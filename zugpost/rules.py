"""Regeln, blockierte Absender und Ordnersuche."""
import json, re, time

FIELDS = {"from": "Absender", "to": "Empfänger", "subject": "Betreff", "body": "Text", "size": "Größe (KB)", "att": "Hat Anhang", "important": "Hohe Wichtigkeit"}
OPS = {"contains": "enthält", "not": "enthält nicht", "is": "ist genau", "starts": "beginnt mit", "regex": "passt auf Muster", "gt": "größer als"}
ACTIONS = {"move": "Verschieben nach", "category": "Kategorie zuweisen", "read": "Als gelesen markieren", "flag": "Kennzeichnen", "pin": "Anheften", "copy": "Kopieren nach", "alert": "Hinweisfenster zeigen", "delete": "In den Papierkorb", "stop": "Keine weiteren Regeln"}


def test(store, m, c):
    f, op, v = c["field"], c.get("op", ""), str(c.get("value", "")).strip()
    if f == "att":
        return bool(m["has_att"])
    if f == "important":
        return m["importance"] > 0
    if f == "size":
        try:
            return m["size"] > float(v.replace(",", ".")) * 1024
        except ValueError:
            return False
    if f == "body":
        r = store.one("SELECT body FROM fts WHERE rowid=?", m["id"])
        x = r[0] if r else ""
    else:
        x = {"from": f"{m['sender_name']} {m['sender']}", "to": m["rcpt"], "subject": m["subject"]}[f] or ""
    a, b = x.lower(), v.lower()
    if not v:
        return False
    if op == "is":
        return b == a or (f == "from" and b in (m["sender"], (m["sender_name"] or "").lower()))
    if op == "regex":
        try:
            return bool(re.search(v, x[:20000], re.I))
        except re.error:
            return False
    return {"contains": b in a, "not": b not in a, "starts": a.startswith(b) or (f == "from" and m["sender"].startswith(b))}.get(op, False)


def apply(store, mids):
    """Auf neue Nachrichten anwenden; liefert die IDs, die danach noch im ursprünglichen Ordner liegen."""
    rules = [(json.loads(r["conditions"]), json.loads(r["actions"]), r["match_all"]) for r in store.all("SELECT * FROM rules WHERE enabled=1 ORDER BY position,id")]
    blocked = set(store.get("blocked", []))
    keep = []
    for mid in mids:
        m = store.one("SELECT * FROM messages WHERE id=? AND deleted=0", mid)
        if not m:
            continue
        acc = store.account_of(mid)
        if m["sender"] in blocked or "@" + m["sender"].split("@")[-1] in blocked:
            j = store.folder_by_role(acc["id"], "junk")
            if j:
                store.move(mid, j["id"])
                continue
        if m["thread"] and store.one("SELECT 1 FROM messages WHERE thread=? AND muted=1", m["thread"]):
            store.set_flag(mid, "seen", True)
            t = store.folder_by_role(acc["id"], "trash")
            if t:
                store.move(mid, t["id"])
                continue
        moved = False
        for conds, acts, every in rules:
            if not conds or not (all if every else any)(test(store, m, c) for c in conds):
                continue
            stop = False
            for a in acts:
                k, v = a["do"], a.get("value")
                if k == "move" and v and store.one("SELECT 1 FROM folders WHERE id=?", int(v)):
                    store.move(mid, int(v)); moved = True
                elif k == "delete":
                    t = store.folder_by_role(acc["id"], "trash")
                    if t:
                        store.move(mid, t["id"]); moved = True
                elif k == "category" and v:
                    cur = [x for x in m["categories"].split(",") if x]
                    store.run("UPDATE messages SET categories=? WHERE id=?", ",".join(dict.fromkeys(cur + [v])), mid)
                elif k == "copy" and v and store.one("SELECT 1 FROM folders WHERE id=?", int(v)):
                    store.copy(mid, int(v))
                elif k == "alert":
                    store.set("alerts", (store.get("alerts", []) + [mid])[-50:])
                elif k == "read":
                    store.set_flag(mid, "seen", True)
                elif k == "flag":
                    store.set_flag(mid, "flagged", True)
                elif k == "pin":
                    store.run("UPDATE messages SET pinned=1 WHERE id=?", mid)
                elif k == "stop":
                    stop = True
            if stop or moved:
                break
            m = store.one("SELECT * FROM messages WHERE id=?", mid)
        if not moved:
            keep.append(mid)
    return keep


def wake_snoozed(store):
    now = int(time.time())
    r = store.all("SELECT id FROM messages WHERE snooze_until>0 AND snooze_until<=?", now)
    for m in r:
        store.run("UPDATE messages SET snooze_until=0,date=? WHERE id=?", now, m["id"])
        store.set_flag(m["id"], "seen", False)
    return [m["id"] for m in r]
