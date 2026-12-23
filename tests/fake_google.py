"""Nachbau der Google Calendar API v3 nach der öffentlichen Beschreibung, mit einstellbaren Störungen."""
import json, random, re, threading, urllib.parse
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo
from dateutil.rrule import rrulestr

UTC = timezone.utc


class Err(Exception):
    def __init__(self, code, reason="x"):
        self.code, self.reason = code, reason


def inst(d):
    if d.get("date"):
        return d["date"]
    t = datetime.fromisoformat(d["dateTime"].replace("Z", "+00:00"))
    return (t if t.tzinfo else t.replace(tzinfo=ZoneInfo(d["timeZone"]))).astimezone(UTC)


def norm(d):
    d = {k: v for k, v in d.items() if v is not None}
    if "date" in d:
        if "dateTime" in d:
            raise Err(400, "invalid")
        date.fromisoformat(d["date"]); return {"date": d["date"]}
    z = d.get("timeZone", "Europe/Berlin"); return {"dateTime": inst({**d, "timeZone": z}).astimezone(ZoneInfo(z)).isoformat(), "timeZone": z}


class Google:
    def __init__(self):
        self.cals = {"kim@gmail.com": dict(summary="kim@gmail.com", primary=True, selected=True, accessRole="owner"), "team@group.calendar.google.com": dict(summary="Team", accessRole="reader", selected=True)}
        self.ev = {c: {} for c in self.cals}; self.seq = 0; self.minseq = 0; self.faults, self.rnd, self.lock, self.mails, self.token, self.revoked, self.page = 0, random.Random(1), threading.RLock(), [], "T1", False, 3; self.log = []; self.hook = None
        g = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def go(h):
                n = int(h.headers.get("Content-Length") or 0); body = h.rfile.read(n); u = urllib.parse.urlparse(h.path); q = dict(urllib.parse.parse_qsl(u.query))
                f = g.rnd.random() < g.faults and g.rnd.choice(["503", "drop", "lost", "429"])
                try:
                    if f in ("503", "429") and u.path != "/token":
                        raise Err(int(f), "backendError" if f == "503" else "rateLimitExceeded")
                    if f == "drop":
                        h.connection.close(); return
                    if u.path == "/token":
                        r = g.tok(dict(urllib.parse.parse_qsl(body.decode())))
                    elif h.headers.get("Authorization") != "Bearer " + g.token:
                        raise Err(401, "authError")
                    else:
                        g.log.append((h.command, u.path.split("/events")[-1])); hk = g.hook; hk and hk(h.command, u.path)
                        with g.lock:
                            r = g.route(h.command, [urllib.parse.unquote(x) for x in u.path.strip("/").split("/")], q, json.loads(body) if body else None, h.headers.get("If-Match"))
                    if f == "lost":  # ausgeführt, aber die Antwort kommt nicht an
                        h.connection.close(); return
                    code = 200
                except Err as e:
                    code, r = e.code, ({"error": e.reason} if u.path == "/token" else {"error": {"code": e.code, "message": e.reason, "errors": [{"reason": e.reason}]}})
                b = json.dumps(r).encode() if r is not None else b""; h.send_response(code); h.send_header("Content-Length", str(len(b))); h.end_headers(); h.wfile.write(b)
            do_GET = do_POST = do_PATCH = do_DELETE = go

            def log_message(h, *a):
                pass
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H); self.srv.daemon_threads = True; self.srv.handle_error = lambda *a: None; threading.Thread(target=self.srv.serve_forever, daemon=True).start(); self.url = f"http://127.0.0.1:{self.srv.server_port}"

    def tok(self, f):
        if f["grant_type"] == "refresh_token" and (self.revoked or f["refresh_token"] != "R"):
            raise Err(400, "invalid_grant")
        return dict(access_token=self.token, refresh_token="R", expires_in=3600, scope="https://www.googleapis.com/auth/calendar.events https://www.googleapis.com/auth/calendar.calendarlist.readonly")

    def stamp(self, e):
        self.seq += 1; e["_seq"] = self.seq; e["etag"] = f'"{self.seq}"'; return e

    def out(self, e):
        if e["status"] == "cancelled":
            return {k: e[k] for k in ("id", "status", "etag", "recurringEventId", "originalStartTime") if k in e}
        r = {k: v for k, v in e.items() if not k.startswith("_")}; r["reminders"] = r.get("reminders") or {"useDefault": True}; r.setdefault("organizer", {"email": "kim@gmail.com", "self": True}); return r

    def starts(self, m):
        """Alle ursprünglichen Beginne einer Serie bis 2032."""
        s = m["start"]; ad = "date" in s; z = None if ad else ZoneInfo(s["timeZone"]); d0 = datetime.fromisoformat(s["date"]) if ad else inst(s).astimezone(z).replace(tzinfo=None); out = []; ex = set()
        for l in m.get("recurrence") or []:
            if l.startswith("EXDATE"):
                v = l.split(":", 1)[1]; ex |= {datetime.strptime(x[:15], "%Y%m%dT%H%M%S") if "T" in x else datetime.strptime(x, "%Y%m%d") for x in v.split(",")}
        rule = next(l[6:] for l in m["recurrence"] if l.startswith("RRULE:")); u = re.search(r"UNTIL=(\d{8})(T\d{6}Z)?", rule)
        if u:
            if bool(u[2]) == ad:
                raise Err(400, "invalid UNTIL")
            t = datetime.strptime(u[1] + u[2], "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC).astimezone(z).replace(tzinfo=None) if u[2] else datetime.strptime(u[1], "%Y%m%d"); rule = rule.replace(u[0], "UNTIL=" + t.strftime("%Y%m%dT%H%M%S"))
        for d in rrulestr(rule, dtstart=d0).xafter(d0, inc=True):
            if d.year > 2029:
                break
            if d not in ex:
                out.append({"date": d.date().isoformat()} if ad else {"dateTime": d.replace(tzinfo=z).isoformat(), "timeZone": s["timeZone"]})
        return out

    def iid(self, m, o):
        x = inst(o); return m["id"] + "_" + (x.replace("-", "") if isinstance(x, str) else x.strftime("%Y%m%dT%H%M%SZ"))

    def virtual(self, m, o):
        a, b = m["start"], m["end"]; e = {k: v for k, v in m.items() if k not in ("recurrence", "id", "etag", "_seq")}
        if "date" in a:
            n = date.fromisoformat(b["date"]) - date.fromisoformat(a["date"]); end = {"date": (date.fromisoformat(o["date"]) + n).isoformat()}
        else:
            end = norm({"dateTime": (inst(o) + (inst(b) - inst(a))).isoformat(), "timeZone": a["timeZone"]})
        return {**e, "id": self.iid(m, o), "recurringEventId": m["id"], "originalStartTime": o, "start": o, "end": end, "etag": m["etag"], "status": "confirmed" if m["status"] != "tentative" else "tentative"}

    def find(self, c, i):
        E = self.ev[c]
        if i in E:
            return E[i]
        m = E.get(i.rsplit("_", 1)[0])
        if m and m["status"] != "cancelled" and m.get("recurrence"):
            for o in self.starts(m):
                if self.iid(m, o) == i:
                    return self.virtual(m, o)
        raise Err(404, "notFound")

    def check(self, e, new):
        for k in ("start", "end"):
            e[k] = norm(e[k])
        if ("date" in e["start"]) != ("date" in e["end"]) or inst(e["end"]) < inst(e["start"]) or ("date" in e["start"] and inst(e["end"]) <= inst(e["start"])):
            raise Err(400, "timeRangeEmpty")
        if e.get("recurrence"):
            assert all(l.startswith(("RRULE:", "EXDATE", "RDATE")) for l in e["recurrence"]); self.starts(e)
        for a in e.get("attendees") or []:
            a["self"] = a["email"] == "kim@gmail.com"
        return e

    def patch(self, c, i, b, etag=None, su="none"):
        e = dict(self.find(c, i))
        if etag and etag != e["etag"]:
            raise Err(412, "conditionNotMet")
        if e["status"] == "cancelled" and "recurringEventId" not in e:
            raise Err(404, "notFound")
        if e["status"] == "cancelled":
            e = {**self.virtual(self.ev[c][e["recurringEventId"]], e["originalStartTime"])}
        bad = set(b) - {"summary", "location", "description", "start", "end", "transparency", "status", "visibility", "reminders", "extendedProperties", "attendees", "recurrence"}; assert not bad, bad
        for k, v in b.items():
            if k in ("start", "end"):
                e[k] = {**e.get(k, {}), **v}
            elif k == "extendedProperties":
                p = {**(e.get(k) or {}).get("private", {}), **v["private"]}; e[k] = {"private": {x: y for x, y in p.items() if y is not None}}
            elif v is None:
                e.pop(k, None)
            else:
                e[k] = v
        if "recurringEventId" in e and e.get("recurrence"):
            raise Err(400, "invalid")
        self.check(e, False); self.ev[c][i] = self.stamp(e); self.prune(c, e)
        if su == "all" and e.get("attendees"):
            self.mails.append(e["summary"])
        return self.out(e)

    def prune(self, c, m):
        """Ausnahmen, die nicht mehr zur Serie gehören, fallen weg."""
        ks = [x for x in self.ev[c].values() if x.get("recurringEventId") == m["id"]]
        if ks:
            ok = {self.iid(m, o) for o in self.starts(m)} if m.get("recurrence") and m["status"] != "cancelled" else set()
            for x in ks:
                if x["id"] not in ok:
                    del self.ev[c][x["id"]]

    def insert(self, c, b, imp=False, su=None):
        if su == "all" and b.get("attendees"):
            self.mails.append(b["summary"])
        i = b.get("id") or f"srv{self.seq}e"
        if i in self.ev[c]:
            raise Err(409, "duplicate")
        assert re.fullmatch("[a-v0-9]{5,1024}", i), i
        if imp:
            o = next((e for e in self.ev[c].values() if e.get("iCalUID") == b["iCalUID"] and "recurringEventId" not in e), None); i = o["id"] if o else i
        e = self.check({"status": "confirmed", "iCalUID": i + "@google.com", **b, "id": i}, True); self.ev[c][i] = self.stamp(e); return self.out(e)

    def delete(self, c, i, etag=None, su="none"):
        e = dict(self.find(c, i))
        if e["status"] == "cancelled":
            raise Err(410, "deleted")
        if etag and etag != e["etag"]:
            raise Err(412, "conditionNotMet")
        if su == "all" and e.get("attendees"):
            self.mails.append("Absage " + e["summary"])
        e["status"] = "cancelled"; self.ev[c][i] = self.stamp(e); self.prune(c, e)

    def route(self, meth, p, q, b, etag):
        if p == ["users", "me", "calendarList"]:
            return {"items": [{"id": i, "defaultReminders": [{"method": "popup", "minutes": 30}], "timeZone": "Europe/Berlin", "backgroundColor": "#123456", **c} for i, c in self.cals.items()]}
        c = p[1]; E = self.ev[c]; su = q.get("sendUpdates")
        if meth != "GET" and self.cals[c]["accessRole"] not in ("owner", "writer"):
            raise Err(403, "requiredAccessLevel")
        if len(p) == 3 and meth == "GET":
            assert q.get("singleEvents") == "false"
            if "syncToken" in q:
                assert not {"iCalUID", "timeMin"} & set(q); t = int(q["syncToken"])
                if t < self.minseq:
                    raise Err(410, "fullSyncRequired")
                L = [e for e in E.values() if e["_seq"] > t]
            else:
                L = [e for e in E.values() if (e["status"] != "cancelled" or ("recurringEventId" in e and E.get(e["recurringEventId"], {}).get("status") != "cancelled")) and ("iCalUID" not in q or e["iCalUID"] == q["iCalUID"])]
            L.sort(key=lambda e: e["_seq"] if self.seq % 2 else -e["_seq"]); o = int(q.get("pageToken") or 0); r = {"items": [self.out(e) for e in L[o:o + self.page]], "defaultReminders": []}
            r.update({"nextPageToken": str(o + self.page)} if o + self.page < len(L) else {"nextSyncToken": str(self.seq)}); return r
        if len(p) == 3:
            assert not ("id" in b and "iCalUID" in b); return self.insert(c, b, False, su)
        if p[3] == "import":
            return self.insert(c, b, True)
        if len(p) == 5 and p[4] == "instances":
            m = E[p[3]]; assert "originalStart" in q; o = q["originalStart"]; w = o if len(o) == 10 else datetime.fromisoformat(o.replace("Z", "+00:00")).astimezone(UTC); return {"items": [E.get(self.iid(m, x)) and {**self.out(E[self.iid(m, x)])} or self.out(self.virtual(m, x)) for x in self.starts(m) if inst(x) == w]}
        if meth == "GET":
            return self.out(self.find(c, p[3]))
        if meth == "PATCH":
            return self.patch(c, p[3], b, etag, su)
        if meth == "DELETE":
            return self.delete(c, p[3], etag, su)

    def view(self, c, lo, hi):
        """Was ein Mensch bei Google sähe: (Titel, Beginn, Ende) aller Vorkommen."""
        out = []; E = self.ev[c]
        for e in list(E.values()):
            if e["status"] == "cancelled":
                continue
            for x in ([self.virtual(e, o) for o in self.starts(e) if self.iid(e, o) not in E] if e.get("recurrence") else [e]):
                loc = lambda d: datetime.fromisoformat(d["date"]) if "date" in d else inst(d).astimezone(ZoneInfo("Europe/Berlin")).replace(tzinfo=None)
                a, z = loc(x["start"]), loc(x["end"])
                if lo <= a < hi:
                    out.append((x.get("summary", ""), a, z, x.get("location", "")))
        return sorted(out)
