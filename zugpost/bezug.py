"""Verknüpfung zwischen einer Mail und dem, was daraus entstanden ist: Termine und Aufgaben.
Gemerkt wird die Kennung der Nachricht (Message-ID), nicht nur die Nummer hier in der Datenbank. So übersteht der Bezug das Verschieben,
auch in ein anderes Konto oder durch ein anderes Programm. „mail“ hält Absender und Betreff fest, falls es die Nachricht nicht mehr gibt."""
from datetime import date

KEYS = ("msg_id", "msgid", "mail")
name = lambda m: " · ".join((m["sender_name"] or m["sender"] or "Unbekannt", m["subject"] or "(kein Betreff)"))[:300]


def migrate(store):
    """Nach dem Anlegen der Spalten: ältere Aufgaben kennen nur die Nummer der Nachricht"""
    store.db.execute("CREATE TABLE IF NOT EXISTS dlinks(event INTEGER PRIMARY KEY, msg_id INT, msgid TEXT DEFAULT '', mail TEXT DEFAULT '')")  # Termine im Kalender des Handys
    for t in store.all("SELECT id,msg_id FROM tasks WHERE msg_id IS NOT NULL AND mail=''"):
        store.update("tasks", t["id"], **(link(store, t["msg_id"]) or dict(msg_id=None)))


def link(store, mid):
    """Angaben zu einer Nachricht, wie sie Termin oder Aufgabe mitbekommen; {} ohne Nachricht"""
    m = mid and store.one("SELECT * FROM messages WHERE id=?", mid)
    return dict(msg_id=m["id"], msgid=m["msgid"] or "", mail=name(m)) if m else {}


def find(store, r):
    """Nachricht zu einem Termin oder einer Aufgabe, am liebsten außerhalb des Papierkorbs"""
    if not r or not r["mail"]:
        return None
    q = "SELECT m.*,f.role FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.deleted=0 AND "
    if r["msgid"]:
        return store.one(q + "m.msgid=? ORDER BY f.role IN ('trash','junk'),m.id!=?,m.id", r["msgid"], r["msg_id"] or 0)
    m = store.one(q + "m.id=?", r["msg_id"] or 0)
    return m if m and name(m) == r["mail"] else None  # Nummern werden nach dem Löschen neu vergeben


def show(store, r):
    """Für die Anzeige: dict(id, text, gone) oder None"""
    if not r or not r["mail"]:
        return None
    m = find(store, r)
    return dict(id=m["id"] if m else 0, text=r["mail"], gone=not m, trash=bool(m and m["role"] == "trash"))


def made(store, mid):
    """Was aus dieser Nachricht entstanden ist: Liste aus dict(kind, id, title, when, done)"""
    m = store.one("SELECT id,msgid,sender_name,sender,subject FROM messages WHERE id=?", mid)
    if not m:
        return []
    w, a = ("msgid=?", (m["msgid"],)) if m["msgid"] else ("msgid='' AND msg_id=? AND mail=?", (mid, name(m)))
    out = [dict(kind="task", id=t["id"], title=t["title"], when=t["due"] or "", done=bool(t["done"])) for t in store.all(f"SELECT * FROM tasks WHERE mail!='' AND {w} ORDER BY id", *a)]
    seen = set()
    for e in store.all(f"SELECT * FROM events WHERE mail!='' AND {w} ORDER BY recurrence_id!='',start", *a):
        if e["uid"] not in seen:
            seen.add(e["uid"]); out.append(dict(kind="event", id=e["id"], title=e["summary"], when=e["start"], done=not e["rrule"] and e["end"][:10] < date.today().isoformat()))
    return out


def text(x):
    d = x["when"][:10].split("-"); t = f"{d[2]}.{d[1]}.{d[0]}" if len(d) == 3 else ""
    if x["kind"] == "event":
        return f"Termin: {x['title']}" + (f", {t}" if t else "")
    return f"Aufgabe: {x['title']}" + (", erledigt" if x["done"] else f", fällig {t}" if t else "")


def warn(store, mids):
    """Hinweis vor oder nach dem Löschen, wenn an den Nachrichten noch etwas Offenes hängt; sonst leer"""
    mids = set(mids); td = date.today().isoformat(); hit = {}
    for r in store.all("SELECT 'Aufgabe' k,title t,msg_id,msgid,mail,'t'||id u FROM tasks WHERE mail!='' AND done=0 UNION ALL SELECT 'Termin',summary,msg_id,msgid,mail,uid FROM events WHERE mail!='' AND (rrule!='' OR end>=?)", td):
        m = find(store, r)
        if m and m["id"] in mids:
            hit.setdefault(r["u"], f"{r['k']} „{r['t']}“")
    h = list(hit.values()); return "" if not h else "Damit verknüpft: " + ", ".join(h[:3]) + (f" und {len(h) - 3} weitere" if len(h) > 3 else "")


def by_uid(store, uid, mid):
    """Angenommene Einladung: der Termin zeigt auf die Mail, auch wenn ihn Google angelegt hat"""
    d = link(store, mid)
    d and store.run("UPDATE events SET msg_id=?,msgid=?,mail=? WHERE uid=?", d["msg_id"], d["msgid"], d["mail"], uid)
