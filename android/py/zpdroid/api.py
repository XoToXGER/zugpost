"""Alles, was die Oberfläche aufrufen kann. Jede Funktion bekommt ein dict und liefert JSON-taugliche Daten."""
import base64, html as H, json, os, re, shutil, tempfile, threading, time, uuid
from datetime import date, datetime, timedelta, timezone
from zugpost import VERSION, bezug, crypt, extras, gcal, ical, mailutil as mu, net, rules, sigcore as G, smime, sorter
from zugpost.store import Store, check_backup, restore_backup
from .events import Ask, Cal
from .motor import Motor

F = {}
STEPS = [dict(name="Erledigt", acts=[dict(do="read"), dict(do="done"), dict(do="archive")]), dict(name="Antworten und löschen", acts=[dict(do="reply"), dict(do="delete")]), dict(name="Team-E-Mail", acts=[dict(do="mail", value="")])]
DEFAULTS = dict(theme="system", font=0, threads=True, groups=True, density=1, preview=2, swipe_left="trash", swipe_right="archive", after="list", undo_seconds=10, check_att=True, confirm_subject=True, quote_reply="indent", quote_forward="include", remote_images=False, receipt_policy="ask", fetch="push", notify=True, notify_hide=False, remind=True, task_remind=True, task_hour=9, holidays="", birthdays=True, device_calendar=True, device_contacts=True, default_reminder=15, cal_view="", week_no=True, cal_start=7, auto_invites="", keep_declined=False, mark_read=True, autoarchive=0, offline=False, search_trash=False, ribbon=True, layout="auto", invite_delete=False, accent="", ms_client="", update_start=True, ai_on=False, sort_on=False, sort_unread=False, ai_notify=False, ai_auto=False)
FREE = set(DEFAULTS) | {"device_hidden", "phone_calendar", "quiet_accounts", "blocked", "image_senders", "folded", "quicksteps", "asked_backup", "autoreply", "last_key"}


def api(fn):
    F[fn.__name__.rstrip("_")] = fn; return fn


class App:
    def __init__(self):
        self.s = self.m = self.b = None; self.undo = []; self.cache = ""; self.ms = self.g = self.update = None; self.open = 0


A = App()


def start(bridge, cache):
    """Einmal beim Start des Prozesses; bridge ist die Java-Seite."""
    import zugpost.net as n
    A.b, A.cache = bridge, cache; os.makedirs(cache, exist_ok=True); A.s = Store(); A.m = Motor(A.s, bridge); A.m.reading = lambda: A.open
    for k in ("auto_backup",):
        A.s.get(k) is None and A.s.set(k, 0)


def call(name, args="{}"):
    """Einstieg aus Java: JSON hinein, JSON heraus"""
    try:
        r = dict(ok=True, data=F[name](**json.loads(args or "{}")))
    except Ask as e:
        r = dict(ok=False, error=str(e), ask=True)
    except (gcal.GAuthError, gcal.GError) as e:
        r = dict(ok=False, error=str(e), ask=True)
    except KeyError as e:
        r = dict(ok=False, error=f"Unbekannt: {e}")
    except Exception as e:
        import traceback; traceback.print_exc(); r = dict(ok=False, error=net.friendly(e))
    finally:
        A.s and A.s.db.in_transaction and A.s.db.execute("ROLLBACK")
    return json.dumps(r)


def tick():
    return A.m.tick()


def wake():
    return A.m.next_wake()


def has_accounts():
    return bool(A.m.accounts())


def live():
    """Der Dienst läuft: Dauerverbindungen aufbauen und einmal abrufen"""
    A.m.idle(); A.m.sync(None, True)


def network():
    """Neue Netzverbindung: alte Dauerverbindungen sind tot, sofort neu aufbauen"""
    with A.m.lock:
        ds = [A.m.idlers.pop(i) for i in [*A.m.idlers]]
    [d.end() for d in ds]; A.m.idle(); A.m.sync(None, True); A.m.kick.set()


def timezone(name):
    os.environ["TZ"] = name; hasattr(time, "tzset") and time.tzset(); A.m.emit("calendar"); return tick()


def background(seconds=45):
    """Vom Hintergrunddienst: abrufen, Fälliges erledigen, nächsten Wecker liefern"""
    A.m.sync(None, True, seconds); return A.m.tick()


get = lambda k: A.s.get(k, DEFAULTS.get(k))
J = lambda rows: [dict(r) for r in rows]


# --- Überblick ---------------------------------------------------------------
@api
def boot():
    s = A.s; return dict(version=VERSION, settings=dict({k: get(k) for k in FREE}, ms_client=ms_client()), accounts=accounts(), folders=folders(), hints=hint_count(), categories=J(s.all("SELECT * FROM categories")), quicksteps=s.get("quicksteps", STEPS), labels=dict(rules=dict(fields=rules.FIELDS, ops=rules.OPS, actions=rules.ACTIONS), states=extras.STATES, sig=dict(styles=G.STYLES, fonts=G.FONTS, fields=G.FIELDS)), crypt=bool(s.get("backup_crypt")))


def accounts():
    s = A.s; return [dict(id=a["id"], name=a["name"], email=a["email"], realname=a["realname"], color=a["color"], owner=a["owner"], state=A.m.state.get(a["id"]), idle=getattr(A.m.idlers.get(a["id"]), "state", ""), busy=a["id"] in A.m.running) for a in s.all("SELECT * FROM accounts WHERE kind='imap' ORDER BY position,id")]


ROLE = {"inbox": "Posteingang", "sent": "Gesendet", "drafts": "Entwürfe", "archive": "Archiv", "junk": "Junk", "trash": "Papierkorb"}


def fname(f):
    return ROLE.get(f["role"]) or f["name"].split("/")[-1]


def tree(fs):
    """Unterordner direkt hinter ihren Elternordner stellen, auch unter den Posteingang; Ordner mit fester Aufgabe stehen immer oben"""
    by = {f["name"].lower(): f for f in fs if f["sel"] or not f["role"]}; kids = {}
    for f in fs:
        up = f["name"]
        while not f["role"] and "/" in up:
            up = up.rsplit("/", 1)[0]
            if up.lower() in by:
                f["parent"] = by[up.lower()]["id"]; break
        kids.setdefault(f["parent"], []).append(f)
    out = []

    def add(i, d):
        for f in kids.get(i, []):
            f["depth"] = d; out.append(f); add(f["id"], d + 1)
    add(0, 0); return out


@api
def folders():
    s = A.s; un = {r[0]: (r[1], r[2]) for r in s.all("SELECT folder_id,SUM(seen=0),COUNT(*) FROM messages WHERE deleted=0 AND snooze_until=0 GROUP BY folder_id")}; out = []
    for a in s.all("SELECT * FROM accounts ORDER BY kind='local',position,id"):
        fs = [dict(id=f["id"], name=f["name"], title=fname(f), role=f["role"], depth=0, parent=0, unread=un.get(f["id"], (0, 0))[0] or 0, total=un.get(f["id"], (0, 0))[1], fav=f["favorite"], sel=f["selectable"]) for f in s.all("SELECT * FROM folders WHERE account_id=? AND role!='all' ORDER BY name COLLATE NOCASE", a["id"])]
        fs.sort(key=lambda f: (list(ROLE).index(f["role"]) if f["role"] in ROLE else 9)); fs = tree(fs); out.append(dict(id=a["id"], name=a["name"], local=a["kind"] == "local", folders=fs))
    n = lambda q: s.one(q)[0]
    return dict(accounts=out, searches=J(s.all("SELECT * FROM searchfolders ORDER BY name")), unread=n("SELECT COUNT(*) FROM messages m JOIN folders f ON f.id=m.folder_id WHERE f.role='inbox' AND m.seen=0 AND m.deleted=0 AND m.snooze_until=0"), snoozed=n("SELECT COUNT(*) FROM messages WHERE snooze_until>0 AND deleted=0"), flagged=n("SELECT COUNT(*) FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.flagged=1 AND m.deleted=0 AND f.role NOT IN ('trash','junk')"), outbox=n("SELECT COUNT(*) FROM outbox"), failed=n("SELECT COUNT(*) FROM outbox WHERE status='Fehler'"))


# --- Listen ------------------------------------------------------------------
FILTER = {"": "", "unread": " AND m.seen=0", "flagged": " AND m.flagged=1", "att": " AND m.has_att=1", "important": " AND m.importance>0", "pinned": " AND m.pinned=1"}
SORT = {"date": "m.date DESC", "old": "m.date ASC", "from": "COALESCE(NULLIF(m.sender_name,''),m.sender) COLLATE NOCASE,m.date DESC", "subject": "m.subject COLLATE NOCASE,m.date DESC", "size": "m.size DESC"}


def where(key, q="", scope="all", flt=""):
    s = A.s; k, _, i = key.partition(":"); a = []; t = "Alle Posteingänge"; w = "f.role='inbox' AND m.snooze_until=0"; f = None
    if k == "folder":
        f = s.one("SELECT f.*,a.name an,a.kind ak FROM folders f JOIN accounts a ON a.id=f.account_id WHERE f.id=?", int(i))
        if not f:
            return where("unified", q, "all", flt)
        w, a, t = "m.folder_id=? AND m.snooze_until=0", [f["id"]], fname(f)
    elif k == "snoozed":
        w, t = "m.snooze_until>0", "Zurückgestellt"
    elif k == "flagged":
        w, t = "m.flagged=1 AND f.role NOT IN ('trash','junk')", "Gekennzeichnet"
    elif k == "search":
        r = s.one("SELECT * FROM searchfolders WHERE id=?", int(i))
        if r:
            w, a = s.search_sql(r["query"]); w += " AND f.role NOT IN ('trash','junk')"; t = r["name"]
    if q.strip():
        w, a = s.search_sql(q); t = "Suche"
        if f and scope == "folder":
            w += " AND (f.id=? OR (f.account_id=? AND substr(f.name,1,?)=?))"; a += [f["id"], f["account_id"], len(f["name"]) + 1, f["name"] + "/"]
        elif f and scope == "account":
            w += " AND f.account_id=?"; a.append(f["account_id"])
        if "ordner:" not in q and scope != "folder" and not get("search_trash"):
            w += " AND f.role NOT IN ('trash','junk')"
    return w + FILTER.get(flt, ""), a, t, f


@api
def list_(key="unified", q="", scope="all", flt="", sort="date", limit=60, threads=None):
    s = A.s; w, a, t, f = where(key, q, scope, flt); order = SORT[sort]; th = get("threads") if threads is None else threads
    pin = "m.pinned DESC," if sort in ("date", "old") else ""; cap = max(400, limit * 6)
    rows = s.all(f"SELECT m.id,m.thread,m.subject,m.sender_name,m.sender,m.rcpt,m.date,m.preview,m.seen,m.flagged,m.answered,m.has_att,m.importance,m.pinned,m.categories,m.snooze_until,m.due,m.size,f.role,f.name fn,f.account_id FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.deleted=0 AND {w} ORDER BY {pin}{order} LIMIT {cap}", *a); out, by = [], {}
    for m in rows:
        g = by.get(m["thread"]) if th else None
        if g:
            g["ids"].append(m["id"]); g["n"] += 1; g["unread"] += not m["seen"]; g["flagged"] = g["flagged"] or m["flagged"]; g["att"] = g["att"] or m["has_att"]; w_ = m["sender_name"] or m["sender"]; w_ in g["people"] or g["people"].append(w_); continue
        if len(out) >= limit:
            continue
        own = m["role"] in ("sent", "drafts"); r = [x[0] or x[1] for x in mu.split_addresses(m["rcpt"] or "")]
        d = dict(id=m["id"], ids=[m["id"]], n=1, unread=int(not m["seen"]), who=("An: " + ", ".join(r[:3]) if r else "(kein Empfänger)") if own else m["sender_name"] or m["sender"], people=[m["sender_name"] or m["sender"]], sender=m["sender"], subject=m["subject"] or "(kein Betreff)", preview=m["preview"], date=m["date"], flagged=m["flagged"], answered=m["answered"], att=m["has_att"], imp=m["importance"], pinned=m["pinned"], cats=[c for c in m["categories"].split(",") if c], snooze=m["snooze_until"], due=m["due"], size=m["size"], role=m["role"], folder=ROLE.get(m["role"]) or m["fn"].split("/")[-1], account=m["account_id"]); out.append(d); by[m["thread"]] = d
    total = s.one(f"SELECT COUNT(*),SUM(m.seen=0) FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.deleted=0 AND {w}", *a)
    return dict(title=t, sub=f["an"] if f else "", role=f["role"] if f else "", rows=out, total=total[0], unread=total[1] or 0, more=len(rows) == cap or len(out) >= limit and len(by) >= limit and len(rows) > sum(r["n"] for r in out))


@api
def outbox():
    return J(A.s.all("SELECT id,subject,rcpts,send_at,status,error FROM outbox ORDER BY send_at"))


@api
def outbox_do(id, what):
    o = A.s.one("SELECT * FROM outbox WHERE id=?", id)
    if not o or o["status"] == "sendet":
        raise Ask("Diese Nachricht wird gerade gesendet oder ist schon weg.")
    if what == "now":
        A.s.update("outbox", id, status="wartet", send_at=int(time.time()), error=""); A.m.kick.set(); return {}
    A.s.run("DELETE FROM outbox WHERE id=?", id); A.m.emit("changed")
    if what == "delete":
        return {}
    acc = o["account_id"]; f = A.s.role_folder(acc, "drafts"); mid, _ = A.s.add_message(f["id"], bytes(o["raw"]), seen=1); A.s.op(mid, "append")  # zurück in die Entwürfe
    if o["draft_id"] and A.s.one("SELECT 1 FROM messages WHERE id=?", o["draft_id"]):
        A.s.expunge(o["draft_id"])
    A.m.push_soon(); return dict(draft=mid)


# --- Eine Nachricht -------------------------------------------------------------
@api
def thread(ids):
    """Nachrichten einer Unterhaltung samt eigener Antworten, älteste zuerst"""
    s = A.s; t = {r[0] for r in s.all(f"SELECT thread FROM messages WHERE id IN ({','.join('?' * len(ids))})", *ids)}; bad = "('drafts')" if s.one("SELECT 1 FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.id=? AND f.role IN ('trash','junk')", ids[0]) else "('trash','junk','drafts')"
    ex = [] if len(t) != 1 else s.all(f"SELECT m.id FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.thread=? AND m.deleted=0 AND f.role NOT IN {bad}", *t); all_ids = dict.fromkeys(ids + [r[0] for r in ex]); seen = set(); out = []
    for m in s.all(f"SELECT m.id,m.msgid,m.sender_name,m.sender,m.date,m.preview,m.seen,m.has_att,f.role FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.id IN ({','.join('?' * len(all_ids))}) AND m.deleted=0 ORDER BY m.date,m.id", *all_ids):
        if m["msgid"] and m["msgid"] in seen and m["id"] not in ids:
            continue
        seen.add(m["msgid"]); out.append(dict(m))
    return out


def content(mid):
    raw = A.s.raw(mid); m = mu.parse(raw); return raw, m, mu.Content(m)


@api
def message(id, images=False, read=True):
    s = A.s; r = s.one("SELECT m.*,f.role,f.name fn,f.account_id FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.id=?", id)
    if not r:
        raise Ask("Diese Nachricht gibt es nicht mehr.")
    raw, m, c = content(id); bars = []; bar = lambda t, kind="", b=(): bars.append(dict(text=t, kind=kind, buttons=list(b)))
    rep = mu.split_addresses(mu.hdr(m, "Reply-To"))
    if rep and rep[0][1].lower().split("@")[-1] != r["sender"].split("@")[-1]:
        bar(f"Antworten gehen an eine andere Adresse: {rep[0][1]}")
    if r["sender_name"] and re.search(r"\S+@\S+\.\w+", r["sender_name"]) and r["sender"] not in r["sender_name"].lower():
        bar(f"Vorsicht: Der angezeigte Name enthält eine andere Adresse. Tatsächlicher Absender: {r['sender']}", "bad")
    A.open = id; sm = smime.kind(m)
    if c.encrypted or sm == "encrypted":
        bar(f"Diese Nachricht ist mit {'S/MIME' if sm else 'PGP'} verschlüsselt. Öffnen kannst du sie nur mit Zugpost am PC.")
    elif c.signed or sm:
        bar(f"Diese Nachricht ist mit {'S/MIME' if sm else 'PGP'} signiert. Prüfen kannst du das nur mit Zugpost am PC.")
    bars += assist.bars(id); bars += made_bars(id)
    allow = images or r["sender"] in s.get("image_senders", []) or get("remote_images"); h, ext = mu.render_html(c, allow)
    if ext and not allow:
        bar("Externe Bilder sind blockiert, damit Absender nicht sehen, ob du gelesen hast.", "", [["Bilder laden", "images"], ["Immer für diesen Absender", "images_always"]])
    if c.calendar:
        x = Cal(A.m).reader(id, c); x and bars.append(dict(x, cal=True))
    x = mu.hdr(m, "Expires") or mu.hdr(m, "Expiry-Date")
    if x:
        try:
            t = mu.parsedate_to_datetime(x).timestamp(); bar(("Abgelaufen seit " if t < time.time() else "Gültig bis ") + f"{datetime.fromtimestamp(t):%d.%m.%Y, %H:%M} Uhr")
        except (TypeError, ValueError, OverflowError, OSError):
            pass
    sens = {"personal": "Persönlich", "private": "Privat", "company-confidential": "Vertraulich"}.get(mu.hdr(m, "Sensitivity").strip().lower()); sens and bar(f"Vom Absender gekennzeichnet als: {sens}")
    if r["flagged"] and r["due"]:
        bar("Nachverfolgung: fällig am " + "{2}.{1}.{0}".format(*r["due"].split("-")), "", [["Erledigt", "done"]])
    pol = get("receipt_policy"); wish = mu.hdr(m, "Disposition-Notification-To") and not r["answered"] and id not in s.get("receipts", []) and r["role"] not in ("sent", "drafts", "junk", "trash")
    if wish and pol == "always":
        receipt(id, True)
    elif wish and pol == "ask":
        bar("Der Absender bittet um eine Lesebestätigung.", "", [["Bestätigen", "receipt"], ["Ignorieren", "receipt_no"]])
    if read and not r["seen"] and get("mark_read"):
        s.set_flag(id, "seen", True); A.b.cancel(json.dumps([id])); A.m.push_soon(); A.m.emit("changed")
    p = lambda k: [dict(name=n, mail=a) for n, a in mu.split_addresses(mu.hdr(m, k))]; own = s.one("SELECT 1 FROM accounts WHERE kind='imap' AND email=? COLLATE NOCASE", r["sender"])
    return dict(id=id, subject=r["subject"] or "(kein Betreff)", name=r["sender_name"], sender=r["sender"], to=p("To"), cc=p("Cc"), bcc=p("Bcc"), date=r["date"], seen=1 if read else r["seen"], flagged=r["flagged"], pinned=r["pinned"], due=r["due"], muted=r["muted"], cats=[x for x in r["categories"].split(",") if x], html=h, rich=bool(c.html), bars=bars, role=r["role"], account=r["account_id"], own=bool(own), blocked=r["sender"] in s.get("blocked", []), snooze=r["snooze_until"], unsub=unsub(m), folder=r["folder_id"],
                atts=[dict(i=i, name=a["name"], type=a["type"], size=len(a["data"])) for i, a in enumerate(c.visible_attachments())])


def made_bars(mid):
    """Was aus einer Mail entstanden ist: Aufgaben, eigene Termine und solche im Kalender des Geräts"""
    s = A.s; m = s.one("SELECT msgid FROM messages WHERE id=?", mid); h = s.one("SELECT task_id FROM hints WHERE msg_id=? AND status='done'", mid); xs = [x for x in bezug.made(s, mid) if not (h and x["kind"] == "task" and x["id"] == h["task_id"] and not x["done"])]
    for d in s.all("SELECT * FROM dlinks WHERE msgid=? AND (msgid!='' OR msg_id=?)", m["msgid"] or "", mid):
        try:
            r = json.loads(A.b.cal_event(d["event"])); a = datetime.fromtimestamp(r["start"] / 1000, timezone.utc if r["allday"] else ical.zone("")); xs.append(dict(kind="event", dev=str(r["start"]), id=d["event"], title=r["title"], when=a.replace(tzinfo=None).isoformat(), done=False))
        except Exception:  # am Handy gelöscht oder Kalender nicht mehr freigegeben
            pass
    return [dict(text=bezug.text(x), kind="", buttons=[["Öffnen", f"m:{x['kind']}:" + (f"d{x['id']}:{x['dev']}" if x.get("dev") else f"l{x['id']}:" if x["kind"] == "event" else str(x["id"]))]]) for x in xs[:4]]


def unsub(m):
    u = re.findall(r"<\s*((?:https?|mailto):[^>\s]+)\s*>", mu.hdr(m, "List-Unsubscribe")); return next((x for x in u if x.startswith("http")), u[0] if u else "")


@api
def attachment(id, i):
    """Anhang in den Zwischenspeicher legen, damit ihn das Handy öffnen oder speichern kann"""
    a = content(id)[2].visible_attachments()[i]; d = os.path.join(A.cache, "att", f"{id}-{i}"); os.makedirs(d, exist_ok=True); p = os.path.join(d, a["name"])
    with open(p, "wb") as f:
        f.write(a["data"])
    n = a["name"].lower(); return dict(path=p, name=a["name"], type=a["type"], kind="ics" if a["type"] == "text/calendar" or n.endswith(".ics") else "vcf" if n.endswith(".vcf") else "", image=a["type"].startswith("image/"))


@api
def source(id):
    p = os.path.join(A.cache, "att", f"quelle-{id}"); os.makedirs(p, exist_ok=True); r = A.s.one("SELECT subject FROM messages WHERE id=?", id); p = os.path.join(p, mu.safe_name(re.sub(r'[:*?"<>|]', "_", (r and r[0]) or "Nachricht"))[:80] + ".eml"); raw = A.s.raw(id); open(p, "wb").write(raw)
    return dict(path=p, name=os.path.basename(p), type="message/rfc822", head=raw[:60000].decode("utf-8", "replace"))


@api
def plain(id):
    c = content(id)[2]; r = A.s.one("SELECT subject,sender_name,sender FROM messages WHERE id=?", id); return dict(title=r[0] or "", who=r[1] or r[2], text=re.sub(r"(?m)^>.*\n?", "", c.body_text())[:60000])


@api
def printable(id):
    r = A.s.one("SELECT * FROM messages WHERE id=?", id); m, c = content(id)[1:]; h, _ = mu.render_html(c, r["sender"] in A.s.get("image_senders", []) or get("remote_images")); e = H.escape
    head = f"<h2 style='font:600 18px sans-serif;margin:0 0 8px'>{e(r['subject'] or '')}</h2><p style='font:12px sans-serif;border-bottom:1px solid #999;padding-bottom:8px'>Von: {e(mu.formataddr_u((r['sender_name'], r['sender'])))}<br>An: {e(mu.hdr(m, 'To'))}<br>{datetime.fromtimestamp(r['date']):%d.%m.%Y, %H:%M} Uhr</p>"; return dict(title=r["subject"] or "Nachricht", html=h.replace("<body>", "<body>" + head, 1))


@api
def receipt(id, yes):
    s = A.s
    if yes:
        acc = s.account_of(id); r = s.one("SELECT * FROM messages WHERE id=?", id); to = mu.split_addresses(mu.hdr(mu.parse(s.raw(id)), "Disposition-Notification-To"))
        if acc["kind"] == "imap" and to:
            A.m.enqueue(acc, mu.build((acc["realname"], acc["email"]), to[:1], [], [], "Gelesen: " + r["subject"], f"Deine Nachricht „{r['subject']}“ vom {datetime.fromtimestamp(r['date']):%d.%m.%Y, %H:%M} Uhr wurde angezeigt.", in_reply_to=r["msgid"]), [to[0][1]])
    s.set("receipts", (s.get("receipts", []) + [id])[-2000:])


@api
def invitation(id, what):
    return Cal(A.m).answer(id, what)


# --- Aktionen auf Nachrichten ---------------------------------------------------
def by_account(ids, role):
    g = {}
    for i in ids:
        a = A.s.account_of(i); f = a and (A.s.role_folder(a["id"], role, False) if role == "trash" else A.s.folder_by_role(a["id"], role)); g.setdefault(f["id"] if f else None, []).append(i)
    return g


def hint_count():
    from zugpost import ki
    return dict(tasks=len(ki.pending(A.s)), sort=len(sorter.pending(A.s)))


def shift(ids, fid, learn=False):
    """Verschieben und fürs Rückgängigmachen merken; über Konten hinweg geht das nicht zurück."""
    s = A.s; dst = s.one("SELECT account_id FROM folders WHERE id=?", fid); keep = []
    for i in ids:
        m = s.one("SELECT m.folder_id,f.account_id FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.id=? AND m.deleted=0", i)
        if m and m[0] != fid:
            m[1] == dst[0] and keep.append((i, m[0])); s.move(i, fid); learn and sorter.learn(s, i, m[0], fid)
    if keep:
        A.undo = A.undo[-19:] + [keep]
    return len(keep)


@api
def act(what, ids, arg=None):
    s = A.s; ids = [i for i in ids if s.one("SELECT 1 FROM messages WHERE id=? AND deleted=0", i)]; r = {}; U = lambda **k: [s.update("messages", i, **k) for i in ids]
    if what in ("read", "unread"):
        [s.set_flag(i, "seen", what == "read") for i in ids]
    elif what in ("flag", "unflag"):
        [s.set_flag(i, "flagged", what == "flag") for i in ids]; what == "unflag" and U(due="", remind=0)
    elif what in ("pin", "unpin"):
        U(pinned=int(what == "pin"))
    elif what == "due":  # arg: {"due": ISO-Datum oder "", "remind": Zeit}; None = erledigt
        for i in ids:
            s.set_flag(i, "flagged", arg is not None); s.update("messages", i, due=(arg or {}).get("due", ""), remind=(arg or {}).get("remind", 0))
    elif what == "snooze":
        U(snooze_until=int(arg or 0))
    elif what in ("cat", "uncat"):
        for i in ids:
            c = [x for x in s.one("SELECT categories FROM messages WHERE id=?", i)[0].split(",") if x and x != arg]; s.update("messages", i, categories=",".join(c + ([arg] if what == "cat" else [])))
    elif what in ("mute", "unmute"):
        for i in ids:
            s.run("UPDATE messages SET muted=? WHERE thread=(SELECT thread FROM messages WHERE id=?)", int(what == "mute"), i)
    elif what == "move":
        r = dict(undo=shift(ids, int(arg), True), n=len(ids))
    elif what == "copy":
        [s.copy(i, int(arg)) for i in ids]
    elif what in ("archive", "junk", "inbox"):
        n = 0
        for f, x in by_account(ids, what).items():
            if f is None:
                raise Ask(f"Dieses Konto hat keinen Ordner „{ROLE[what]}“.")
            n += shift(x, f)
        r = dict(undo=n, n=len(ids))
    elif what == "trash":
        final, n, hint = [], 0, bezug.warn(s, ids)
        for f, x in by_account(ids, "trash").items():
            for i in x:
                if f is None or s.one("SELECT folder_id FROM messages WHERE id=?", i)[0] == f:
                    final.append(i)
                else:
                    n += shift([i], f)
        if n > 1:  # als einen Schritt merken
            A.undo[-n:] = [[y for z in A.undo[-n:] for y in z]]
        if final and arg != "final":
            return dict(confirm=len(final), undo=n, **({"hint": h} if (h := bezug.warn(s, final)) else {}))
        [s.expunge(i) for i in final]; r = dict(undo=n, n=len(ids), hint=hint)
    elif what == "final":
        [s.expunge(i) for i in ids]
    what in ("read", "archive", "trash", "final", "junk", "move", "snooze") and ids and A.b.cancel(json.dumps(ids)); A.m.push_soon(); A.m.kick.set(); A.b.rearm(); A.m.emit("changed"); return r


@api
def undo():
    if not A.undo:
        return 0
    x = A.undo.pop(); n = 0
    for i, f in x:
        if A.s.one("SELECT 1 FROM messages WHERE id=? AND deleted=0", i) and A.s.one("SELECT 1 FROM folders WHERE id=?", f):
            A.s.move(i, f); n += 1
    A.m.push_soon(); A.m.emit("changed"); return n


@api
def sender_do(what, sender, id=None):
    s = A.s
    if what in ("block", "unblock"):
        b = set(s.get("blocked", [])); (b.add if what == "block" else b.discard)(sender); s.set("blocked", sorted(b))
        return act("junk", [id]) if what == "block" and id else {}
    if what == "images":
        s.set("image_senders", sorted(set(s.get("image_senders", []) + [sender]))); return {}
    ids = [r[0] for r in s.all("SELECT m.id FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.sender=? AND f.role='inbox' AND m.deleted=0 ORDER BY m.date DESC", sender)]
    if what == "count":
        return dict(n=len(ids))
    ids = ids[1:] if what == "sweep_keep" else ids; n = 0
    for f, x in by_account(ids, "archive" if what == "sweep_archive" else "trash").items():
        n += shift(x, f) if f else 0
    A.m.push_soon(); A.m.emit("changed"); return dict(undo=n)


@api
def clean(ids):
    """Unterhaltung aufräumen: vollständig zitierte Nachrichten in den Papierkorb"""
    x = extras.redundant(A.s, ids); return dict(n=len(x), **(act("trash", x) if x else {}))


@api
def quickstep(name, ids):
    """Liefert, was danach zu öffnen ist (Antwort, neue Mail)"""
    st = next(q for q in A.s.get("quicksteps", STEPS) if q["name"] == name); order = ["read", "unread", "flag", "done", "category", "reply", "all", "forward", "mail", "event", "task", "copy", "archive", "move", "junk", "delete"]; out = dict(open=None, undo=0)
    for a in sorted(st["acts"], key=lambda a: order.index(a["do"])):
        d, v = a["do"], a.get("value")
        if d in ("reply", "all", "forward", "mail", "event", "task"):
            out["open"] = dict(mode=d, id=ids[0] if ids else None, to=v or ""); continue
        r = act({"done": "due", "category": "cat", "delete": "trash"}.get(d, d), ids, None if d == "done" else v); out["undo"] = r.get("undo", 0) or out["undo"]
    return out


# --- Ordner ----------------------------------------------------------------------
@api
def folder_do(what, id=None, account=None, name="", parent=None):
    s = A.s; f = s.one("SELECT * FROM folders WHERE id=?", id) if id else None; aid = f["account_id"] if f else account; acc = s.one("SELECT * FROM accounts WHERE id=?", aid); name = name.strip().replace("/", "-")

    def path(full):
        if not s.remote(acc):
            return full
        d = s.get(f"delim-{aid}", "/"); return (acc["root"] + d if acc["root"] else "") + net.utf7_enc(full.replace("/", d))
    if what == "create":
        if not name:
            raise Ask("Bitte einen Namen eingeben.")
        p = s.one("SELECT name FROM folders WHERE id=?", parent) if parent else None; full = (p[0] + "/" if p else "") + name; net.folder_command(s, acc, "create", path(full)); s.run("INSERT OR IGNORE INTO folders(account_id,path,name) VALUES(?,?,?)", aid, path(full), full)
    elif what == "rename":
        full = "/".join(f["name"].split("/")[:-1] + [name])
        if not name or s.one("SELECT 1 FROM folders WHERE account_id=? AND name=?", aid, full):
            raise Ask(f"„{name}“ gibt es schon." if name else "Bitte einen Namen eingeben.")
        p = path(full); net.folder_command(s, acc, "rename", f["path"], p)
        for x in s.all("SELECT * FROM folders WHERE account_id=? AND (id=? OR substr(name,1,?)=?)", aid, f["id"], len(f["name"]) + 1, f["name"] + "/"):
            s.update("folders", x["id"], name=full + x["name"][len(f["name"]):], path=p + x["path"][len(f["path"]):])
    elif what == "delete":
        if f["role"]:
            raise Ask("Dieser Ordner gehört fest zum Konto.")
        if s.one("SELECT 1 FROM folders WHERE account_id=? AND substr(name,1,?)=?", aid, len(f["name"]) + 1, f["name"] + "/"):
            raise Ask("Der Ordner enthält Unterordner. Bitte zuerst diese löschen.")
        net.folder_command(s, acc, "delete", f["path"]); [s.drop_message(r[0]) for r in s.all("SELECT id FROM messages WHERE folder_id=?", id)]; s.run("DELETE FROM folders WHERE id=?", id)
    elif what == "empty":
        [s.expunge(r[0]) for r in s.all("SELECT id FROM messages WHERE folder_id=? AND deleted=0", id)]
    elif what == "read":
        [s.set_flag(r[0], "seen", True) for r in s.all("SELECT id FROM messages WHERE folder_id=? AND deleted=0 AND seen=0", id)]
    elif what == "fav":
        s.update("folders", id, favorite=int(not f["favorite"]))
    A.m.push_soon(); A.m.emit("changed"); return {}


@api
def searchfolder(what, id=None, name="", query=""):
    if what == "delete":
        A.s.run("DELETE FROM searchfolders WHERE id=?", id)
    elif id:
        A.s.update("searchfolders", id, name=name, query=query)
    else:
        return A.s.insert("searchfolders", name=name, query=query)


@api
def read_all(key):
    w, a, _, _ = where(key); ids = [r[0] for r in A.s.all(f"SELECT m.id FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.deleted=0 AND m.seen=0 AND {w}", *a)]; act("read", ids); return len(ids)


@api
def sync(only=None):
    if not A.m.accounts():
        raise Ask("Richte zuerst ein E-Mail-Konto ein.")
    if A.m.offline:
        raise Ask("Zugpost ist auf offline gestellt.")
    A.m.next_feeds = 0; A.m.sync(only); A.m.bg(A.m.tick); return {}


# --- Schreiben ---------------------------------------------------------------------
@api
def compose(mode="new", id=None, to="", cc="", bcc="", subject="", body="", account=None):
    """Ausgangsdaten fürs Schreibfenster"""
    s = A.s; accs = s.all("SELECT * FROM accounts WHERE kind='imap' AND enabled=1 ORDER BY position,id")
    if not accs:
        raise Ask("Richte zuerst ein E-Mail-Konto ein.")
    out = dict(account=account or accs[0]["id"], to=to, cc=cc, bcc=bcc, subject=subject, html=H.escape(body).replace("\n", "<br>"), quote="", atts=[], reply_to=None, headers=["", ""], draft=None, importance=0, receipt=False, sign=True, mode=mode)
    if id and mode != "new":
        raw, m, c = content(id); r = s.one("SELECT * FROM messages WHERE id=?", id); acc = s.account_of(id); subj = mu.hdr(m, "Subject"); out["account"] = acc["id"] if acc["kind"] == "imap" else out["account"]
        if mode in ("draft", "again"):
            fr = mu.split_addresses(mu.hdr(m, "From")); x = fr and s.one("SELECT * FROM accounts WHERE kind='imap' AND enabled=1 AND email=? COLLATE NOCASE", fr[0][1]); out["account"] = x["id"] if x else out["account"]; h = c.html
            if h:
                h = re.search(r"(?is)<body[^>]*>(.*)</body>", h); h = h[1] if h else c.html; h = re.sub(r"cid:([^\"'\s>)]+)", lambda k: (lambda p: f"data:{p[0]};base64,{base64.b64encode(p[1]).decode()}" if p else "")(c.inline.get(H.unescape(k[1]))), h)
            else:
                h = H.escape(c.text or "").replace("\r", "").replace("\n", "<br>")
            pr = mu.hdr(m, "Importance").lower(); out.update(to=mu.hdr(m, "To"), cc=mu.hdr(m, "Cc"), bcc=mu.hdr(m, "Bcc"), subject=subj, html=h, sign=False, draft=id if mode == "draft" else None, importance=1 if pr == "high" else -1 if pr == "low" else 0, receipt=bool(mu.hdr(m, "Disposition-Notification-To")), headers=[mu.hdr(m, "In-Reply-To"), mu.hdr(m, "References")] if mode == "draft" else ["", ""]); out["atts"] = [stash(a["name"], a["type"], a["data"]) for a in c.visible_attachments()]
            return finish(out)
        text = c.body_text(); q = "<br>".join(H.escape(l) for l in text[:60000].splitlines()); pre = "<br>".join("&gt; " + H.escape(l) for l in text[:60000].splitlines()); style = get("quote_forward" if mode == "forward" else "quote_reply"); eml = lambda: [stash(mu.safe_name(re.sub(r'[:*?"<>|]', "_", subj or "Nachricht"))[:80] + ".eml", "application/octet-stream", raw)]
        if mode == "forward":
            out["subject"] = subj if re.match(r"(?i)(fwd?|wg):", subj) else "Fwd: " + subj; out["to"] = to
            if style == "attach":
                out["atts"] = eml(); return finish(out)
            head = "".join(f"<b>{t}:</b> {H.escape(mu.hdr(m, k))}<br>" for t, k in (("Von", "From"), ("Datum", "Date"), ("An", "To"), ("Cc", "Cc"), ("Betreff", "Subject")) if mu.hdr(m, k)); out["quote"] = f"<p>---------- Weitergeleitete Nachricht ----------<br>{head}</p><p>{pre if style == 'prefix' else q}</p>"; out["atts"] = [stash(a["name"], a["type"], a["data"]) for a in c.visible_attachments()]; return finish(out)
        mine = {a["email"].lower() for a in accs}; t = mu.split_addresses(mu.hdr(m, "Reply-To") or mu.hdr(m, "From"))
        if t and t[0][1].lower() in mine:
            t = mu.split_addresses(mu.hdr(m, "To"))
        seen = {a.lower() for _, a in t} | mine; more = []
        for n, a in mu.split_addresses(mu.hdr(m, "To")) + mu.split_addresses(mu.hdr(m, "Cc")) if mode == "all" else ():
            if a.lower() not in seen:
                seen.add(a.lower()); more.append((n, a))
        j = lambda xs: ", ".join(mu.formataddr_u(x) for x in xs); q = f"<p>{pre}</p>" if style == "prefix" else f"<p>{q}</p>" if style == "include" else f"<blockquote style=\"margin:0 0 0 12px;padding-left:8px;border-left:2px solid #b8c4ca;color:#5d6b73\">{q}</blockquote>"
        out.update(to=j(t), cc=j(more), subject=subj if re.match(r"(?i)(re|aw):", subj) else "Re: " + subj, reply_to=id, headers=[r["msgid"], mu.hdr(m, "References")], quote="" if style in ("none", "attach") else f"<p>Am {datetime.fromtimestamp(r['date']):%d.%m.%Y um %H:%M} schrieb {H.escape(r['sender_name'] or r['sender'])}:</p>{q}", atts=eml() if style == "attach" else [])
    return finish(out)


def finish(o):
    s = A.s; o["accounts"] = [dict(id=a["id"], name=a["name"], email=a["email"]) for a in s.all("SELECT * FROM accounts WHERE kind='imap' AND enabled=1 ORDER BY position,id")]; o["templates"] = J(s.all("SELECT * FROM templates ORDER BY name")); o["signatures"] = [*s.get("signatures", {})]; o["signature"] = signature_for(o["account"], o["mode"] not in ("new", "again")) if o["sign"] else None; o["undo"] = get("undo_seconds"); return o


@api
def signature_for(account, reply=False, name=None):
    """Signatur, bei eingeschalteter KI mit dem Hinweis für Empfänger"""
    from zugpost import ki
    d = plain_signature(account, reply, name)
    if name in ("none", ""):
        return d
    n = ki.notice(A.s, account, d["html"]); p = f'<p style="margin:8px 0 0;font-size:12px;color:#66727a">{H.escape(n)}</p>'
    return dict(name=d["name"] or "acc", html=d["html"] + p, text=(d["text"] + "\n\n" + n).strip()) if n else d


def plain_signature(account, reply=False, name=None):
    """HTML der Signatur, wie sie ans Ende des Textes kommt; "" = keine"""
    s = A.s; use = s.get("sig_use", {}).get(str(account), ["acc", "acc"])
    n = name if name is not None else use[1 if reply else 0]; n = n[2:] if n.startswith("n:") else n; card = s.get("signature_cards", {}).get(n)
    if card:
        return dict(name=n, html=card["html"], text=s.get("signatures", {}).get(n, ""))
    a = s.one("SELECT signature FROM accounts WHERE id=?", account); t = (a and a[0] or "") if n == "acc" else "" if n in ("none", "") else s.get("signatures", {}).get(n, "")
    return dict(name=n, html=H.escape(t).replace("\n", "<br>"), text=t) if t.strip() else dict(name="", html="", text="")


def stash(name, typ, data):
    d = os.path.join(A.cache, "out", uuid.uuid4().hex); os.makedirs(d); p = os.path.join(d, mu.safe_name(name)); open(p, "wb").write(data); return dict(path=p, name=name, type=typ or "application/octet-stream", size=len(data))


def own_file(p):
    """Nur Dateien aus dem eigenen Zwischenspeicher lesen"""
    r = os.path.realpath(p)
    if not r.startswith(os.path.realpath(A.cache) + os.sep):
        raise Ask("Diese Datei liegt nicht im Zwischenspeicher von Zugpost.")
    return r


def expand_names(t):
    s = A.s; sp = lambda t: [p.strip() for p in re.split(r'[,;](?=(?:[^"]*"[^"]*")*[^"]*$)', t) if p.strip()]; ls = {r["name"].lower(): json.loads(r["members"]) for r in s.all("SELECT * FROM lists")}; out = []
    for p in sp(t):
        for x in ls.get(p.lower(), [p]):
            if "@" not in x:
                hit = {mu.formataddr_u((c["name"], json.loads(c["emails"])[0])) for c in s.all("SELECT * FROM contacts") if json.loads(c["emails"]) and x.lower() in (c["name"].lower(), c["first"].lower(), c["last"].lower())}; x = hit.pop() if len(hit) == 1 else x
            out.append(x)
    return ", ".join(out), [p for p in out if not any(mu.valid_address(a) for _, a in mu.split_addresses(p))]


def make(d):
    s = A.s; a = s.one("SELECT * FROM accounts WHERE id=?", d["account"]); h = d["html"]; pics = []

    def pic(m):
        x = G.from_uri(H.unescape(m[2])); cid = f"{uuid.uuid4().hex}@zugpost"; mime = re.match(r"data:([\w/.+-]+)", H.unescape(m[2]))[1]
        if not x:
            return m[1] + m[3]
        pics.append((cid, mime, x, f"Bild{len(pics) + 1}.{mime.split('/')[1].split('+')[0].replace('jpeg', 'jpg')}")); return f"{m[1]}cid:{cid}{m[3]}"
    h = re.sub(r"(<img\b[^>]*?\bsrc\s*=\s*[\"'])(data:image/[^\"']+)([\"'])", pic, h); full = f'<html><body style="font-family:sans-serif">{h}</body></html>'; files = [(x["name"], x["type"], open(own_file(x["path"]), "rb").read()) for x in d["atts"]]
    rich = not d.get("plain"); o = d.get("options") or {}
    if not rich:
        files += [(n, t, b) for _, t, b, n in pics]
    return a, mu.build((a["realname"], a["email"]), mu.split_addresses(d["to"]), mu.split_addresses(d["cc"]), mu.split_addresses(d["bcc"]), d["subject"], d["text"], full if rich else None, files, d.get("importance", 0), d.get("receipt", False), *d["headers"], inline=pics if rich else (), extra={"Sensitivity": o.get("sensitivity"), "Reply-To": o.get("reply_to")})


@api
def save_draft(d):
    s = A.s; a, m = make(d); f = s.role_folder(a["id"], "drafts"); old = d.get("draft"); n, _ = s.add_message(f["id"], m.as_bytes(), seen=1); s.op(n, "append")
    if old and s.one("SELECT 1 FROM messages WHERE id=?", old):
        s.expunge(old)
    A.m.push_soon(); A.m.emit("changed"); return n


@api
def send(d, at=None, sure=()):
    """sure: Rückfragen, die schon bejaht sind"""
    bad = []
    for k in ("to", "cc", "bcc"):
        d[k], b = expand_names(d[k]); bad += b
    if bad:
        raise Ask("Diese Empfänger sind keine gültigen Adressen:\n" + "\n".join(bad[:8]))
    rc = [x[1] for k in ("to", "cc", "bcc") for x in mu.split_addresses(d[k])]
    if not rc:
        raise Ask("Bitte mindestens eine Person eintragen.")
    if not d["subject"].strip() and "subject" not in sure:
        return dict(ask="subject", text="Ohne Betreff senden?")
    own = d["text"].split("\n-- \n")[0].split("schrieb ")[0]
    if get("check_att") and not d["atts"] and "att" not in sure and re.search(r"(?i)\b(im|als|den|siehe) anhang|angehängt|beigefügt|\battached\b", own):
        return dict(ask="att", text="Du erwähnst einen Anhang, es ist aber keiner angefügt. Trotzdem senden?")
    if at and at < time.time():
        raise Ask("Der Zeitpunkt liegt in der Vergangenheit.")
    a, m = make(d); t = at or int(time.time()) + get("undo_seconds"); i = A.s.insert("outbox", account_id=a["id"], raw=m.as_bytes(), sender=a["email"], rcpts=json.dumps([*dict.fromkeys(rc)]), subject=d["subject"], send_at=t, draft_id=d.get("draft"), reply_to=d.get("reply_to"), dsn=int(bool((d.get("options") or {}).get("dsn")))); A.m.kick.set(); A.b.rearm(); A.m.emit("changed"); return dict(id=i, at=t, later=bool(at))


@api
def suggest(q):
    """Adressen aus Kontakten, Verteilern, Handykontakten und bisherigen Mails"""
    s = A.s; q = q.strip().lower(); out = {}
    if len(q) < 2:
        return []
    for r in s.all("SELECT name FROM lists"):
        q in r[0].lower() and out.setdefault(r[0].lower(), dict(name=r[0], mail="", value=r[0], kind="Verteiler"))
    for c in s.all("SELECT name,emails,org FROM contacts"):
        for e in json.loads(c["emails"]):
            if q in f"{c['name']} {e} {c['org']}".lower():
                out.setdefault(e.lower(), dict(name=c["name"], mail=e, value=mu.formataddr_u((c["name"], e)), kind=""))
    if get("device_contacts"):
        try:
            for c in json.loads(A.b.contacts(q) or "[]"):
                for e in c["emails"]:
                    out.setdefault(e.lower(), dict(name=c["name"], mail=e, value=mu.formataddr_u((c["name"], e)), kind=""))
        except Exception:
            pass
    x = f"%{q}%"
    for r in s.all("SELECT m.sender_name,m.sender,COUNT(*) n FROM messages m JOIN folders f ON f.id=m.folder_id WHERE f.role NOT IN ('junk','trash') AND (m.sender LIKE ? OR m.sender_name LIKE ?) GROUP BY m.sender ORDER BY n DESC LIMIT 12", x, x) if len(out) < 12 else ():
        extras.ROBOT.match(r[1].split("@")[0]) or out.setdefault(r[1].lower(), dict(name=r[0], mail=r[1], value=mu.formataddr_u((r[0], r[1])), kind=""))
    for r in s.all("SELECT DISTINCT m.rcpt FROM messages m JOIN folders f ON f.id=m.folder_id WHERE f.role='sent' AND m.rcpt LIKE ? ORDER BY m.date DESC LIMIT 20", x) if len(out) < 12 else ():
        for n, e in mu.split_addresses(r[0]):
            if q in f"{n} {e}".lower():
                out.setdefault(e.lower(), dict(name=n, mail=e, value=mu.formataddr_u((n, e)), kind=""))
    return [*out.values()][:12]


@api
def clear_cache():
    for d in ("att", "out", "in"):
        shutil.rmtree(os.path.join(A.cache, d), ignore_errors=True)


# --- Kalender -------------------------------------------------------------------------
D = lambda t: datetime.fromisoformat(t)


@api
def events(lo, hi):
    return Cal(A.m).occurrences(D(lo), D(hi))


@api
def calendars():
    c = Cal(A.m); return dict(list=c.calendars(), default=c.default())


@api
def event_search(q):
    return Cal(A.m).search(q)


@api
def event_get(id, key=""):
    e = Cal(A.m).get(id, key); e["join"] = ical.meeting(dict(location=e.get("loc"), description=e.get("desc"))); return e


def after(r):
    A.b.rearm(); A.m.emit("calendar"); return r


@api
def event_save(v, how="all"):
    return after(Cal(A.m).save(v, how))


@api
def event_move(id, key, a, b, how="all"):
    return after(Cal(A.m).move(id, key, a, b, how))


@api
def event_delete(id, key="", how="all"):
    return after(Cal(A.m).delete(id, key, how))


@api
def event_invite(id):
    return Cal(A.m).invite(id)


@api
def event_cancel(data):
    return Cal(A.m).cancel(data)


@api
def event_from_mail(id):
    r = A.s.one("SELECT * FROM messages WHERE id=?", id); c = content(id)[2]; return dict({"from": id}, title=re.sub(r"(?i)^((re|aw|wg|fwd?):\s*)+", "", r["subject"] or ""), mail=bezug.show(A.s, bezug.link(A.s, id)), desc=c.body_text()[:4000].strip(), attendees=[dict(email=r["sender"], name=r["sender_name"], partstat="NEEDS-ACTION")])


@api
def calendar_do(what, id="", name="", color="", url=""):
    s = A.s; i = int(id[1:]) if id else 0
    if id[:1] == "d":
        h = set(s.get("device_hidden", [])); (h.discard if i in h else h.add)(i); s.set("device_hidden", sorted(h))
    elif what == "toggle":
        s.run("UPDATE calendars SET visible=1-visible WHERE id=?", i)
    elif what == "new":
        s.insert("calendars", name=name.strip() or "Kalender", color=color or "#2f6f8f")
    elif what == "subscribe":
        u = re.sub("^webcals?://", "https://", url.strip())
        if not re.match("https?://", u):
            raise Ask("Bitte eine Adresse mit https:// oder webcal:// eingeben.")
        n = s.insert("calendars", name=name.strip() or "Internetkalender", color=color or "#76508f", kind="ics", url=u); A.m.bg(A.m.fetch_calendars, n)
    elif what == "edit":
        s.update("calendars", i, name=name, color=color)
    elif what == "delete":
        if s.one("SELECT kind FROM calendars WHERE id=?", i)[0] == "local" and s.one("SELECT COUNT(*) FROM calendars WHERE kind='local'")[0] < 2:
            raise Ask("Mindestens ein eigener Kalender muss bleiben.")
        s.run("DELETE FROM events WHERE calendar_id=?", i); s.run("DELETE FROM calendars WHERE id=?", i)
    return after({})


@api
def import_file(path):
    """ICS, VCF, CSV, EML oder MBOX übernehmen"""
    p = own_file(path); d = open(p, "rb").read(); n = p.lower(); t = d.decode("utf-8", "replace")
    if "BEGIN:VCALENDAR" in t[:5000]:
        k = Cal(A.m).import_events([e for e in ical.parse_ics(t)[1] if not e.get("cancelled")]); after(0); return f"{k} Termin(e) in den Zugpost-Kalender übernommen"
    if "BEGIN:VCARD" in t[:5000] or n.endswith(".csv"):
        cs = extras.parse_contacts_csv(d) if n.endswith(".csv") else ical.parse_vcf(t); k = 0
        for c in cs:
            c = {x: json.dumps(v) if isinstance(v, list) else v for x, v in c.items()}; c["uid"] = c.get("uid") or str(uuid.uuid4())
            if not A.s.one("SELECT 1 FROM contacts WHERE uid=? OR (name=? AND emails=?)", c["uid"], c["name"], c["emails"]):
                A.s.insert("contacts", **c); k += 1
        A.m.emit("changed"); return f"{k} Kontakt(e) übernommen" + (f", {len(cs) - k} gab es schon" if len(cs) > k else "")
    fid = extras.local_folder(A.s, "Importiert"); k = 0
    if d[:5] == b"From ":
        import mailbox
        for m in mailbox.mbox(p):
            A.s.add_message(fid, m.as_bytes(), seen=1); k += 1
    elif re.match(rb"[\w-]+:", d):
        A.s.add_message(fid, d, seen=1); k = 1
    if not k:
        raise Ask("Mit dieser Datei kann Zugpost nichts anfangen. Möglich sind .ics, .vcf, .csv, .eml und .mbox.")
    A.m.emit("changed"); return f"{k} Nachricht(en) in „Importiert“ abgelegt"


def export(name, data):
    x = stash(name, "", data); return x


@api
def export_calendar(id):
    return export("Kalender.ics", ical.write_ics(A.s.all("SELECT * FROM events WHERE calendar_id=?", int(id[1:]))).encode())


@api
def export_contacts():
    return export("Kontakte.vcf", ical.write_vcf(A.s.all("SELECT * FROM contacts ORDER BY name")).encode())


# --- Kontakte, Aufgaben, Notizen -----------------------------------------------------------
@api
def contacts(q=""):
    s = A.s; q = q.lower().strip(); L = lambda c: dict(c, emails=json.loads(c["emails"]), phones=json.loads(c["phones"]), own=True); own = [L(c) for c in s.all("SELECT * FROM contacts ORDER BY favorite DESC,name COLLATE NOCASE")]; have = {e.lower() for c in own for e in c["emails"]}; dev = []
    if get("device_contacts"):
        try:
            dev = [dict(c, own=False, id=f"d{c['id']}") for c in json.loads(A.b.contacts("") or "[]") if not (c["emails"] and all(e.lower() in have for e in c["emails"]))]
        except Exception:
            pass
    f = [c for c in own + dev if not q or q in f"{c['name']} {c.get('org', '')} {' '.join(c['emails'] + c['phones'])}".lower()]; return dict(rows=f, lists=[dict(id=l["id"], name=l["name"], members=json.loads(l["members"])) for l in s.all("SELECT * FROM lists ORDER BY name")])


@api
def contact_save(c):
    i = c.pop("id", None); c = {k: c.get(k, "") for k in ("name", "first", "last", "emails", "phones", "org", "title", "address", "birthday", "notes", "favorite", "category")}; c["emails"] = [e.strip() for e in c["emails"] or [] if e.strip()]; c["phones"] = [p.strip() for p in c["phones"] or [] if p.strip()]; c["favorite"] = int(bool(c["favorite"]))
    bad = [e for e in c["emails"] if not mu.valid_address(e)]
    if bad:
        raise Ask(f"„{bad[0]}“ ist keine gültige Adresse.")
    c["name"] = c["name"].strip() or " ".join(x for x in (c["first"].strip(), c["last"].strip()) if x) or c["org"] or (c["emails"] or [""])[0]
    if not c["name"]:
        raise Ask("Bitte mindestens einen Namen oder eine Adresse eintragen.")
    if not c["first"] and not c["last"]:
        a = c["name"].rsplit(" ", 1); c["first"], c["last"] = (a[0], a[1]) if len(a) > 1 else (c["name"], "")
    c.update(emails=json.dumps(c["emails"]), phones=json.dumps(c["phones"]))
    if i:
        A.s.update("contacts", i, **c); return i
    return A.s.insert("contacts", uid=str(uuid.uuid4()), **c)


@api
def contact_delete(id):
    A.s.run("DELETE FROM contacts WHERE id=?", id)


@api
def contact_mails(mails):
    q = " OR ".join(["m.sender=?"] * len(mails)); return [dict(id=r[0], subject=r[1] or "(kein Betreff)", date=r[2]) for r in A.s.all(f"SELECT m.id,m.subject,m.date FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.deleted=0 AND f.role NOT IN ('trash','junk') AND ({q}) ORDER BY m.date DESC LIMIT 15", *[m.lower() for m in mails])] if mails else []


@api
def list_save(name, members, id=None):
    if not name.strip():
        raise Ask("Bitte einen Namen eingeben.")
    d = dict(name=name.strip(), members=json.dumps([m.strip() for m in members if m.strip()])); A.s.update("lists", id, **d) if id else A.s.insert("lists", **d)


@api
def list_delete(id):
    A.s.run("DELETE FROM lists WHERE id=?", id)


@api
def tasks():
    return [dict(t, link=bezug.show(A.s, t)) for t in A.s.all("SELECT * FROM tasks ORDER BY done,due='',due,priority DESC,id")]


@api
def task_save(t):
    i = t.get("id"); d = {k: t[k] for k in ("title", "notes", "due", "priority", "done", "category") if k in t}
    if not i and t.get("msg_id"):
        d.update(bezug.link(A.s, t["msg_id"]))
    if not i and not d.get("title", "").strip():
        raise Ask("Bitte einen Titel eingeben.")
    if "due" in d:
        d["reminded"] = 0
    r = A.s.update("tasks", i, **d) or i if i else A.s.insert("tasks", **d); A.b.rearm(); return r


@api
def task_delete(id):
    A.s.run("DELETE FROM tasks WHERE id=?", id) if id != "done" else A.s.run("DELETE FROM tasks WHERE done=1")


@api
def notes():
    return J(A.s.all("SELECT * FROM notes ORDER BY modified DESC"))


@api
def note_save(body, id=None):
    t = next((l.strip() for l in body.splitlines() if l.strip()), "Notiz")[:80]; d = dict(title=t, body=body, modified=int(time.time()))
    if id:
        A.s.update("notes", id, **d); return id
    return A.s.insert("notes", **d)


@api
def note_delete(id):
    A.s.run("DELETE FROM notes WHERE id=?", id)


# --- Einstellungen ------------------------------------------------------------------------
@api
def set_(key, value):
    if key not in FREE:
        raise Ask("Diese Einstellung gibt es nicht.")
    A.s.set(key, value)
    if key in ("fetch", "offline"):
        A.m.bg(A.m.idle); A.b.rearm(); key == "offline" and not value and A.m.sync()
    return {}


@api
def account_get(id):
    a = dict(A.s.one("SELECT * FROM accounts WHERE id=?", id)); a["sig_use"] = A.s.get("sig_use", {}).get(str(id), ["acc", "acc"]); return a


@api
def discover(email):
    h = net.discover(email); d = email.rsplit("@", 1)[-1].lower(); kind = "google" if "gmail" in h[0] else "microsoft" if "office365" in h[0] else "icloud" if "mail.me.com" in h[0] else ""; return dict(kind=kind, imap_host=h[0], imap_port=h[1], imap_sec=h[2], smtp_host=h[3], smtp_port=h[4], smtp_sec=h[5], domain=d)


@api
def account_save(d, password=""):
    """Prüfen und speichern; das Passwort landet nur im Schlüsselspeicher des Geräts."""
    s = A.s; i = d.get("id"); d = {k: d[k] for k in ("name", "email", "realname", "imap_host", "imap_port", "imap_sec", "smtp_host", "smtp_port", "smtp_sec", "username", "signature", "sync_days", "save_sent", "color", "auth", "oauth_client") if k in d}; ms = d.get("auth") == "microsoft"; d["email"] = d["email"].strip()
    if not mu.valid_address(d["email"]):
        raise Ask("Bitte eine gültige E-Mail-Adresse eintragen.")
    if not i and s.one("SELECT 1 FROM accounts WHERE kind='imap' AND email=? COLLATE NOCASE", d["email"]):
        raise Ask("Dieses Konto ist schon eingerichtet.")
    if ms:
        return ms_save(d, i)
    if d.get("auth") == "google":
        return assist.google_save(d, i)
    if "office365" in d["imap_host"] or "outlook" in d["smtp_host"]:
        raise Ask("Microsoft erlaubt keine Anmeldung per Passwort. Dafür braucht Zugpost die Client-ID.")
    d["username"] = d.get("username", "").strip() or d["email"]; d["name"] = d.get("name", "").strip() or d["email"]; password = password.replace(" ", "") if "gmail" in d["imap_host"] else password; key = f"pw-{i or 0}"; old = net._memory.get(key)
    if not i and not password:
        raise Ask("Bitte das Passwort eintragen.")
    if password:
        net._memory[key] = password
    try:
        d["auth"] = "password"; x = dict(d, id=i or 0, owner=0, smtp_user=""); c = net.imap_connect(x); c.logout(); net.smtp_connect(x).quit()
    except Exception:
        net._memory.pop(key, None); old is not None and net._memory.__setitem__(key, old); raise
    if i:
        s.update("accounts", i, **d); s.run("UPDATE accounts SET imap_host=?,imap_port=?,imap_sec=?,smtp_host=?,smtp_port=?,smtp_sec=?,smtp_user=? WHERE owner=?", *[d[k] for k in ("imap_host", "imap_port", "imap_sec", "smtp_host", "smtp_port", "smtp_sec", "username")], i); s.run("UPDATE accounts SET username=? WHERE owner=? AND root!=''", d["username"], i)
    else:
        net._memory.pop(key, None); d.setdefault("color", ["#2f6f8f", "#b8412f", "#4f7f3a", "#76508f", "#a8761a"][s.one("SELECT COUNT(*) FROM accounts WHERE kind='imap'")[0] % 5]); i = s.insert("accounts", kind="imap", **d)
    kept = net.secret_set(f"pw-{i}", password) if password else True; A.m.sync([i]); return dict(id=i, kept=kept)


# --- Microsoft-Konten -----------------------------------------------------------
# Derselbe Weg wie am PC (Gerätecode), also auch dieselbe App-Registrierung und Client-ID. Ohne Client-ID bleibt der Knopf ausgegraut.
def ms_client():
    r = None if get("ms_client") else A.s.one("SELECT oauth_client FROM accounts WHERE oauth_client!='' LIMIT 1"); return get("ms_client") or (r[0] if r else "")


@api
def ms_begin(client, email):
    if not re.fullmatch(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", client.strip()):
        raise Ask("Das ist keine gültige Client-ID. Sie sieht so aus: 12345678-1234-1234-1234-123456789abc")
    if not mu.valid_address(email.strip()):
        raise Ask("Bitte zuerst die E-Mail-Adresse eintragen.")
    r = net.ms_start(client.strip(), email.strip()); me = A.ms = dict(state="wait", token="", error="", client=client.strip(), email=email.strip().lower())

    def wait():
        end, step = time.time() + min(int(r.get("expires_in", 900)), 900), max(1, int(r.get("interval", 5))); bad = 0
        while A.ms is me and time.time() < end:
            time.sleep(step)
            if A.ms is not me:
                return
            try:
                t = net.ms_poll(me["client"], r["device_code"], me["email"]); bad = 0
            except net.AuthError as e:
                me.update(state="error", error=str(e)); break
            except Exception as e:  # kurz ohne Netz, während der Browser offen ist
                bad += 1
                if bad < 12:
                    continue
                me.update(state="error", error=net.friendly(e)); break
            if t:
                me.update(state="ok", token=t); break
        else:
            me.update(state="error", error="Der Code ist abgelaufen. Bitte noch einmal anmelden.")
        A.ms is me and A.m.emit("ms", ms_state())
    threading.Thread(target=wait, daemon=True).start(); return dict(code=r["user_code"], url=r["verification_uri"])


@api
def ms_state():
    return dict(state=A.ms["state"], error=A.ms["error"], email=A.ms["email"]) if A.ms else dict(state="", error="", email="")


@api
def ms_cancel():
    A.ms = None


def ms_save(d, i):
    """Konto mit Microsoft-Anmeldung prüfen und speichern"""
    s = A.s; d["username"] = d.get("username", "").strip() or d["email"]; d["name"] = d.get("name", "").strip() or d["email"]; t = A.ms if A.ms and A.ms["state"] == "ok" and A.ms["email"] == d["email"].lower() else None
    if not t and not (i and net.secret_get(f"oauth-{i}")):
        raise Ask("Bitte zuerst bei Microsoft anmelden.")
    k = "neu" if t else i; old = s.one("SELECT oauth_client FROM accounts WHERE id=?", i or 0); d["oauth_client"] = t["client"] if t else old[0]; clear = lambda: (net._memory.pop("oauth-neu", None), net._tokens.pop("neu", None), net.secret_del("oauth-neu"))
    if t:
        net._tokens.pop("neu", None); net._memory["oauth-neu"] = t["token"]
    try:
        x = dict(d, id=k, owner=0, smtp_user=""); net.imap_connect(x).logout(); net.smtp_connect(x).quit()
    except Exception:
        t and (t.update(token=net.secret_get("oauth-neu") or t["token"]), clear()); raise
    ref = net.secret_get("oauth-neu") if t else ""
    if i:
        s.update("accounts", i, **d); s.run("UPDATE accounts SET auth='microsoft',oauth_client=?,imap_host=?,smtp_host=?,smtp_user=? WHERE owner=?", d["oauth_client"], d["imap_host"], d["smtp_host"], d["username"], i)
    else:
        d.setdefault("color", ["#2f6f8f", "#b8412f", "#4f7f3a", "#76508f", "#a8761a"][s.one("SELECT COUNT(*) FROM accounts WHERE kind='imap'")[0] % 5]); i = s.insert("accounts", kind="imap", **d)
    kept = True
    if t:
        kept = net.secret_set(f"oauth-{i}", ref); net._tokens.pop(i, None); clear(); A.ms = None
    A.m.sync([i]); return dict(id=i, kept=kept)


@api
def account_do(what, id):
    s = A.s
    if what == "delete":
        A.m.remove_account(id)
    elif what == "up":
        ids = [r[0] for r in s.all("SELECT id FROM accounts WHERE kind='imap' ORDER BY position,id")]; k = ids.index(id); k and ids.insert(k - 1, ids.pop(k)); [s.update("accounts", x, position=n) for n, x in enumerate(ids)]
    A.m.emit("changed"); return {}


@api
def shared_search(owner):
    o = dict(A.s.one("SELECT * FROM accounts WHERE id=?", owner)); c = net.imap_connect(o)
    try:
        return sorted(net.shared_roots(c, o))
    finally:
        c.logout()


@api
def shared_save(owner, email, realname="", login="", behalf=0):
    s = A.s; o = dict(s.one("SELECT * FROM accounts WHERE id=?", owner)); email = email.strip()
    if "gmail" in o["imap_host"]:
        raise Ask("Google öffnet delegierte Postfächer nur im Browser, nicht für Mailprogramme.")
    if not mu.valid_address(email):
        raise Ask("Bitte die Adresse des freigegebenen Postfachs eintragen.")
    if s.one("SELECT 1 FROM accounts WHERE kind='imap' AND email=? COLLATE NOCASE", email):
        raise Ask("Dieses Postfach ist schon eingerichtet.")
    d = {k: o[k] for k in ("imap_host", "imap_port", "imap_sec", "smtp_host", "smtp_port", "smtp_sec", "auth", "oauth_client", "color", "position", "sync_days")}; d.update(kind="imap", owner=o["id"], email=email, name=email, realname=realname, behalf=behalf, smtp_user=o["username"]); d["username"], d["root"] = net.shared_find(o, email, login); net.imap_connect(dict(d, id=0)).logout(); i = s.insert("accounts", **d); A.m.sync([i]); return i


@api
def rule_list():
    return [dict(r, conditions=json.loads(r["conditions"]), actions=json.loads(r["actions"])) for r in A.s.all("SELECT * FROM rules ORDER BY position,id")]


@api
def rule_save(r):
    i = r.get("id"); d = dict(name=r["name"].strip() or "Regel", enabled=int(r.get("enabled", 1)), match_all=int(r.get("match_all", 1)), conditions=json.dumps(r["conditions"]), actions=json.dumps(r["actions"]))
    if not r["conditions"] or not r["actions"]:
        raise Ask("Eine Regel braucht mindestens eine Bedingung und eine Aktion.")
    return A.s.update("rules", i, **d) if i else A.s.insert("rules", position=A.s.one("SELECT COALESCE(MAX(position),0)+1 FROM rules")[0], **d)


@api
def rule_do(what, id):
    s = A.s
    if what == "delete":
        s.run("DELETE FROM rules WHERE id=?", id)
    elif what == "run":
        r = s.one("SELECT * FROM rules WHERE id=?", id); on = [x[0] for x in s.all("SELECT id FROM rules WHERE enabled=1 AND id!=?", id)]; ids = [x[0] for x in s.all("SELECT m.id FROM messages m JOIN folders f ON f.id=m.folder_id WHERE f.role='inbox' AND m.deleted=0")]; cs, n = json.loads(r["conditions"]), 0
        try:  # nur diese Regel auf den Posteingang anwenden
            [s.update("rules", x, enabled=0) for x in on]; n = sum((all if r["match_all"] else any)(rules.test(s, s.one("SELECT * FROM messages WHERE id=?", i), c) for c in cs) for i in ids); r["enabled"] or s.update("rules", id, enabled=1); rules.apply(s, ids)
        finally:
            [s.update("rules", x, enabled=1) for x in on]; s.update("rules", id, enabled=r["enabled"])
        A.m.push_soon(); A.m.emit("changed"); return n
    elif what == "toggle":
        s.run("UPDATE rules SET enabled=1-enabled WHERE id=?", id)


@api
def category(what, name, color="", new=""):
    s = A.s
    if what == "delete":
        s.run("DELETE FROM categories WHERE name=?", name); new = ""
    elif what == "save" and (new or name).strip():
        n = (new or name).strip().replace(",", " "); s.run("DELETE FROM categories WHERE name=?", name); s.run("INSERT OR REPLACE INTO categories VALUES(?,?)", n, color or "#2f6f8f"); new = n
    if what == "delete" or new != name:
        for m in s.all("SELECT id,categories FROM messages WHERE (','||categories||',') LIKE ?", f"%,{name},%"):
            s.update("messages", m[0], categories=",".join(x for x in (new if y == name else y for y in m[1].split(",")) if x))
    A.m.emit("changed"); return J(s.all("SELECT * FROM categories"))


@api
def template(what, id=None, name="", subject="", body=""):
    s = A.s
    if what == "delete":
        s.run("DELETE FROM templates WHERE id=?", id)
    elif what == "save":
        s.update("templates", id, name=name, subject=subject, body=body) if id else s.insert("templates", name=name or "Vorlage", subject=subject, body=body)
    return J(s.all("SELECT * FROM templates ORDER BY name"))


@api
def signatures():
    s = A.s; c = s.get("signature_cards", {}); return dict(list=[dict(name=n, text=t, html=c.get(n, {}).get("html", ""), fields=c.get(n, {}).get("fields") or {}) for n, t in s.get("signatures", {}).items()], use=s.get("sig_use", {}), default=G.DEFAULT)


@api
def signature_render(fields):
    return G.render(fields)


@api
def signature_adopt(html, fetch=False):
    r = G.remote_images(html)
    if r and not fetch:
        return dict(ask=len(r), hosts=sorted({u.split("/")[2] for u in r}))
    return dict(html=G.adopt(html, (lambda u: net.http(u, limit=3_000_000)) if fetch else None))


@api
def signature_save(name, old="", fields=None, html=None, text=None):
    s = A.s; name = name.strip()
    if not name:
        raise Ask("Bitte eine Bezeichnung eingeben.")
    if name != old and name in s.get("signatures", {}):
        raise Ask(f"„{name}“ gibt es schon.")
    if old and old != name:
        signature_delete(old, name)
    if text is not None:
        G.forget(s, name); t = s.get("signatures", {}); t[name] = text; s.set("signatures", t)
    else:
        G.save(s, name, fields, html)


@api
def signature_delete(name, new=None):
    s = A.s; G.forget(s, name); t = s.get("signatures", {}); t.pop(name, None); s.set("signatures", t); u = {k: [("n:" + new if new else "acc") if x == "n:" + name else x for x in v] for k, v in s.get("sig_use", {}).items()}; s.set("sig_use", u)


@api
def signature_use(account, new, reply):
    u = A.s.get("sig_use", {}); u[str(account)] = [new, reply]; A.s.set("sig_use", u)


@api
def feeds():
    return J(A.s.all("SELECT id,name,url,folder_id,error FROM feeds ORDER BY name"))


@api
def feed_do(what, id=None, url=""):
    s = A.s
    if what == "delete":
        s.run("DELETE FROM feeds WHERE id=?", id)
    else:
        u = re.sub("^feed:(//)?", "https://", url.strip()); u = u if re.match("https?://", u) else "https://" + u; raw = net.http(u)
        try:
            t, items = extras.parse_feed(raw)
        except Exception:
            m = re.search(rb"""(?is)<link[^>]+type=["']application/(?:rss|atom)\+xml["'][^>]*>""", raw); h = m and re.search(rb"""href=["']([^"']+)""", m[0])
            if not h:
                raise Ask("Unter dieser Adresse liegt kein RSS- oder Atom-Feed.")
            from urllib.parse import urljoin
            u = urljoin(u, H.unescape(h[1].decode("utf-8", "replace"))); t, items = extras.parse_feed(net.http(u))
        n = (t or u.split("/")[2])[:60]; f = s.insert("feeds", name=n, url=u, folder_id=extras.local_folder(s, "RSS-Feeds/" + n.replace("/", "-"))); extras.store_feed(s, f, items, 30); A.m.emit("changed")
    return feeds()


@api
def autoreply(a):
    old = A.s.get("autoreply") or {}; A.s.set("autoreply", dict(a, since=old.get("since") if old.get("on") and a.get("on") else int(time.time()), log=old.get("log", {}) if old.get("on") else {}))


@api
def storage():
    s = A.s; n = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(s.dir) for f in fs); return dict(size=n, mails=s.one("SELECT COUNT(*) FROM messages WHERE deleted=0")[0], ops=s.one("SELECT COUNT(*) FROM ops")[0], folders=[dict(name=r[0] + " · " + (ROLE.get(r[1]) or r[2]), size=r[3], n=r[4]) for r in s.all("SELECT a.name,f.role,f.name,SUM(m.size),COUNT(*) FROM messages m JOIN folders f ON f.id=m.folder_id JOIN accounts a ON a.id=f.account_id GROUP BY f.id ORDER BY 4 DESC LIMIT 12")])


# --- Sicherung ------------------------------------------------------------------------------
@api
def backup(password=None):
    """Sicherung im selben Format wie am PC. password: neu setzen; sonst gilt das hinterlegte."""
    s = A.s
    if password is not None and password != "":
        w = crypt.weak(password)
        if w:
            raise Ask(w)
        crypt.enable(s, crypt.derive(password))
    k = crypt.key(s); d = os.path.join(A.cache, "out", uuid.uuid4().hex); os.makedirs(d); p = os.path.join(d, f"Zugpost-{datetime.now():%Y-%m-%d}" + (crypt.SUFFIX if k else ".tar.gz")); s.backup(p, k); k and check_backup(p, k); return dict(path=p, name=os.path.basename(p), type="application/octet-stream", size=os.path.getsize(p), crypt=bool(k))


@api
def backup_off():
    crypt.disable(A.s)


@api
def restore(path, password=None):
    """Auch Sicherungen vom PC. Der bisherige Stand wird erst nach erfolgreicher Prüfung ersetzt."""
    p = own_file(path); salt = crypt.salt_of(p); k = None
    if salt:
        k = crypt.derive(password, salt) if password else None
        if not k:
            try:
                k = crypt.key(A.s)
            except OSError:
                k = None
            k = k if k and crypt.fits(p, k) else None
        if not k or not crypt.fits(p, k):
            if password:
                raise Ask("Das Passwort stimmt nicht, oder die Datei ist beschädigt.")
            return dict(password=True)
    A.m.shutdown(20); d = A.s.dir; A.s.close(); err = None
    try:
        restore_backup(p, d, k)
        for x in d.parent.glob(d.name + ".alt-*"):  # auf dem Handy ist Platz knapp: den alten Stand nicht aufheben
            shutil.rmtree(x, ignore_errors=True)
    except Exception as e:
        err = e
    A.s = Store(); A.m = Motor(A.s, A.b); A.undo = []
    if err:
        raise err
    if k:
        try:
            crypt.key(A.s)
        except OSError:
            crypt.enable(A.s, k)
    A.s.run("DELETE FROM calendars WHERE kind='google'"); A.s.run("DELETE FROM events WHERE calendar_id NOT IN (SELECT id FROM calendars)"); A.s.set("google_accounts", []); A.s.set("auto_backup", 0); no = [a["name"] for a in A.s.all("SELECT * FROM accounts WHERE kind='imap' AND owner=0") if not net.secret_get(f"pw-{a['id']}")]; A.m.emit("changed"); A.m.emit("calendar"); return dict(done=True, missing=no)


@api
def notification(kind, id, what):
    """Knöpfe in der Benachrichtigung"""
    if kind == "mail":
        return act({"read": "read", "trash": "trash", "archive": "archive", "junk": "junk"}[what], [id])
    if kind == "task" and what == "done":
        return task_save(dict(id=id, done=1))


from . import assist  # noqa: E402  registriert seine Funktionen
