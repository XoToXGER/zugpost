"""Outlook-Abgleich gegen den nachgebauten Server: dieselben Prüfungen wie bei Google, dazu die Eigenheiten von Graph."""
import json, sys, os, tempfile, unittest
from datetime import datetime, timedelta
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_google as G
from test_google import A, D, HI, LO, ME, Store, gcal, net, ui_cal
from fake_graph import Graph
from zugpost import msgraph as M

ACC = ME + M.MARK


class Outlook(G.T):
    def setUp(self):
        self.q = G.QApplication.instance() or G.QApplication([]); self.g = g = Graph(); self.s = Store(tempfile.mkdtemp()); self.s.set("offline", True); gcal._tok.clear(); net._memory["graph-" + ACC] = json.dumps(dict(client="c", user=ME, refresh="R")); self.s.set("ms_accounts", [ACC])
        for t in (mock.patch.object(M, "BASE", g.url), mock.patch.object(net, "ms_call", lambda *a: {"error": "invalid_grant", "error_description": "AADSTS70008"} if g.revoked else {"access_token": g.token, "refresh_token": "R", "expires_in": 3600}), mock.patch.object(gcal, "Sync", lambda s, a, stop=None, sleep=lambda t: None: M.Sync(s, ACC, stop, sleep))):
            t.start(); self.addCleanup(t.stop)
        self.w = A.Main(self.s); self.c = self.w.cal; self.sync(); self.cid = self.s.one("SELECT id FROM calendars WHERE remote=?", ME)[0]

    test_login = None  # andere Anmeldung

    def test_write(self):
        i = self.add("Zahnarzt", D(4, 2), reminder=15, private=1, category="Privat", status="away", location="Praxis", description="Zeile 1\nZeile 2"); self.same(); r = next(iter(self.g.ev[ME].values())); self.assertEqual((r["visibility"], r["_show"], r["_cat"]), ("private", "oof", ["Privat"])); e = self.occ("Zahnarzt")[0].e
        self.assertEqual((e["status"], e["category"], e["private"], e["reminder"], e["description"]), ("away", "Privat", 1, 15, "Zeile 1\nZeile 2")); self.g.log.clear(); self.sync(); self.assertFalse([x for x in self.g.log if x[0] != "GET"]); self.assertEqual(len(self.g.log), 3, "ohne Änderung nur die knappen Listen")
        o = self.occ("Zahnarzt")[0]; self.c.reschedule(o, o.a + timedelta(days=1, hours=2), o.b + timedelta(days=1, hours=2)); self.same(); self.assertEqual(self.mine()[0][1], D(4, 3, 11)); self.ed(self.occ("Zahnarzt")[0], start="2027-04-05", end="2027-04-06", allday=1, tz="", status="free", category="", reminder=-1); self.same(); r = next(iter(self.g.ev[ME].values())); self.assertEqual((r["start"], r["transparency"], r["_cat"]), ({"date": "2027-04-05"}, "transparent", []))

    def test_retry(self):
        """Antwort aufs Anlegen geht verloren: kein doppelter Termin, spätere Änderungen kommen trotzdem an"""
        for quiet in (False, True):
            self.g.quiet = quiet; i = self.add("Einmal", D(2, 1 + quiet)); http = M.Sync.http

            def lost(y, m, p, b=None):
                r = http(y, m, p, b)
                if m == "POST":
                    raise OSError("weg")
                return r
            with mock.patch.object(M.Sync, "http", lost), self.assertRaises(OSError):
                M.Sync(self.s, ACC, sleep=lambda t: None).run()
            self.s.update("events", i, summary=f"Neu {quiet}"); gcal.touch(self.s, i); self.same()
        self.assertEqual([x[0] for x in self.mine()], ["Neu False", "Neu True"])

    def test_abort_after_series(self):
        """Abbruch zwischen Senden und Neueinlesen einer Serie: eine inzwischen dort geänderte Ausnahme geht nicht verloren"""
        i = self.radd("Serie", D(3, 1), "RRULE:FREQ=WEEKLY;COUNT=5"); self.same(); self.g.patch(ME, i + "_20270315T080000Z", {"summary": "Dort anders"}); self.ed(self.occ("Serie")[0], location="Hier")
        with mock.patch.object(M.Sync, "family", side_effect=OSError("weg")), self.assertRaises(OSError):
            M.Sync(self.s, ACC, sleep=lambda t: None).run()
        self.same(); self.assertEqual(len(self.occ("Dort anders")), 1)

    def test_guests(self):
        A2 = [{"email": "bo@x.de", "responseStatus": "accepted"}, {"email": ME, "responseStatus": "needsAction"}]; self.radd("Fremd", D(2, 1), attendees=A2, organizer={"email": "bo@x.de"}); self.radd("Nein", D(2, 3), attendees=[dict(a) for a in A2], organizer={"email": "bo@x.de"}); self.sync(); o = self.occ("Fremd")[0]; self.assertTrue(self.c.readonly(o)); self.assertTrue(self.c.guest(o.e))
        self.c.answer(o.e, "ACCEPTED"); self.c.answer(self.occ("Nein")[0].e, "DECLINED"); self.sync(2); self.assertEqual([a["responseStatus"] for a in next(iter(self.g.ev[ME].values()))["attendees"]], ["accepted", "accepted"]); self.assertEqual(self.g.mails, ["Fremd", "Nein"]); self.assertEqual(self.occ("Nein"), []); self.assertEqual(self.occ("Fremd")[0].e["partstat"], "ACCEPTED")
        # eine per Mail angenommene fremde Einladung darf niemanden anschreiben
        self.g.mails.clear(); self.c.store_event(dict(calendar_id=self.cid, uid="fremd@x", summary="Per Mail", start=D(2, 5).isoformat(), end=D(2, 5, 10).isoformat(), tz="Europe/Berlin", organizer="bo@x.de", attendees=[{"email": "bo@x.de"}, {"email": ME}])); self.same(); self.assertEqual(self.g.mails, [])

    def test_ask_before_invite(self):
        fragen = []; e = dict(self.s.one("SELECT * FROM events WHERE id=?", self.add("Runde", D(2, 2)))); self.same()
        for ja in (False, True):
            d = ui_cal.EventDialog(self.c, dict(self.occ("Runde")[0].e)); d.who.setText("Bo <bo@x.de>")
            with mock.patch.object(ui_cal, "ask", lambda *a, **k: fragen.append(a[2]) or ja):
                d.ok()
            self.assertEqual(d.result(), int(ja))
        self.assertIn("Outlook", fragen[0]); self.ed(self.occ("Runde")[0], attendees=json.dumps([{"email": "bo@x.de", "name": "Bo"}])); self.same(); self.assertEqual(self.g.mails, ["Runde"])
        with mock.patch.object(ui_cal, "ask", lambda *a, **k: False):
            o = self.occ("Runde")[0]; self.c.reschedule(o, o.a + timedelta(hours=1), o.b + timedelta(hours=1)); self.c.delete(self.occ("Runde")[0])
        self.assertEqual(gcal.pending(self.s), 0, "ohne Zustimmung geht nichts raus")

    def test_teams(self):
        i = self.radd("Teams", D(2, 1), description="Beitreten: https://teams.microsoft.com/l/x"); self.g.ev[ME][i]["_online"] = 1; self.same(); self.ed(self.occ("Teams")[0], location="Raum 3"); self.same(); self.assertEqual(self.occ("Teams")[0].e["location"], "Raum 3"); self.ed(self.occ("Teams")[0], description="weg"); self.sync(2); self.assertIn("teams.microsoft.com", self.g.ev[ME][i]["description"]); self.assertIn("nur in Outlook", self.s.one("SELECT reason FROM gconflicts")[0])

    def test_rules(self):
        s = {"dateTime": "2027-03-09T09:00:00", "timeZone": "Europe/Berlin"}
        for r in ("FREQ=DAILY", "FREQ=DAILY;INTERVAL=3;COUNT=4", "FREQ=WEEKLY;BYDAY=TU,TH;UNTIL=20270401T215959Z", "FREQ=WEEKLY;INTERVAL=2;BYDAY=TU;WKST=SU", "FREQ=MONTHLY;BYMONTHDAY=9", "FREQ=MONTHLY;BYDAY=2TU", "FREQ=MONTHLY;BYDAY=-1FR", "FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=-1", "FREQ=YEARLY;BYMONTH=3;BYMONTHDAY=9", "FREQ=YEARLY;BYMONTH=11;BYDAY=4TH", "FREQ=MONTHLY;BYMONTHDAY=28,29,30,31;BYSETPOS=-1"):
            self.assertEqual(M.rule_in(M.rule_out(r, s), s, "Europe/Berlin"), "RRULE:" + r)
        self.assertEqual(M.rule_out("FREQ=DAILY;UNTIL=20270312T075959Z", s)["range"]["endDate"], "2027-03-11"); self.assertEqual(M.rule_out("FREQ=YEARLY", s)["pattern"], dict(type="absoluteYearly", interval=1, dayOfMonth=9, month=3))
        for r in ("FREQ=HOURLY", "FREQ=WEEKLY;BYDAY=1MO", "FREQ=MONTHLY;BYMONTHDAY=1,15", "FREQ=YEARLY;BYWEEKNO=3"):
            with self.assertRaises(gcal.GError):
                M.rule_out(r, s)

    def test_window(self):
        """Verbinden, Stand und Trennen in der Oberfläche; abgeschaltetes Modul gleicht nicht ab"""
        from PySide6.QtTest import QTest; from zugpost import ui_ms
        self.assertEqual([a for a, _ in self.w.engine.cal_accounts()], [ACC]); self.w.engine.mods.set("ms", False); self.assertEqual(self.w.engine.cal_accounts(), []); self.w.engine.mods.set("ms", True); self.c.show_state(); self.assertIn("Outlook abgeglichen", self.c.state.text())
        gcal.note(self.s, ACC, "auth"); self.c.show_state(); self.assertEqual(self.c.state.text(), "Outlook: neu anmelden"); gcal.note(self.s, ACC, ""); acc = self.s.insert("accounts", name="B", email="bo@outlook.example", username="bo@outlook.example", kind="imap", auth="microsoft", oauth_client="cid"); start = []
        with mock.patch.object(net, "ms_start", lambda c, u, sc: start.append((c, u, sc)) or dict(verification_uri="https://x", user_code="AB12", device_code="d", interval=-1)), mock.patch.object(net, "ms_poll", lambda *a: "R"), mock.patch.object(ui_ms.webbrowser, "open"), mock.patch.object(net, "secret_set", lambda k, v: net._memory.__setitem__(k, v) or True):
            d = ui_ms.OutlookDialog(self.w); d.show(); self.assertEqual(d.pick.currentData(), acc); d.go()
            for _ in range(300):
                QTest.qWait(50)
                if d.msg.text().startswith("Verbunden"): break
        self.assertEqual(start, [("cid", "bo@outlook.example", M.scope(True))]); self.assertTrue(M.mspeople.options(self.s, "bo@outlook.example" + M.MARK)["on"]); self.assertEqual(d.msg.text(), "Verbunden mit bo@outlook.example (Outlook). Termine und Kontakte werden geladen."); self.assertEqual(len(M.accounts(self.s)), 2); d.reject(); self.add("Weg", D(2, 2)); M.disconnect(self.s, ACC); self.assertEqual(M.accounts(self.s), ["bo@outlook.example (Outlook)"]); self.assertIsNone(self.s.one("SELECT 1 FROM calendars WHERE gacc=?", ACC))

    def test_people_page(self):
        """Der Abgleich holt Kontakte mit und die Kontaktseite zeigt sie"""
        M.mspeople.configure(self.s, ACC, on=True); self.g.person(displayName="Bo Berg"); y = self.sync(); self.w.engine.calendars.emit(y.changed); self.assertIn("Bo Berg", [self.w.people.l.item(i).text() for i in range(self.w.people.l.count())]); self.assertFalse(M.Sync.people_changed)

    def test_uid(self):
        x = "040000008200E00074C5B7101A82E00800000000000000000000000000000000000000002A0000007643616C2D55696401000000" + "abc-1@x.de".encode().hex() + "00"; self.assertEqual(M.uid_of(x), "abc-1@x.de"); self.assertEqual(M.uid_of("040000008200E0"), "040000008200E0")


del G.T  # sonst liefe die Google-Prüfung hier noch einmal mit
if __name__ == "__main__":
    unittest.main()
