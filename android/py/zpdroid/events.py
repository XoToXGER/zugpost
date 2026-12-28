"""Kalender fürs Handy: Zugposts eigene Kalender und die Kalender des Geräts in einer Ansicht."""
import json, re, uuid
from datetime import date, datetime, timedelta, timezone
from zugpost import bezug, extras, ical, mailutil as mu

FIELDS = ("calendar_id", "uid", "summary", "location", "description", "start", "end", "allday", "tz", "rrule", "exdates", "recurrence_id", "reminder", "status", "private", "category", "organizer", "attendees", "sequence", "partstat", "reminded") + bezug.KEYS
DAYS = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
iso = lambda d: d.isoformat(timespec="minutes")


class Ask(Exception):
    """Meldung für die Oberfläche, kein Programmfehler"""


class Cal:
    def __init__(self, motor):
        self.m, self.s, self.b = motor, motor.s, motor.b

    # --- Kalender -------------------------------------------------------
    def device(self):
        try:
            return json.loads(self.b.cal_list() or "[]") if self.s.get("device_calendar", True) else []
        except Exception:
            return []

    def calendars(self):
        hide = set(self.s.get("device_hidden", [])); out = [dict(id=f"l{c['id']}", name=c["name"], color=c["color"], visible=bool(c["visible"]), kind=c["kind"], url=c["url"], error=c["error"], write=c["kind"] == "local", group="Zugpost") for c in self.s.all("SELECT * FROM calendars WHERE kind IN ('local','ics') ORDER BY kind DESC,id")]
        return out + [dict(id=f"d{c['id']}", name=c["name"], color=c["color"], visible=c["id"] not in hide, kind="device", url="", error="", write=c["write"], group=c["account"]) for c in self.device()]

    def default(self):
        cs = [c for c in self.calendars() if c["write"]]; d = self.s.get("phone_calendar") or next((c["id"] for c in cs if c["kind"] == "device" and "@" in c["group"]), None)
        return d if any(c["id"] == d for c in cs) else cs[0]["id"]

    # --- Vorkommen ------------------------------------------------------
    def rid(self, e, key):
        return key if e["allday"] else datetime.fromisoformat(key).replace(tzinfo=ical.zone(e["tz"])).astimezone(timezone.utc).isoformat()

    def local(self, lo, hi, hidden=False):
        cs = {c["id"]: c for c in self.s.all("SELECT * FROM calendars" + ("" if hidden else " WHERE visible=1"))}; cat = {c["name"]: c["color"] for c in self.s.all("SELECT * FROM categories")}
        over = {tuple(r) for r in self.s.all("SELECT calendar_id,uid,recurrence_id FROM events WHERE recurrence_id!=''")}
        for e in self.s.all("SELECT * FROM events WHERE start<=? AND (rrule!='' OR end>=?)", (hi + timedelta(days=1)).isoformat(), (lo - timedelta(days=2)).date().isoformat()):
            if e["calendar_id"] not in cs:
                continue
            for a, b, k in ical.expand(e, lo, hi):
                if not (e["rrule"] and (e["calendar_id"], e["uid"], self.rid(e, k)) in over):
                    yield e, a, b, k, cat.get(e["category"]) or cs[e["calendar_id"]]["color"], cs[e["calendar_id"]]["kind"] == "local"

    def occurrences(self, lo, hi, hidden=False):
        out = [dict(id=f"l{e['id']}", key=k, title=e["summary"], a=iso(a), b=iso(b), allday=bool(e["allday"]), color=c, cal=f"l{e['calendar_id']}", loc=e["location"], desc=e["description"][:300], serie=bool(e["rrule"] or e["recurrence_id"]), write=w, status=e["status"], private=bool(e["private"]), category=e["category"], uid=e["uid"]) for e, a, b, k, c, w in self.local(lo, hi, hidden)]
        z = ical.zone(""); ms = lambda d: int(d.replace(tzinfo=z).timestamp() * 1000); hide = set() if hidden else set(self.s.get("device_hidden", []))
        if self.s.get("device_calendar", True):
            try:
                rs = json.loads(self.b.cal_instances(ms(lo), ms(hi)) or "[]")
            except Exception:
                rs = []
            for r in rs:
                if r["cal"] in hide:
                    continue
                f = (lambda x: datetime.fromtimestamp(x / 1000, timezone.utc).replace(tzinfo=None)) if r["allday"] else (lambda x: datetime.fromtimestamp(x / 1000, z).replace(tzinfo=None)); a, b = f(r["begin"]), f(r["end"])
                if b < lo or a >= hi or (r["allday"] and b <= lo):
                    continue
                out.append(dict(id=f"d{r['id']}", key=str(r["begin"]), title=r["title"] or "(ohne Titel)", a=iso(a), b=iso(b), allday=r["allday"], color=r["color"], cal=f"d{r['cal']}", loc=r["loc"], desc=r["desc"][:300], serie=bool(r["rrule"]), write=r["write"], status="free" if r["free"] else "busy", private=False, category="", uid=r.get("uid") or f"d{r['id']}"))
        if not hidden:
            for y in range(lo.year, hi.year + 1):
                for d, n in extras.holidays(y, self.s.get("holidays", "")).items():
                    x = datetime.combine(d, datetime.min.time())
                    if lo <= x < hi:
                        out.append(self.info(n, x, self.s.get("color_holiday") or "#7a6a9c"))
            for c in self.s.all("SELECT name,birthday FROM contacts WHERE birthday!=''") if self.s.get("birthdays", True) else ():
                y, m, d = map(int, c["birthday"].split("-"))
                for yr in range(lo.year, hi.year + 1):
                    try:
                        x = datetime(yr, m, d)
                    except ValueError:
                        x = datetime(yr, 2, 28)
                    if lo <= x < hi:
                        out.append(self.info(c["name"] + (f" wird {yr - y}" if y > 1604 and yr > y else " hat Geburtstag"), x, "#a8761a"))
        return sorted(out, key=lambda o: (not o["allday"], o["a"], o["title"]))

    def info(self, t, x, c):
        return dict(id="", key="", title=t, a=iso(x), b=iso(x + timedelta(days=1)), allday=True, color=c, cal="", loc="", desc="", serie=False, write=False, status="free", private=False, category="", uid="")

    def search(self, q):
        q = q.lower(); now = datetime.now(); return [o for o in self.occurrences(now - timedelta(days=365), now + timedelta(days=365), True) if q in f"{o['title']} {o['loc']} {o['desc']}".lower()][:200]

    # --- Einzelner Termin ----------------------------------------------
    def get(self, id, key):
        if id[0] == "d":
            r = json.loads(self.b.cal_event(int(id[1:]))); z = timezone.utc if r["allday"] else ical.zone(""); a = datetime.fromtimestamp(int(key) / 1000, z).replace(tzinfo=None); b = a + timedelta(milliseconds=r["duration"])
            return dict(id=id, key=key, title=r["title"], a=iso(a), b=iso(b), allday=r["allday"], cal=f"d{r['cal']}", loc=r["loc"], desc=r["desc"], rrule=r["rrule"], reminder=r["reminder"], status="free" if r["free"] else "busy", private=False, category="", attendees=r["attendees"], write=r["write"], kind="device", organizer=r["organizer"], color=r["color"], serie=bool(r["rrule"]), mail=bezug.show(self.s, self.s.one("SELECT * FROM dlinks WHERE event=?", int(id[1:]))), **self.there(a, b, "" if r["allday"] else r["tz"]))
        e = self.s.one("SELECT * FROM events WHERE id=?", int(id[1:]))
        if not e:
            raise Ask("Diesen Termin gibt es nicht mehr.")
        a, b = self.times(dict(e, **(self.shift(e, key) if e["rrule"] and key else {}))); c = self.s.one("SELECT * FROM calendars WHERE id=?", e["calendar_id"])
        return dict(id=id, key=key, title=e["summary"], a=iso(a), b=iso(b), allday=bool(e["allday"]), cal=f"l{e['calendar_id']}", loc=e["location"], desc=e["description"], rrule=e["rrule"], reminder=e["reminder"], status=e["status"], private=bool(e["private"]), category=e["category"], attendees=json.loads(e["attendees"]), write=c["kind"] == "local", kind=c["kind"], organizer=e["organizer"], color=c["color"], serie=bool(e["rrule"]), mail=bezug.show(self.s, e), **self.there(a, b, "" if e["allday"] else e["tz"]))

    def there(self, a, b, tz):
        """Zeitzone des Termins und seine Zeiten dort, wenn sie von der des Geräts abweicht"""
        z = ical.zone(tz); l = ical.zone("")
        return dict(tz="", za="", zb="") if not tz or z.key == l.key else dict(tz=z.key, za=iso(a.replace(tzinfo=l).astimezone(z).replace(tzinfo=None)), zb=iso(b.replace(tzinfo=l).astimezone(z).replace(tzinfo=None)))

    def times(self, e):
        a, b = datetime.fromisoformat(e["start"]), datetime.fromisoformat(e["end"])
        if e["allday"]:
            return a, max(b, a + timedelta(days=1))
        z, l = ical.zone(e["tz"]), ical.zone(""); return tuple(x.replace(tzinfo=z).astimezone(l).replace(tzinfo=None) for x in (a, b))

    def describe(self, e):
        a, b = self.times(e); t = f"{DAYS[a.weekday()]}, {a:%d.%m.%Y}"
        return t + ("" if e["allday"] else f", {a:%H:%M} bis {b:%H:%M} Uhr") + (" (Serie)" if e["rrule"] else "")

    def conflicts(self, e):
        a, b = self.times(e)
        return [] if e["allday"] else [o["title"] for o in self.occurrences(a, b, True) if not o["allday"] and o["uid"] != e["uid"] and o["status"] != "free" and o["a"] < iso(b) and o["b"] > iso(a)][:3]

    def put(self, e, id_=None, **kw):
        e = {**e, **kw}; d = {k: e[k] for k in FIELDS if k in e}; d.setdefault("calendar_id", self.s.one("SELECT id FROM calendars WHERE kind='local' ORDER BY id")[0])
        for k in ("exdates", "attendees"):
            if k in d and not isinstance(d[k], str):
                d[k] = json.dumps(d[k])
        if id_:
            self.s.update("events", id_, **d); return id_
        return self.s.insert("events", **d)

    # --- Speichern ------------------------------------------------------
    def save(self, v, how="all"):
        """v: Eingaben in Ortszeit; how: one | rest | all. Liefert {invite: n} wenn Teilnehmer zu fragen sind."""
        a, b = datetime.fromisoformat(v["a"]), datetime.fromisoformat(v["b"])
        if v["allday"]:
            a, b = a.replace(hour=0, minute=0), b.replace(hour=0, minute=0); b = b if b > a else a + timedelta(days=1)
        if b < a:
            raise Ask("Das Ende liegt vor dem Beginn.")
        if v.get("rrule"):
            try:
                ical.rrulestr(re.sub(r"UNTIL=(\d{8})(T\d{6}Z?)?", r"UNTIL=\1T235959", v["rrule"]), dtstart=a)
            except ValueError:
                raise Ask("Diese Wiederholung ist ungültig.")
        zone = v.get("zone") or ""  # Eingaben gelten in dieser Zeitzone; fehlt sie, sind es Ortszeiten und die Zone des Termins bleibt
        if zone and not v["allday"]:
            zone = ical.zone(zone).key; a, b = (x.replace(tzinfo=ical.zone(zone)).astimezone(ical.zone("")).replace(tzinfo=None) for x in (a, b)); v = dict(v, a=iso(a), b=iso(b), zone=zone)
        old = v.get("id") or ""
        if old and old[0] != v["cal"][0] or (old and old[0] == "d" and self.get(old, v["key"])["cal"] != v["cal"]):  # in einen anderen Kalender: neu anlegen, dann alt entfernen
            if self.get(old, v["key"])["rrule"] and how != "all":
                raise Ask("Einzelne Termine einer Serie lassen sich nicht in einen anderen Kalender verschieben.")
            if self.get(old, v["key"])["rrule"]:
                first = self.series_start(old); d = b - a; a = datetime.combine(first, a.time()); b = a + d; v = dict(v, a=iso(a), b=iso(b))
            v = self.back(v, a, b); r = self.save(dict(v, id="", key="", link=self.link(old)), "all"); self.delete(old, v["key"], "all", True); return r
        ln = v.get("link") or bezug.link(self.s, v.get("from"))
        if v["cal"][0] == "d":
            return self.save_device(v, how, a, b, ln)
        z = ical.local_tz_name()
        n = dict(calendar_id=int(v["cal"][1:]), summary=v["title"].strip() or "(ohne Titel)", location=v["loc"], description=v["desc"], allday=int(v["allday"]), rrule=v.get("rrule", ""), reminder=int(v["reminder"]), status=v["status"], private=int(v["private"]), category=v["category"], attendees=v.get("attendees", []))
        tz = "" if v["allday"] else zone or z; back = lambda d: d.date().isoformat() if v["allday"] else d.replace(tzinfo=ical.zone("")).astimezone(ical.zone(tz)).replace(tzinfo=None).isoformat()
        if not old:
            i = self.put(dict(n, **ln, uid=f"{uuid.uuid4()}@zugpost", start=back(a), end=back(b), tz=tz)); return self.ask_invite(i)
        e = dict(self.s.one("SELECT * FROM events WHERE id=?", int(old[1:]))); e["attendees"] = json.loads(e["attendees"]); seq = (e["sequence"] or 0) + 1; tz = "" if v["allday"] else zone or e["tz"] or z
        n.update(start=back(a), end=back(b), tz=tz, sequence=seq); other = not v["allday"] and not e["allday"] and ical.zone(tz).key != ical.zone(e["tz"]).key
        if how == "all" or not e["rrule"]:
            if e["rrule"] and v["key"]:  # Verschiebung des angezeigten Vorkommens auf den Beginn der Serie übertragen
                oa, _ = self.times(dict(e, **self.shift(e, v["key"]))); sa, _ = self.times(e); da = a - oa; na = sa + da; n.update(start=back(na), end=back(na + (b - a)))
            if e["rrule"] and (n["rrule"] != e["rrule"] or n["start"] != e["start"] or other):
                n["exdates"] = "[]"; self.s.run("DELETE FROM events WHERE calendar_id=? AND uid=? AND recurrence_id!=''", e["calendar_id"], e["uid"])
            if n["start"] != e["start"] or other or n["reminder"] != e["reminder"]:
                n["reminded"] = 0
            i = self.put(n, e["id"])
            if n["calendar_id"] != e["calendar_id"]:
                self.s.run("UPDATE events SET calendar_id=? WHERE uid=? AND calendar_id=?", n["calendar_id"], e["uid"], e["calendar_id"])
        elif how == "one":
            i = self.put({**e, **n, "rrule": "", "exdates": "[]", "recurrence_id": self.rid(e, v["key"]), "reminded": 0, "calendar_id": e["calendar_id"]})
        else:
            rr = n["rrule"]; m = re.search(r"COUNT=(\d+)", rr)
            if m and rr == e["rrule"]:
                past = len(ical.expand({**e, "exdates": "[]"}, datetime.fromisoformat(e["start"]) - timedelta(days=2), self.times({**e, **self.shift(e, v["key"])})[0])); rr = rr.replace(m[0], f"COUNT={max(1, int(m[1]) - past)}")
            i = self.put({**e, **n, "rrule": rr, "exdates": "[]", "uid": f"{uuid.uuid4()}@zugpost", "sequence": 0, "reminded": 0}); self.end_series(e, v["key"])
        return self.ask_invite(i)

    def back(self, v, a, b):
        """Ortszeiten wieder in die gewählte Zeitzone, bevor save() sie noch einmal liest"""
        z = v.get("zone")
        if not z or v["allday"]:
            return v
        f = lambda d: iso(d.replace(tzinfo=ical.zone("")).astimezone(ical.zone(z)).replace(tzinfo=None)); return dict(v, a=f(a), b=f(b))

    def link(self, id):
        r = self.s.one("SELECT * FROM dlinks WHERE event=?" if id[0] == "d" else "SELECT * FROM events WHERE id=?", int(id[1:])); return {k: r[k] for k in bezug.KEYS} if r and r["mail"] else {}

    def save_device(self, v, how, a, b, ln=None):
        ms = lambda d: int(d.replace(tzinfo=timezone.utc if v["allday"] else ical.zone("")).timestamp() * 1000); d = dict(id=int(v["id"][1:]) if v.get("id") else 0, key=int(v.get("key") or 0), cal=int(v["cal"][1:]), title=v["title"].strip() or "(ohne Titel)", loc=v["loc"], desc=v["desc"], allday=v["allday"], begin=ms(a), end=ms(b), rrule=v.get("rrule", ""), reminder=int(v["reminder"]), free=v["status"] == "free", tz="UTC" if v["allday"] else v.get("zone") or ical.local_tz_name(), zone=bool(v.get("zone")), how=how)
        if d["id"] and how == "rest":
            old = json.loads(self.b.cal_event(d["id"])); d["rrule"] = self.rest_rule(old, d["key"], d["rrule"]); d["oldrule"] = self.until(old, d["key"])
        r = json.loads(self.b.cal_save(json.dumps(d)))
        if r.get("error"):
            raise Ask(r["error"])
        ln = ln or (d["id"] and self.link(v["id"]))
        if ln and r.get("id"):
            self.s.run("INSERT OR REPLACE INTO dlinks VALUES(?,?,?,?)", r["id"], *[ln[k] for k in bezug.KEYS])
        return {}

    def until(self, old, key):
        t = datetime.fromtimestamp(key / 1000, timezone.utc); u = (t - timedelta(days=1)).strftime("%Y%m%d") if old["allday"] else (t - timedelta(seconds=1)).strftime("%Y%m%dT%H%M%SZ"); return re.sub(r";?(UNTIL|COUNT)=[^;]*", "", old["rrule"]) + ";UNTIL=" + u

    def rest_rule(self, old, key, rule):
        m = re.search(r"COUNT=(\d+)", rule)
        if not m or rule != old["rrule"]:
            return rule
        z = "UTC" if old["allday"] else old["tz"] or ical.local_tz_name(); f = lambda x: datetime.fromtimestamp(x / 1000, ical.zone(z)).replace(tzinfo=None); s = f(old["start"]); past = len([1 for _ in ical.rrulestr(rule, dtstart=s).between(s, f(key), inc=True)]) - 1; return rule.replace(m[0], f"COUNT={max(1, int(m[1]) - past)}")

    def series_start(self, id):
        if id[0] == "d":
            r = json.loads(self.b.cal_event(int(id[1:]))); return datetime.fromtimestamp(r["start"] / 1000, timezone.utc if r["allday"] else ical.zone("")).date()
        return self.times(self.s.one("SELECT * FROM events WHERE id=?", int(id[1:])))[0].date()

    def move(self, id, key, a, b, how):
        """Ziehen im Kalender: nur die Zeit ändern"""
        v = self.get(id, key); da = (datetime.fromisoformat(a).date() - datetime.fromisoformat(v["a"]).date()).days; v.update(a=a, b=b)
        if v["rrule"] and how != "one" and da:
            r = shift_rule(v["rrule"], da)
            if r is None:
                raise Ask("Diese Serie ist an feste Tage gebunden. Bitte den Termin öffnen und die Wiederholung neu wählen.")
            v["rrule"] = r
        return self.save(v, how)

    def shift(self, e, key):
        d = datetime.fromisoformat(e["end"]) - datetime.fromisoformat(e["start"]); b = datetime.fromisoformat(key) + d; return dict(start=key, end=b.date().isoformat() if e["allday"] else b.isoformat())

    def end_series(self, e, key):
        r = self.rid(e, key); self.s.run("DELETE FROM events WHERE calendar_id=? AND uid=? AND recurrence_id!='' AND recurrence_id>=?", e["calendar_id"], e["uid"], r)
        if key == e["start"]:
            self.s.run("DELETE FROM events WHERE id=?", e["id"])
        else:
            d = datetime.fromisoformat(key); u = (d - timedelta(days=1)).strftime("%Y%m%d") if e["allday"] else (d.replace(tzinfo=ical.zone(e["tz"])).astimezone(timezone.utc) - timedelta(seconds=1)).strftime("%Y%m%dT%H%M%SZ"); self.s.update("events", e["id"], rrule=re.sub(r";?(UNTIL|COUNT)=[^;]*", "", e["rrule"]) + ";UNTIL=" + u)

    def delete(self, id, key, how="all", quiet=False):
        if id[0] == "d":
            old = json.loads(self.b.cal_event(int(id[1:]))); d = dict(id=int(id[1:]), key=int(key or 0), how=how if old["rrule"] else "all", delete=True)
            if d["how"] == "rest":
                d["oldrule"] = self.until(old, d["key"]); d["how"] = "all" if d["key"] <= old["start"] else "rest"
            r = json.loads(self.b.cal_save(json.dumps(d)))
            if r.get("error"):
                raise Ask(r["error"])
            d["how"] == "all" and self.s.run("DELETE FROM dlinks WHERE event=?", d["id"])
            return {}
        e = self.s.one("SELECT * FROM events WHERE id=?", int(id[1:]))
        if not e:
            return {}
        n = dict(e); at = json.loads(e["attendees"]); acc = self.mine(e)
        if how == "one" and e["rrule"]:
            self.s.update("events", e["id"], exdates=json.dumps(sorted(set(json.loads(e["exdates"])) | {key}))); n.update(self.shift(e, key), rrule="", exdates="[]", recurrence_id=self.rid(e, key))
        elif how == "rest" and e["rrule"] and key != e["start"]:
            self.end_series(e, key)
        elif e["recurrence_id"]:
            self.s.run("DELETE FROM events WHERE id=?", e["id"]); par = self.s.one("SELECT * FROM events WHERE uid=? AND calendar_id=? AND rrule!=''", e["uid"], e["calendar_id"])
            if par:
                k = e["recurrence_id"] if par["allday"] else datetime.fromisoformat(e["recurrence_id"]).astimezone(ical.zone(par["tz"])).replace(tzinfo=None).isoformat(); self.s.update("events", par["id"], exdates=json.dumps(sorted(set(json.loads(par["exdates"])) | {k})))
        else:
            self.s.run("DELETE FROM events WHERE uid=? AND calendar_id=?", e["uid"], e["calendar_id"])
        if acc and at and not quiet:
            n["sequence"] = (e["sequence"] or 0) + 1; return dict(cancel=json.dumps({k: n[k] for k in FIELDS}), n=len(at)) if how != "rest" else {}
        return {}

    # --- Einladungen ----------------------------------------------------
    def mine(self, e):
        return self.s.one("SELECT * FROM accounts WHERE kind='imap' AND email=? COLLATE NOCASE", e["organizer"]) if e["organizer"] else None

    def ask_invite(self, i):
        e = self.s.one("SELECT * FROM events WHERE id=?", i); at = json.loads(e["attendees"])
        if not at or (e["organizer"] and not self.mine(e)):
            return {}
        acc = self.mine(e) or self.s.one("SELECT * FROM accounts WHERE kind='imap' AND enabled=1 ORDER BY position,id")
        return dict(invite=i, n=len(at), sender=acc["email"], title=e["summary"]) if acc else {}

    def invite(self, i):
        e = self.s.one("SELECT * FROM events WHERE id=?", i); acc = self.mine(e) or self.s.one("SELECT * FROM accounts WHERE kind='imap' AND enabled=1 ORDER BY position,id"); self.s.update("events", i, organizer=acc["email"]); self.mail(acc, dict(self.s.one("SELECT * FROM events WHERE id=?", i)), "REQUEST")

    def cancel(self, text):
        e = json.loads(text); acc = self.mine(e); acc and self.mail(acc, e, "CANCEL")

    def mail(self, acc, e, method):
        to = [(a.get("name", ""), a["email"]) for a in json.loads(e["attendees"])]; t = ("Abgesagt: " if method == "CANCEL" else "Einladung: ") + e["summary"]; body = f"{t}\n\n{self.describe(e)}\n" + (f"Ort: {e['location']}\n" if e["location"] else "") + (f"\n{e['description']}" if e["description"] else "")
        self.m.enqueue(acc, mu.build((acc["realname"], acc["email"]), to, [], [], t, body, calendar=(ical.write_ics([e], method), method)), [x[1] for x in to])

    def reader(self, mid, c):
        """Was über einer Einladung in der Nachricht steht: dict(text, kind, buttons)"""
        text, method = c.calendar; me2, evs = ical.parse_ics(text); method = method or me2
        if not evs:
            return None
        e = evs[0]; when = self.describe(e); mine = {a[0].lower() for a in self.s.all("SELECT email FROM accounts WHERE kind='imap'")}; have = self.s.one("SELECT * FROM events WHERE uid=? AND recurrence_id=?", e["uid"], e["recurrence_id"]); sender = self.s.one("SELECT sender FROM messages WHERE id=?", mid)[0]
        if method == "REPLY":
            a = next((x for x in e["attendees"] if x["email"].lower() == sender), None)
            if have and a:
                at = json.loads(have["attendees"]); hit = [x for x in at if x["email"].lower() == sender]; [x.update(partstat=a["partstat"]) for x in hit]; hit and self.s.update("events", have["id"], attendees=json.dumps(at))
            st = {"ACCEPTED": "hat zugesagt", "DECLINED": "hat abgelehnt", "TENTATIVE": "hat mit Vorbehalt zugesagt"}.get(a["partstat"] if a else "", "hat geantwortet"); return dict(text=f"{sender} {st}: {e['summary']}, {when}", kind="good" if a and a["partstat"] == "ACCEPTED" else "", buttons=[])
        if method == "CANCEL":
            ok = have and sender == (have["organizer"] or "").lower(); return dict(text=f"Abgesagt: {e['summary']}, {when}", kind="bad", buttons=[["Aus Kalender entfernen", "remove"]] if ok else [])
        if method == "COUNTER":
            ok = have and (have["organizer"] or "").lower() in mine and any(x["email"].lower() == sender for x in json.loads(have["attendees"])) and not have["rrule"]
            return dict(text=f"{sender} schlägt für „{e['summary']}“ eine andere Zeit vor: {when}" + (f"\nBisher: {self.describe(have)}" if have else "") + (f"\n{e['description']}" if e["description"] else ""), kind="", buttons=[["Übernehmen", "counter"]] if ok else [])
        if (e["organizer"] or "").lower() in mine:
            return None
        clash = self.conflicts(e); st = {"ACCEPTED": "Du hast zugesagt.", "TENTATIVE": "Du hast mit Vorbehalt zugesagt.", "DECLINED": "Du hast abgelehnt."}.get(have["partstat"] if have else self.s.get("answers", {}).get(e["uid"], ""), "")
        return dict(text=f"Einladung: {e['summary']}\n{when}" + (f"\nOrt: {e['location']}" if e["location"] else "") + (f"\nÜberschneidet sich mit: {', '.join(clash)}" if clash else "") + (f"\n{st}" if st else ""), kind="", day=self.times(e)[0].date().isoformat(), buttons=([[u[0], "url:" + u[1]]] if (u := ical.meeting(e)) else []) + ([["Zusagen", "ACCEPTED"], ["Vorbehalt", "TENTATIVE"], ["Ablehnen", "DECLINED"]] if method == "REQUEST" else [["In den Kalender", "import"]]))

    def answer(self, mid, what):
        c = mu.Content(mu.parse(self.s.raw(mid))); evs = ical.parse_ics(c.calendar[0])[1]; e = evs[0]
        if what == "import":
            return self.import_events(evs)
        have = self.s.one("SELECT * FROM events WHERE uid=? AND recurrence_id=?", e["uid"], e["recurrence_id"])
        if what == "remove":
            self.remove_uid(e["uid"], e["recurrence_id"]); return 1
        if what == "counter":
            a, b = self.times(e); z = ical.zone(have["tz"]); f = lambda d: d.replace(tzinfo=ical.zone("")).astimezone(z).replace(tzinfo=None).isoformat(); self.put({"calendar_id": have["calendar_id"]}, have["id"], start=f(a), end=f(b), sequence=(have["sequence"] or 0) + 1, reminded=0); self.invite(have["id"]); return 1
        self.rsvp(mid, evs, what); return 1

    def rsvp(self, mid, evs, st):
        acc = self.s.account_of(mid); e = evs[0]
        if acc["kind"] != "imap":
            raise Ask("Die Nachricht liegt in einem lokalen Ordner ohne E-Mail-Konto.")
        mine = {a[0].lower() for a in self.s.all("SELECT email FROM accounts WHERE kind='imap'")}; me = next((a["email"] for a in e["attendees"] if a["email"].lower() in mine), acc["email"])
        for x in evs:
            [a.update(partstat=st) for a in x["attendees"] if a["email"].lower() == me.lower()]
        self.remove_uid(e["uid"]); a, b = self.times(e); known = any(o["uid"] == e["uid"] for o in self.occurrences(a, b, True))  # Google legt Einladungen oft schon selbst an
        ans = self.s.get("answers", {}); ans[e["uid"]] = st; self.s.set("answers", dict(list(ans.items())[-300:]))
        if not known and (st != "DECLINED" or self.s.get("keep_declined", False)):
            for x in evs:
                x["status"] = {"ACCEPTED": x["status"], "TENTATIVE": "tentative", "DECLINED": "free"}[st]; x["reminder"] = x["reminder"] if x["reminder"] >= 0 else self.s.get("default_reminder", 15); self.put(x, partstat=st)
        bezug.by_uid(self.s, e["uid"], mid)
        if mu.valid_address(e["organizer"]):
            r = {**e, "attendees": [{"email": me, "name": acc["realname"], "partstat": st}]}; w = {"ACCEPTED": "Zugesagt", "TENTATIVE": "Mit Vorbehalt", "DECLINED": "Abgelehnt"}[st]
            self.m.enqueue(acc, mu.build((acc["realname"], acc["email"]), [("", e["organizer"])], [], [], f"{w}: {e['summary']}", f"{w}: {e['summary']}", calendar=(ical.write_ics([r], "REPLY"), "REPLY")), [e["organizer"]])

    def auto_answer(self, ids):
        how = self.s.get("auto_invites", ""); known = {e.lower() for r in self.s.all("SELECT emails FROM contacts") for e in json.loads(r[0])}; mine = {a[0].lower() for a in self.s.all("SELECT email FROM accounts WHERE kind='imap'")}
        for i in ids if how else ():
            m = self.s.one("SELECT m.sender,f.role FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.id=? AND m.deleted=0", i)
            if not m or m["role"] in ("junk", "trash", "sent") or m["sender"] not in known:
                continue
            c = mu.Content(mu.parse(self.s.raw(i)))
            if not c.calendar:
                continue
            me, evs = ical.parse_ics(c.calendar[0])
            if (c.calendar[1] or me) != "REQUEST" or not evs or (evs[0]["organizer"] or "").lower() != m["sender"] or m["sender"] in mine or not any(a["email"].lower() in mine for a in evs[0]["attendees"]) or self.s.get("answers", {}).get(evs[0]["uid"]):
                continue
            busy = self.conflicts(evs[0])
            if not busy or how == "decline":
                self.rsvp(i, evs, "DECLINED" if busy else "ACCEPTED")

    def remove_uid(self, uid, rid=None):
        L = "AND calendar_id IN (SELECT id FROM calendars WHERE kind='local')"
        if rid:
            par = self.s.one(f"SELECT * FROM events WHERE uid=? AND rrule!='' {L}", uid); self.s.run(f"DELETE FROM events WHERE uid=? AND recurrence_id=? {L}", uid, rid)
            if par:
                k = rid if par["allday"] else datetime.fromisoformat(rid).astimezone(ical.zone(par["tz"])).replace(tzinfo=None).isoformat(); self.s.update("events", par["id"], exdates=json.dumps(json.loads(par["exdates"]) + [k]))
        else:
            self.s.run(f"DELETE FROM events WHERE uid=? {L}", uid)

    def import_events(self, evs):
        cal = self.s.one("SELECT id FROM calendars WHERE kind='local' ORDER BY id")[0]
        for e in evs:
            old = self.s.one("SELECT id FROM events WHERE uid=? AND recurrence_id=? AND calendar_id=?", e["uid"], e["recurrence_id"], cal); self.put(e, old and old[0], calendar_id=cal)
        return len(evs)


WD = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]


def shift_rule(rule, days):
    """Wochentage einer Serie um ganze Tage mitverschieben. None, wenn das nicht eindeutig geht."""
    if not days or "BY" not in rule:
        return rule
    m = re.search(r"BYDAY=([A-Z,]+)(?=;|$)", rule)
    if "FREQ=WEEKLY" not in rule or not m or re.search(r"BY(?!DAY)", rule):
        return None
    ds = {WD[(WD.index(d) + days) % 7] for d in m[1].split(",")}; return rule.replace(m[0], "BYDAY=" + ",".join(d for d in WD if d in ds))
