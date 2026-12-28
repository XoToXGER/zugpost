"""Nachbau der Kalender-Schnittstelle von Microsoft Graph. Speichert wie der Google-Nachbau, spricht aber das Format von Graph (eigene Umrechnung)."""
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from fake_google import UTC, Err, Google, inst

ME = "kim@gmail.com"; BER = "W. Europe Standard Time"; D7 = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]; S2 = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
READONLY = {"id", "changeKey", "iCalUId", "type", "organizer", "isOrganizer", "responseStatus", "seriesMasterId", "originalStart", "occurrenceId"}


class Graph(Google):
    def __init__(self):
        self.P = {}; super().__init__()

    quiet = False  # beim Wiederholen: False = 409, True = den vorhandenen Termin liefern

    def key(self, c, e):
        """In Exchange stecken Ausnahmen in der Serie: Jede Änderung daran ändert auch den Schlüssel der Serie"""
        return "K" + str(max([e["_seq"]] + [x["_seq"] for x in self.ev[c].values() if x.get("recurringEventId") == e["id"]]) if "_seq" in e else e["etag"])

    def t(self, d):
        return {"dateTime": (d["date"] + "T00:00:00" if "date" in d else inst(d).strftime("%Y-%m-%dT%H:%M:%S")) + ".0000000", "timeZone": "UTC"}

    def rule(self, m):
        o = dict(x.split("=") for x in m["recurrence"][0][6:].split(";")); a = datetime.fromisoformat(m["start"].get("date") or m["start"]["dateTime"]); p = dict(interval=int(o.get("INTERVAL", 1)), month=0, dayOfMonth=0, firstDayOfWeek="sunday", index="first")
        if o["FREQ"] == "DAILY": p["type"] = "daily"
        elif o["FREQ"] == "WEEKLY": p.update(type="weekly", firstDayOfWeek="monday", daysOfWeek=[D7[S2.index(x)] for x in o["BYDAY"].split(",")] if "BYDAY" in o else [D7[a.weekday()]])
        elif "BYDAY" in o: p.update(type="relativeMonthly", index=dict(zip("1234", ("first", "second", "third", "fourth"))).get(o["BYDAY"][0], "last"), daysOfWeek=[D7[S2.index(o["BYDAY"][-2:])]])
        else: p.update(type="absoluteMonthly", dayOfMonth=int(o.get("BYMONTHDAY", a.day)))
        g = dict(type="noEnd", startDate=a.date().isoformat(), endDate="0001-01-01", numberOfOccurrences=0, recurrenceTimeZone=BER)
        if "COUNT" in o: g.update(type="numbered", numberOfOccurrences=int(o["COUNT"]))
        if "UNTIL" in o:
            u = o["UNTIL"]; d = datetime.strptime(u[:15], "%Y%m%dT%H%M%S").replace(tzinfo=UTC).astimezone(ZoneInfo("Europe/Berlin")) if "T" in u else datetime.strptime(u, "%Y%m%d"); g.update(type="endDate", endDate=((d - timedelta(days=1)) if "T" in u and d.time() < a.time() else d).date().isoformat())
        return dict(pattern=p, range=g)

    def g2m(self, c, e, sel):
        show = "free" if e.get("transparency") == "transparent" else e.get("_show", "tentative" if e["status"] == "tentative" else "busy"); st = {"accepted": "accepted", "declined": "declined", "tentative": "tentativelyAccepted"}; org = (e.get("organizer") or {}).get("email", ME); at = e.get("attendees") or []; me = next((a for a in at if a["email"] == ME), {})
        ov = [o for o in (e.get("reminders") or {}).get("overrides", [])]; r = dict(id=e["id"], changeKey=self.key(c, e), type="seriesMaster" if e.get("recurrence") else "exception" if "recurringEventId" in e and e["id"] in self.ev[c] else "occurrence" if "recurringEventId" in e else "singleInstance", subject=e.get("summary", ""), body={"contentType": "text", "content": e.get("description", "") + "\r\n"}, start=self.t(e["start"]), end=self.t(e["end"]),
             isAllDay="date" in e["start"], originalStartTimeZone=BER, location={"displayName": e.get("location", ""), "locationType": "default"}, showAs=show, sensitivity="private" if e.get("visibility") == "private" else "normal", categories=e.get("_cat", []), isReminderOn=bool(ov), reminderMinutesBeforeStart=ov[0]["minutes"] if ov else 15,
             attendees=[{"type": "optional" if a.get("optional") else "required", "status": {"response": st.get(a.get("responseStatus"), "none")}, "emailAddress": {"address": a["email"], "name": a.get("displayName") or a["email"]}} for a in at], organizer={"emailAddress": {"address": org, "name": org}}, isOrganizer=org == ME, responseStatus={"response": "organizer" if org == ME else st.get(me.get("responseStatus"), "notResponded")},
             recurrence=self.rule(e) if e.get("recurrence") else None, seriesMasterId=e.get("recurringEventId"), iCalUId=e["iCalUID"] if "recurringEventId" not in e else "anders-" + e["id"], isOnlineMeeting=bool(e.get("_online")))
        if "recurringEventId" in e:
            o = e["originalStartTime"]; r["originalStart"] = self.t(o)["dateTime"] + "Z"; r["occurrenceId"] = self.oid(e)
        if "_tx" in e: r["transactionId"] = e["_tx"]
        return {k: v for k, v in r.items() if k in sel}

    def oid(self, e):
        o = e["originalStartTime"]; return f"OID.{e['recurringEventId']}." + (o.get("date") or inst(o).astimezone(ZoneInfo("Europe/Berlin")).date().isoformat())

    def m2g(self, b, old):
        assert not READONLY & set(b), b; x = {}; T = {"subject": "summary"}; z = lambda d: {"dateTime": d["dateTime"], "timeZone": {BER: "Europe/Berlin"}.get(d["timeZone"], d["timeZone"])}
        for k, v in b.items():
            if k in T: x[T[k]] = v
            elif k == "location": x["location"] = v["displayName"]
            elif k == "body": x["description"] = v["content"]
            elif k in ("start", "end"):
                ad = b["isAllDay"]; assert not ad or v["dateTime"].endswith("T00:00:00"); x[k] = {"date": v["dateTime"][:10], "dateTime": None, "timeZone": None} if ad else {"date": None, **z(v)}
            elif k == "showAs": old["_show"] = v; x.update(transparency="transparent" if v == "free" else "opaque", status="tentative" if v == "tentative" else "confirmed")
            elif k == "sensitivity": x["visibility"] = "private" if v == "private" else "default"
            elif k == "categories": old["_cat"] = v
            elif k == "isReminderOn": x["reminders"] = {"useDefault": False, "overrides": [{"method": "popup", "minutes": b["reminderMinutesBeforeStart"]}] if v else []}
            elif k == "attendees": x["attendees"] = [{"email": a["emailAddress"]["address"], "displayName": a["emailAddress"]["name"], "optional": a["type"] == "optional", "responseStatus": "needsAction"} for a in v]
            elif k == "recurrence": x["recurrence"] = [self.rrule(v, b.get("start") or old["start"], b.get("isAllDay", "date" in old.get("start", {})))] if v else None
            else: assert k in ("isAllDay", "reminderMinutesBeforeStart", "transactionId"), k
        return x

    def rrule(self, r, start, ad):
        p, g = r["pattern"], r["range"]; d = [S2[D7.index(x)] for x in p.get("daysOfWeek", [])]; t = p["type"]; o = "FREQ=" + ("DAILY" if t == "daily" else "WEEKLY" if t == "weekly" else "MONTHLY"); n = p["interval"]; o += f";INTERVAL={n}" if n > 1 else ""; day = (start.get("dateTime") or start["date"])[:10]; assert g["startDate"] == day, (g, day)
        if t == "weekly": assert d; o += ";BYDAY=" + ",".join(d)
        elif t == "relativeMonthly": o += ";BYDAY=" + {"first": "1", "second": "2", "third": "3", "fourth": "4", "last": "-1"}[p["index"]] + d[0]
        elif t == "absoluteMonthly": assert int(day[-2:]) == p["dayOfMonth"]; o += f";BYMONTHDAY={p['dayOfMonth']}"
        if g["type"] == "numbered": o += f";COUNT={g['numberOfOccurrences']}"
        if g["type"] == "endDate": assert g["endDate"] >= day; e = g["endDate"].replace("-", ""); o += ";UNTIL=" + (e if ad else datetime.strptime(e + "235959", "%Y%m%d%H%M%S").replace(tzinfo=ZoneInfo("Europe/Berlin")).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ"))
        return "RRULE:" + o

    def where(self, i):
        for c in self.ev:
            try:
                e = self.find(c, i)
                if e["status"] != "cancelled": return c, e
            except Err: pass
        raise Err(404, "ErrorItemNotFound")

    def person(self, folder="", **kw):
        self.seq += 1; i = f"p{self.seq}/+="; e = dict(displayName="", givenName="", surname="", emailAddresses=[], mobilePhone=None, homePhones=[], businessPhones=[], companyName=None, jobTitle=None, homeAddress={}, businessAddress={}, otherAddress={}, birthday=None, personalNotes="", middleName="Q", assistantName="bleibt"); e.update(kw, id=i, changeKey=f"C{self.seq}", _f=folder); self.P[i] = e; return i

    def people(self, meth, p, q, b):
        sel = set((q.get("$select") or "id").split(",")); out = lambda e: {k: v for k, v in e.items() if k in sel}
        if p[1] == "contactFolders" and len(p) == 2: return {"value": [{"id": "F/1"}]}
        if len(p) == 4 or len(p) == 2 and meth == "GET":
            L = [e for e in self.P.values() if e["_f"] == (p[2] if len(p) == 4 else "")]; o = int(q.get("$skip", 0)); r = {"value": [out(e) for e in L[o:o + self.page]]}
            if o + self.page < len(L): r["@odata.nextLink"] = f"{self.url}/" + "/".join(x.replace("/", "%2F") for x in p) + f"?$select={q['$select']}&$skip={o + self.page}"
            return r
        ok = {"displayName", "givenName", "surname", "emailAddresses", "mobilePhone", "homePhones", "businessPhones", "companyName", "jobTitle", "homeAddress", "businessAddress", "otherAddress", "birthday", "personalNotes"}
        if meth in ("POST", "PATCH"):
            assert not set(b) - ok, b; assert len(b.get("emailAddresses", [])) <= 3 and len(b.get("homePhones", [])) <= 2 and len(b.get("businessPhones", [])) <= 2
            assert meth == "POST" or "displayName" in b
        if meth == "POST": return {"id": self.person(**b)}
        e = self.P.get(p[2])
        if not e: raise Err(404, "ErrorItemNotFound")
        if meth == "GET": return out(e)
        if meth == "DELETE": del self.P[p[2]]; return {}
        self.edit(p[2], **b); return {}

    def edit(self, i, **kw):
        self.seq += 1; self.P[i].update(kw, changeKey=f"C{self.seq}")

    def route(self, meth, p, q, b, etag):
        if p[1] in ("contacts", "contactFolders"): return self.people(meth, p, q, b)
        sel = set((q.get("$select") or "id").split(",")); top = min(int(q.get("$top", 10)), self.page)
        if p == ["me", "calendars"]:
            return {"value": [dict(id=i, name=c["summary"], canEdit=c["accessRole"] == "owner", isDefaultCalendar=bool(c.get("primary")), hexColor="") for i, c in self.cals.items()]}
        if p[1] == "calendars":
            c = p[2]
            if meth == "GET":
                L = sorted((e for e in self.ev[c].values() if e["status"] != "cancelled" and "recurringEventId" not in e), key=lambda e: e["id"]); o = int(q.get("$skip", 0)); r = {"value": [self.g2m(c, e, sel) for e in L[o:o + top]]}
                if o + top < len(L): r["@odata.nextLink"] = f"{self.url}/me/calendars/{c.replace('@', '%40')}/events?$select={q['$select']}&$top={q['$top']}&$skip={o + top}"
                return r
            if self.cals[c]["accessRole"] != "owner": raise Err(403, "ErrorAccessDenied")
            tx = b.get("transactionId"); had = next((e for e in self.ev[c].values() if tx and e.get("_tx") == tx and e["status"] != "cancelled"), None)
            if had:
                if self.quiet: return self.g2m(c, had, {"id"})
                raise Err(409, "ErrorDuplicateTransactionId")
            x = {}; g = {k: v for k, v in self.m2g(b, x).items() if v is not None}; g = {k: {a: w for a, w in v.items() if w is not None} if k in ("start", "end") else v for k, v in g.items()}; e = self.insert(c, {**g, "id": f"m{self.seq}graph"}, False, "all"); self.ev[c][e["id"]].update(x, _tx=tx); return {"id": e["id"]}
        c, e = self.where(p[2]); write = meth != "GET"
        if write and self.cals[c]["accessRole"] != "owner": raise Err(403, "ErrorAccessDenied")
        if len(p) == 4 and p[3] == "instances":
            lo, hi = (datetime.fromisoformat(q[k].replace("Z", "+00:00")) for k in ("startDateTime", "endDateTime")); out = []
            for o in self.starts(e):
                x = self.ev[c].get(self.iid(e, o)) or self.virtual(e, o); u = inst(x["start"]) if x["status"] != "cancelled" else None
                if u and lo <= (datetime.fromisoformat(u).replace(tzinfo=UTC) if isinstance(u, str) else u) < hi: out.append(self.g2m(c, x, sel))
            return {"value": out[:50]}
        if len(p) == 4:  # antworten
            assert e["organizer"]["email"] != ME; st = {"accept": "accepted", "decline": "declined", "tentativelyAccept": "tentative"}[p[3]]; at = [{**a, "responseStatus": st} if a["email"] == ME else a for a in e["attendees"]]; self.patch(c, e["id"], {"attendees": at}, None, "all" if b["sendResponse"] else "none"); st == "declined" and self.delete(c, e["id"]); return {}
        if meth == "GET":
            r = self.g2m(c, e, sel)
            if sel & {"exceptionOccurrences", "cancelledOccurrences"}:
                assert e.get("recurrence") and q["$expand"] == "exceptionOccurrences"; K = [x for x in self.ev[c].values() if x.get("recurringEventId") == e["id"]]; r["exceptionOccurrences"] = [self.g2m(c, x, sel if self.seq % 2 else {"id", "subject", "occurrenceId", "start", "end"}) for x in K if x["status"] != "cancelled"]; r["cancelledOccurrences"] = [self.oid(x) for x in K if x["status"] == "cancelled"]
            return r
        if meth == "DELETE":
            return self.delete(c, e["id"], None, "all")
        if e.get("recurrence") and "start" in b: assert "recurrence" in b
        x = {**e}; g = self.m2g(b, x); self.patch(c, e["id"], g, None, "all"); self.ev[c][e["id"]].update({k: x[k] for k in ("_show", "_cat") if k in x}); return {}
