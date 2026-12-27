"""Lokaler Speicher (SQLite). Jede Thread-Instanz bekommt ihre eigene Verbindung."""
import json, os, re, sqlite3, threading, time
from pathlib import Path
from . import plat

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS accounts(id INTEGER PRIMARY KEY, kind TEXT DEFAULT 'imap', name TEXT, email TEXT, realname TEXT,
 imap_host TEXT, imap_port INT, imap_sec TEXT, smtp_host TEXT, smtp_port INT, smtp_sec TEXT, username TEXT,
 auth TEXT DEFAULT 'password', oauth_client TEXT DEFAULT '', signature TEXT DEFAULT '', color TEXT DEFAULT '#2f6f8f',
 sync_days INT DEFAULT 90, save_sent INT DEFAULT 1, position INT DEFAULT 0, enabled INT DEFAULT 1);
CREATE TABLE IF NOT EXISTS folders(id INTEGER PRIMARY KEY, account_id INT, path TEXT, name TEXT, role TEXT DEFAULT '',
 uidvalidity INT, favorite INT DEFAULT 0, color TEXT DEFAULT '', selectable INT DEFAULT 1, UNIQUE(account_id,path));
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, folder_id INT, server_folder INT, uid INT, msgid TEXT, thread TEXT,
 subject TEXT, sender_name TEXT, sender TEXT, rcpt TEXT, date INT, size INT, preview TEXT, seen INT DEFAULT 0, flagged INT DEFAULT 0,
 answered INT DEFAULT 0, has_att INT DEFAULT 0, importance INT DEFAULT 0, pinned INT DEFAULT 0, snooze_until INT DEFAULT 0,
 categories TEXT DEFAULT '', muted INT DEFAULT 0, deleted INT DEFAULT 0, UNIQUE(server_folder,uid));
CREATE INDEX IF NOT EXISTS m_folder ON messages(folder_id,date);
CREATE INDEX IF NOT EXISTS m_thread ON messages(thread);
CREATE INDEX IF NOT EXISTS m_msgid ON messages(msgid);
CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(subject,sender,rcpt,body,tokenize='unicode61 remove_diacritics 2');
CREATE TABLE IF NOT EXISTS ops(id INTEGER PRIMARY KEY, account_id INT, msg_id INT, op TEXT, arg TEXT, tries INT DEFAULT 0, error TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY, account_id INT, raw BLOB, sender TEXT, rcpts TEXT, subject TEXT, send_at INT,
 status TEXT DEFAULT 'wartet', error TEXT DEFAULT '', draft_id INT, reply_to INT);
CREATE TABLE IF NOT EXISTS rules(id INTEGER PRIMARY KEY, name TEXT, enabled INT DEFAULT 1, match_all INT DEFAULT 1, conditions TEXT, actions TEXT, position INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS searchfolders(id INTEGER PRIMARY KEY, name TEXT, query TEXT);
CREATE TABLE IF NOT EXISTS categories(name TEXT PRIMARY KEY, color TEXT);
CREATE TABLE IF NOT EXISTS templates(id INTEGER PRIMARY KEY, name TEXT, subject TEXT, body TEXT);
CREATE TABLE IF NOT EXISTS calendars(id INTEGER PRIMARY KEY, name TEXT, color TEXT, visible INT DEFAULT 1, kind TEXT DEFAULT 'local', url TEXT DEFAULT '', error TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, calendar_id INT, uid TEXT, summary TEXT, location TEXT DEFAULT '', description TEXT DEFAULT '',
 start TEXT, end TEXT, allday INT DEFAULT 0, tz TEXT DEFAULT '', rrule TEXT DEFAULT '', exdates TEXT DEFAULT '[]', recurrence_id TEXT DEFAULT '',
 reminder INT DEFAULT -1, status TEXT DEFAULT 'busy', private INT DEFAULT 0, category TEXT DEFAULT '', organizer TEXT DEFAULT '',
 attendees TEXT DEFAULT '[]', sequence INT DEFAULT 0, reminded INT DEFAULT 0, partstat TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS e_uid ON events(uid);
CREATE TABLE IF NOT EXISTS contacts(id INTEGER PRIMARY KEY, uid TEXT, name TEXT, first TEXT DEFAULT '', last TEXT DEFAULT '', emails TEXT DEFAULT '[]',
 phones TEXT DEFAULT '[]', org TEXT DEFAULT '', title TEXT DEFAULT '', address TEXT DEFAULT '', birthday TEXT DEFAULT '', notes TEXT DEFAULT '', favorite INT DEFAULT 0, category TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS lists(id INTEGER PRIMARY KEY, name TEXT, members TEXT DEFAULT '[]');
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, title TEXT, notes TEXT DEFAULT '', due TEXT DEFAULT '', priority INT DEFAULT 0, done INT DEFAULT 0, msg_id INT, category TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY, title TEXT, body TEXT DEFAULT '', modified INT);
"""


def data_dir():
    base = os.environ.get("ZUGPOST_HOME") or plat.data_home()
    p = Path(base)
    (p / "mail").mkdir(parents=True, exist_ok=True)
    os.chmod(p, 0o700)
    return p


class Store:
    def __init__(self, path=None):
        self.dir = Path(path) if path else data_dir()
        (self.dir / "mail").mkdir(parents=True, exist_ok=True)
        self.local = threading.local()
        self.db.executescript(SCHEMA)
        from .gcal import migrate
        migrate(self)
        from .extras import migrate as more
        more(self)
        if not self.one("SELECT 1 FROM calendars"):
            self.run("INSERT INTO calendars(name,color) VALUES('Kalender','#2f6f8f')")
        if not self.one("SELECT 1 FROM categories"):
            for n, c in (("Wichtig", "#b8412f"), ("Arbeit", "#2f6f8f"), ("Privat", "#4f7f3a"), ("Warten auf", "#a8761a"), ("Reise", "#76508f")):
                self.run("INSERT INTO categories VALUES(?,?)", n, c)
        if not self.one("SELECT 1 FROM accounts WHERE kind='local'"):
            aid = self.run("INSERT INTO accounts(kind,name,email,position) VALUES('local','Lokale Ordner','',999)")
            for n, r in (("Posteingang", "inbox"), ("Entwürfe", "drafts"), ("Gesendet", "sent"), ("Archiv", "archive"), ("Junk", "junk"), ("Papierkorb", "trash")):
                self.run("INSERT INTO folders(account_id,path,name,role) VALUES(?,?,?,?)", aid, n, n, r)

    @property
    def db(self):
        c = getattr(self.local, "c", None)
        if c is None:
            c = sqlite3.connect(self.dir / "zugpost.db", timeout=30, isolation_level=None)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL"); c.execute("PRAGMA synchronous=NORMAL"); c.execute("PRAGMA secure_delete=ON")
            c.create_function("REGEXP", 2, lambda p, s: 1 if re.search(p, s or "", re.I) else 0)
            self.local.c = c
        return c

    def run(self, sql, *a):
        return self.db.execute(sql, a).lastrowid

    def all(self, sql, *a):
        return self.db.execute(sql, a).fetchall()

    def one(self, sql, *a):
        return self.db.execute(sql, a).fetchone()

    def insert(self, table, **kw):
        k = list(kw)
        return self.run(f"INSERT INTO {table}({','.join(k)}) VALUES({','.join('?' * len(k))})", *kw.values())

    def update(self, table, id_, **kw):
        self.run(f"UPDATE {table} SET {','.join(k + '=?' for k in kw)} WHERE id=?", *kw.values(), id_)

    def get(self, key, default=None):
        r = self.one("SELECT value FROM settings WHERE key=?", key)
        return json.loads(r[0]) if r else default

    def set(self, key, value):
        self.run("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", key, json.dumps(value))

    # --- Nachrichten -------------------------------------------------
    def raw_path(self, mid):
        return self.dir / "mail" / f"{mid // 1000:05d}" / f"{mid}.eml"

    def raw(self, mid):
        try:
            return self.raw_path(mid).read_bytes()
        except OSError:
            return b""

    def folder_by_role(self, account_id, role):
        return self.one("SELECT * FROM folders WHERE account_id=? AND role=?", account_id, role)

    def add_message(self, folder_id, raw, uid=None, seen=0, flagged=0, answered=0, date=None):
        from .mailutil import summarize
        try:
            s = summarize(raw)
        except Exception:  # eine kaputte Mail darf den Abgleich nicht aufhalten
            s = dict(msgid="", refs=[], subject="(unlesbare Nachricht)", sender_name="", sender="", rcpt="", date=0, body="", preview="", has_att=0, importance=0)
        if uid is not None and s["msgid"]:  # Kopie einer noch nicht abgeglichenen lokalen Nachricht?
            r = self.one("SELECT id FROM messages WHERE folder_id=? AND msgid=? AND uid IS NULL AND deleted=0", folder_id, s["msgid"])
            if r and not self.one("SELECT 1 FROM ops WHERE msg_id=? AND op='append'", r["id"]):
                self.run("UPDATE messages SET uid=?,server_folder=? WHERE id=?", uid, folder_id, r["id"])
                return r["id"], False
        self.db.execute("BEGIN IMMEDIATE")
        try:
            mid = self.insert("messages", folder_id=folder_id, server_folder=folder_id if uid is not None else None, uid=uid, msgid=s["msgid"],
                              thread=self.find_thread(s), subject=s["subject"], sender_name=s["sender_name"], sender=s["sender"], rcpt=s["rcpt"],
                              date=s["date"] or date or int(time.time()), size=len(raw), preview=s["preview"], seen=seen, flagged=flagged,
                              answered=answered, has_att=s["has_att"], importance=s["importance"])
            self.run("INSERT INTO fts(rowid,subject,sender,rcpt,body) VALUES(?,?,?,?,?)", mid, s["subject"], s["sender_name"] + " " + s["sender"], s["rcpt"], s["body"])
            p = self.raw_path(mid)
            p.parent.mkdir(exist_ok=True)
            p.write_bytes(raw)
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        return mid, True

    def find_thread(self, s):
        for ref in s["refs"]:
            r = self.one("SELECT thread FROM messages WHERE msgid=? LIMIT 1", ref)
            if r:
                return r[0]
        return s["refs"][0] if s["refs"] else (s["msgid"] or f"solo-{time.time_ns()}")

    def drop_message(self, mid):
        self.run("DELETE FROM messages WHERE id=?", mid)
        self.run("DELETE FROM fts WHERE rowid=?", mid)
        self.run("DELETE FROM ops WHERE msg_id=?", mid)
        self.raw_path(mid).unlink(missing_ok=True)

    def account_of(self, mid):
        return self.one("SELECT a.* FROM accounts a JOIN folders f ON f.account_id=a.id JOIN messages m ON m.folder_id=f.id WHERE m.id=?", mid)

    @staticmethod
    def remote(a):
        """Liegen die Ordner dieses Kontos auf einem Server? Bei POP3 und lokalen Ordnern nicht."""
        return bool(a) and a["kind"] != "local" and a["proto"] != "pop3"

    def op(self, mid, op, arg=""):
        a = self.account_of(mid)
        if self.remote(a):
            self.insert("ops", account_id=a["id"], msg_id=mid, op=op, arg=str(arg))

    def set_flag(self, mid, flag, on):
        col = {"seen": "seen", "flagged": "flagged", "answered": "answered"}[flag]
        r = self.one(f"SELECT {col} FROM messages WHERE id=?", mid)
        if r is None or r[0] == int(on):
            return
        self.run(f"UPDATE messages SET {col}=? WHERE id=?", int(on), mid)
        self.op(mid, ("+" if on else "-") + flag)

    def move(self, mid, folder_id):
        m = self.one("SELECT * FROM messages WHERE id=?", mid)
        if not m or m["folder_id"] == folder_id:
            return
        src = self.one("SELECT * FROM folders WHERE id=?", m["folder_id"])
        dst = self.one("SELECT * FROM folders WHERE id=?", folder_id)
        if src["account_id"] == dst["account_id"]:
            self.run("UPDATE messages SET folder_id=?,snooze_until=0 WHERE id=?", folder_id, mid)
            self.op(mid, "move", folder_id)
        else:  # über Kontogrenzen: erst im Ziel anlegen, Quelle erst nach Erfolg entfernen
            new, _ = self.add_message(folder_id, self.raw(mid), None, m["seen"], m["flagged"], m["answered"], m["date"])
            self.run("UPDATE messages SET categories=?,pinned=?,date=? WHERE id=?", m["categories"], m["pinned"], m["date"], new)
            sa = self.remote(self.one("SELECT * FROM accounts WHERE id=?", src["account_id"]))
            da = self.remote(self.one("SELECT * FROM accounts WHERE id=?", dst["account_id"]))
            if not da:
                self.expunge(mid)
            else:
                if not sa:
                    self.op(new, "append", f"then-drop:{mid}")
                    self.run("UPDATE messages SET deleted=1 WHERE id=?", mid)
                else:
                    self.op(new, "append", f"then-expunge:{mid}")
                    self.run("UPDATE messages SET deleted=1 WHERE id=?", mid)

    def copy(self, mid, folder_id):
        m = self.one("SELECT * FROM messages WHERE id=?", mid)
        if m:
            new, _ = self.add_message(folder_id, self.raw(mid), None, m["seen"], m["flagged"], m["answered"], m["date"])
            self.update("messages", new, categories=m["categories"], date=m["date"]); self.op(new, "append")
            return new

    def role_folder(self, aid, role, local=True):
        """Ordner des Kontos, bei freigegebenen Postfächern sonst der des eigenen Kontos, zuletzt der lokale."""
        a = self.one("SELECT owner FROM accounts WHERE id=?", aid); f = self.folder_by_role(aid, role) or (a and a[0] and self.folder_by_role(a[0], role))
        return f or (self.folder_by_role(self.one("SELECT id FROM accounts WHERE kind='local'")[0], role) if local else None)

    def delete(self, mid):
        """In den Papierkorb; dort bereits liegende endgültig löschen."""
        f = self.one("SELECT f.* FROM folders f JOIN messages m ON m.folder_id=f.id WHERE m.id=?", mid)
        if not f:
            return
        trash = self.role_folder(f["account_id"], "trash", False)
        if trash and f["id"] != trash["id"]:
            self.move(mid, trash["id"])
        else:
            self.expunge(mid)

    def expunge(self, mid):
        a = self.account_of(mid)
        m = self.one("SELECT uid FROM messages WHERE id=?", mid)
        if self.remote(a) and (m["uid"] is not None or self.one("SELECT 1 FROM ops WHERE msg_id=? AND op!='append'", mid)):
            self.run("UPDATE messages SET deleted=1 WHERE id=?", mid)
            self.op(mid, "expunge")
        else:
            self.drop_message(mid)

    # --- Suche -------------------------------------------------------
    def search_sql(self, q):
        """Suchsprache: freie Wörter plus von: an: betreff: kategorie: ist: hat: vor: nach: größer: ordner:"""
        where, args, words = ["m.deleted=0"], [], []
        for neg, key, quoted, plain in re.findall(r'(-?)(?:(\w+):)?(?:"([^"]*)"|(\S+))', q):
            v = (quoted or plain).strip()
            k = key.lower()
            if not v:
                continue
            cond, a = None, []
            if k in ("von", "from"):
                cond, a = "(m.sender LIKE ? OR m.sender_name LIKE ?)", [f"%{v}%"] * 2
            elif k in ("an", "to"):
                cond, a = "m.rcpt LIKE ?", [f"%{v}%"]
            elif k in ("betreff", "subject"):
                cond, a = "m.subject LIKE ?", [f"%{v}%"]
            elif k in ("kategorie", "category"):
                cond, a = "(','||m.categories||',') LIKE ?", [f"%,{v},%"]
            elif k in ("ordner", "folder"):
                cond, a = "m.folder_id IN (SELECT id FROM folders WHERE name LIKE ?)", [f"%{v}%"]
            elif k in ("ist", "is"):
                cond = {"ungelesen": "m.seen=0", "gelesen": "m.seen=1", "markiert": "m.flagged=1", "wichtig": "m.importance>0",
                        "angeheftet": "m.pinned=1", "fällig": "(m.flagged=1 AND m.due!='' AND m.due<=date('now','localtime'))", "beantwortet": "m.answered=1"}.get(v.lower(), "0")
            elif k in ("hat", "has"):
                cond = {"anhang": "m.has_att=1", "kategorie": "m.categories!=''"}.get(v.lower(), "0")
            elif k in ("vor", "nach", "before", "after"):
                t = parse_day(v)
                cond, a = ("0", []) if t is None else ("m.date<?" if k in ("vor", "before") else "m.date>=?", [t])
            elif k in ("größer", "groesser", "larger"):
                n = re.match(r"(\d+)\s*([kKmM]?)", v)
                cond, a = "m.size>?", [int(n[1]) * {"": 1, "k": 1024, "m": 1048576}[n[2].lower()] if n else 0]
            else:
                w = (key + ":" + v) if key else v
                t = '"' + w.replace('"', '""') + '"' + ("" if quoted else "*")
                if neg:
                    where.append("m.id NOT IN (SELECT rowid FROM fts WHERE fts MATCH ?)"); args.append(t)
                else:
                    words.append(t)
                continue
            where.append(("NOT " if neg else "") + "(" + cond + ")")
            args += a
        if words:
            where.append("m.id IN (SELECT rowid FROM fts WHERE fts MATCH ?)")
            args.append(" ".join(words))
        return " AND ".join(where), args

    def backup(self, target, key=None):
        """key: Hauptschlüssel aus crypt, sonst unverschlüsselt"""
        import tarfile, tempfile
        from . import crypt
        with tempfile.TemporaryDirectory() as t:
            snap = Path(t) / "zugpost.db"
            dst = sqlite3.connect(snap)
            self.db.backup(dst); dst.close()
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | plat.O_BINARY, 0o600)
            with os.fdopen(fd, "wb") as f:
                out = crypt.Writer(f, key) if key else f
                with tarfile.open(fileobj=out, mode="w|gz") as tar:
                    tar.add(snap, "zugpost.db"); tar.add(self.dir / "mail", "mail", recursive=False)
                    for d in sorted((self.dir / "mail").iterdir()):
                        for x in [d] + sorted(d.iterdir()):
                            try:
                                tar.add(x, f"mail/{d.name}" + (f"/{x.name}" if x != d else ""), recursive=False)
                            except FileNotFoundError:  # während der Sicherung gelöscht
                                pass
                key and out.close()


def check_backup(path, key):
    """Verschlüsselte Sicherung vollständig lesen und prüfen"""
    import tarfile
    from . import crypt
    with open(path, "rb") as f:
        r = crypt.Reader(f, key); names = 0; db = False
        with tarfile.open(fileobj=r, mode="r|gz") as tar:
            for m in tar:
                names += 1; db = db or m.name == "zugpost.db"
        r.drain()
    if not db:
        raise crypt.CryptError("Die Sicherung ist unvollständig.")
    return names


def restore_backup(archive, target, key=None):
    """Stellt eine Sicherung her; der bisherige Ordner bleibt als .alt-<Zeit> erhalten."""
    import tarfile
    target = Path(target)
    tmp = target.with_name(target.name + ".neu")
    if tmp.exists():
        import shutil; shutil.rmtree(tmp)
    tmp.mkdir(parents=True, mode=0o700)
    from . import crypt
    try:
        with open(archive, "rb") as f:
            if crypt.salt_of(archive) and not key:
                raise crypt.CryptError("Diese Sicherung ist verschlüsselt, das Passwort fehlt.")
            r = crypt.Reader(f, key) if crypt.salt_of(archive) else f
            with tarfile.open(fileobj=r, mode="r|gz") as tar:
                tar.extractall(tmp, filter="data")
            r is not f and r.drain()  # erst übernehmen, wenn auch das Ende geprüft ist
        if not (tmp / "zugpost.db").is_file():
            raise ValueError("Das ist keine Zugpost-Sicherung.")
    except BaseException:
        import shutil; shutil.rmtree(tmp, ignore_errors=True); raise
    if target.exists():
        target.rename(target.with_name(f"{target.name}.alt-{int(time.time())}"))
    tmp.rename(target)


def parse_day(s):
    from datetime import datetime
    for f in ("%d.%m.%Y", "%Y-%m-%d", "%d.%m.%y"):
        try:
            return int(datetime.strptime(s, f).timestamp())
        except ValueError:
            pass


def _close(self):
    c = getattr(self.local, "c", None)
    if c is not None:
        c.close()
        self.local.c = None


Store.close = _close
