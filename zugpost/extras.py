"""Funktionen ohne Oberfläche: Aufräumen, Abwesenheit, Archivieren, RSS, Feiertage, Rechtschreibung, Importe."""
import csv, hashlib, html, io, json, os, re, shutil, subprocess, threading, time
from datetime import date, datetime, timedelta
from email.utils import format_datetime, parsedate_to_datetime
from . import mailutil as mu, plat

COLUMNS = (("messages", "due", "TEXT DEFAULT ''"), ("messages", "remind", "INT DEFAULT 0"), ("outbox", "dsn", "INT DEFAULT 0"), ("tasks", "reminded", "INT DEFAULT 0"),
           ("accounts", "owner", "INT DEFAULT 0"), ("accounts", "root", "TEXT DEFAULT ''"), ("accounts", "smtp_user", "TEXT DEFAULT ''"), ("accounts", "behalf", "INT DEFAULT 0"),
           ("accounts", "proto", "TEXT DEFAULT 'imap'"), ("accounts", "pop_keep", "INT DEFAULT -1"),
           ("hints", "kind", "TEXT DEFAULT 'task'"), ("hints", "a", "TEXT DEFAULT ''"), ("hints", "b", "TEXT DEFAULT ''"), ("hints", "place", "TEXT DEFAULT ''"), ("hints", "event_id", "INT"), ("hints", "ver", "INT DEFAULT 1"),
           ("events", "msg_id", "INT"), ("events", "msgid", "TEXT DEFAULT ''"), ("events", "mail", "TEXT DEFAULT ''"), ("tasks", "msgid", "TEXT DEFAULT ''"), ("tasks", "mail", "TEXT DEFAULT ''"))  # freigegebene Postfächer: Zugang über das Konto „owner“


def migrate(store):
    store.db.execute("CREATE TABLE IF NOT EXISTS feeds(id INTEGER PRIMARY KEY, name TEXT, url TEXT, folder_id INT, seen TEXT DEFAULT '[]', error TEXT DEFAULT '')")
    store.db.execute("CREATE TABLE IF NOT EXISTS hints(id INTEGER PRIMARY KEY, msg_id INT UNIQUE, msgid TEXT DEFAULT '', status TEXT DEFAULT 'wait', rel TEXT DEFAULT '', prio INT DEFAULT 0, title TEXT DEFAULT '', due TEXT DEFAULT '', why TEXT DEFAULT '', task_id INT, tries INT DEFAULT 0, error TEXT DEFAULT '', made INT DEFAULT 0)"); store.db.execute("CREATE INDEX IF NOT EXISTS h_msgid ON hints(msgid)")  # KI-Vorschläge
    store.db.execute("CREATE TABLE IF NOT EXISTS sortmap(account_id INT, sender TEXT, folder_id INT, n INT DEFAULT 1, PRIMARY KEY(account_id,sender))")  # Sortier-Assistent: gelernte Absender
    store.db.execute("CREATE TABLE IF NOT EXISTS sorts(id INTEGER PRIMARY KEY, msg_id INT UNIQUE, status TEXT DEFAULT 'wait', folder_id INT, made INT DEFAULT 0, tries INT DEFAULT 0)")  # Vorschläge für neue Mails
    from . import smime; smime.migrate(store)
    store.db.execute("CREATE TABLE IF NOT EXISTS pop(account_id INT, uidl TEXT, loaded INT DEFAULT 0, PRIMARY KEY(account_id,uidl))")
    for t, c, d in COLUMNS:
        if c not in [r[1] for r in store.all(f"PRAGMA table_info({t})")]:
            store.run(f"ALTER TABLE {t} ADD COLUMN {c} {d}")
    from . import bezug; bezug.migrate(store)


def local_folder(store, name, role=""):
    aid = store.one("SELECT id FROM accounts WHERE kind='local'")[0]
    if role:
        f = store.folder_by_role(aid, role)
        if f:
            return f["id"]
    store.run("INSERT OR IGNORE INTO folders(account_id,path,name) VALUES(?,?,?)", aid, name, name)
    return store.one("SELECT id FROM folders WHERE account_id=? AND path=?", aid, name)[0]


# --- Unterhaltungen aufräumen --------------------------------------------
MARK = re.compile(r"(?im)^(>.*|.*\b(schrieb|wrote)\b.*:\s*|-{3,} ?(Ursprüngliche|Weitergeleitete|Original|Forwarded).*|(Von|From): .*)$")
words = lambda t: " " + " ".join(re.sub(r"(?m)^[> ]+", "", t).split()) + " "


def own_and_quoted(raw):
    c = mu.Content(mu.parse(raw)); t = c.body_text().replace("\r", ""); m = MARK.search(t)
    return c, re.split(r"\n-- ?\n", t)[0], t[m.start():] if m else ""


def redundant(store, ids):
    """Nachrichten, deren Text vollständig in einer späteren Antwort zitiert ist. Nachrichten mit Anhang bleiben immer."""
    out, cache = [], {}
    get = lambda i: cache.get(i) or cache.setdefault(i, own_and_quoted(store.raw(i)))
    skip = dict(unread=store.get("clean_keep_unread", True), cat=store.get("clean_keep_cat", True), flag=store.get("clean_keep_flag", True))
    for i in ids:
        m = store.one("SELECT * FROM messages WHERE id=? AND deleted=0", i)
        if not m or not m["msgid"] or m["has_att"] or m["pinned"] or (skip["unread"] and not m["seen"]) or (skip["cat"] and m["categories"]) or (skip["flag"] and m["flagged"]):
            continue
        later = store.all("SELECT m.id FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.thread=? AND m.id!=? AND m.date>=? AND m.deleted=0 AND f.role NOT IN ('trash','junk','drafts')", m["thread"], i, m["date"])
        if not later:
            continue
        c, own, _ = get(i)
        if c.signed or c.encrypted or c.calendar or not own.strip():
            continue
        for l in later:
            if l[0] in out:
                continue
            refs = mu.hdr(mu.parse(store.raw(l[0])), "References") + mu.hdr(mu.parse(store.raw(l[0])), "In-Reply-To")
            if m["msgid"] in refs and words(own) in words(get(l[0])[2]):
                out.append(i); break
    return out


# --- Automatische Antworten ----------------------------------------------
ROBOT = re.compile(r"(?i)^(no[-_.]?reply.*|do[-_.]?not[-_.]?reply.*|mailer-daemon|postmaster|bounces?([-+].*)?|owner-.*|.*-(request|bounces?|owner)|newsletter.*|notifications?|notify|news|marketing|infomail|root|daemon)$")


def human(h, sender):
    """Von einem Menschen geschrieben, keine Liste, kein Automat (nach RFC 3834)"""
    g = lambda n: mu.hdr(h, n).strip().lower()
    return bool(mu.valid_address(sender)) and not ROBOT.match(sender.split("@")[0]) and not (g("Auto-Submitted") not in ("", "no") or g("Precedence") in ("bulk", "list", "junk") or any(g(n) for n in ("List-Id", "List-Unsubscribe", "List-Post", "Feedback-ID", "X-Autoreply", "X-Autorespond")) or g("Return-Path") == "<>" or re.search(r"\b(all|oof|autoreply)\b", g("X-Auto-Response-Suppress")))


def wants_reply(store, mid, acc, mine):
    """Nur Menschen antworten, die mir direkt geschrieben haben (nach RFC 3834)."""
    m = store.one("SELECT m.*,f.role FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.id=? AND m.deleted=0", mid)
    if not m or m["role"] in ("junk", "trash", "drafts", "sent") or m["sender"] in mine:
        return None
    h = mu.parse(store.raw(mid))
    if not human(h, m["sender"]):
        return None
    to = {a.lower() for _, a in mu.split_addresses(mu.hdr(h, "To")) + mu.split_addresses(mu.hdr(h, "Cc"))}
    return m if acc["email"].lower() in to else None


_lock = threading.Lock()


def autoreply(store, mids, now=None):
    with _lock:
        return _autoreply(store, mids, now)


def _autoreply(store, mids, now):
    a, now = store.get("autoreply") or {}, now or int(time.time())
    if not a.get("on") or not a.get("text", "").strip() or now < a.get("from", 0) or (a.get("to") and now > a["to"]):
        return 0
    mine = {r[0].lower() for r in store.all("SELECT email FROM accounts WHERE kind='imap'")}; log = a.get("log", {}); n = 0
    known = {e.lower() for r in store.all("SELECT emails FROM contacts") for e in json.loads(r[0])} if a.get("contacts") else None
    for i in mids:
        acc = store.account_of(i)
        if not acc or acc["kind"] != "imap" or acc["owner"]:  # nie im Namen eines freigegebenen Postfachs
            continue
        m = wants_reply(store, i, acc, mine)
        if not m or m["sender"] in log or m["date"] < max(a.get("from", 0), a.get("since", 0)) - 60 or (known is not None and m["sender"] not in known):
            continue
        r = mu.build((acc["realname"], acc["email"]), [(m["sender_name"], m["sender"])], [], [], (a.get("subject") or "Automatische Antwort") + ": " + (m["subject"] or ""), a["text"], in_reply_to=m["msgid"], extra={"Auto-Submitted": "auto-replied", "X-Auto-Response-Suppress": "All"})
        store.insert("outbox", account_id=acc["id"], raw=r.as_bytes(), sender=acc["email"], rcpts=json.dumps([m["sender"]]), subject=mu.hdr(r, "Subject"), send_at=now); log[m["sender"]] = now; n += 1
    if n:
        cur = store.get("autoreply") or {}; cur["log"] = {**cur.get("log", {}), **log}; store.set("autoreply", cur)
    return n


# --- Archivieren ----------------------------------------------------------
def old_messages(store, fids, before):
    q = ",".join("?" * len(fids))
    return [r[0] for r in store.all(f"SELECT id FROM messages WHERE folder_id IN ({q}) AND date<? AND deleted=0 AND flagged=0 AND pinned=0 AND snooze_until=0 AND due=''", *fids, before)] if fids else []


def auto_archive(store, now=None):
    """Alte, gelesene Nachrichten aus dem Posteingang in das Archiv desselben Kontos legen."""
    n, now = store.get("autoarchive", 0), now or int(time.time())
    if not n or now - store.get("autoarchive_last", 0) < 86400:
        return []
    store.set("autoarchive_last", now); done = []
    for a in store.all("SELECT id FROM accounts WHERE enabled=1 AND owner=0"):
        src, dst = store.folder_by_role(a[0], "inbox"), store.folder_by_role(a[0], "archive")
        if src and dst:
            for i in old_messages(store, [src["id"]], now - n * 30 * 86400):
                if store.one("SELECT seen FROM messages WHERE id=?", i)[0]:
                    store.move(i, dst["id"]); done.append(i)
    return done


# --- Sicherung nach Zeitplan ---------------------------------------------
def backup_dir(store):
    return store.get("auto_backup_dir") or str(store.dir) + "-Sicherungen"


AUTO = r"Zugpost-Automatik-\d{4}-\d\d-\d\d-\d{6}"


def plain_backups(store):
    """Unverschlüsselte automatische Sicherungen; eigene Dateien des Nutzers bleiben außen vor."""
    d = backup_dir(store)
    return [os.path.join(d, f) for f in sorted(os.listdir(d)) if re.fullmatch(AUTO + r"\.tar\.gz", f)] if os.path.isdir(d) else []


def scheduled_backup(store, now=None):
    from . import crypt
    from .store import check_backup
    d, key = backup_dir(store), crypt.key(store)
    if store.get("auto_backup_dir") and not os.path.isdir(d):
        raise OSError(f"Der Ordner „{d}“ ist nicht erreichbar.")
    os.makedirs(d, mode=0o700, exist_ok=True); need = sum(f.stat().st_size for f in store.dir.rglob("*") if f.is_file() and "ollama" not in f.relative_to(store.dir).parts[:1])
    if shutil.disk_usage(d).free < need + 200_000_000:
        raise OSError("Auf dem Datenträger ist zu wenig Platz frei.")
    name = f"Zugpost-Automatik-{now or datetime.now():%Y-%m-%d-%H%M%S}" + (crypt.SUFFIX if key else ".tar.gz"); tmp = os.path.join(d, name + ".teil")
    try:
        store.backup(tmp, key); key and check_backup(tmp, key); os.replace(tmp, os.path.join(d, name))
    finally:
        os.path.exists(tmp) and os.remove(tmp)
    if key and store.get("backup_drop_plain"):  # ausdrücklich so gewählt; die neue Datei ist gerade geprüft
        [os.remove(f) for f in plain_backups(store)]; store.set("backup_drop_plain", False)
    old = sorted(f for f in os.listdir(d) if re.fullmatch(AUTO + r"\.(tar\.gz|zugpost)", f))
    for f in old[:-max(1, store.get("auto_backup_keep", 3))]:
        os.remove(os.path.join(d, f))
    return os.path.join(d, name)


# --- RSS und Atom ---------------------------------------------------------
def parse_feed(raw):
    import xml.etree.ElementTree as ET
    if b"<!ENTITY" in raw[:200000]:
        raise ValueError("Der Feed enthält nicht erlaubte Definitionen.")
    root = ET.fromstring(raw.lstrip()); tag = lambda e: e.tag.split("}")[-1].lower(); out = []
    kids = lambda e: {tag(c): c for c in reversed(list(e))}
    txt = lambda e: ("".join(e.itertext()) if e is not None else "").strip()
    if tag(root) not in ("rss", "feed", "rdf"):
        raise ValueError("Unter dieser Adresse liegt kein RSS- oder Atom-Feed.")
    ch = next((e for e in root.iter() if tag(e) == "channel"), root); title = txt(kids(ch).get("title"))
    for e in root.iter():
        if tag(e) not in ("item", "entry"):
            continue
        k = kids(e); link = txt(k.get("link"))
        for l in e:
            if tag(l) == "link" and l.get("href") and l.get("rel", "alternate") == "alternate":
                link = l.get("href")
        body = next((txt(k[n]) for n in ("encoded", "content", "description", "summary") if n in k and txt(k[n])), ""); d = next((txt(k[n]) for n in ("pubdate", "published", "updated", "date") if n in k), "")
        try:
            when = parsedate_to_datetime(d)
        except (TypeError, ValueError):
            try:
                when = datetime.fromisoformat(d.replace("Z", "+00:00"))
            except ValueError:
                when = datetime.now()
        out.append(dict(id=txt(k.get("guid")) or txt(k.get("id")) or link or txt(k.get("title")), title=re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", txt(k.get("title"))))) or "(ohne Titel)", link=link, body=body, when=when.astimezone(), who=re.sub(r"\s+", " ", txt(k.get("creator")) or txt(k.get("author")))))
    return title, out


def store_feed(store, fid, items, limit=100):
    f = store.one("SELECT * FROM feeds WHERE id=?", fid); seen = set(json.loads(f["seen"])); host = re.sub(r"[^\w.-]", "", f["url"].split("/")[2].split("@")[-1].split(":")[0]) or "feed"; keys, new = [], []
    for x in items[:limit]:
        k = hashlib.sha1(x["id"].encode()).hexdigest()[:20]; keys.append(k)
        if k in seen:
            continue
        link = html.escape(x["link"], True) if re.match("https?://", x["link"]) else ""; plain = mu.html_to_text(x["body"])
        m = mu.build((f["name"], f"feed@{host}"), [], [], [], x["title"], plain + (f"\n\n{x['link']}" if link else ""), f"<html><body><h2>{html.escape(x['title'])}</h2>" + (f"<p>{html.escape(x['who'])}</p>" if x["who"] else "") + x["body"] + (f'<p><a href="{link}">Im Browser öffnen</a></p>' if link else "") + "</body></html>")
        del m["Date"], m["Message-ID"]; m["Date"] = format_datetime(x["when"]); m["Message-ID"] = f"<{k}.{fid}@rss.zugpost>"; new.append(store.add_message(f["folder_id"], m.as_bytes())[0])
    store.update("feeds", fid, seen=json.dumps(keys + [k for k in seen if k not in keys][:2000]), error=""); return new


# --- Feiertage ------------------------------------------------------------
STATES = [("", "Keine"), ("DE", "Deutschland, nur bundesweite"), ("BW", "Baden-Württemberg"), ("BY", "Bayern"), ("BE", "Berlin"), ("BB", "Brandenburg"), ("HB", "Bremen"), ("HH", "Hamburg"), ("HE", "Hessen"), ("MV", "Mecklenburg-Vorpommern"), ("NI", "Niedersachsen"), ("NW", "Nordrhein-Westfalen"), ("RP", "Rheinland-Pfalz"), ("SL", "Saarland"), ("SN", "Sachsen"), ("ST", "Sachsen-Anhalt"), ("SH", "Schleswig-Holstein"), ("TH", "Thüringen"), ("AT", "Österreich")]


def holidays(y, st):
    if not st:
        return {}
    from dateutil.easter import easter
    e = easter(y); D = lambda n: e + timedelta(days=n); r = {date(y, 1, 1): "Neujahr", D(1): "Ostermontag", D(39): "Christi Himmelfahrt", D(50): "Pfingstmontag", date(y, 12, 25): "1. Weihnachtstag", date(y, 12, 26): "2. Weihnachtstag"}
    if st == "AT":
        r.update({date(y, 1, 6): "Heilige Drei Könige", date(y, 5, 1): "Staatsfeiertag", D(60): "Fronleichnam", date(y, 8, 15): "Mariä Himmelfahrt", date(y, 10, 26): "Nationalfeiertag", date(y, 11, 1): "Allerheiligen", date(y, 12, 8): "Mariä Empfängnis", date(y, 12, 25): "Christtag", date(y, 12, 26): "Stefanitag"}); return r
    r.update({D(-2): "Karfreitag", date(y, 5, 1): "Tag der Arbeit", date(y, 10, 3): "Tag der Deutschen Einheit"})
    for d, n, where, since in ((date(y, 1, 6), "Heilige Drei Könige", "BW BY ST", 0), (date(y, 3, 8), "Internationaler Frauentag", "BE", 2019), (date(y, 3, 8), "Internationaler Frauentag", "MV", 2023), (e, "Ostersonntag", "BB", 0), (D(49), "Pfingstsonntag", "BB", 0), (D(60), "Fronleichnam", "BW BY HE NW RP SL", 0), (date(y, 8, 15), "Mariä Himmelfahrt", "SL", 0),
                               (date(y, 9, 20), "Weltkindertag", "TH", 2019), (date(y, 10, 31), "Reformationstag", "BB MV SN ST TH", 0), (date(y, 10, 31), "Reformationstag", "HB HH NI SH", 2018), (date(y, 11, 1), "Allerheiligen", "BW BY NW RP SL", 0)):
        if st in where.split() and y >= since:
            r[d] = n
    if st == "SN":
        x = date(y, 11, 22); r[x - timedelta(days=(x.weekday() - 2) % 7)] = "Buß- und Bettag"
    return r


# --- Rechtschreibung (hunspell) ------------------------------------------
DICTS = ("/usr/share/hunspell", "/usr/share/myspell/dicts", "/usr/share/myspell")


def dictionaries():
    s = plat.system_spell()
    if s:
        return sorted(s.languages())
    return sorted({f[:-4] for d in DICTS if os.path.isdir(d) for f in os.listdir(d) if f.endswith(".dic") and os.path.exists(os.path.join(d, f[:-4] + ".aff"))}) if shutil.which("hunspell") else []


def usual(have):
    """Voreinstellung: Deutsch und Englisch, sonst das erste vorhandene Wörterbuch"""
    out = [next((x for x in (full, short) if x in have), None) or next((x for x in have if x.startswith(short)), None) for full, short in (("de_DE", "de"), ("en_US", "en"))]
    return [x for x in out if x] or have[:1]


def speller(langs, extra=()):
    s = plat.system_spell(); return SystemSpeller(s, langs, extra) if s else Speller(langs, extra)


class Speller:
    WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*")

    def __init__(self, langs, extra=()):
        self.cache, self.extra, self.p = {}, {w.lower() for w in extra}, None
        try:
            self.p = subprocess.Popen(["hunspell", "-a", "-i", "utf-8", "-d", langs], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C.UTF-8"}); assert self.p.stdout.readline().startswith(b"@")
        except (OSError, AssertionError):
            self.close()

    def close(self):
        if self.p:
            self.p.kill(); self.p.wait(); self.p.stdin.close(); self.p.stdout.close(); self.p = None

    def ask(self, w):
        """None = richtig, sonst Liste der Vorschläge"""
        if not self.p or len(w) < 2 or w.lower() in self.extra or (w.isupper() and len(w) < 6):
            return None
        if w not in self.cache:
            try:
                self.p.stdin.write(f"^{w.replace('’', chr(39))}\n".encode()); self.p.stdin.flush(); r = None
                while (l := self.p.stdout.readline().decode("utf-8", "replace")).strip():
                    if l[0] == "&":
                        r = [x.strip() for x in l.split(":", 1)[1].split(",")]
                    elif l[0] == "#":
                        r = []
                if not l:
                    self.close(); return None
                self.cache[w] = r
            except OSError:
                self.close(); return None
        return self.cache[w]

    def wrong(self, text):
        return [(m.start(), m.end() - m.start()) for m in self.WORD.finditer(text) if self.ask(m[0]) is not None]


class SystemSpeller(Speller):
    """Prüfung mit den Wörterbüchern von Windows oder macOS"""
    def __init__(self, api, langs, extra=()):
        self.cache, self.extra, self.p, self.langs = {}, {w.lower() for w in extra}, api, langs.split(",")

    def close(self):
        self.p = None

    def ask(self, w):
        if not self.p or len(w) < 2 or w.lower() in self.extra or (w.isupper() and len(w) < 6):
            return None
        if w not in self.cache:
            self.cache[w] = None if any(self.p.good(w, l) for l in self.langs) else list(dict.fromkeys(x for l in self.langs for x in self.p.suggest(w, l)[:6]))
        return self.cache[w]


# --- Töne und Vorlesen ----------------------------------------------------
play = plat.play


class Voice:
    p = None

    def say(self, text, lang="de"):
        self.stop(); x = plat.voice_command(lang)
        if not x:
            return False
        try:
            self.p = subprocess.Popen(x, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **plat.QUIET); p = self.p
        except OSError:
            return False

        def feed():
            try:
                p.stdin.write(text.encode()); p.stdin.close()
            except OSError:
                pass
        threading.Thread(target=feed, daemon=True).start(); return True

    def stop(self):
        on = bool(self.p and self.p.poll() is None)
        if on:
            self.p.kill(); self.p.wait()
            if self.p.args[0] == "spd-say":
                subprocess.run(["spd-say", "-C"], stderr=subprocess.DEVNULL)
        self.p = None; return on


# --- Importe --------------------------------------------------------------
CSV = {"first": ("vorname", "first name", "given name"), "last": ("nachname", "last name", "family name"), "name": ("name", "anzeigename", "display name"), "org": ("firma", "company", "organization name", "organization 1 - name"), "title": ("position", "job title", "organization title"), "birthday": ("geburtstag", "birthday"), "notes": ("notizen", "notes")}


def parse_contacts_csv(data):
    for cs in ("utf-8-sig", "cp1252"):
        try:
            t = data.decode(cs); break
        except UnicodeDecodeError:
            continue
    else:
        t = data.decode("latin-1")
    head = t.split("\n", 1)[0]; rows = csv.DictReader(io.StringIO(t, newline=""), delimiter=max(",;\t", key=head.count)); out = []
    for r in rows:
        r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)}; c = {f: next((r[n] for n in ns if r.get(n)), "") for f, ns in CSV.items()}
        c["emails"] = list(dict.fromkeys(v for k, v in r.items() if re.search(r"e-?mail", k) and mu.valid_address(v))); c["phones"] = list(dict.fromkeys(v for k, v in r.items() if re.search(r"telefon|phone|mobil|handy", k) and re.search(r"\d{3}", v) and "fax" not in k))
        c["address"] = ", ".join(x for x in (next((r[k] for k in ks if r.get(k)), "") for ks in (("straße geschäftlich", "business street", "straße privat", "home street", "address 1 - street"), ("postleitzahl geschäftlich", "business postal code", "postleitzahl privat", "home postal code", "address 1 - postal code"), ("ort geschäftlich", "business city", "ort privat", "home city", "address 1 - city"))) if x)
        b = c["birthday"]; c["birthday"] = ""
        for f in ("%d.%m.%Y", "%Y-%m-%d", "%m/%d/%Y"):
            try:
                c["birthday"] = datetime.strptime(b, f).strftime("%Y-%m-%d"); break
            except ValueError:
                pass
        if c["birthday"].startswith("0000") or c["birthday"] == "1900-01-00":
            c["birthday"] = ""
        c["name"] = c["name"] or " ".join(x for x in (c["first"], c["last"]) if x) or c["org"] or (c["emails"] or [""])[0]
        if c["name"]:
            out.append(c)
    return out


def pst_messages(path, tmp):
    """Outlook-Datendatei mit readpst entpacken; liefert (Ordnername, Rohdaten)."""
    if not shutil.which("readpst"):
        raise RuntimeError(plat.hint("pst"))
    r = subprocess.run(["readpst", "-e", "-q", "-o", tmp, "--", path], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout or "readpst ist fehlgeschlagen").strip()[:300])
    for root, ds, fs in os.walk(tmp):
        ds.sort()
        for f in sorted(fs):
            if f.lower().endswith(".eml"):
                yield os.path.relpath(root, tmp).replace(os.sep, "/"), open(os.path.join(root, f), "rb").read()
