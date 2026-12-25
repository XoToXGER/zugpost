"""Entwicklungsserver: dieselbe Oberfläche und derselbe Kern wie in der App, nur mit nachgebauter Java-Seite.
python android/tests/dev.py [Port] – Daten in einem Wegwerfordner"""
import json, os, queue, sys, tempfile, threading, time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
HERE = Path(__file__).resolve().parent; ROOT = HERE.parent.parent
os.environ.setdefault("ZUGPOST_HOME", tempfile.mkdtemp(prefix="zp-dev-")); os.environ.setdefault("TZ", "Europe/Berlin"); time.tzset()
sys.path[:0] = [str(HERE.parent / "py"), str(ROOT)]

import types
K = types.ModuleType("keyring"); K.d = {}; K.get_password = lambda s, n: K.d.get(n); K.set_password = lambda s, n, v: K.d.__setitem__(n, v); K.delete_password = lambda s, n: K.d.pop(n, None); sys.modules["keyring"] = K


class Bridge:
    """Merkt sich, was die Java-Seite bekäme; Gerätekalender mit einem Google-Konto"""
    def __init__(self):
        self.ev, self.notes, self.woke, self.last = [], [], 0, 0; self.cond = threading.Condition(); z = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0); ms = lambda d: int(d.timestamp() * 1000); self.cals = [dict(id=1, name="kim@gmail.example", color="#4f7f3a", account="kim@gmail.example", write=True), dict(id=2, name="Familie", color="#b8412f", account="kim@gmail.example", write=False)]; self.d = {}; self.n = 0
        for c, t, off, h, dur, rr in ((1, "Zahnarzt", 1, 9, 45, ""), (1, "Yogakurs", -7, 18, 60, "FREQ=WEEKLY"), (2, "Elternabend", 2, 19, 90, "")):
            self.add(dict(cal=c, title=t, loc="", desc="", allday=False, begin=ms(z + timedelta(days=off, hours=h)), end=ms(z + timedelta(days=off, hours=h, minutes=dur)), rrule=rr, reminder=15, free=False, tz="Europe/Berlin"))

    def add(self, e):
        self.n += 1; self.d[self.n] = dict(e, ex={}); return self.n

    def emit(self, t):
        with self.cond:
            self.ev.append(t); self.cond.notify_all()

    def notify(self, t): self.notes += json.loads(t)
    def rearm(self): self.woke += 1
    def cancel(self, t): self.gone = json.loads(t)
    def contacts(self, q): return json.dumps([c for c in (dict(id=1, name="Jonna Petrik", emails=["jonna@petrik.example"], phones=["+49 170 5550101"]), dict(id=2, name="Werkstatt Nord", emails=[], phones=["+49 40 5550199"])) if q in f"{c['name']} {c['emails']}".lower()])
    def cal_list(self): return json.dumps(self.cals)

    def cal_event(self, i):
        e = self.d[int(i)]; return json.dumps(dict(id=i, cal=e["cal"], title=e["title"], loc=e["loc"], desc=e["desc"], allday=e["allday"], start=e["begin"], duration=e["end"] - e["begin"], rrule=e["rrule"], reminder=e["reminder"], free=e["free"], tz=e["tz"], attendees=[], organizer="", write=self.cals[e["cal"] - 1]["write"], color=self.cals[e["cal"] - 1]["color"]))

    def cal_instances(self, lo, hi):
        from zugpost import ical; out = []; z = ical.zone("")
        for i, e in self.d.items():
            c = self.cals[e["cal"] - 1]; dur = e["end"] - e["begin"]; tz = timezone.utc if e["allday"] else z; s = datetime.fromtimestamp(e["begin"] / 1000, tz).replace(tzinfo=None); keys = [int(d.replace(tzinfo=tz).timestamp() * 1000) for d in ical.rrulestr(e["rrule"].replace("Z", ""), dtstart=s).between(datetime.fromtimestamp(lo / 1000) - timedelta(days=2), datetime.fromtimestamp(hi / 1000) + timedelta(days=1), inc=True)] if e["rrule"] else [e["begin"]]
            for k in keys:
                x = {**e, **e["ex"][k]} if e["ex"].get(k) else e
                if k in e["ex"] and e["ex"][k] is None:
                    continue
                b = x["begin"] if x is not e else k; f = x["end"] if x is not e else k + dur
                if b < hi and f > lo:
                    out.append(dict(id=i, begin=b, end=f, title=x["title"], allday=x["allday"], loc=x["loc"], desc=x["desc"], color=c["color"], cal=e["cal"], rrule=e["rrule"], write=c["write"], free=x["free"]))
        return json.dumps(out)

    def cal_save(self, t):
        d = json.loads(t); self.last = d; i = d["id"]
        if d.get("delete"):
            if d["how"] == "all": self.d.pop(i)
            elif d["how"] == "one": self.d[i]["ex"][d["key"]] = None
            else: self.d[i]["rrule"] = d["oldrule"]
            return "{}"
        v = {k: d[k] for k in ("cal", "title", "loc", "desc", "allday", "begin", "end", "rrule", "reminder", "free", "tz")}
        if not i: return json.dumps(dict(id=self.add(v)))
        e = self.d[i]
        if d["how"] == "one" and e["rrule"]: e["ex"][d["key"]] = {k: v[k] for k in ("title", "loc", "desc", "allday", "begin", "end", "free")}
        elif d["how"] == "rest": e["rrule"] = d["oldrule"]; self.add(v)
        else:
            if e["rrule"]: s = e["begin"] + v["begin"] - d["key"]; v.update(end=s + v["end"] - v["begin"], begin=s)
            e.update(v)
        return "{}"


def serve(port, bridge):
    from zpdroid import api
    TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png"}

    class Hd(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def out(self, b, t="application/json"):
            self.send_response(200); self.send_header("Content-Type", t + "; charset=utf-8"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

        def do_GET(self):
            if self.path.startswith("/events"):
                n = int(self.path.split("=")[-1])
                with bridge.cond:
                    len(bridge.ev) > n or bridge.cond.wait(20)
                    return self.out(json.dumps(dict(n=len(bridge.ev), ev=bridge.ev[n:])).encode())
            p = HERE.parent / "app/src/main/assets/www" / (self.path.split("?")[0].lstrip("/") or "index.html"); self.out(p.read_bytes(), TYPES.get(p.suffix, "text/plain")) if p.is_file() else self.send_error(404)

        def do_POST(self):
            b = self.rfile.read(int(self.headers["Content-Length"]))
            if self.path.startswith("/file/"):  # ersetzt die Dateiauswahl des Handys
                return self.out(json.dumps(api.stash(self.path[6:], self.headers["Content-Type"], b)).encode())
            r = api.call(self.path[5:], b.decode()); api.A.s.close(); self.out(r.encode())
    ThreadingHTTPServer(("127.0.0.1", port), Hd).serve_forever()


if __name__ == "__main__":
    from zugpost.demo import fill
    from zpdroid import api
    b = Bridge(); api.start(b, tempfile.mkdtemp(prefix="zp-cache-")); fill(api.A.s); api.A.s.set("offline", True); print("bereit", flush=True); serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8765, b)
