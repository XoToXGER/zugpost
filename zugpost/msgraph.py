"""Zwei-Wege-Abgleich mit Outlook-Kalendern (Microsoft Graph v1.0).

Die ganze Logik (vormerken, Felder zusammenführen, Konflikte festhalten, Serien) steckt in gcal.Sync. Hier wird nur übersetzt:
Graph-Termine werden als Google-Termine gelesen und umgekehrt geschrieben. Unterschiede:
* Es gibt keine Änderungsliste für ganze Kalender. Deshalb holt jeder Abgleich eine knappe Liste aus Kennung und changeKey und lädt nur Geändertes.
* Ausnahmen einer Serie hängen an der Serie. Alle paar Stunden werden Serien zur Sicherheit ganz neu gelesen.
* Outlook verschickt Einladungen und Absagen immer selbst, das lässt sich nicht abstellen. Die Oberfläche fragt deshalb vorher.
"""
import json, re, time, urllib.parse
from datetime import date, datetime, timedelta, timezone
from . import gcal, ical, mspeople, net
from .gcal import GAuthError, GError

BASE = "https://graph.microsoft.com/v1.0"
SCOPE = "offline_access https://graph.microsoft.com/Calendars.ReadWrite"
MARK = " (Outlook)"  # Konten heißen hier „adresse (Outlook)“, damit sie nie mit einem Google-Konto gleicher Adresse zusammenfallen
FULL = 6 * 3600
F = "id,changeKey,type,subject,body,start,end,isAllDay,originalStartTimeZone,location,showAs,sensitivity,categories,isReminderOn,reminderMinutesBeforeStart,attendees,organizer,isOrganizer,responseStatus,recurrence,seriesMasterId,originalStart,occurrenceId,iCalUId,isOnlineMeeting,transactionId"
SHOW = {"tentative": "tentative", "away": "oof", "elsewhere": "workingElsewhere"}
DAY = dict(zip(("MO", "TU", "WE", "TH", "FR", "SA", "SU"), ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")))
IDX = {1: "first", 2: "second", 3: "third", 4: "fourth", -1: "last"}
ANSWER = {"accepted": "accept", "declined": "decline", "tentative": "tentativelyAccept"}
UTC = timezone.utc
qt = lambda x: urllib.parse.quote(x, safe="")


# --- Anmeldung ---------------------------------------------------------------
def accounts(s):
    return s.get("ms_accounts", [])


def access(acc, fresh=False):
    with gcal._lock:
        t = gcal._tok.get(acc)
        if t and not fresh and t[1] > time.time() + 120:
            return t[0]
        try:
            c = json.loads(net.secret_get(f"graph-{acc}") or "")
        except ValueError:
            raise GAuthError("Bitte für den Outlook-Kalender neu anmelden (Kalender > … > Outlook-Kalender).") from None
        r = net.ms_call("token", c["user"], {"client_id": c["client"], "grant_type": "refresh_token", "refresh_token": c["refresh"], "scope": c.get("scope", SCOPE)})
        if "access_token" not in r:
            raise GAuthError(net.ms_text(r, "Die Anmeldung für den Outlook-Kalender ist abgelaufen. Bitte neu verbinden; deine Änderungen bleiben gespeichert."))
        if r.get("refresh_token") and r["refresh_token"] != c["refresh"]:
            net.secret_set(f"graph-{acc}", json.dumps({**c, "refresh": r["refresh_token"]}))
        gcal._tok[acc] = (r["access_token"], time.time() + int(r.get("expires_in", 3600))); return r["access_token"]


def scope(people):
    return SCOPE + (" " + mspeople.SCOPE if people else "")


def may_people(acc):
    """Hat die letzte Anmeldung auch die Kontakte umfasst?"""
    try:
        return mspeople.SCOPE in json.loads(net.secret_get(f"graph-{acc}") or "{}").get("scope", "")
    except ValueError:
        return False


def connect(s, client, user, refresh, people=False, up=False):
    """Nach der Anmeldung: prüfen und merken. Liefert (Konto, dauerhaft gespeichert)."""
    acc = user.strip().lower() + MARK; ok = net.secret_set(f"graph-{acc}", json.dumps(dict(client=client, user=user.strip(), refresh=refresh, scope=scope(people)))); gcal._tok.pop(acc, None)
    Sync(s, acc).http("GET", "/me/calendars?$top=1&$select=id"); s.set("ms_accounts", sorted(set(accounts(s)) | {acc})); mspeople.configure(s, acc, on=people, up=people and up); return acc, ok


def disconnect(s, acc):
    gcal.forget(s, acc); mspeople.forget(s, acc); net.secret_del(f"graph-{acc}"); s.set("ms_accounts", [a for a in accounts(s) if a != acc])


# --- Umwandlung --------------------------------------------------------------
def bad(t):
    return GError(400, "invalid", t)


def uid_of(i):
    """Outlook verpackt fremde Kennungen: die ursprüngliche steht lesbar darin"""
    m = re.search(r"7643616C2D55696401000000((?:[0-9A-F]{2})+?)00$", i or "", re.I)
    try:
        return bytes.fromhex(m[1]).decode() if m else i
    except ValueError:
        return i


def tz_name(n):
    n = ical.WIN.get(n, n)
    try:
        ical.ZoneInfo(n); return n
    except Exception:
        return ical.local_tz_name()


WINNAME = {v: k for k, v in ical.WIN.items()}


def utc(x):
    d = datetime.fromisoformat(re.sub(r"(\.\d{1,6})\d*", r"\1", x["dateTime"]).replace("Z", "+00:00")); return (d if d.tzinfo else d.replace(tzinfo=ical.zone(x.get("timeZone") or "UTC"))).astimezone(UTC).replace(microsecond=0)


def when(x, allday, tz):
    if allday:  # Mitternacht, je nach Postfach in UTC oder Ortszeit
        d = datetime.fromisoformat(x["dateTime"][:19]); return {"date": (d + timedelta(hours=12)).date().isoformat()}
    return {"dateTime": utc(x).astimezone(ical.zone(tz)).isoformat(), "timeZone": tz}


def rule_in(r, start, tz):
    """Graph-Serie -> RRULE"""
    p, g = r["pattern"], r["range"]; t = p["type"]; n = int(p.get("interval") or 1); o = {}; back = {v: k for k, v in DAY.items()}; days = [back[d.lower()] for d in p.get("daysOfWeek") or []]; k = {v: x for x, v in IDX.items()}.get(p.get("index", "first"), 1); m = int(p.get("dayOfMonth") or 0)
    o["FREQ"] = "DAILY" if t == "daily" else "WEEKLY" if t == "weekly" else "MONTHLY" if t.endswith("Monthly") else "YEARLY"
    if n > 1:
        o["INTERVAL"] = n
    if t == "weekly":
        o["BYDAY"] = ",".join(sorted(days, key=list(DAY).index)); w = back.get((p.get("firstDayOfWeek") or "monday").lower(), "MO")
        if w != "MO" and n > 1:
            o["WKST"] = w
    if t.endswith("Yearly"):
        o["BYMONTH"] = int(p["month"])
    if t.startswith("absolute"):
        o["BYMONTHDAY"] = str(m) if m < 29 else ",".join(str(x) for x in range(28, m + 1))
        if m > 28:  # Outlook nimmt in kurzen Monaten den letzten Tag
            o["BYSETPOS"] = -1
    if t.startswith("relative"):
        o.update({"BYDAY": f"{k}{days[0]}"} if len(days) == 1 else {"BYDAY": ",".join(days), "BYSETPOS": k})
    if g["type"] == "numbered":
        o["COUNT"] = int(g["numberOfOccurrences"])
    elif g["type"] == "endDate":
        e = g["endDate"].replace("-", ""); o["UNTIL"] = e if "date" in start else datetime.strptime(e + "235959", "%Y%m%d%H%M%S").replace(tzinfo=ical.zone(tz)).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    return "RRULE:" + ";".join(f"{a}={b}" for a, b in o.items())


def rule_out(rr, start):
    """RRULE -> Graph-Serie; start im Google-Format"""
    o = dict(x.split("=", 1) for x in rr.split(":", 1)[-1].split(";") if "=" in x); f = o.get("FREQ"); ad = bool(start.get("date")); a = datetime.fromisoformat(start["date"] if ad else start["dateTime"]); n = int(o.get("INTERVAL", 1))
    no = bad("Outlook kennt diese Wiederholung nicht. Wähle eine einfachere Regel."); by = [x for x in o.get("BYDAY", "").split(",") if x]; pos = o.get("BYSETPOS"); p = dict(interval=n)
    if set(o) - {"FREQ", "INTERVAL", "BYDAY", "BYMONTHDAY", "BYMONTH", "BYSETPOS", "COUNT", "UNTIL", "WKST"} or f not in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY"):
        raise no
    if f == "DAILY" and not by:
        p["type"] = "daily"
    elif f in ("DAILY", "WEEKLY"):
        if f == "DAILY" and n > 1 or any(x not in DAY for x in by) or pos or "BYMONTH" in o:
            raise no
        p.update(type="weekly", daysOfWeek=[DAY[x] for x in by] or [list(DAY.values())[a.weekday()]], firstDayOfWeek=DAY[o.get("WKST", "MO")])
    else:
        kind = "Monthly" if f == "MONTHLY" else "Yearly"; mo = o.get("BYMONTH", str(a.month))
        if not mo.isdigit() or (f == "MONTHLY" and "BYMONTH" in o):
            raise no
        if by:
            if "BYMONTHDAY" in o:
                raise no
            m = [re.fullmatch(r"([+-]?\d+)?([A-Z]{2})", x) for x in by]; i = int(pos or (m[0] and m[0][1]) or 0)
            if not all(m) or i not in IDX or (len(by) > 1 and any(x[1] for x in m)):
                raise no
            p.update(type="relative" + kind, daysOfWeek=[DAY[x[2]] for x in m], index=IDX[i])
        else:
            md = o.get("BYMONTHDAY", str(a.day)).split(",")
            if not all(x.isdigit() for x in md) or (len(md) > 1 and pos != "-1"):
                raise no
            p.update(type="absolute" + kind, dayOfMonth=max(map(int, md)))
        if f == "YEARLY":
            p["month"] = int(mo)
    g = dict(type="noEnd", startDate=a.date().isoformat())
    if "COUNT" in o:
        g.update(type="numbered", numberOfOccurrences=int(o["COUNT"]))
    elif "UNTIL" in o:
        u = datetime.strptime(o["UNTIL"][:8], "%Y%m%d")
        if "T" in o["UNTIL"]:
            u = datetime.strptime(o["UNTIL"][:15], "%Y%m%dT%H%M%S"); u = u.replace(tzinfo=UTC).astimezone(ical.zone(start["timeZone"])).replace(tzinfo=None) if o["UNTIL"].endswith("Z") else u
            u -= timedelta(days=int(not ad and u.time() < a.time()))
        g.update(type="endDate", endDate=max(u.date(), a.date()).isoformat())
    if not ad:
        g["recurrenceTimeZone"] = WINNAME.get(start["timeZone"], start["timeZone"])
    return dict(pattern=p, range=g)


def to_google(e, me, master=None):
    """Graph-Termin -> Google-Termin, wie ihn gcal versteht. master: die schon umgewandelte Serie bei Ausnahmen"""
    ad = bool(e.get("isAllDay")); tz = "" if ad else tz_name(e.get("originalStartTimeZone") or "") if not master or master["start"].get("date") else master["start"]["timeZone"]; show = e.get("showAs") or "busy"; own = e.get("isOrganizer", True); mail = lambda x: ((x or {}).get("emailAddress") or {}).get("address") or ""
    R = {"accepted": "accepted", "organizer": "accepted", "declined": "declined", "tentativelyAccepted": "tentative"}; at = []; org = mail(e.get("organizer")); mine = R.get((e.get("responseStatus") or {}).get("response"), "needsAction")
    for a in e.get("attendees") or []:
        m = mail(a); s = m.lower() == me
        if m:
            at.append({"email": m, "displayName": a["emailAddress"].get("name") if a["emailAddress"].get("name") != m else "", "optional": a.get("type") == "optional", "responseStatus": mine if s and not own else R.get((a.get("status") or {}).get("response"), "needsAction"), **({"self": True} if s else {})})
    if not own and not any(a.get("self") for a in at):  # an einen anderen Namen desselben Postfachs eingeladen
        at.append({"email": me, "displayName": "", "optional": False, "responseStatus": mine, "self": True})
    ext = {k: v for k, v in (("zugpostStatus", {"oof": "away", "workingElsewhere": "elsewhere"}.get(show)), ("zugpostKategorie", (e.get("categories") or [""])[0])) if v}
    r = dict(id=e["id"], etag=e["changeKey"], status="tentative" if show == "tentative" else "confirmed", summary=e.get("subject") or "", location=(e.get("location") or {}).get("displayName") or "", description=((e.get("body") or {}).get("content") or "").replace("\r\n", "\n").strip(),
             start=when(e["start"], ad, tz), end=when(e["end"], ad, tz), transparency="transparent" if show == "free" else "opaque", visibility="private" if e.get("sensitivity") in ("private", "confidential") else "default", extendedProperties={"private": ext}, attendees=at,
             reminders={"useDefault": False, "overrides": [{"method": "popup", "minutes": max(0, int(e.get("reminderMinutesBeforeStart") or 0))}] if e.get("isReminderOn") else []}, organizer={"email": org, **({"self": True} if own else {})}, iCalUID=master["iCalUID"] if master else uid_of(e.get("iCalUId")) or e["id"], categories=e.get("categories") or [])
    if e.get("isOnlineMeeting"):
        r["online"] = True
    if e.get("recurrence") and not master:
        r["recurrence"] = [rule_in(e["recurrence"], r["start"], tz)]
    if master:
        r.update(recurringEventId=master["id"], originalStartTime=orig(e, master))
    return r


def orig(e, master):
    """Ursprünglicher Beginn eines Vorkommens: am Tag aus der Kennung, sonst wie angegeben"""
    s = master["start"]; m = re.search(r"\.(\d{4}-\d\d-\d\d)$", e if isinstance(e, str) else e.get("occurrenceId") or "")
    if m:
        return {"date": m[1]} if s.get("date") else {"dateTime": datetime.fromisoformat(m[1] + s["dateTime"][10:19]).replace(tzinfo=ical.zone(s["timeZone"])).isoformat(), "timeZone": s["timeZone"]}
    x = {"dateTime": e["originalStart"], "timeZone": "UTC"} if e.get("originalStart") else e["start"]; return when(x, bool(s.get("date")), s.get("timeZone", ""))


def to_graph(b, cur=None):
    """Google-Änderung -> Graph-Änderung. cur: jetziger Stand, weil Outlook manches zusammenfasst, was bei Google getrennt ist"""
    g = {}; cur = cur or {}
    if "summary" in b:
        g["subject"] = b["summary"]
    if "location" in b:
        g["location"] = {"displayName": b["location"]}
    if "description" in b:
        if cur.get("online"):  # der Text enthält die Einwahldaten
            raise bad("Bei Teams-Besprechungen lässt sich die Beschreibung nur in Outlook ändern.")
        g["body"] = {"contentType": "text", "content": b["description"]}
    if "start" in b:
        s = b["start"]; ad = bool(s.get("date")); g["isAllDay"] = ad
        for k in ("start", "end"):
            z = b[k].get("timeZone") or ical.local_tz_name(); g[k] = {"dateTime": b[k]["date"] + "T00:00:00" if ad else b[k]["dateTime"][:19], "timeZone": WINNAME.get(z, z)}
    if "recurrence" in b or ("start" in b and cur.get("recurrence")):
        rr = next((x for x in b.get("recurrence", cur.get("recurrence")) or [] if x.startswith("RRULE")), ""); g["recurrence"] = rule_out(rr, {k: v for k, v in (b.get("start") or cur["start"]).items() if v}) if rr else None
    x = (b.get("extendedProperties") or {}).get("private") or {}; old = (cur.get("extendedProperties") or {}).get("private") or {}
    if {"transparency", "status"} & set(b) or "zugpostStatus" in x:
        v = lambda k, d: b.get(k, cur.get(k, d)); g["showAs"] = "free" if v("transparency", "") == "transparent" else "tentative" if v("status", "") == "tentative" else SHOW.get(x["zugpostStatus"] if "zugpostStatus" in x else old.get("zugpostStatus"), "busy")
    if "zugpostKategorie" in x:
        g["categories"] = [c for c in [x["zugpostKategorie"]] if c] + [c for c in (cur.get("categories") or [])[1:] if c != x["zugpostKategorie"]]
    if "visibility" in b:
        g["sensitivity"] = "private" if b["visibility"] == "private" else "normal"
    if "reminders" in b:
        m = [o["minutes"] for o in b["reminders"].get("overrides", []) if o["method"] == "popup"]; g["isReminderOn"] = bool(m)
        if m:
            g["reminderMinutesBeforeStart"] = m[0]
    if "attendees" in b:
        g["attendees"] = [{"emailAddress": {"address": a["email"], "name": a.get("displayName") or a["email"]}, "type": "optional" if a.get("optional") else "required"} for a in b["attendees"]]
    return g


# --- Abgleich ----------------------------------------------------------------
class Sync(gcal.Sync):
    NAME = "Outlook"; people_changed = False  # für die Kontaktseite

    def __init__(self, store, acc, stop=None, sleep=time.sleep):
        super().__init__(store, acc, stop, sleep); self.me = acc.removesuffix(MARK).lower()

    def run(self):
        super().run()
        if mspeople.options(self.s, self.acc)["on"] and not self.stop.is_set():
            try:
                p = mspeople.People(self); p.run(); self.errors += p.errors
            except GError as e:
                self.errors.append(f"Outlook-Kontakte: {e.message or e}")
            finally:
                Sync.people_changed |= p.changed
        return self

    def token(self, fresh):
        return access(self.acc, fresh)

    def http(self, method, path, body=None):
        return self.send(method, path if path.startswith("http") else BASE + path, body, {"Prefer": 'IdType="ImmutableId", outlook.body-content-type="text"'})

    def every(self, path):
        out = []
        while path:
            r = self.http("GET", path); out += r.get("value", []); path = r.get("@odata.nextLink")
            if path and not path.startswith(BASE):  # nie mit unserem Zugang woanders hin
                raise GError(400, "", "Unerwartete Antwort von Microsoft.")
        return out

    # Lesen
    def family_of(self, gid):
        """Termin samt Ausnahmen und abgesagten Vorkommen, im Google-Format"""
        e = self.http("GET", f"/me/events/{qt(gid)}?$select={F}")
        if e.get("seriesMasterId"):
            return [to_google(e, self.me, self.family_of(e["seriesMasterId"])[0])]
        m = to_google(e, self.me); out = [m]
        if e.get("recurrence"):
            x = self.http("GET", f"/me/events/{qt(gid)}?$select={F},exceptionOccurrences,cancelledOccurrences&$expand=exceptionOccurrences")
            for i in x.get("exceptionOccurrences") or []:
                out.append(to_google(i if "changeKey" in i and "end" in i and "showAs" in i else self.http("GET", f"/me/events/{qt(i['id'])}?$select={F}"), self.me, m))
            out += [dict(id=i, status="cancelled", recurringEventId=m["id"], originalStartTime=orig(i, m)) for i in x.get("cancelledOccurrences") or []]
        return out

    def real(self, cal, gid):
        """Solange die Antwort aufs Anlegen fehlt, kennt Zugpost nur die eigene Kennung (transactionId)"""
        if not re.fullmatch("[0-9a-f]{32}", gid):
            return gid
        r = next((e for e in self.every(f"/me/calendars/{qt(cal)}/events?$select=id,transactionId&$top=500") if e.get("transactionId") == gid), None)
        if not r:
            raise GError(404, "notFound", "nicht gefunden")
        return r["id"]

    def pages(self, path, **q):
        if path == "/users/me/calendarList":
            return [dict(id=c["id"], summary=c.get("name") or "Kalender", accessRole="owner" if c.get("canEdit") else "reader", primary=bool(c.get("isDefaultCalendar")), selected=True, backgroundColor=c.get("hexColor") or "#0f6cbd") for c in self.every("/me/calendars?$top=100")], {}
        p = [urllib.parse.unquote(x) for x in path.strip("/").split("/")]
        if len(p) == 5:  # Vorkommen anhand des ursprünglichen Beginns
            fam = self.family_of(p[3]); o = q["originalStart"]; want = o if len(o) == 10 else datetime.fromisoformat(o.replace("Z", "+00:00")).astimezone(UTC).isoformat(); hit = [x for x in fam[1:] if gcal.rid_of(x["originalStartTime"], "") == want]
            if not hit:
                d = datetime.fromisoformat(want).replace(tzinfo=None); f = lambda n: (d + timedelta(days=n)).strftime("%Y-%m-%dT%H:%M:%SZ")
                hit = [x for x in (to_google(e, self.me, fam[0]) for e in self.every(f"/me/events/{qt(p[3])}/instances?startDateTime={f(-2)}&endDateTime={f(2)}&$select={F}&$top=50")) if gcal.rid_of(x["originalStartTime"], "") == want]
            return hit, {}
        r = self.s.one("SELECT e.gid FROM events e JOIN calendars c ON c.id=e.calendar_id WHERE c.remote=? AND c.gacc=? AND e.uid=? AND e.recurrence_id='' AND e.etag!=''", p[1], self.acc, q["iCalUID"])
        try:
            return (self.family_of(r[0]) if r else []), {}
        except GError as e:
            if e.status != 404:
                raise
            return [], {}

    # Schreiben
    def call(self, method, path, q=None, body=None, etag=None):
        p = [urllib.parse.unquote(x) for x in path.strip("/").split("/")]; cal = p[1]
        if method == "POST":
            foreign = p[-1] == "import"; b = {k: v for k, v in body.items() if not (foreign and k == "attendees")}; g = to_graph(b)  # fremde Einladungen nie mit Teilnehmern anlegen, Outlook würde sie anschreiben
            if body.get("id"):
                g["transactionId"] = body["id"]
            r = self.family_of(self.http("POST", f"/me/calendars/{qt(cal)}/events", g)["id"])[0]
            if r["summary"].strip() != (body.get("summary") or "").strip():  # Wiederholung: Outlook nennt den schon angelegten Termin
                raise GError(409, "duplicate")
            return r
        gid = self.real(cal, p[3])
        if method == "DELETE":
            if etag and self.http("GET", f"/me/events/{qt(gid)}?$select=id,changeKey")["changeKey"] != etag:
                raise GError(412, "conditionNotMet")
            return self.http("DELETE", f"/me/events/{qt(gid)}")
        cur = self.family_of(gid)[0]
        if method == "GET":
            return cur
        if etag and cur["etag"] != etag:
            raise GError(412, "conditionNotMet")
        if "attendees" in body and not cur["organizer"].get("self"):  # selbst eingeladen: antworten statt ändern
            st = next((a.get("responseStatus") for a in body.pop("attendees") if a.get("email", "").lower() == self.me), ""); had = next((a["responseStatus"] for a in cur["attendees"] if a.get("self")), "")
            if st in ANSWER and st != had:
                self.http("POST", f"/me/events/{qt(gid)}/{ANSWER[st]}", {"sendResponse": (q or {}).get("sendUpdates") == "all"})
                if st == "declined":  # Outlook nimmt abgesagte Termine aus dem Kalender
                    return {**cur, "attendees": [{**a, "responseStatus": st} if a.get("self") else a for a in cur["attendees"]]}
        g = to_graph(body, cur); g and self.http("PATCH", f"/me/events/{qt(gid)}", g); return self.family_of(gid)[0]

    def commit(self, cal, e, r):
        """Eine geänderte Serie bleibt vorgemerkt, bis sie samt Ausnahmen neu gelesen ist. Sonst gälte ihr neuer Schlüssel schon als bekannt, und bei einem Abbruch fehlten inzwischen in Outlook geänderte Vorkommen."""
        if r and r.get("recurrence"):
            self.s.run("INSERT OR IGNORE INTO gstale VALUES(?,?)", cal["id"], r["iCalUID"])
        super().commit(cal, e, r)

    # Holen
    def pull(self, cal):
        for r in self.s.all("SELECT uid FROM gstale WHERE calendar_id=?", cal["id"]):
            self.busy(cal, r[0]) or self.family(cal, r[0])
        root = f"/me/calendars/{qt(cal['remote'])}/events"; now = int(time.time()); full = not cal["synctoken"].isdigit() or int(cal["synctoken"]) + FULL < now
        there = {e["id"]: e for e in self.every(root + "?$select=id,changeKey,type,transactionId&$top=500")}; here = {r["gid"]: r for r in self.s.all("SELECT gid,etag,uid FROM events WHERE calendar_id=? AND recurrence_id='' AND etag!=''", cal["id"])}
        own = {r[0] for r in self.s.all("SELECT gid FROM events WHERE calendar_id=? AND gid!='' AND etag='' UNION SELECT gid FROM gdeleted WHERE calendar_id=?", cal["id"], cal["id"])}  # gerade selbst angelegt, Antwort steht noch aus
        new = [i for i, e in there.items() if e.get("transactionId") not in own and (i not in here or here[i]["etag"] != e["changeKey"] or (full and e.get("type") == "seriesMaster"))]; got = {}
        if len(new) > 30:
            got = {e["id"]: [to_google(e, self.me)] for e in self.every(root + f"?$select={F}&$top=100") if not e.get("recurrence")}
        fams = []
        for i in new:
            if self.stop.is_set():
                return
            try:
                fams.append(got.get(i) or self.family_of(i))
            except GError as e:
                if e.status != 404:  # sonst: inzwischen gelöscht
                    raise

        def part():
            for x in fams:
                o = here.get(x[0]["id"]); self.put(cal, x[0]["iCalUID"], x); o and o["uid"] != x[0]["iCalUID"] and self.put(cal, o["uid"], [])
            for i, r in here.items():
                if i not in there:
                    self.put(cal, r["uid"], [])
            full and self.s.run("UPDATE calendars SET synctoken=? WHERE id=?", str(now), cal["id"])
        self.tx(part)
