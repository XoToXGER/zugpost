"""Zwei-Wege-Abgleich mit Google Kalender (Calendar API v3).

Grundsätze:
* Lokale Änderungen stehen zuerst in der Datenbank (events.dirty, gdeleted) und überstehen Abstürze und Offline-Zeiten.
* Es werden nur Felder gesendet, die hier geändert wurden, abgesichert über ETags.
* Ändern beide Seiten dasselbe Feld, gewinnt niemand stillschweigend: gconflicts hält die eigene Fassung fest.
* Serien werden immer als Ganzes (Serie + Ausnahmen) neu geladen, damit nie halbe Zustände entstehen.
"""
import base64, hashlib, html, json, re, secrets, threading, time, urllib.error, urllib.parse, urllib.request, uuid
from datetime import date, datetime, timedelta, timezone
from . import ical, net

BASE = "https://www.googleapis.com/calendar/v3"
AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
REVOKE = "https://oauth2.googleapis.com/revoke"
SCOPES = ["https://www.googleapis.com/auth/calendar.events", "https://www.googleapis.com/auth/calendar.calendarlist.readonly"]
MAIL = "https://mail.google.com/"
CONTENT = ("summary", "location", "description", "start", "end", "allday", "tz", "rrule", "exdates", "recurrence_id", "reminder", "status", "private", "category", "attendees")


class GAuthError(Exception):
    """Anmeldung nötig."""


class GError(Exception):
    def __init__(self, status, reason="", message=""):
        super().__init__(message or reason or f"HTTP {status}"); self.status, self.reason, self.message = status, reason, message

    @property
    def temporary(self):
        return self.status >= 500 or self.status in (408, 429) or self.reason in ("rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded", "backendError")


# --- Datenbank -------------------------------------------------------------
def migrate(s):
    have = lambda t: {r[1] for r in s.all(f"PRAGMA table_info({t})")}
    for t, cols in (("calendars", dict(gacc="TEXT DEFAULT ''", remote="TEXT DEFAULT ''", access="TEXT DEFAULT ''", synctoken="TEXT DEFAULT ''", defrem="INT DEFAULT -1", synced="INT DEFAULT 0")),
                    ("events", dict(gid="TEXT DEFAULT ''", etag="TEXT DEFAULT ''", raw="TEXT DEFAULT ''", dirty="INT DEFAULT 0", rev="INT DEFAULT 0", notify="INT DEFAULT 0"))):
        h = have(t)
        for k, d in cols.items():
            if k not in h:
                s.run(f"ALTER TABLE {t} ADD COLUMN {k} {d}")
    s.db.executescript("""CREATE TABLE IF NOT EXISTS gdeleted(id INTEGER PRIMARY KEY, calendar_id INT, gid TEXT, etag TEXT, uid TEXT, summary TEXT, exception INT DEFAULT 0, notify INT DEFAULT 0);
      CREATE TABLE IF NOT EXISTS gconflicts(id INTEGER PRIMARY KEY, calendar_id INT, gid TEXT, uid TEXT, mine TEXT, keys TEXT DEFAULT '[]', reason TEXT, created INT);
      CREATE TABLE IF NOT EXISTS gstale(calendar_id INT, uid TEXT, PRIMARY KEY(calendar_id,uid)); CREATE INDEX IF NOT EXISTS e_gid ON events(calendar_id,gid);""")


def is_google(s, cal):
    r = s.one("SELECT kind FROM calendars WHERE id=?", cal)
    return bool(r and r[0] == "google")


def service(s, cal):
    """Anbieter eines abgeglichenen Kalenders, sonst leer"""
    r = s.one("SELECT gacc FROM calendars WHERE id=? AND kind='google'", cal)
    return "" if not r else "Outlook" if r[0].endswith("(Outlook)") else "Google"


def touch(s, eid, notify=False):
    """Nach jeder lokalen Änderung aufrufen."""
    s.run("UPDATE events SET dirty=1,rev=rev+1,notify=MAX(notify,?) WHERE id=? AND calendar_id IN (SELECT id FROM calendars WHERE kind='google')", int(notify), eid)


def remove(s, eid, notify=False):
    """Termin lokal entfernen und, wenn Google ihn kennt oder kennen könnte, dort zum Löschen vormerken."""
    e = s.one("SELECT * FROM events WHERE id=?", eid)
    if not e:
        return
    own = not s.db.in_transaction
    if own:
        s.db.execute("BEGIN IMMEDIATE")
    try:
        if e["gid"] and is_google(s, e["calendar_id"]):
            s.insert("gdeleted", calendar_id=e["calendar_id"], gid=e["gid"], etag=e["etag"], uid=e["uid"], summary=e["summary"], exception=int(bool(e["recurrence_id"])), notify=int(notify))
        s.run("DELETE FROM events WHERE id=?", eid)
        own and s.db.execute("COMMIT")
    except BaseException:
        own and s.db.execute("ROLLBACK")
        raise


def pending(s):
    return s.one("SELECT (SELECT COUNT(*) FROM events WHERE dirty=1)+(SELECT COUNT(*) FROM gdeleted)")[0]


# --- Umwandlung ------------------------------------------------------------
def _when(x, caltz):
    if x.get("date"):
        return x["date"], "", 1
    d = datetime.fromisoformat(x["dateTime"].replace("Z", "+00:00")); tz = x.get("timeZone") or caltz or ical.local_tz_name()
    try:
        ical.ZoneInfo(tz)
    except Exception:
        tz = ical.local_tz_name()
    if d.tzinfo:
        d = d.astimezone(ical.zone(tz)).replace(tzinfo=None)
    return d.replace(microsecond=0).isoformat(), tz, 0


def rid_of(orig, caltz):
    v, tz, ad = _when(orig, caltz)
    return v if ad else datetime.fromisoformat(v).replace(tzinfo=ical.zone(tz)).astimezone(timezone.utc).isoformat()


def wall(rid, e):
    """Kennung eines Vorkommens (UTC oder Datum) als Schlüssel in der Zeitzone der Serie."""
    return rid[:10] if e["allday"] else datetime.fromisoformat(rid).astimezone(ical.zone(e["tz"])).replace(tzinfo=None).isoformat()


def plain(t):
    if not re.search(r"<(br|p|a|b|i|u|ul|ol|li|div|span|html)\b", t or "", re.I):
        return t or ""
    t = re.sub(r"(?i)<li[^>]*>", "\n- ", re.sub(r"(?i)<br\s*/?>|</p>|</div>|</ul>|</ol>", "\n", t))
    return html.unescape(re.sub(r"<[^>]+>", "", t)).strip()


def to_local(r, caltz="", defrem=-1):
    st, tz, ad = _when(r["start"], caltz); en, tz2, _ = _when(r["end"], caltz)
    if not ad and tz2 != tz:
        en = datetime.fromisoformat(en).replace(tzinfo=ical.zone(tz2)).astimezone(ical.zone(tz)).replace(tzinfo=None).isoformat()
    ext = (r.get("extendedProperties") or {}).get("private") or {}; rem = r.get("reminders") or {}
    pop = [int(o["minutes"]) for o in rem.get("overrides", []) if o.get("method") == "popup"]
    status = "free" if r.get("transparency") == "transparent" else "tentative" if r.get("status") == "tentative" else "away" if r.get("eventType") == "outOfOffice" else ext.get("zugpostStatus", "busy")
    rr, ex = "", []
    for l in r.get("recurrence") or []:
        p = ical.prop(l)
        if p and p[0] == "RRULE" and not rr:
            rr = p[2].strip()
        elif p and p[0] == "EXDATE":
            for v in p[2].split(","):
                x, xz, xa = ical._dt(v, p[1])
                if not xa and tz and not (ad):
                    x = datetime.fromisoformat(x).replace(tzinfo=ical.zone(xz)).astimezone(ical.zone(tz)).replace(tzinfo=None).isoformat()
                ex.append(x)
    at = [{"email": a.get("email", ""), "name": a.get("displayName", ""), "opt": bool(a.get("optional")), "self": bool(a.get("self")),
           "partstat": {"accepted": "ACCEPTED", "declined": "DECLINED", "tentative": "TENTATIVE"}.get(a.get("responseStatus"), "NEEDS-ACTION")} for a in r.get("attendees") or []]
    me = next((a for a in at if a["self"]), None)
    return dict(uid=r.get("iCalUID") or r["id"], summary=r.get("summary", ""), location=r.get("location", ""), description=plain(r.get("description", "")), start=st, end=en, allday=ad, tz=tz, rrule=rr, exdates=sorted(ex),
                recurrence_id=rid_of(r["originalStartTime"], caltz) if r.get("recurringEventId") and r.get("originalStartTime") else "", reminder=defrem if rem.get("useDefault", True) else (min(pop) if pop else -1),
                status=status, private=int(r.get("visibility") in ("private", "confidential")), category=ext.get("zugpostKategorie", ""), organizer=(r.get("organizer") or {}).get("email", "") if at else "", attendees=at,
                partstat=me["partstat"] if me else "", sequence=int(r.get("sequence") or 0))


def _j(v):
    return json.loads(v or "[]") if isinstance(v, str) else (v or [])


def to_body(e):
    """Lokaler Termin -> Google-Felder. Jeder Schlüssel wird einzeln verglichen."""
    def t(v):
        return {"date": v[:10], "dateTime": None, "timeZone": None} if e["allday"] else {"date": None, "dateTime": v[:19], "timeZone": e["tz"] or ical.local_tz_name()}
    end = e["end"]
    if e["allday"] and end[:10] <= e["start"][:10]:
        end = (date.fromisoformat(e["start"][:10]) + timedelta(days=1)).isoformat()
    b = {"summary": e["summary"] or "", "location": e["location"] or "", "description": e["description"] or "", "when": {"start": t(e["start"]), "end": t(end)}, "transparency": "transparent" if e["status"] == "free" else "opaque",
         "status": "tentative" if e["status"] == "tentative" else "confirmed", "visibility": "private" if e["private"] else "default", "zstatus": e["status"] if e["status"] in ("away", "elsewhere") else "", "zcat": e["category"] or "", "reminder": min(int(e["reminder"] if e["reminder"] is not None else -1), 40320),
         "attendees": sorted(([a["email"].lower(), a.get("name") or "", bool(a.get("opt")), a.get("partstat") or "NEEDS-ACTION"] for a in _j(e["attendees"])), key=str)}
    if not e["recurrence_id"]:
        b["rrule"] = e["rrule"] or ""
    return b


def diff(a, b):
    return {k for k in a if a.get(k) != b.get(k)}


def patch_of(keys, b, raw, e, new=False):
    """Google-Anfrage nur aus den genannten Schlüsseln."""
    p = {k: b[k] for k in keys if k in ("summary", "location", "description", "transparency", "status", "visibility")}
    if "when" in keys:
        p["start"], p["end"] = ({k: {x: y for x, y in b["when"][k].items() if y is not None or not new} for k in ("start", "end")}).values()
    if "reminder" in keys:
        p["reminders"] = {"useDefault": False, "overrides": [{"method": "popup", "minutes": b["reminder"]}] if b["reminder"] >= 0 else []}
        if not new and b["reminder"] >= 0:  # E-Mail-Erinnerungen von Google behalten
            p["reminders"]["overrides"] += [o for o in (raw.get("reminders") or {}).get("overrides", []) if o.get("method") == "email"][:4]
    if keys & {"zstatus", "zcat"}:
        p["extendedProperties"] = {"private": {n: b[k] or None for k, n in (("zstatus", "zugpostStatus"), ("zcat", "zugpostKategorie")) if k in keys and (b[k] or not new)}}
    if "attendees" in keys:
        old = {a.get("email", "").lower(): a for a in raw.get("attendees") or []}; R = {"ACCEPTED": "accepted", "DECLINED": "declined", "TENTATIVE": "tentative"}; p["attendees"] = []
        for m, n, opt, ps in b["attendees"]:
            a = {k: v for k, v in old.get(m, {}).items()}; a.update(email=m, optional=opt, responseStatus=R.get(ps, "needsAction"))
            if n:
                a["displayName"] = n
            p["attendees"].append(a)
    if "rrule" in keys:
        keep = [l for l in raw.get("recurrence") or [] if not l.upper().startswith(("RRULE", "EXDATE"))] if b["rrule"] else []
        ex = [l for l in raw.get("recurrence") or [] if l.upper().startswith("EXDATE")] if b["rrule"] and "when" not in keys else []
        p["recurrence"] = (["RRULE:" + b["rrule"]] + keep + ex) if b["rrule"] else None
        if new:
            if not b["rrule"]:
                p.pop("recurrence")
            else:
                p["recurrence"] += ["EXDATE" + ical._f({**e, "x": x}, "x") for x in _j(e["exdates"])]
    return p


# --- Verbindung ------------------------------------------------------------
_tok, _lock = {}, threading.Lock()


def request(method, url, body=None, headers=None, form=None, timeout=40):
    h = dict(headers or {}); h["User-Agent"] = "Zugpost"; data = None
    if body is not None:
        data = json.dumps(body).encode(); h["Content-Type"] = "application/json; charset=utf-8"
    elif form is not None:
        data = urllib.parse.urlencode(form).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, h, method=method), timeout=timeout) as f:
            raw = f.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read()); x = j.get("error")
            if isinstance(x, dict):
                raise GError(e.code, (x.get("errors") or [{}])[0].get("reason", ""), x.get("message", "")) from None
            raise GError(e.code, str(x or ""), str(j.get("error_description", ""))) from None
        except ValueError:
            raise GError(e.code) from None


def creds(acc):
    v = net.secret_get(f"google-{acc}")
    if not v:
        raise GAuthError("Bitte bei Google neu anmelden (Kalender > … > Google-Kalender).")
    return json.loads(v)


def access(acc, fresh=False):
    with _lock:
        t = _tok.get(acc)
        if t and not fresh and t[1] > time.time() + 120:
            return t[0]
        c = creds(acc)
        try:
            r = request("POST", TOKEN, form=dict(client_id=c["client_id"], client_secret=c["client_secret"], refresh_token=c["refresh_token"], grant_type="refresh_token"))
        except GError as e:
            if e.reason in ("invalid_grant", "unauthorized_client", "invalid_client", "deleted_client"):
                raise GAuthError("Die Google-Anmeldung ist abgelaufen. Bitte neu verbinden; deine Änderungen bleiben gespeichert.") from None
            raise
        _tok[acc] = (r["access_token"], time.time() + int(r.get("expires_in", 3600)))
        return r["access_token"]


class Login:
    """Anmeldung im Browser mit PKCE und lokaler Rückleitung."""
    def __init__(self, client_id, client_secret, hint="", mail=False, cal=True):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        self.id, self.secret, self.state, self.verifier, self.result, self.cancelled, self.mail = client_id, client_secret, secrets.token_urlsafe(24), secrets.token_urlsafe(64), None, False, mail; me = self

        class H(BaseHTTPRequestHandler):
            def do_GET(h):
                q = urllib.parse.parse_qs(urllib.parse.urlparse(h.path).query); good = secrets.compare_digest((q.get("state") or [""])[0], me.state)
                if good and ("code" in q or "error" in q):
                    me.result = ("code", q["code"][0]) if "code" in q else ("error", q["error"][0])
                t = "Fertig. Du kannst dieses Fenster schließen und zu Zugpost zurückkehren." if good and "code" in q else "Die Anmeldung wurde nicht abgeschlossen."
                h.send_response(200 if good else 400); h.send_header("Content-Type", "text/html; charset=utf-8"); h.end_headers(); h.wfile.write(f"<meta charset=utf-8><title>Zugpost</title><p style='font:18px sans-serif;margin:3em'>{t}</p>".encode())

            def log_message(h, *a):
                pass
        self.srv = HTTPServer(("127.0.0.1", 0), H); self.srv.timeout = 1; self.redirect = f"http://127.0.0.1:{self.srv.server_port}"
        ch = base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest()).decode().rstrip("=")
        self.url = AUTH + "?" + urllib.parse.urlencode({"client_id": client_id, "redirect_uri": self.redirect, "response_type": "code", "scope": " ".join(SCOPES * cal + [MAIL] * mail), "code_challenge": ch, "code_challenge_method": "S256", "state": self.state, "access_type": "offline", "prompt": "consent", **({"login_hint": hint} if hint else {})})

    def wait(self, seconds=600):
        end = time.time() + seconds
        try:
            while not self.result and time.time() < end and not self.cancelled:
                self.srv.handle_request()
        finally:
            self.srv.server_close()
        if not self.result:
            raise GAuthError("Die Anmeldung wurde nicht abgeschlossen.")
        if self.result[0] == "error":
            raise GAuthError("Google hat den Zugriff nicht erteilt." if self.result[1] == "access_denied" else f"Google meldet: {self.result[1]}")
        try:
            r = request("POST", TOKEN, form=dict(client_id=self.id, client_secret=self.secret, code=self.result[1], code_verifier=self.verifier, grant_type="authorization_code", redirect_uri=self.redirect))
        except GError as e:
            raise GAuthError(f"Die Anmeldung ist fehlgeschlagen: {e.message or e.reason}") from None
        have = r.get("scope", "").split(); r["calendar"] = all(x in have for x in SCOPES)
        if self.mail and MAIL not in have:
            raise GAuthError("Der Zugriff auf Gmail fehlt. Bitte noch einmal anmelden und bei Google das Häkchen für E-Mail setzen.")
        if not self.mail and not r["calendar"]:
            raise GAuthError("Es fehlt eine Berechtigung. Bitte noch einmal verbinden und bei Google beide Häkchen für den Kalender setzen.")
        if not r.get("refresh_token"):
            raise GAuthError("Google hat keine dauerhafte Anmeldung geliefert. Bitte noch einmal verbinden.")
        return r


def read_client(path):
    try:
        j = json.load(open(path, encoding="utf-8")); c = j.get("installed")
        if not c:
            raise GAuthError("Diese Datei gehört zu einem anderen Anwendungstyp. Bitte bei Google „Desktop-App“ wählen.")
        return c["client_id"], c["client_secret"]
    except (ValueError, KeyError, OSError, AttributeError):
        raise GAuthError("Das ist keine Client-Datei von Google (client_secret_….json).") from None


def connect(s, client_id, client_secret, tokens):
    """Nach der Anmeldung: Konto anlegen oder erneuern. Liefert die Konto-Kennung (Adresse)."""
    r = request("GET", BASE + "/users/me/calendarList?minAccessRole=freeBusyReader", headers={"Authorization": "Bearer " + tokens["access_token"]}); prim = next((c for c in r.get("items", []) if c.get("primary")), None)
    acc = prim["id"] if prim else (r["items"][0]["id"] if r.get("items") else "google"); _tok.pop(acc, None)
    ok = net.secret_set(f"google-{acc}", json.dumps(dict(client_id=client_id, client_secret=client_secret, refresh_token=tokens["refresh_token"])))
    s.set("google_accounts", sorted(set(s.get("google_accounts", [])) | {acc})); return acc, ok


def client(s):
    """Schon hinterlegte Zugangsdatei von Google: (ID, Geheimnis) oder None"""
    for k in ["google-client"] + [f"google-{a}" for a in s.get("google_accounts", [])] + [f"oauth-{r[0]}" for r in s.all("SELECT id FROM accounts WHERE auth='google'")]:
        try:
            c = json.loads(net.secret_get(k) or ""); return c["client_id"], c["client_secret"]
        except (ValueError, KeyError, TypeError):
            pass


def save_client(cid, sec):
    return net.secret_set("google-client", json.dumps(dict(client_id=cid, client_secret=sec)))


def mail_token(ref):
    """Zugang für IMAP und SMTP aus der gespeicherten Anmeldung: (Token, Sekunden)"""
    c = json.loads(ref)
    try:
        r = request("POST", TOKEN, form=dict(client_id=c["client_id"], client_secret=c["client_secret"], refresh_token=c["refresh_token"], grant_type="refresh_token"))
    except GError as e:
        if e.reason in ("invalid_grant", "unauthorized_client", "invalid_client", "deleted_client"):
            raise net.AuthError("Die Google-Anmeldung ist abgelaufen. Bitte neu anmelden: Einstellungen > Konten > Konto bearbeiten > Neu anmelden.") from None
        raise
    return r["access_token"], int(r.get("expires_in", 3600))


def forget(s, acc):
    """Kalender eines Kontos hier entfernen; beim Anbieter bleibt alles"""
    for c in s.all("SELECT id FROM calendars WHERE gacc=?", acc):
        for t in ("events", "gdeleted", "gconflicts", "gstale"):
            s.run(f"DELETE FROM {t} WHERE calendar_id=?", c[0])
        s.run("DELETE FROM calendars WHERE id=?", c[0])
    _tok.pop(acc, None); note(s, acc, "")


def note(s, acc, text):
    """Störung je Konto merken; „auth“ heißt: neu anmelden"""
    d = {k: v for k, v in s.get("cal_errors", {}).items() if k != acc}
    if text:
        d[acc] = text
    s.set("cal_errors", d); s.set("google_error", "auth" if "auth" in d.values() else "; ".join(d.values())[:500])


def disconnect(s, acc):
    try:
        if s.one("SELECT 1 FROM accounts WHERE auth='google' AND lower(username)=lower(?)", acc):
            raise LookupError  # der Widerruf würde auch die E-Mail abmelden
        request("POST", REVOKE, form={"token": creds(acc)["refresh_token"]}, timeout=10)
    except Exception:
        pass
    forget(s, acc); net.secret_del(f"google-{acc}"); s.set("google_accounts", [a for a in s.get("google_accounts", []) if a != acc])


# --- Abgleich --------------------------------------------------------------
class Sync:
    NAME = "Google"  # msgraph.py nutzt dieselbe Logik für Outlook

    def __init__(self, store, acc, stop=None, sleep=time.sleep):
        self.me = acc; self.s, self.acc, self.stop, self.sleep, self.changed, self.errors = store, acc, stop or threading.Event(), sleep, False, []

    def token(self, fresh):
        return access(self.acc, fresh)

    def send(self, method, url, body, headers):
        """Anfrage mit Anmeldung; bei Störungen mehrere Versuche"""
        fresh = False
        for n in range(5):
            h = {**headers, "Authorization": "Bearer " + self.token(fresh)}; fresh = False
            try:
                return request(method, url, body, h)
            except GError as e:
                if e.status == 401 and n < 2:
                    fresh = True; continue
                if e.status == 401:
                    raise GAuthError(f"{self.NAME} lehnt die Anmeldung ab. Bitte neu verbinden.") from None
                if not e.temporary or n == 4 or self.stop.is_set():
                    raise
                self.sleep(min(30, 2 ** n + secrets.randbelow(1000) / 1000))

    def call(self, method, path, q=None, body=None, etag=None):
        return self.send(method, BASE + path + ("?" + urllib.parse.urlencode({k: v for k, v in q.items() if v is not None}) if q else ""), body, {"If-Match": etag} if etag else {})

    def pages(self, path, **q):
        out, tok = [], None
        while True:
            r = self.call("GET", path, {**q, "pageToken": tok}); out += r.get("items", []); tok = r.get("nextPageToken")
            if not tok:
                return out, r

    def ev(self, cal, gid=""):
        return f"/calendars/{urllib.parse.quote(cal['remote'], safe='')}/events" + (f"/{urllib.parse.quote(gid, safe='')}" if gid else "")

    def run(self):
        self.calendars()
        for c in self.s.all("SELECT * FROM calendars WHERE gacc=? AND kind='google' ORDER BY id", self.acc):
            if self.stop.is_set():
                break
            try:
                if c["access"] in ("owner", "writer"):
                    self.push(c)
                self.pull(c); self.s.run("UPDATE calendars SET synced=?,error='' WHERE id=?", int(time.time()), c["id"])
            except GError as e:
                self.s.run("UPDATE calendars SET error=? WHERE id=?", f"{e.message or e}"[:300], c["id"]); self.errors.append(f"{c['name']}: {e.message or e}")
        return self

    def calendars(self):
        items, _ = self.pages("/users/me/calendarList", minAccessRole="reader", maxResults=250); seen = set()
        for i in items:
            seen.add(i["id"]); old = self.s.one("SELECT * FROM calendars WHERE gacc=? AND remote=?", self.acc, i["id"]); pop = [int(o["minutes"]) for o in i.get("defaultReminders", []) if o.get("method") == "popup"]
            kw = dict(name=i.get("summaryOverride") or i.get("summary") or i["id"], access=i.get("accessRole", "reader"), defrem=min(pop) if pop else -1, url=i.get("timeZone", ""))
            if old:
                if any(old[k] != v for k, v in kw.items()):
                    self.s.update("calendars", old["id"], **kw); self.changed = True
            else:
                cid = self.s.insert("calendars", kind="google", gacc=self.acc, remote=i["id"], color=i.get("backgroundColor", "#2f6f8f"), visible=int(bool(i.get("selected") or i.get("primary"))), **kw); self.changed = True
                if i.get("primary") and not self.s.get("default_calendar"):
                    self.s.set("default_calendar", cid)
        for c in self.s.all("SELECT * FROM calendars WHERE gacc=?", self.acc):
            if c["remote"] not in seen:
                for e in self.s.all("SELECT * FROM events WHERE calendar_id=? AND dirty=1", c["id"]):
                    self.conflict(c, e, set(), f"Der Kalender ist bei {self.NAME} nicht mehr vorhanden.")
                for t in ("events", "gdeleted", "gstale"):
                    self.s.run(f"DELETE FROM {t} WHERE calendar_id=?", c["id"])
                self.s.run("DELETE FROM calendars WHERE id=?", c["id"]); self.changed = True

    # Senden
    def push(self, cal):
        fam = set()
        for d in self.s.all("SELECT * FROM gdeleted WHERE calendar_id=? ORDER BY exception DESC,id", cal["id"]):
            try:
                self.call("DELETE", self.ev(cal, d["gid"]), {"sendUpdates": "all" if d["notify"] else "none"}, etag=d["etag"] or None)
            except GError as e:
                if e.status == 412:  # inzwischen geändert: nicht löschen, sondern zeigen
                    self.errors.append(f"„{d['summary']}“ wurde bei {self.NAME} inzwischen geändert und deshalb nicht gelöscht.")
                elif e.temporary:
                    raise
                elif e.status not in (404, 410):
                    self.errors.append(f"„{d['summary']}“ konnte nicht gelöscht werden: {e.message}")
            self.s.run("DELETE FROM gdeleted WHERE id=?", d["id"]); fam.add(d["uid"]); self.changed = True
        for e in self.s.all("SELECT * FROM events WHERE calendar_id=? AND dirty=1 ORDER BY recurrence_id!='',id", cal["id"]):
            if self.stop.is_set():
                return
            e = self.s.one("SELECT * FROM events WHERE id=? AND dirty=1", e["id"])
            if not e:
                continue
            try:
                self.push_one(cal, e)
            except GError as x:
                if x.temporary:
                    raise
                self.conflict(cal, e, set(), f"{self.NAME} hat die Änderung abgelehnt: {x.message or x.reason or x.status}"); self.drop_dirty(cal, e)
            if e["rrule"] or e["recurrence_id"] or (e["raw"] and "recurrence" in e["raw"]):
                r = self.s.one("SELECT uid FROM events WHERE id=?", e["id"]); fam.add(r[0] if r else e["uid"]); fam.add(e["uid"])
        for u in fam:
            self.family(cal, u)

    def q(self, e):
        return {"sendUpdates": "all" if e["notify"] else "none"}

    def push_one(self, cal, e):
        b = to_body(e); caltz = cal["url"]
        if not e["etag"]:
            if e["recurrence_id"]:
                return self.push_new_exception(cal, e, b)
            body = patch_of(set(b), b, {}, e, True); foreign = e["organizer"] and not any(a.get("self") for a in _j(e["attendees"])) and e["organizer"].lower() != self.me.lower() and not e["uid"].endswith("@zugpost")
            if foreign:  # fremde Einladung oder importierter Termin: Kennung und Organisator behalten
                body.update(iCalUID=e["uid"], organizer={"email": e["organizer"]}); r = self.call("POST", self.ev(cal) + "/import", None, body)
            else:
                gid = e["gid"] or uuid.uuid4().hex
                self.s.run("UPDATE events SET gid=? WHERE id=? AND gid=''", gid, e["id"])
                if not self.s.one("SELECT 1 FROM events WHERE id=? AND gid=?", e["id"], gid):
                    return  # gerade wieder gelöscht
                body["id"] = gid  # eigene Kennung: Wiederholen erzeugt keine Doppelten
                try:
                    r = self.call("POST", self.ev(cal), self.q(e), body)
                except GError as x:
                    if x.status != 409:
                        raise
                    r = self.call("GET", self.ev(cal, gid))
                    if r.get("status") == "cancelled":
                        self.s.run("UPDATE events SET gid='' WHERE id=?", e["id"]); return self.push_one(cal, self.s.one("SELECT * FROM events WHERE id=?", e["id"]))
                    k = diff(b, to_body(to_local(r, caltz, cal["defrem"])))
                    if k:
                        r = self.call("PATCH", self.ev(cal, gid), self.q(e), patch_of(k, b, r, e), r["etag"])
            self.cut(cal, e, r); return self.commit(cal, e, r)
        base = json.loads(e["raw"]); loc = to_local(base, caltz, cal["defrem"]); etag = e["etag"]
        keys = diff(b, to_body(loc))
        if not keys:
            self.cut(cal, e, base); return self.commit(cal, e, None)
        for _ in range(4):
            try:
                r = self.call("PATCH", self.ev(cal, e["gid"]), self.q(e), patch_of(keys, b, base, e), etag); self.cut(cal, e, r); return self.commit(cal, e, r)
            except GError as x:
                if x.status in (404, 410):
                    self.conflict(cal, e, keys, f"Der Termin wurde bei {self.NAME} inzwischen gelöscht."); self.gone(e); return
                if x.status != 412:
                    raise
            now = self.call("GET", self.ev(cal, e["gid"]))
            if now.get("status") == "cancelled":
                self.conflict(cal, e, keys, f"Der Termin wurde bei {self.NAME} inzwischen gelöscht."); self.gone(e); return
            nb = to_body(to_local(now, caltz, cal["defrem"])); theirs = diff(nb, to_body(loc)); clash = {k for k in keys & theirs if nb[k] != b[k]}
            if clash:
                self.conflict(cal, e, keys, f"Der Termin wurde gleichzeitig bei {self.NAME} geändert."); self.cut(cal, e, now); return self.commit(cal, e, now)
            keys = {k for k in keys if nb[k] != b[k]}; base, etag = now, now["etag"]
            if not keys:
                self.cut(cal, e, now); return self.commit(cal, e, now)
        raise GError(503, "backendError", "Der Termin ändert sich gerade laufend. Nächster Versuch folgt.")

    def cut(self, cal, e, r):
        """Hier entfernte Einzeltermine einer Serie auch bei Google entfernen. Läuft vor dem Abhaken, damit ein Abbruch nichts verschluckt."""
        if not e["rrule"] or not r.get("recurrence"):
            return
        loc = to_local(r, cal["url"], cal["defrem"]); old = json.loads(e["raw"]) if e["raw"] else {}; known = set(loc["exdates"]) | ({wall(rid_of(x["originalStartTime"], cal["url"]), loc) for x in old.get("_cancelled", [])} if old and to_local(old, cal["url"])["start"] == loc["start"] else set())
        move = datetime.fromisoformat(loc["start"]) - datetime.fromisoformat(e["start"])  # Serie wurde bei Google verschoben
        for k in sorted(_j(e["exdates"])):
            d = datetime.fromisoformat(k) + move; k = d.date().isoformat() if loc["allday"] else d.isoformat()
            i = self.instance(cal, r["id"], k, loc) if k not in known else None
            if i and i.get("status") != "cancelled":
                try:
                    self.call("DELETE", self.ev(cal, i["id"]), self.q(e))
                except GError as x:
                    if x.status not in (404, 410):
                        raise

    def instance(self, cal, master, key, m):
        """Vorkommen einer Serie anhand seines ursprünglichen Beginns."""
        o = key[:10] if m["allday"] else datetime.fromisoformat(key).replace(tzinfo=ical.zone(m["tz"])).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"); want = key[:10] if m["allday"] else datetime.fromisoformat(key).replace(tzinfo=ical.zone(m["tz"])).astimezone(timezone.utc).isoformat()
        items, _ = self.pages(self.ev(cal, master) + "/instances", originalStart=o, showDeleted="true"); return next((i for i in items if rid_of(i["originalStartTime"], cal["url"]) == want), None)

    def push_new_exception(self, cal, e, b):
        m = self.s.one("SELECT * FROM events WHERE calendar_id=? AND uid=? AND recurrence_id='' AND etag!=''", cal["id"], e["uid"]); i = None
        if m:
            loc = to_local(json.loads(m["raw"]), cal["url"], cal["defrem"]); i = self.instance(cal, m["gid"], wall(e["recurrence_id"], loc), loc)
        if not i or i.get("status") == "cancelled" or not i.get("start"):
            self.conflict(cal, e, set(), f"Dieses Vorkommen der Serie gibt es bei {self.NAME} nicht mehr."); self.gone(e); return
        k = diff(b, to_body(to_local(i, cal["url"], cal["defrem"]))); body = patch_of(k, b, i, e)
        self.commit(cal, e, self.call("PATCH", self.ev(cal, i["id"]), self.q(e), body, i.get("etag")) if body else i)

    def commit(self, cal, e, r):
        """Ergebnis übernehmen. Wurde der Termin währenddessen erneut geändert, bleibt er vorgemerkt."""
        self.changed = True
        if r is None:
            self.s.run("UPDATE events SET dirty=0,notify=0 WHERE id=? AND rev=?", e["id"], e["rev"]); return
        if e["raw"] and "_cancelled" in e["raw"]:
            r = {**r, "_cancelled": json.loads(e["raw"]).get("_cancelled", [])}
        self.s.db.execute("BEGIN IMMEDIATE")
        try:
            cur = self.s.one("SELECT rev,exdates FROM events WHERE id=?", e["id"])
            if cur:
                self.s.run("UPDATE events SET gid=?,etag=?,raw=? WHERE id=?", r["id"], r["etag"], json.dumps(r), e["id"])
                if cur["rev"] == e["rev"]:
                    d = to_local(r, cal["url"], cal["defrem"]); d["exdates"] = sorted(set(d["exdates"]) | (set(_j(cur["exdates"])) if d["start"] == e["start"] else set())); self.write(cal, d, r, e["id"])
            else:  # währenddessen gelöscht
                self.s.run("UPDATE gdeleted SET etag=? WHERE calendar_id=? AND gid=?", r["etag"], cal["id"], r["id"])
            self.s.db.execute("COMMIT")
        except BaseException:
            self.s.db.execute("ROLLBACK"); raise

    def conflict(self, cal, e, keys, why):
        self.s.insert("gconflicts", calendar_id=cal["id"], gid=e["gid"], uid=e["uid"], mine=json.dumps({k: e[k] for k in CONTENT + ("uid", "organizer")}), keys=json.dumps(sorted(keys)), reason=why, created=int(time.time())); self.changed = True

    def gone(self, e):
        self.s.run("DELETE FROM events WHERE id=? AND rev=?", e["id"], e["rev"]); self.changed = True

    def drop_dirty(self, cal, e):
        if e["etag"]:
            try:
                r = self.call("GET", self.ev(cal, e["gid"]))
            except GError as x:
                if x.status not in (404, 410):
                    raise
                r = {"status": "cancelled"}
            if r.get("status") != "cancelled":
                return self.commit(cal, e, r)
        self.gone(e)

    # Holen
    def write(self, cal, d, r, eid=None):
        kw = {**d, "attendees": json.dumps(d["attendees"]), "exdates": json.dumps(d["exdates"]), "calendar_id": cal["id"], "gid": r["id"], "etag": r["etag"], "raw": json.dumps(r), "dirty": 0, "notify": 0}
        if eid:
            self.s.update("events", eid, **kw)
        else:
            self.s.insert("events", **kw)

    def busy(self, cal, uid):
        return self.s.one("SELECT 1 FROM events WHERE calendar_id=? AND uid=? AND dirty=1", cal["id"], uid) or self.s.one("SELECT 1 FROM gdeleted WHERE calendar_id=? AND uid=?", cal["id"], uid)

    def put(self, cal, uid, items):
        """Alle Termine einer Kennung (Einzeltermin oder Serie samt Ausnahmen) ersetzen. Muss in einer Transaktion laufen."""
        if self.busy(cal, uid):
            self.s.run("INSERT OR IGNORE INTO gstale VALUES(?,?)", cal["id"], uid); return
        live = [i for i in items if i.get("status") != "cancelled" and i.get("start")]; dead = [i for i in items if i.get("status") == "cancelled" and i.get("recurringEventId") and i.get("originalStartTime")]
        rows = {r["gid"]: r for r in self.s.all("SELECT * FROM events WHERE calendar_id=? AND uid=?", cal["id"], uid)}
        for i in live:
            d = to_local(i, cal["url"], cal["defrem"])
            if d["rrule"]:
                mine = [x for x in dead if x["recurringEventId"] == i["id"]]; i = {**i, "_cancelled": [{"id": x["id"], "originalStartTime": x["originalStartTime"]} for x in mine]}; d["exdates"] = sorted(set(d["exdates"]) | {wall(rid_of(x["originalStartTime"], cal["url"]), d) for x in mine})
            o = rows.pop(i["id"], None) or self.s.one("SELECT * FROM events WHERE calendar_id=? AND gid=?", cal["id"], i["id"])
            if o and o["dirty"]:
                self.s.run("INSERT OR IGNORE INTO gstale VALUES(?,?)", cal["id"], uid); continue
            if not o or o["raw"] != json.dumps(i) or any(o[k] != (json.dumps(v) if isinstance(v, list) else v) for k, v in d.items()):
                self.changed = True; self.write(cal, d, i, o and o["id"])
        for o in rows.values():
            self.s.run("DELETE FROM events WHERE id=?", o["id"]); self.changed = True
        self.s.run("DELETE FROM gstale WHERE calendar_id=? AND uid=?", cal["id"], uid)

    def tx(self, fn):
        self.s.db.execute("BEGIN IMMEDIATE")
        try:
            fn(); self.s.db.execute("COMMIT")
        except BaseException:
            self.s.db.execute("ROLLBACK"); raise

    def family(self, cal, uid):
        items, _ = self.pages(self.ev(cal), iCalUID=uid, singleEvents="false", maxResults=2500); self.tx(lambda: self.put(cal, uid, items))

    def group(self, items):
        by = {i["id"]: i.get("iCalUID") for i in items if i.get("iCalUID")}; g, lost = {}, []
        for i in items:
            u = i.get("iCalUID") or by.get(i.get("recurringEventId"))
            g.setdefault(u, []).append(i) if u else lost.append(i)
        return g, lost

    def pull(self, cal):
        for r in self.s.all("SELECT uid FROM gstale WHERE calendar_id=?", cal["id"]):
            if not self.busy(cal, r[0]):
                self.family(cal, r[0])
        tok = cal["synctoken"]; P = dict(singleEvents="false", maxResults=2500)
        if tok:
            try:
                items, last = self.pages(self.ev(cal), syncToken=tok, **P)
            except GError as e:
                if e.status != 410:
                    raise
                tok = ""
        if not tok:
            items, last = self.pages(self.ev(cal), **P); g, _ = self.group(items)

            def full():
                keep = set(g)
                for r in self.s.all("SELECT DISTINCT uid FROM events WHERE calendar_id=?", cal["id"]):
                    if r[0] not in keep:
                        self.put(cal, r[0], [])
                for u, x in g.items():
                    self.put(cal, u, x)
                self.s.run("UPDATE calendars SET synctoken=? WHERE id=?", last.get("nextSyncToken", ""), cal["id"])
            self.tx(full); return
        fam, one = {}, {}
        for i in items:
            row = self.s.one("SELECT uid,rrule,recurrence_id FROM events WHERE calendar_id=? AND gid=?", cal["id"], i["id"]); par = self.s.one("SELECT uid FROM events WHERE calendar_id=? AND gid=?", cal["id"], i["recurringEventId"]) if i.get("recurringEventId") else None
            uid = i.get("iCalUID") or (row and row["uid"]) or (par and par["uid"])
            if not uid:
                continue
            if row and row["uid"] != uid:
                fam[row["uid"]] = 1
            if i.get("recurrence") or i.get("recurringEventId") or (row and (row["rrule"] or row["recurrence_id"])):
                fam[uid] = 1
            else:
                one.setdefault(uid, []).append(i)
        got = {u: self.pages(self.ev(cal), iCalUID=u, **P)[0] for u in fam}

        def part():
            for u, x in {**one, **got}.items():
                self.put(cal, u, x)
            self.s.run("UPDATE calendars SET synctoken=? WHERE id=?", last.get("nextSyncToken", tok), cal["id"])
        self.tx(part)


# --- Konflikte -------------------------------------------------------------
def resolve(s, cid, mine):
    """mine=True: eigene Fassung erneut senden. False: Google-Fassung behalten."""
    c = s.one("SELECT * FROM gconflicts WHERE id=?", cid)
    if not c:
        return
    if mine:
        m = json.loads(c["mine"]); row = s.one("SELECT * FROM events WHERE calendar_id=? AND gid=?", c["calendar_id"], c["gid"]) if c["gid"] else None; keys = json.loads(c["keys"])
        M = {"when": ("start", "end", "allday", "tz"), "transparency": ("status",), "status": ("status",), "zstatus": ("status",), "zcat": ("category",), "visibility": ("private",)}
        if row:
            f = {x for k in keys for x in M.get(k, (k,))} or set(CONTENT) - {"exdates", "recurrence_id"}; s.update("events", row["id"], **{k: m[k] for k in f}); touch(s, row["id"])
        else:
            cal = c["calendar_id"] if s.one("SELECT 1 FROM calendars WHERE id=? AND (kind='local' OR access IN ('owner','writer'))", c["calendar_id"]) else s.one("SELECT id FROM calendars WHERE kind='local'")[0]
            m.update(uid=f"{uuid.uuid4()}@zugpost", recurrence_id="", calendar_id=cal, organizer="", attendees=json.dumps([{k: v for k, v in a.items() if k != "self"} for a in _j(m["attendees"])])); touch(s, s.insert("events", **m))
    s.run("DELETE FROM gconflicts WHERE id=?", cid)
