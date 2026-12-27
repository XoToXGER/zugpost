"""IMAP-Abgleich, SMTP-Versand, Kontoerkennung und Zugangsdaten."""
import base64, hashlib, imaplib, json, poplib, re, smtplib, socket, ssl, threading, time, urllib.parse, urllib.request
from datetime import datetime, timedelta
from email.utils import getaddresses
from .mailutil import strip_bcc

imaplib._MAXLINE = poplib._MAXLINE = 20_000_000
TIMEOUT = 40
SERVICE = "zugpost"
_memory = {}

PRESETS = {
    "gmail.com": ("imap.gmail.com", 993, "ssl", "smtp.gmail.com", 465, "ssl"), "googlemail.com": ("imap.gmail.com", 993, "ssl", "smtp.gmail.com", 465, "ssl"),
    "gmx.de": ("imap.gmx.net", 993, "ssl", "mail.gmx.net", 465, "ssl"), "gmx.net": ("imap.gmx.net", 993, "ssl", "mail.gmx.net", 465, "ssl"),
    "web.de": ("imap.web.de", 993, "ssl", "smtp.web.de", 587, "starttls"), "t-online.de": ("secureimap.t-online.de", 993, "ssl", "securesmtp.t-online.de", 465, "ssl"),
    "posteo.de": ("posteo.de", 993, "ssl", "posteo.de", 465, "ssl"), "mailbox.org": ("imap.mailbox.org", 993, "ssl", "smtp.mailbox.org", 465, "ssl"),
    "icloud.com": ("imap.mail.me.com", 993, "ssl", "smtp.mail.me.com", 587, "starttls"), "me.com": ("imap.mail.me.com", 993, "ssl", "smtp.mail.me.com", 587, "starttls"),
    "yahoo.com": ("imap.mail.yahoo.com", 993, "ssl", "smtp.mail.yahoo.com", 465, "ssl"), "yahoo.de": ("imap.mail.yahoo.com", 993, "ssl", "smtp.mail.yahoo.com", 465, "ssl"),
}
for d in ("outlook.com", "outlook.de", "hotmail.com", "hotmail.de", "live.com", "live.de", "msn.com"):
    PRESETS[d] = ("outlook.office365.com", 993, "ssl", "smtp-mail.outlook.com", 587, "starttls")


from .plat import WIN


class AuthError(Exception):
    pass


# --- Zugangsdaten im System-Schlüsselbund --------------------------------
def secret_get(key):
    if key in _memory:
        return _memory[key]
    try:
        import keyring
        v = keyring.get_password(SERVICE, key); n = re.fullmatch("\x01(\\d+)", v or "")
        return "".join(keyring.get_password(SERVICE, f"{key}#{i}") for i in range(int(n[1]))) if n else v
    except Exception:
        return None


def secret_set(key, value):
    """True, wenn dauerhaft im Schlüsselbund gespeichert; sonst nur bis zum Beenden im Speicher."""
    _memory[key] = value
    try:
        import keyring
        if WIN and len(value) > 1000:  # die Windows-Anmeldeinformationen fassen nur kurze Einträge
            ps = [value[i:i + 1000] for i in range(0, len(value), 1000)]; [keyring.set_password(SERVICE, f"{key}#{i}", p) for i, p in enumerate(ps)]; keyring.set_password(SERVICE, key, f"\x01{len(ps)}")
        else:
            keyring.set_password(SERVICE, key, value)
        old = _memory.pop(key); ok = secret_get(key) == value; _memory[key] = old
        return ok
    except Exception:
        return False


def secret_del(key):
    _memory.pop(key, None)
    try:
        import keyring
        n = re.fullmatch("\x01(\\d+)", keyring.get_password(SERVICE, key) or ""); [keyring.delete_password(SERVICE, f"{key}#{i}") for i in range(int(n[1]) if n else 0)]
        keyring.delete_password(SERVICE, key)
    except Exception:
        pass


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    """Eine gesicherte Adresse darf nicht auf eine ungesicherte umleiten: Dort könnte jemand die Antwort verändern."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://") and req.full_url.lower().startswith("https://"):
            raise urllib.error.URLError("Die Umleitung führt zu einer ungesicherten Adresse.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def http(url, data=None, limit=10_000_000):
    if not url.startswith("https://") and not url.startswith("http://"):
        raise ValueError("Nur http- und https-Adressen sind erlaubt.")
    body = urllib.parse.urlencode(data).encode() if data else None
    r = urllib.request.Request(url, body, {"User-Agent": "Zugpost"})
    try:
        with urllib.request.build_opener(SafeRedirect).open(r, timeout=20) as f:
            return f.read(limit)
    except urllib.error.HTTPError as e:
        if data is not None:
            return e.read(limit)
        raise


PRE_IMAP = {p[0] for p in PRESETS.values()}
POP = {"imap.gmail.com": "pop.gmail.com", "imap.gmx.net": "pop.gmx.net", "imap.web.de": "pop3.web.de", "secureimap.t-online.de": "securepop.t-online.de", "posteo.de": "posteo.de", "imap.mailbox.org": "pop3.mailbox.org", "imap.mail.yahoo.com": "pop.mail.yahoo.com"}


def discover(addr, proto="imap"):
    dom = addr.rsplit("@", 1)[-1].lower()
    if dom in PRESETS:
        p = PRESETS[dom]; return p if proto == "imap" else (POP.get(p[0], ""), 995, "ssl") + p[3:]
    import xml.etree.ElementTree as ET
    for u in (f"https://autoconfig.{dom}/mail/config-v1.1.xml", f"https://autoconfig.thunderbird.net/v1.1/{dom}"):
        try:
            raw = http(u, limit=200_000)
            if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
                continue
            root, res = ET.fromstring(raw), []
            for tag, typ in (("incomingServer", proto), ("outgoingServer", "smtp")):
                best = None
                for s in root.iter(tag):
                    st = (s.findtext("socketType") or "").upper()
                    if s.get("type") == typ and st in ("SSL", "STARTTLS") and (best is None or st == "SSL"):
                        best = (s.findtext("hostname"), int(s.findtext("port")), "ssl" if st == "SSL" else "starttls")
                res += best
            return tuple(res)
        except Exception:
            continue
    return (f"imap.{dom}", 993, "ssl", f"smtp.{dom}", 465, "ssl") if proto == "imap" else (f"pop.{dom}", 995, "ssl", f"smtp.{dom}", 465, "ssl")


# --- Microsoft-Anmeldung (Gerätecode) ------------------------------------
MS = "https://login.microsoftonline.com/{}/oauth2/v2.0/"
PRIVATE = {"live", "outlook", "hotmail", "msn", "passport"}
_tenant = {}


def ms_call(what, user, form):
    """Firmenkonten im eigenen Verzeichnis anmelden, damit auch nur dort zugelassene Apps gehen; private und unbekannte über „common“."""
    dom = user.split("@")[-1].lower(); t = _tenant.get(dom) or ("common" if dom.split(".")[0] in PRIVATE or not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", dom) else dom)
    r = json.loads(http(MS.format(t) + what, form))
    if t != "common" and re.search(r"AADSTS(90002|900023|50059)", r.get("error_description") or ""):  # Adresse gehört zu keinem Verzeichnis
        t = "common"; r = json.loads(http(MS.format(t) + what, form))
    _tenant[dom] = t; return r


def ms_text(r, d):
    """Häufige Absagen von Microsoft verständlich"""
    x = r.get("error_description") or d; c = re.search(r"AADSTS(\d+)", x); c = c[1] if c else ""
    return {"65001": "Die App ist in deiner Firma noch nicht freigegeben. Das kann nur die IT („Administratorzustimmung“).", "90094": "Die App ist in deiner Firma noch nicht freigegeben. Das kann nur die IT („Administratorzustimmung“).",
            "700016": "Diese Client-ID ist im Verzeichnis deiner Firma nicht bekannt. Bitte bei der IT nachfragen.", "50194": "Diese App ist nur für ein einzelnes Verzeichnis zugelassen, und deine Adresse gehört nicht dazu.", "7000218": "In der App-Registrierung sind „öffentliche Clientflüsse“ noch nicht erlaubt.",
            "53003": "Eine Sicherheitsregel deiner Firma verbietet diese Anmeldung (bedingter Zugriff). Darüber entscheidet die IT.", "50105": "Du bist dieser App in deiner Firma nicht zugewiesen. Das kann nur die IT."}.get(c, "") + (f" (AADSTS{c})" if c in ("65001", "90094", "700016", "50194", "7000218", "53003", "50105") else x.splitlines()[0])


MS_SCOPE = "offline_access https://outlook.office.com/IMAP.AccessAsUser.All https://outlook.office.com/SMTP.Send"


def ms_start(client, user=""):
    r = ms_call("devicecode", user, {"client_id": client, "scope": MS_SCOPE})
    if "device_code" not in r:
        raise AuthError(ms_text(r, "Anmeldung nicht möglich"))
    return r


def ms_poll(client, dev, user=""):
    """None = noch offen, sonst Refresh-Token."""
    r = ms_call("token", user, {"client_id": client, "grant_type": "urn:ietf:params:oauth:grant-type:device_code", "device_code": dev})
    if r.get("error") in ("authorization_pending", "slow_down"):
        return None
    if "refresh_token" not in r:
        raise AuthError(ms_text(r, "Anmeldung abgelehnt"))
    return r["refresh_token"]


_tokens, _tlock = {}, threading.Lock()


def cred(acc):
    """Konto, dessen Anmeldung gilt: bei freigegebenen Postfächern das eigene."""
    return dict(acc).get("owner") or acc["id"]


def access_token(acc):
    k = cred(acc)
    with _tlock:
        t = _tokens.get(k)
        if t and t[1] > time.time() + 120:
            return t[0]
        ref = secret_get(f"oauth-{k}")
        if not ref:
            raise AuthError(f"Bitte bei {'Google' if acc['auth'] == 'google' else 'Microsoft'} neu anmelden (Einstellungen > Konten).")
        if acc["auth"] == "google":
            from . import gcal
            t, n = gcal.mail_token(ref); _tokens[k] = (t, time.time() + n); return t
        r = ms_call("token", dict(acc).get("smtp_user") or acc["username"], {"client_id": acc["oauth_client"], "grant_type": "refresh_token", "refresh_token": ref, "scope": MS_SCOPE})
        if "access_token" not in r:
            raise AuthError(ms_text(r, "Anmeldung abgelaufen"))
        if r.get("refresh_token"):
            secret_set(f"oauth-{k}", r["refresh_token"])
        _tokens[k] = (r["access_token"], time.time() + int(r.get("expires_in", 3600)))
        return r["access_token"]


def xoauth(acc, user=None):
    return f"user={user or acc['username']}\x01auth=Bearer {access_token(acc)}\x01\x01"


def password(acc):
    p = secret_get(f"pw-{cred(acc)}")
    if not p:
        raise AuthError("Kein Passwort hinterlegt.")
    return p


# --- IMAP ----------------------------------------------------------------
def utf7_dec(s):
    def f(m):
        if not m[1]:
            return "&"
        b = m[1].replace(",", "/")
        return base64.b64decode(b + "=" * (-len(b) % 4)).decode("utf-16-be", "replace")
    return re.sub(r"&([^-]*)-", f, s)


def utf7_enc(s):
    def f(m):
        return "&" + base64.b64encode(m[0].encode("utf-16-be")).decode().rstrip("=").replace("/", ",") + "-"
    return re.sub(r"[^\x20-\x7e]+", f, s.replace("&", "&-"))


def quote(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


ROLES = {"\\sent": "sent", "\\drafts": "drafts", "\\trash": "trash", "\\junk": "junk", "\\archive": "archive", "\\all": "all", "\\flagged": "all", "\\important": "all"}
NAMES = {"sent": ("sent", "sent items", "sent messages", "gesendet", "gesendete objekte", "gesendete elemente", "sent mail"), "drafts": ("drafts", "draft", "entwürfe", "entwurf"),
         "trash": ("trash", "papierkorb", "deleted items", "deleted messages", "gelöschte elemente", "gelöscht", "bin"),
         "junk": ("junk", "spam", "junk-e-mail", "junk e-mail", "junk email", "spamverdacht", "bulk mail"), "archive": ("archive", "archiv", "archives")}
FLAG = {"seen": "\\Seen", "flagged": "\\Flagged", "answered": "\\Answered"}


def tls():
    return ssl.create_default_context()


def imap_connect(acc):
    h, p, sec = acc["imap_host"], int(acc["imap_port"]), acc["imap_sec"]
    if sec == "ssl":
        c = imaplib.IMAP4_SSL(h, p, ssl_context=tls(), timeout=TIMEOUT)
    else:
        c = imaplib.IMAP4(h, p, timeout=TIMEOUT)
        if sec == "starttls":
            c.starttls(tls())
        elif h not in ("localhost", "127.0.0.1", "::1"):
            c.shutdown()
            raise AuthError("Unverschlüsselte Verbindungen sind nur zum eigenen Rechner erlaubt.")
    try:
        if acc["auth"] in ("microsoft", "google"):
            tok = xoauth(acc)
            c.authenticate("XOAUTH2", lambda _: tok.encode())
        else:
            pw = password(acc)
            u = acc["username"]
            try:
                c.login(u if hasattr(c, "_astring") or not re.search(r'[\\"\s]', u) else quote(u), pw)
            except UnicodeEncodeError:
                c.authenticate("PLAIN", lambda _: f"\0{acc['username']}\0{pw}".encode())
    except imaplib.IMAP4.error as e:
        c.shutdown()
        if acc["auth"] == "google":
            raise AuthError(f"Google hat {acc['username']} nicht angenommen. Hast du dich im Browser mit genau diesem Konto angemeldet?")
        raise AuthError(f"Anmeldung abgelehnt: {str(e).strip(chr(39) + 'b')[:200]}")
    c.capability_set = set(" ".join(x.decode() for x in c.capability()[1]).upper().split())
    return c


def ok(res, what="Befehl"):
    if res[0] != "OK":
        raise imaplib.IMAP4.error(f"{what} fehlgeschlagen: {res[1]}")
    return res[1]


def listing(c, pat="*"):
    """Ordnerliste des Servers: [(Pfad, Trenner, Merkmale)]"""
    out = []
    for l in ok(c.list('""', quote(pat) if pat != "*" else pat), "Ordnerliste"):
        if isinstance(l, tuple):
            m = re.match(rb"\((.*?)\) (NIL|\"(?:\\.|[^\"])*\") ", l[0]); path = l[1].decode("utf-8", "replace")
        elif l:
            m = re.match(rb"\((.*?)\) (NIL|\"(?:\\.|[^\"])*\") (.*)$", l)
            path = m[3].decode("utf-8", "replace") if m else ""
            if path.startswith('"'):
                path = re.sub(r"\\(.)", r"\1", path[1:-1])
        else:
            continue
        if m:
            out.append((path, "" if m[2] == b"NIL" else m[2].decode()[1:-1].replace("\\\\", "\\"), m[1].decode().lower().split()))
    return out


usable = lambda fl: "\\noselect" not in fl and "\\nonexistent" not in fl


# --- Freigegebene Postfächer ---------------------------------------------
def namespaces(c):
    """Bereiche für Postfächer anderer: [(Präfix, Trenner)] aus RFC 2342 (eigene, fremde, gemeinsame)"""
    if "NAMESPACE" not in c.capability_set:
        return []
    out, depth, group, strs = [], 0, 0, []
    for t in re.findall(r'\(|\)|NIL|"(?:\\.|[^"\\])*"', b" ".join(x for x in ok(c.namespace(), "Namensräume") if isinstance(x, bytes)).decode("utf-8", "replace")):
        if t == "(":
            depth += 1; strs = [] if depth == 2 else strs
        elif t == ")":
            if depth == 2 and group and len(strs) and strs[0]:
                out.append((strs[0], strs[1] if len(strs) > 1 else strs[0][-1]))
            depth -= 1; group += depth == 0
        elif t == "NIL":
            group += depth == 0; depth == 2 and strs.append("")
        else:
            strs.append(re.sub(r"\\(.)", r"\1", t[1:-1]))
    return out


def shared_roots(c, acc):
    """Postfächer, die der Server als Ordner anderer zeigt: {Adresse: Pfad}"""
    dom = acc["email"].split("@")[-1]; me = {acc["email"].lower(), acc["username"].lower(), acc["email"].split("@")[0].lower()}; out = {}
    for pre, d in namespaces(c):
        for path, _, fl in listing(c, pre + "*"):
            leaf = path[len(pre):].split(d)[0] if d else path[len(pre):]
            if path.startswith(pre) and leaf and utf7_dec(leaf).lower() not in me:
                n = utf7_dec(leaf); out.setdefault(n if "@" in n else f"{n}@{dom}", pre + leaf)
    return out


def shared_find(acc, email, login=""):
    """Zugang zu einem freigegebenen Postfach über das eigene Konto suchen: (Benutzername, Pfad)"""
    if acc["auth"] == "microsoft":  # Microsoft 365: eigenes Zugriffstoken, Name des Postfachs
        return email, ""
    if login:
        return login, ""
    c = imap_connect(acc)
    try:
        roots = shared_roots(c, acc); exchange = b"Microsoft Exchange" in (c.welcome or b"")
    finally:
        try:
            c.logout()
        except Exception:
            pass
    low = {k.lower(): v for k, v in roots.items()}
    if email.lower() in low:
        return acc["username"], low[email.lower()]
    same = [v for k, v in roots.items() if k.split("@")[0].lower() == email.split("@")[0].lower()]
    if len(same) == 1:
        return acc["username"], same[0]
    if exchange:  # Exchange im eigenen Haus: Anmeldename\Postfachalias
        return f"{acc['username']}\\{email.split('@')[0]}", ""
    raise AuthError(f"Der Server zeigt kein für dich freigegebenes Postfach „{email}“." + (" Freigegeben sind: " + ", ".join(sorted(roots)) + "." if roots else " Hat die IT dir das Recht schon gegeben? Falls sie dir einen besonderen Anmeldenamen genannt hat, trage ihn unten ein."))


# --- POP3 ----------------------------------------------------------------
is_pop = lambda a: dict(a).get("proto") == "pop3"
LOCAL = (("Posteingang", "inbox"), ("Entwürfe", "drafts"), ("Gesendet", "sent"), ("Archiv", "archive"), ("Junk", "junk"), ("Papierkorb", "trash"))


def pop_connect(acc):
    h, p, sec = acc["imap_host"], int(acc["imap_port"]), acc["imap_sec"]
    if sec == "ssl":
        c = poplib.POP3_SSL(h, p, context=tls(), timeout=TIMEOUT)
    else:
        c = poplib.POP3(h, p, timeout=TIMEOUT)
        try:
            if sec == "starttls":
                c.stls(tls())
            elif h not in ("localhost", "127.0.0.1", "::1"):
                raise AuthError("Unverschlüsselte Verbindungen sind nur zum eigenen Rechner erlaubt.")
        except poplib.error_proto as e:
            c.close(); raise AuthError("Der Server bietet keine verschlüsselte Verbindung an.") from e
        except BaseException:
            c.close(); raise
    try:
        c.user(acc["username"]); c.pass_(password(acc))
    except poplib.error_proto as e:
        c.close(); t = (e.args[0].decode("utf-8", "replace") if e.args and isinstance(e.args[0], bytes) else str(e)).removeprefix("-ERR").strip()[:200]
        if re.search(r"(?i)in-use|locked|lock busy", t):
            raise TimeoutError("Postfach gerade belegt") from e
        raise AuthError(f"Anmeldung abgelehnt: {t}" if t else "Anmeldung abgelehnt.") from e
    except BaseException:
        c.close(); raise
    return c


class PopSyncer:
    """Holt neue Nachrichten in den lokalen Posteingang. Gelöscht wird auf dem Server nur, was sicher hier liegt und nur, wenn es so eingestellt ist (pop_keep: -1 nie, 0 sofort, sonst nach Tagen)."""
    def __init__(self, store, acc, progress, on_new, stop):
        self.s, self.acc, self.progress, self.on_new, self.stop = store, acc, progress, on_new, stop

    def run(self):
        s, a = self.s, self.acc; i = a["id"]; pop_folders(s, i); box = s.folder_by_role(i, "inbox"); self.progress(f"{a['name']}: Posteingang"); c = pop_connect(a); new = []
        try:
            here = self.listing(c); known = {r["uidl"]: r for r in s.all("SELECT * FROM pop WHERE account_id=?", i)}; first = not s.get(f"pop-{i}")
            todo = sorted(((n, u) for u, n in here.items() if u not in known), reverse=first); cut = time.time() - a["sync_days"] * 86400 if first and a["sync_days"] else 0; old = 0; ids = 0
            for k, (n, u) in enumerate(todo):
                if self.stop.is_set():
                    return new
                self.progress(f"{a['name']}: Posteingang ({k + 1} von {len(todo)})")
                if cut and (old >= 20 or self.before(c, n, cut)):  # beim ersten Mal nur den gewählten Zeitraum; Älteres bleibt unberührt auf dem Server
                    old += 1; s.run("INSERT OR IGNORE INTO pop(account_id,uidl) VALUES(?,?)", i, u); continue
                old = 0; raw = b"\r\n".join(c.retr(n)[1]) + b"\r\n"; mid, _ = s.add_message(box["id"], raw, None, date=int(time.time())); s.run("INSERT OR REPLACE INTO pop(account_id,uidl,loaded) VALUES(?,?,?)", i, u, int(time.time())); ids += 1
                first or new.append(mid)
                if ids % 15 == 0:
                    self.on_new(box["id"])
            ids and self.on_new(box["id"]); s.set(f"pop-{i}", True)
            if a["pop_keep"] >= 0:
                for r in s.all("SELECT * FROM pop WHERE account_id=? AND loaded>0 AND loaded<=?", i, int(time.time()) - a["pop_keep"] * 86400):
                    r["uidl"] in here and c.dele(here[r["uidl"]])
            try:
                c.quit()  # erst jetzt löscht der Server wirklich
            except (poplib.error_proto, OSError):
                pass  # nichts gelöscht, beim nächsten Abruf noch einmal
            if here:
                [s.run("DELETE FROM pop WHERE account_id=? AND uidl=?", i, u) for u, r in known.items() if u not in here and r["loaded"] < time.time() - 60 * 86400]
        finally:
            c.close()
        return new

    def listing(self, c):
        """{Kennung: Nummer}. Ohne UIDL dient ein Fingerabdruck der Kopfzeilen als Kennung."""
        try:
            out = {}
            for l in c.uidl()[1]:
                n, _, u = l.decode("ascii", "replace").partition(" "); out[u.strip()] = int(n)
            return out
        except poplib.error_proto:
            return {"h:" + hashlib.sha256(b"\n".join(c.top(n, 0)[1])).hexdigest(): n for n in range(1, c.stat()[0] + 1)}

    def before(self, c, n, cut):
        from . import mailutil as mu
        try:
            m = mu.parse(b"\r\n".join(c.top(n, 0)[1])); d = mu.hdr(m, "Received").rpartition(";")[2] or mu.hdr(m, "Date"); return mu.parsedate_to_datetime(d.strip()).timestamp() < cut
        except (poplib.error_proto, ValueError, TypeError, OverflowError):
            return False


def pop_folders(store, aid):
    for n, r in LOCAL:
        store.folder_by_role(aid, r) or store.run("INSERT OR IGNORE INTO folders(account_id,path,name,role) VALUES(?,?,?,?)", aid, n, n, r)


class Syncer:
    def __init__(self, store, acc, progress=lambda s: None, on_new=lambda ids: None, stop=None):
        self.s, self.acc, self.progress, self.on_new = store, acc, progress, on_new
        self.stop = stop or threading.Event()
        self.new_inbox = []

    def run(self, inbox_only=False):
        if is_pop(self.acc):
            return PopSyncer(self.s, self.acc, self.progress, self.on_new, self.stop).run()
        self.c = imap_connect(self.acc)
        try:
            self.push()
            if inbox_only and (f := self.s.folder_by_role(self.acc["id"], "inbox")):
                self.folder(f); return self.new_inbox
            self.folders()
            order = {"inbox": 0, "sent": 1, "drafts": 2}
            fs = sorted(self.s.all("SELECT * FROM folders WHERE account_id=? AND selectable=1 AND role!='all'", self.acc["id"]), key=lambda f: order.get(f["role"], 5))
            for f in fs:
                if self.stop.is_set():
                    break
                self.folder(f)
        finally:
            try:
                self.c.logout()
            except Exception:
                pass
        return self.new_inbox

    def folders(self):
        seen, taken, rows, root = set(), set(), [], self.acc["root"]
        others = [r[0] for r in self.s.all("SELECT root FROM accounts WHERE owner=? AND root!=''", self.acc["id"])]; ls = listing(self.c, root + "*" if root else "*")
        if root:  # freigegebenes Postfach als Ordnerbaum im eigenen Konto: der Baum selbst oder sein INBOX ist der Posteingang
            ls = [x for x in ls if x[0] == root or (x[1] and x[0].startswith(root + x[1]))]; box = next((x[0] for x in ls if x[0] == root and usable(x[2])), None) or next((x[0] for x in ls if x[0].upper() == (root + x[1] + "INBOX").upper()), None)
            if not box:
                raise AuthError("Das freigegebene Postfach ist nicht mehr erreichbar. Vielleicht wurde dir das Recht entzogen.")
        for path, delim, fl in ls:
            if any(path == o or (delim and path.startswith(o + delim)) for o in others) or root and path == root != box:
                continue
            name = utf7_dec(path if not root else path[len(root) + len(delim):] or "INBOX")
            role = "inbox" if (path == box if root else path.upper() == "INBOX") else next((ROLES[x] for x in fl if x in ROLES), "")
            rows.append([path, name, delim, role, int(usable(fl))])
            taken.add(role)
        for r in rows:
            leaf = (r[1].split(r[2])[-1] if r[2] else r[1]).lower()
            if not r[3]:
                for role, ns in NAMES.items():
                    if leaf in ns and role not in taken:
                        r[3] = role; taken.add(role)
                        break
        for path, name, delim, role, sel in rows:
            seen.add(path)
            disp = name.replace(delim, "/") if delim else name
            self.s.run("""INSERT INTO folders(account_id,path,name,role,selectable) VALUES(?,?,?,?,?)
              ON CONFLICT(account_id,path) DO UPDATE SET name=excluded.name,role=excluded.role,selectable=excluded.selectable""", self.acc["id"], path, disp, role, sel)
        self.s.set(f"delim-{self.acc['id']}", next((r[2] for r in rows if r[2]), "/"))
        for f in self.s.all("SELECT * FROM folders WHERE account_id=?", self.acc["id"]):
            if f["path"] not in seen:
                if self.s.one("SELECT 1 FROM ops o JOIN messages m ON m.id=o.msg_id WHERE m.folder_id=? OR m.server_folder=?", f["id"], f["id"]):
                    continue
                for m in self.s.all("SELECT id FROM messages WHERE folder_id=?", f["id"]):
                    self.s.drop_message(m["id"])
                self.s.run("DELETE FROM folders WHERE id=?", f["id"])
        for role, name in () if self.acc["owner"] else (("trash", "Trash"), ("sent", "Sent"), ("drafts", "Drafts"), ("archive", "Archive"), ("junk", "Junk")):
            if role not in taken and not self.s.folder_by_role(self.acc["id"], role):
                if self.c.create(quote(name))[0] == "OK":
                    self.c.subscribe(quote(name))
                    self.s.run("INSERT OR IGNORE INTO folders(account_id,path,name,role) VALUES(?,?,?,?)", self.acc["id"], name, name, role)

    def folder(self, f):
        self.progress(f"{self.acc['name']}: {f['name']}")
        if self.c.select(quote(f["path"]), readonly=True)[0] != "OK":
            return
        v = self.c.response("UIDVALIDITY")[1]
        v = int(v[0]) if v and v[0] else 0
        if f["uidvalidity"] is not None and f["uidvalidity"] != v:  # Server hat neu nummeriert
            for m in self.s.all("SELECT id FROM messages WHERE server_folder=?", f["id"]):
                self.s.drop_message(m["id"])
        self.s.run("UPDATE folders SET uidvalidity=? WHERE id=?", v, f["id"])
        uids = lambda r: {int(x) for x in b" ".join(y for y in ok(r, "Suche") if y).split()}
        every = uids(self.c.uid("SEARCH", "ALL"))
        want = every
        if self.acc["sync_days"]:
            d = datetime.now() - timedelta(days=self.acc["sync_days"])
            mon = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[d.month - 1]
            want = uids(self.c.uid("SEARCH", "SINCE", f"{d.day:02d}-{mon}-{d.year}"))
        known = {r["uid"]: r["id"] for r in self.s.all("SELECT uid,id FROM messages WHERE server_folder=? AND uid IS NOT NULL", f["id"])}
        pending = {r[0] for r in self.s.all("SELECT msg_id FROM ops WHERE account_id=?", self.acc["id"])}
        for u, mid in known.items():
            if u not in every and mid not in pending:
                self.s.drop_message(mid)
        have = sorted(set(known) & every)
        for i in range(0, len(have), 400):
            for u, fl, _, _ in self.fetch(have[i:i + 400], "(UID FLAGS)"):
                mid = known.get(u)
                if mid and mid not in pending:
                    if "\\deleted" in fl:
                        self.s.run("UPDATE messages SET deleted=1 WHERE id=?", mid)
                    else:
                        self.s.run("UPDATE messages SET seen=?,flagged=?,answered=? WHERE id=? AND (seen!=? OR flagged!=? OR answered!=?)",
                                   *(x := ["\\seen" in fl, "\\flagged" in fl, "\\answered" in fl]), mid, *x)
        first = not known and f["uidvalidity"] is None
        new = sorted(want - set(known), reverse=True)
        for i in range(0, len(new), 15):
            if self.stop.is_set():
                return
            self.progress(f"{self.acc['name']}: {f['name']} ({min(i + 15, len(new))} von {len(new)})")
            ids = []
            for u, fl, date, raw in self.fetch(new[i:i + 15], "(UID FLAGS INTERNALDATE BODY.PEEK[])"):
                if raw is None or "\\deleted" in fl:
                    continue
                mid, fresh = self.s.add_message(f["id"], raw, u, int("\\seen" in fl), int("\\flagged" in fl), int("\\answered" in fl), date)
                if fresh:
                    ids.append(mid)
                    if f["role"] == "inbox" and not first:
                        self.new_inbox.append(mid)
            if ids:
                self.on_new(f["id"])

    def fetch(self, uids, what):
        r = ok(self.c.uid("FETCH", ",".join(map(str, uids)), what), "Abruf")
        out, i = [], 0
        while i < len(r):
            x = r[i]; i += 1
            if x is None:
                continue
            head, raw = (x[0], x[1]) if isinstance(x, tuple) else (x, None)
            if isinstance(x, tuple) and i < len(r) and isinstance(r[i], bytes):
                head += r[i]; i += 1
            u = re.search(rb"UID (\d+)", head)
            if not u:
                continue
            fl = re.search(rb"FLAGS \((.*?)\)", head)
            t = imaplib.Internaldate2tuple(head)
            out.append((int(u[1]), fl[1].decode().lower().split() if fl else [], int(time.mktime(t)) if t else None, raw))
        return out

    # Lokale Änderungen zum Server bringen
    def push(self):
        for o in self.s.all("SELECT * FROM ops WHERE account_id=? ORDER BY id", self.acc["id"]):
            if self.stop.is_set():
                return
            if not self.s.one("SELECT 1 FROM ops WHERE id=?", o["id"]):
                continue
            try:
                self.do(o)
                self.s.run("DELETE FROM ops WHERE id=?", o["id"])
            except (imaplib.IMAP4.abort, OSError):
                raise
            except imaplib.IMAP4.error as e:
                self.s.run("UPDATE ops SET tries=tries+1,error=? WHERE id=?", str(e)[:300], o["id"])
                if o["tries"] >= 4:  # aufgeben: Nachricht wieder zeigen, wie sie auf dem Server liegt
                    self.s.run("DELETE FROM ops WHERE id=?", o["id"])
                    if o["op"] in ("move", "expunge"):
                        self.s.run("UPDATE messages SET folder_id=COALESCE(server_folder,folder_id),deleted=0 WHERE id=?", o["msg_id"])
                    self.progress(f"Änderung nicht übernommen: {str(e)[:120]}")

    def path(self, fid):
        r = self.s.one("SELECT path FROM folders WHERE id=?", fid)
        if not r:
            raise imaplib.IMAP4.error("Ordner nicht mehr vorhanden")
        return quote(r[0])

    def do(self, o):
        m = self.s.one("SELECT * FROM messages WHERE id=?", o["msg_id"])
        if not m:
            return
        if o["op"] == "append":
            fl = " ".join(FLAG[k] for k in FLAG if m[k])
            dr = self.s.one("SELECT role FROM folders WHERE id=?", m["folder_id"])["role"] == "drafts"
            raw = self.s.raw(m["id"])
            if not raw:
                raise imaplib.IMAP4.error("Nachrichtendatei fehlt")
            raw = re.sub(rb"\r?\n", b"\r\n", raw)
            r = self.c.append(self.path(m["folder_id"]), f"({fl}{' ' if fl and dr else ''}{chr(92) + 'Draft' if dr else ''})", imaplib.Time2Internaldate(m["date"] or time.time()), raw)
            ok(r, "Ablegen")
            self.placed(m, m["folder_id"], "APPENDUID", r)
            k, _, old = (o["arg"] or "").partition(":")
            if k == "then-drop":
                self.s.drop_message(int(old))
            elif k == "then-expunge" and self.s.one("SELECT 1 FROM messages WHERE id=?", int(old)):
                self.s.op(int(old), "expunge")
            return
        if m["uid"] is None or m["server_folder"] is None:
            if self.s.one("SELECT 1 FROM ops WHERE msg_id=? AND op='append'", m["id"]):
                raise imaplib.IMAP4.error("Nachricht ist noch nicht auf dem Server")
            if o["op"] == "expunge":
                self.s.drop_message(m["id"])
            return
        ok(self.c.select(self.path(m["server_folder"])), "Ordner öffnen")
        u = str(m["uid"])
        if o["op"][0] in "+-":
            ok(self.c.uid("STORE", u, o["op"][0] + "FLAGS", f"({FLAG[o['op'][1:]]})"), "Markieren")
        elif o["op"] == "move":
            dst = int(o["arg"])
            if dst == m["server_folder"]:
                return
            if "MOVE" in self.c.capability_set:
                r = self.c.uid("MOVE", u, self.path(dst))
            else:
                r = self.c.uid("COPY", u, self.path(dst))
            if r[0] != "OK" and dst != m["folder_id"]:
                return
            ok(r, "Verschieben")
            code = self.c.response("COPYUID")[1]
            if "MOVE" not in self.c.capability_set:
                self.remove(u)
            self.placed(m, dst, "COPYUID", ("OK", (code or []) + (r[1] or [])))
        elif o["op"] == "expunge":
            self.remove(u)
            self.s.drop_message(m["id"])

    def remove(self, u):
        ok(self.c.uid("STORE", u, "+FLAGS", "(\\Deleted)"), "Löschen")
        if "UIDPLUS" in self.c.capability_set:
            ok(self.c.uid("EXPUNGE", u), "Löschen")
        # Ohne UIDPLUS bleibt nur die Löschmarkierung: ein normales EXPUNGE träfe auch fremd markierte Mails.

    def placed(self, m, fid, key, res):
        blob = b" ".join(x for x in res[1] if isinstance(x, bytes))
        uid = None
        g = re.search(rb"APPENDUID \d+ (\d+)", blob) if key == "APPENDUID" else re.search(rb"(?:COPYUID )?\d+ [\d:,]+ (\d+)", blob)
        if g:
            uid = int(g[1])
        elif m["msgid"] and self.c.select(self.path(fid), readonly=True)[0] == "OK":
            r = self.c.uid("SEARCH", "HEADER", "Message-ID", quote(m["msgid"]))
            hits = b" ".join(x for x in (r[1] or []) if x).split()
            uid = int(hits[-1]) if hits else None
        if uid is not None:
            for d in self.s.all("SELECT id FROM messages WHERE server_folder=? AND uid=? AND id!=?", fid, uid, m["id"]):
                self.s.drop_message(d["id"])
        self.s.run("UPDATE messages SET uid=?,server_folder=? WHERE id=?", uid, fid if uid is not None else None, m["id"])


class Idler(threading.Thread):
    """Hält eine Verbindung zum Posteingang offen; der Server meldet Neues sofort (IMAP IDLE, RFC 2177)."""
    RENEW, WAITS = 540, (10, 30, 60, 120, 300)

    def __init__(self, acc, wake):
        super().__init__(daemon=True); self.acc, self.wake, self.off, self.c, self.state = acc, wake, threading.Event(), None, "wird verbunden"

    def end(self):
        self.off.set(); c = self.c
        try:
            c and c.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def run(self):
        fails = 0; lost = False
        while not self.off.is_set():
            try:
                self.c = imap_connect(self.acc)
                if "IDLE" not in self.c.capability_set:
                    self.state = "Server kann das nicht"; self.c.logout(); return
                ok(self.c.select(quote(dict(self.acc).get("inbox") or "INBOX"), readonly=True), "Posteingang öffnen")
                if lost:  # in der Zwischenzeit kann etwas angekommen sein
                    self.wake()
                self.state = "aktiv"; began = time.monotonic(); self.watch()
            except Exception as e:
                if self.off.is_set():
                    break
                fails = 0 if self.state == "aktiv" and time.monotonic() - began > 120 else fails + 1; self.state = "unterbrochen: " + (friendly(e) if not type(e) is ConnectionError else str(e))[:120]
            finally:
                try:
                    self.c and self.c.shutdown()
                except Exception:
                    pass
            lost = True; self.off.wait(300 if self.state.startswith("unterbrochen: Anmeldung") else self.WAITS[min(max(0, fails - 1), len(self.WAITS) - 1)])

    def watch(self):
        """Liest direkt vom Socket: Zeitüberschreitungen sind hier normal und dürfen die Verbindung nicht unbrauchbar machen."""
        s, buf, n = self.c.sock, b"", 0; s.settimeout(min(60, self.RENEW))

        def line(end):
            nonlocal buf
            while b"\r\n" not in buf:
                if time.time() > end:
                    return None
                seen = time.time()
                try:
                    d = s.recv(8192)
                except (socket.timeout, TimeoutError):
                    if time.time() - seen > 180:  # Rechner hat geschlafen
                        raise ConnectionError("Verbindung nach dem Ruhezustand erneuern")
                    continue
                if not d:
                    raise ConnectionError("Der Server hat die Verbindung geschlossen.")
                buf += d
                if len(buf) > 1_000_000:
                    raise ConnectionError("Unerwartete Antwort")
            l, _, buf = buf.partition(b"\r\n"); return l
        while not self.off.is_set():
            n += 1; tag = b"ZP%d" % n; s.sendall(tag + b" IDLE\r\n"); end = time.time() + self.RENEW; ready = False
            while (l := line(end)) is not None:
                if l.startswith(b"+"):
                    ready = True
                elif l.startswith(tag):
                    raise ConnectionError("Der Server hat das Warten abgelehnt.")
                elif l.upper().startswith(b"* BYE"):
                    raise ConnectionError("Der Server hat die Verbindung beendet.")
                elif re.match(rb"(?i)\* \d+ (EXISTS|EXPUNGE|FETCH)", l):
                    self.wake()
            if not ready:
                raise ConnectionError("Keine Antwort vom Server")
            s.sendall(b"DONE\r\n"); end = time.time() + 60
            while (l := line(end)) is not None and not l.startswith(tag):
                if re.match(rb"(?i)\* \d+ (EXISTS|EXPUNGE|FETCH)", l):
                    self.wake()
            if l is None:
                raise ConnectionError("Keine Antwort vom Server")


def folder_command(store, acc, cmd, *paths):
    """create / rename / delete auf dem Server ausführen (Pfade in Anzeigeform mit / als Trenner)."""
    if acc["kind"] == "local" or is_pop(acc):
        return
    c = imap_connect(acc)
    try:
        ok(getattr(c, cmd)(*[quote(p) for p in paths]), "Ordner ändern")
        if cmd == "create":
            c.subscribe(quote(paths[0]))
    finally:
        try:
            c.logout()
        except Exception:
            pass


# --- SMTP ----------------------------------------------------------------
HELO = "[127.0.0.1]"  # sonst fragt Python den Rechnernamen ab: dauert auf dem Mac viele Sekunden und verrät ihn dem Server


def smtp_connect(acc):
    h, p, sec = acc["smtp_host"], int(acc["smtp_port"]), acc["smtp_sec"]
    if sec == "ssl":
        s = smtplib.SMTP_SSL(h, p, HELO, timeout=TIMEOUT, context=tls())
    else:
        s = smtplib.SMTP(h, p, HELO, timeout=TIMEOUT)
        if sec == "starttls":
            s.starttls(context=tls())
        elif h not in ("localhost", "127.0.0.1", "::1"):
            s.close()
            raise AuthError("Unverschlüsselte Verbindungen sind nur zum eigenen Rechner erlaubt.")
    s.ehlo()
    if s.has_extn("auth"):
        try:
            me = dict(acc).get("smtp_user") or acc["username"]
            if acc["auth"] in ("microsoft", "google"):
                tok = xoauth(acc, me)
                s.auth("XOAUTH2", lambda ch=None: tok if ch is None else "", initial_response_ok=True)
            else:
                s.login(me, password(acc))
        except smtplib.SMTPAuthenticationError as e:
            s.close()
            raise AuthError(f"Anmeldung am Postausgang abgelehnt ({e.smtp_code})." + (" Für dieses Postfach ist das Senden über SMTP abgeschaltet. Das kann nur die IT einschalten („Authentifiziertes SMTP“)." if b"SmtpClientAuth" in (e.smtp_error or b"") else ""))
    elif sec != "none":
        s.close()
        raise AuthError("Der Postausgangsserver bietet keine Anmeldung an.")
    return s


def send_raw(acc, sender, rcpts, raw, dsn=False):
    s = smtp_connect(acc)
    try:
        intl = any(ord(ch) > 127 for ch in sender + "".join(rcpts))
        refused = s.sendmail(sender, rcpts, strip_bcc(raw), mail_options=["SMTPUTF8"] if intl and s.has_extn("smtputf8") else [], rcpt_options=["NOTIFY=SUCCESS,FAILURE"] if dsn and s.has_extn("dsn") else [])
    finally:
        try:
            s.quit()
        except Exception:
            pass
    return refused


def friendly(e):
    if isinstance(e, AuthError):
        return str(e)
    if isinstance(e, ssl.SSLCertVerificationError):
        return "Das Zertifikat des Servers ist ungültig. Die Verbindung wurde aus Sicherheitsgründen abgebrochen."
    if isinstance(e, socket.gaierror):
        return "Server nicht gefunden. Ist die Adresse richtig und besteht eine Internetverbindung?"
    if isinstance(e, (TimeoutError, ConnectionError)):
        return "Der Server antwortet nicht."
    if isinstance(e, poplib.error_proto):
        return "Der POP3-Server meldet einen Fehler: " + (e.args[0].decode("utf-8", "replace") if e.args and isinstance(e.args[0], bytes) else str(e))[:200]
    if isinstance(e, smtplib.SMTPResponseException) and re.search(r"(?i)SendAsDenied|permissions? to send as|5\.7\.60", str(e.smtp_error)):
        return "Der Server erlaubt dir nicht, unter dieser Adresse zu senden. Für ein freigegebenes Postfach brauchst du dort das Recht „Senden als“."
    if isinstance(e, smtplib.SMTPRecipientsRefused):
        return "Empfänger abgelehnt: " + ", ".join(e.recipients)
    return f"{type(e).__name__}: {str(e)[:250]}"
