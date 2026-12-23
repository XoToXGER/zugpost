"""Google-Abgleich gegen den nachgebauten Server."""
import json, os, random, sys, tempfile, time, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ["ZUGPOST_NOWEB"] = "1"
if hasattr(time, "tzset"):
    os.environ["TZ"] = "Europe/Berlin"; time.tzset()
from datetime import datetime, timedelta
from PySide6.QtWidgets import QApplication
from fake_google import Google
from zugpost import app as A, gcal, net, ui_cal, ui_mail
from zugpost.store import Store

ME = "kim@gmail.com"; LO, HI = datetime(2027, 1, 1), datetime(2028, 1, 1); D = lambda m, d, h=9, mi=0: datetime(2027, m, d, h, mi)
ui_cal.ask = lambda *a, **k: True; ui_cal.tell = ui_mail.tell = lambda *a, **k: None


class T(unittest.TestCase):
    def setUp(self):
        self.q = QApplication.instance() or QApplication([]); self.g = Google(); gcal.BASE, gcal.TOKEN = self.g.url, self.g.url + "/token"; self.s = Store(tempfile.mkdtemp()); self.s.set("offline", True); net._memory["google-" + ME] = json.dumps(dict(client_id="c", client_secret="s", refresh_token="R")); gcal._tok.clear(); self.s.set("google_accounts", [ME]); self.w = A.Main(self.s); self.c = self.w.cal; self.sync(); self.cid = self.s.one("SELECT id FROM calendars WHERE remote=?", ME)[0]

    def tearDown(self):
        self.g.srv.shutdown(); self.g.srv.server_close(); self.w.deleteLater()

    def sync(self, n=1):
        for _ in range(n):
            y = gcal.Sync(self.s, ME, sleep=lambda t: None).run()
        self.assertEqual(y.errors, []); return y

    def add(self, t, a, h=1, **k):
        return self.c.store_event(dict(calendar_id=self.cid, uid=f"{t}-{random.random()}@zugpost", summary=t, start=a.isoformat(), end=(a + timedelta(hours=h)).isoformat(), tz="Europe/Berlin", **k))

    def radd(self, t, a, rr=None, **k):
        z = lambda x: {"dateTime": x.isoformat(), "timeZone": "Europe/Berlin"}; return self.g.insert(ME, {"summary": t, "start": z(a), "end": z(a + timedelta(hours=1)), **({"recurrence": [rr]} if rr else {}), **k})["id"]

    def mine(self):
        return sorted((o.e["summary"], o.a, o.b, o.e["location"]) for o in self.c.occurrences(LO, HI) if o.e["calendar_id"] == self.cid and LO <= o.a < HI)

    def same(self, sync=2):
        self.sync(sync); self.assertEqual(self.mine(), self.g.view(ME, LO, HI)); self.assertEqual(gcal.pending(self.s), 0)

    def occ(self, t):
        return sorted((o for o in self.c.occurrences(LO, HI) if o.e["summary"] == t), key=lambda o: o.a)

    def ed(self, o, how="all", **k):
        self.c.split(o, how, lambda n: n.update(**k) or True)

    def test_read(self):
        a = self.radd("Eins", D(3, 1)); b = self.radd("Serie", D(3, 1), "RRULE:FREQ=WEEKLY;COUNT=5"); self.g.insert(ME, {"summary": "Tag", "start": {"date": "2027-05-01"}, "end": {"date": "2027-05-03"}}); [self.radd(f"n{i}", D(6, i + 1)) for i in range(9)]; self.same()
        self.g.patch(ME, b + "_20270315T080000Z", {"start": {"dateTime": "2027-03-16T15:00:00+01:00"}, "end": {"dateTime": "2027-03-16T16:00:00+01:00"}}); self.g.delete(ME, b + "_20270322T080000Z"); self.g.patch(ME, a, {"summary": "Eins neu", "description": "<b>Hallo</b><br>Welt"}); self.same()
        self.assertEqual(len(self.occ("Serie")), 4); self.assertEqual(self.s.one("SELECT description FROM events WHERE summary='Eins neu'")[0], "Hallo\nWelt"); self.g.delete(ME, a); self.g.delete(ME, b); self.same(); self.assertEqual(self.occ("Serie"), [])

    def test_write(self):
        i = self.add("Zahnarzt", D(4, 2), reminder=15, private=1, category="Privat", status="away", location="Praxis"); self.same(); r = next(iter(self.g.ev[ME].values())); self.assertEqual((r["visibility"], r["reminders"]["overrides"], r["extendedProperties"]["private"]), ("private", [{"method": "popup", "minutes": 15}], {"zugpostStatus": "away", "zugpostKategorie": "Privat"}))
        o = self.occ("Zahnarzt")[0]; self.assertEqual((o.e["status"], o.e["category"], o.e["private"], o.e["reminder"]), ("away", "Privat", 1, 15)); self.g.log.clear(); self.sync(); self.assertFalse([x for x in self.g.log if x[0] != "GET"])
        self.c.reschedule(o, o.a + timedelta(days=1, hours=2), o.b + timedelta(days=1, hours=2)); self.same(); self.assertEqual(self.mine()[0][1], D(4, 3, 11)); self.ed(self.occ("Zahnarzt")[0], start="2027-04-05", end="2027-04-06", allday=1, tz=""); self.same(); self.ed(self.occ("Zahnarzt")[0], start="2027-04-05T10:00:00", end="2027-04-05T11:00:00", allday=0, tz="Europe/Berlin", category="", status="free", reminder=-1); self.same()
        r = next(iter(self.g.ev[ME].values())); self.assertEqual((r["transparency"], r["reminders"]["overrides"], r["extendedProperties"]["private"]), ("transparent", [], {})); self.s.update("events", i, summary=self.s.one("SELECT summary FROM events WHERE id=?", i)[0]); gcal.remove(self.s, i); self.same(); self.assertEqual(self.mine(), [])

    def test_series(self):
        self.add("S", D(3, 1), rrule="FREQ=WEEKLY;COUNT=8"); self.same(); self.assertEqual(len(self.occ("S")), 8)  # über die Zeitumstellung
        o = self.occ("S")[2]; self.ed(o, "one", start="2027-03-16T14:00:00", end="2027-03-16T15:00:00", location="Neu"); self.same(); self.c.scope = lambda _: "one"; self.c.delete(self.occ("S")[4]); self.same(); self.assertEqual(len(self.occ("S")), 7)
        self.ed(next(o for o in self.occ("S") if o.e["recurrence_id"]), start="2027-03-17T14:00:00", end="2027-03-17T15:00:00"); self.same(); self.c.delete(next(o for o in self.occ("S") if o.e["recurrence_id"])); self.same(); self.assertEqual(len(self.occ("S")), 6)
        self.ed(self.occ("S")[3], "rest", summary="S2"); self.same(); self.assertEqual((len(self.occ("S")), len(self.occ("S2"))), (3, 3)); o = self.occ("S")[1]; self.c.scope = lambda _: "all"; self.c.reschedule(o, o.a + timedelta(hours=1), o.b + timedelta(hours=1)); self.same(); self.c.delete(self.occ("S2")[0]); self.same(); self.assertEqual(self.occ("S2"), [])

    def test_series_quick(self):
        """Mehrere Änderungen an einer neuen Serie, bevor überhaupt abgeglichen wurde."""
        self.add("Q", D(5, 3), rrule="FREQ=DAILY;COUNT=10"); self.ed(self.occ("Q")[3], "one", location="X"); self.c.scope = lambda _: "one"; self.c.delete(self.occ("Q")[5]); self.ed(self.occ("Q")[7], "rest", summary="Q2"); self.same(); self.assertEqual((len(self.occ("Q")), len(self.occ("Q2"))), (7, 2)); self.assertEqual(len(self.g.view(ME, LO, HI)), 9)

    def test_move_then_delete_offline(self):
        self.add("V", D(5, 3), rrule="FREQ=WEEKLY;COUNT=6"); self.same(); self.c.scope = lambda _: "all"; o = self.occ("V")[0]; self.c.reschedule(o, o.a + timedelta(hours=2), o.b + timedelta(hours=2)); self.c.scope = lambda _: "one"; self.c.delete(self.occ("V")[2]); self.same(); self.assertEqual(len(self.occ("V")), 5)

    def test_weekday(self):
        self.radd("W", D(3, 2), "RRULE:FREQ=WEEKLY;BYDAY=TU,TH;UNTIL=20270401T215959Z"); self.same(); self.c.scope = lambda _: "all"; o = self.occ("W")[0]; self.c.reschedule(o, o.a + timedelta(days=1), o.b + timedelta(days=1)); self.same(); self.assertEqual({o.a.weekday() for o in self.occ("W")}, {2, 4})
        self.assertEqual(ui_cal.shift_rule("FREQ=MONTHLY;BYDAY=2TU", 1), None)
        d = ui_cal.EventDialog(self.c, dict(self.occ("W")[0].e)); d.title.setText("Nur Titel"); before = dict(d.e); d.ok(); self.assertEqual([k for k in before if d.e[k] != before[k] and k != "attendees" and k != "exdates"], ["summary"])

    def test_merge(self):
        i = self.radd("M", D(2, 1)); self.same(); self.ed(self.occ("M")[0], location="hier"); self.g.patch(ME, i, {"summary": "M dort"}); self.same(); self.assertEqual(self.mine(), [("M dort", D(2, 1), D(2, 1, 10), "hier")]); self.assertIsNone(self.s.one("SELECT 1 FROM gconflicts"))
        self.ed(self.occ("M dort")[0], summary="Meins"); self.g.patch(ME, i, {"summary": "Deren"}); self.same(); self.assertEqual(self.mine()[0][0], "Deren"); k = self.s.one("SELECT id,mine FROM gconflicts"); self.assertIn("Meins", k[1]); gcal.resolve(self.s, k[0], True); self.same(); self.assertEqual(self.g.view(ME, LO, HI)[0][0], "Meins"); self.assertEqual(self.mine()[0][3], "hier")
        self.ed(self.occ("Meins")[0], summary="Doch"); self.g.delete(ME, i); self.same(); self.assertEqual(self.mine(), []); gcal.resolve(self.s, self.s.one("SELECT id FROM gconflicts")[0], True); self.same(); self.assertEqual(self.mine()[0][0], "Doch")
        o = self.occ("Doch")[0]; self.g.patch(ME, o.e["gid"], {"location": "geändert"}); gcal.remove(self.s, o.e["id"]); y = gcal.Sync(self.s, ME).run(); self.assertEqual(len(y.errors), 1); self.same(); self.assertEqual(self.mine()[0][3], "geändert")

    def test_stale_dialog(self):
        """Während der Termin geöffnet ist, ändert Google ein anderes Feld."""
        i = self.radd("A", D(2, 1)); self.same()

        def ch(n):
            self.g.patch(ME, i, {"location": "Google"}); self.sync(); n["summary"] = "B"; return True
        self.c.split(self.occ("A")[0], "all", ch); self.same(); self.assertEqual(self.mine(), [("B", D(2, 1), D(2, 1, 10), "Google")])

    def test_edit_during_push(self):
        i = self.add("E1", D(2, 1)); done = []

        def hook(m, p):
            if m == "POST" and not done:
                done.append(1); self.s.update("events", i, summary="E2"); gcal.touch(self.s, i); self.s.close()
        self.g.hook = hook; self.sync(); self.g.hook = None; self.assertEqual(gcal.pending(self.s), 1); self.same(); self.assertEqual([x[0] for x in self.mine()], ["E2"])
        i = self.add("Weg", D(2, 2)); done.clear()

        def hook2(m, p):
            if m == "POST" and not done:
                done.append(1); gcal.remove(self.s, i); self.s.close()
        self.g.hook = hook2; self.sync(); self.g.hook = None; self.same(); self.assertEqual([x[0] for x in self.mine()], ["E2"])

    def test_access(self):
        t = "team@group.calendar.google.com"; self.g.insert(t, {"summary": "Team", "start": {"date": "2027-02-02"}, "end": {"date": "2027-02-03"}}); self.sync(); self.assertTrue(self.c.readonly(self.occ("Team")[0])); self.assertNotIn(t, [c["remote"] for c in self.c.writable()]); self.assertEqual(self.c.default_cal(), self.cid)
        self.g.token = "T2"; self.add("X", D(2, 1)); self.same(); self.g.token = "T3"; self.g.revoked = True; self.add("Y", D(2, 2))
        with self.assertRaises(gcal.GAuthError):
            self.sync()
        self.assertEqual(gcal.pending(self.s), 1); self.g.revoked = False; self.same(); self.g.minseq = self.g.seq + 1; self.g.seq += 5; self.add("Z", D(2, 3)); self.same()

    def test_guests(self):
        A2 = [{"email": "bo@x.de", "responseStatus": "accepted"}, {"email": ME, "responseStatus": "needsAction"}]; self.radd("Fremd", D(2, 1), attendees=A2, organizer={"email": "bo@x.de"}); self.sync(); o = self.occ("Fremd")[0]; self.assertTrue(self.c.readonly(o)); self.assertTrue(self.c.guest(o.e)); self.c.answer(o.e, "ACCEPTED"); self.sync(2); r = next(iter(self.g.ev[ME].values())); self.assertEqual([a["responseStatus"] for a in r["attendees"]], ["accepted", "accepted"]); self.assertEqual(self.g.mails, ["Fremd"])
        ui_cal.ask = lambda *a, **k: True
        try:
            i = self.add("Runde", D(2, 2), attendees=[{"email": "bo@x.de", "name": "Bo"}]); self.c.invite(i); self.sync(); self.assertEqual(self.g.mails[1:], ["Runde"]); self.assertIsNone(self.s.one("SELECT 1 FROM outbox")); self.c.delete(self.occ("Runde")[0]); self.sync(); self.assertEqual(self.g.mails[2:], ["Absage Runde"])
        finally:
            ui_cal.ask = lambda *a, **k: True

    def test_login(self):
        import threading, urllib.parse, urllib.request
        l = gcal.Login("c", "s"); q = urllib.parse.parse_qs(urllib.parse.urlparse(l.url).query); self.assertEqual(q["code_challenge_method"], ["S256"]); r = []; t = threading.Thread(target=lambda: r.append(l.wait(10))); t.start()
        with self.assertRaises(Exception):
            urllib.request.urlopen(l.redirect + "/?code=x&state=falsch")
        urllib.request.urlopen(l.redirect + "/?code=x&state=" + q["state"][0]); t.join(5); self.assertEqual(gcal.connect(self.s, "c", "s", r[0])[0], ME)

    def test_random(self):
        """Zufällige Änderungen auf beiden Seiten bei gestörter Verbindung; danach müssen beide gleich sein."""
        N = int(os.environ.get("RUNDEN", 12)); stats = [0, 0]
        for seed in range(N):
            self.tearDown(); self.setUp(); R = random.Random(seed); self.g.rnd = random.Random(seed); n = 0
            for step in range(45):
                k = R.random(); occ = [o for o in self.c.occurrences(LO, HI) if o.e["calendar_id"] == self.cid]; n += 1
                if k < .16 or not occ:
                    self.add(f"L{n}", D(R.randint(1, 11), R.randint(1, 28), R.randint(6, 20)), rrule=R.choice(["", "", "FREQ=WEEKLY;COUNT=6", "FREQ=DAILY;COUNT=5", "FREQ=MONTHLY;UNTIL=20271101T225959Z"]))
                elif k < .24:
                    self.radd(f"G{n}", D(R.randint(1, 11), R.randint(1, 28), R.randint(6, 20)), R.choice([None, None, "RRULE:FREQ=WEEKLY;COUNT=6"]))
                elif k < .5:
                    o = R.choice(occ); how = R.choice(["one", "rest", "all"]) if o.e["rrule"] else "all"; h = timedelta(hours=R.randint(-3, 3)); self.c.scope = lambda _, how=how: how
                    R.choice([lambda: self.ed(o, how, summary=f"l{n}"), lambda: self.ed(o, how, location=f"ort{n}"), lambda: self.c.reschedule(o, o.a + h, o.b + h)])()
                elif k < .6:
                    ui_cal.ask = lambda *a, **k: True; self.c.scope = lambda _: R.choice(["one", "rest", "all"]); self.c.delete(R.choice(occ))
                elif k < .8 and self.g.view(ME, LO, HI):
                    with self.g.lock:
                        L = [e for e in self.g.ev[ME].values() if e["status"] != "cancelled"]; e = R.choice(L); i = e["id"]
                        if e.get("recurrence") and R.random() < .6:
                            st = self.g.starts(e); i = self.g.iid(e, R.choice(st)) if st else i
                        try:
                            R.choice([lambda: self.g.patch(ME, i, {"summary": f"g{n}"}), lambda: self.g.patch(ME, i, {"location": f"dort{n}"}), lambda: self.g.delete(ME, i)])()
                        except Exception as x:
                            if type(x).__name__ != "Err":
                                raise
                else:
                    self.g.faults = R.choice([0, .15, .35]); self.g.minseq = self.g.seq if R.random() < .1 else self.g.minseq
                    try:
                        gcal.Sync(self.s, ME, sleep=lambda t: None).run()
                    except (gcal.GError, OSError):
                        stats[1] += 1
                    self.g.faults = 0
            for _ in range(3):
                gcal.Sync(self.s, ME, sleep=lambda t: None).run()
            stats[0] += len(self.s.all("SELECT 1 FROM gconflicts")); self.assertEqual(gcal.pending(self.s), 0, seed); self.assertEqual(self.mine(), self.g.view(ME, LO, HI), seed); self.assertIsNone(self.s.one("SELECT 1 FROM gstale"))
            ids = [r[0] for r in self.s.all("SELECT gid FROM events WHERE calendar_id=?", self.cid)]; self.assertEqual(len(ids), len(set(ids)))
        ui_cal.ask = lambda *a, **k: True; print(f"{N} Durchläufe, {stats[0]} Konflikte festgehalten, {stats[1]} abgebrochene Abgleiche")


if __name__ == "__main__":
    unittest.main()
