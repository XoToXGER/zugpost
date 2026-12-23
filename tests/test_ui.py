"""Durchgängige Abläufe der Oberfläche gegen Testserver."""
import imaplib, json, os, subprocess, sys, tempfile, time, traceback, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("ZUGPOST_NOWEB", "1")
if hasattr(time, "tzset"):
    os.environ["TZ"] = "Europe/Berlin"; time.tzset()
from datetime import datetime, timedelta
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from aiosmtpd.controller import Controller
from zugpost import app as A, ical, mailutil as mu, net, ui_cal, ui_compose, ui_mail, ui_misc
from zugpost.store import Store

errors = []
sys.excepthook = lambda *a: (errors.append(a), traceback.print_exception(*a))
said = []


def patch():
    for m in (A, ui_cal, ui_compose, ui_mail, ui_misc):
        m.ask = lambda *a, **k: True; m.tell = lambda p, t, x, bad=False: said.append(x)


class H:
    got = []; fail = False

    async def handle_DATA(self, s, sess, env):
        if H.fail:
            return "554 abgelehnt"
        H.got.append(env); return "250 OK"


def until(f, t=15):
    e = time.time() + t
    while time.time() < e:
        if f():
            return True
        QTest.qWait(50)
    return False


class T(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        patch(); net.Idler.WAITS = (1, 1); c.q = QApplication.instance() or QApplication([]); c.p = subprocess.Popen(["pymap", "--host", "127.0.0.1", "--port", "11144", "--no-tls", "--no-service", "admin", "--no-service", "managesieve", "dict", "--demo-user", "u", "--demo-password", "p"], stdout=-3, stderr=-3); c.smtp = Controller(H(), hostname="127.0.0.1", port=11026); c.smtp.start()
        for _ in range(100):
            try:
                c.c = imaplib.IMAP4("127.0.0.1", 11144); break
            except OSError:
                time.sleep(.1)
        c.c.login("u", "p"); s = c.s = Store(tempfile.mkdtemp()); c.a = s.insert("accounts", name="Test", email="u@example.org", realname="Uli", imap_host="127.0.0.1", imap_port=11144, imap_sec="none", smtp_host="127.0.0.1", smtp_port=11026, smtp_sec="none", username="u", signature="Gruß\nUli"); net._memory[f"pw-{c.a}"] = "p"
        s.set("undo_seconds", 1); A.apply_theme("light"); c.w = A.Main(s); c.w.show(); c.w.engine.start(); assert until(lambda: s.folder_by_role(c.a, "sent"))

    @classmethod
    def tearDownClass(c):
        c.w.quit(); c.p.terminate(); c.smtp.stop()

    def tearDown(self):
        self.assertEqual(errors, [])

    def deliver(self, raw):
        self.c.append("INBOX", None, None, raw); n = self.s.one("SELECT MAX(id) FROM messages")[0] or 0; self.w.engine.sync(); self.assertTrue(until(lambda: (self.s.one("SELECT MAX(id) FROM messages")[0] or 0) > n)); until(lambda: not self.w.engine.run); QTest.qWait(400); return self.s.one("SELECT MAX(id) FROM messages")[0]

    def test_1_send_undo(self):
        w = self.w; w.compose(to="Ana <ana@example.org>", subject="Erster Test"); c = list(w.composers)[0]; c.body.insertPlainText("Hallo Ana"); c.add_attachment("a.txt", "text/plain", b"xyz"); c.save_draft(); c.touch(); c.save_draft()
        self.assertEqual(self.s.one("SELECT COUNT(*) FROM messages WHERE deleted=0")[0], 1); c.send(); self.assertEqual(len(w.composers), 0)
        w.unsend(self.s.one("SELECT id FROM outbox")[0]); c = list(w.composers)[0]; self.assertIn("Hallo Ana", c.body.toPlainText()); self.assertEqual(len(c.atts), 1); self.assertIn("ana@example.org", c.to.text()); c.send()
        self.assertTrue(until(lambda: H.got)); self.assertTrue(until(lambda: not self.s.one("SELECT 1 FROM outbox"))); QTest.qWait(600); m = mu.Content(mu.parse(H.got[0].content)); self.assertIn("Hallo Ana", m.text); self.assertIn("Gruß", m.html); self.assertEqual(m.attachments[0]["data"], b"xyz"); self.assertEqual(len(H.got), 1)
        self.assertTrue(until(lambda: not self.s.one("SELECT 1 FROM ops") and not w.engine.run, 25)); self.assertEqual(int(self.c.select("Sent")[1][0]), 1); self.assertEqual(int(self.c.select("Drafts")[1][0]), 0)

    def test_2_reply_flow(self):
        w = self.w; H.got.clear(); i = self.deliver(mu.build(("Bo", "bo@x.de"), [("", "u@example.org"), ("Cy", "cy@x.de")], [("", "di@x.de")], [], "Frage", "Passt das?").as_bytes()); w.mail.reload(); w.mail.go(i); w.mail.reply("all"); c = list(w.composers)[0]
        self.assertEqual((c.to.text(), c.subj.text()), ("Bo <bo@x.de>", "Re: Frage")); self.assertIn("cy@x.de", c.cc.text()); self.assertIn("di@x.de", c.cc.text()); self.assertNotIn("u@example.org", c.cc.text()); c.send(); self.assertTrue(until(lambda: H.got))
        self.assertTrue(until(lambda: self.s.one("SELECT answered FROM messages WHERE id=?", i)[0])); self.assertEqual(len({r[0] for r in self.s.all("SELECT thread FROM messages WHERE subject LIKE '%Frage'")}), 1)
        w.mail.reload(); w.mail.go(i); w.mail.delete(); f = lambda: self.s.one("SELECT f.role FROM folders f JOIN messages m ON m.folder_id=f.id WHERE m.id=?", i)[0]; self.assertEqual(f(), "trash"); w.mail.undo(); self.assertEqual(f(), "inbox")
        w.mail.go(i); w.mail.snooze(int(time.time()) - 1); w.engine.minute(); self.assertEqual(self.s.one("SELECT snooze_until FROM messages WHERE id=?", i)[0], 0)
        for t in ("frage", "von:bo", "gibtsnicht", ""):
            w.mail.q.setText(t); w.mail.reload()
        w.mail.set_cat([i], "Arbeit", True); w.mail.toggle_flag(); w.mail.toggle_pin(); w.mail.mute("x", True); w.mail.reader.show_message(i)

    def test_3_failure(self):
        H.fail = True; said.clear()
        try:
            self.w.compose(to="ana@example.org", subject="Scheitert"); c = list(self.w.composers)[0]; c.send(); self.assertTrue(until(lambda: self.s.one("SELECT 1 FROM outbox WHERE status='Fehler'"))); until(lambda: said); self.assertIn("nicht gesendet", said[-1])
        finally:
            H.fail = False
        self.s.run("DELETE FROM outbox")

    def test_4_invite(self):
        a = (datetime.now() + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0); e = dict(uid="inv1", summary="Runde", location="", description="", start=a.isoformat(), end=(a + timedelta(hours=1)).isoformat(), allday=0, tz="Europe/Berlin", rrule="", exdates=[], recurrence_id="", reminder=-1, status="busy", private=0, category="", organizer="bo@x.de", attendees=[{"email": "u@example.org", "name": "Uli"}], sequence=0); H.got.clear()
        i = self.deliver(mu.build(("Bo", "bo@x.de"), [("", "u@example.org")], [], [], "Einladung", "x", calendar=(ical.write_ics([e], "REQUEST"), "REQUEST")).as_bytes()); r = self.w.mail.reader; r.show_message(i); r.rsvp(ical.parse_ics(r.c.calendar[0])[1], "ACCEPTED"); self.assertTrue(until(lambda: H.got)); t, m = mu.Content(mu.parse(H.got[0].content)).calendar
        self.assertEqual((m, H.got[0].rcpt_tos, ical.parse_ics(t)[1][0]["attendees"][0]["partstat"]), ("REPLY", ["bo@x.de"], "ACCEPTED")); self.assertEqual(self.s.one("SELECT partstat FROM events WHERE uid='inv1'")[0], "ACCEPTED")
        # Absage nur vom Einladenden
        for who, left in ("boese@x.de", 1), ("bo@x.de", 1):
            i = self.deliver(mu.build(("", who), [("", "u@example.org")], [], [], "Abgesagt", who, calendar=(ical.write_ics([e], "CANCEL"), "CANCEL")).as_bytes()); r.show_message(i); self.assertEqual(self.s.one("SELECT COUNT(*) FROM events WHERE uid='inv1'")[0], left)
        self.w.cal.remove_uid("inv1", "", self.w); self.assertIsNone(self.s.one("SELECT 1 FROM events WHERE uid='inv1'"))

    def test_5_series(self):
        w, s = self.w.cal, self.s; cal = s.one("SELECT id FROM calendars")[0]; mk = lambda rr: s.insert("events", calendar_id=cal, uid="ser", summary="Serie", start="2027-03-01T09:00:00", end="2027-03-01T10:00:00", tz="Europe/Berlin", rrule=rr); lo, hi = datetime(2027, 2, 1), datetime(2027, 5, 1)
        occ = lambda: sorted((o for o in w.occurrences(lo, hi) if o.e["summary"] == "Serie"), key=lambda o: o.a); clear = lambda: s.run("DELETE FROM events WHERE summary='Serie'")
        for rr in ("FREQ=WEEKLY;COUNT=6", "FREQ=WEEKLY;UNTIL=20270405T215959Z"):
            clear(); mk(rr); self.assertEqual(len(occ()), 6); w.scope = lambda _: "one"; o = occ()[2]; w.reschedule(o, o.a + timedelta(hours=2), o.b + timedelta(hours=2)); self.assertEqual([x.a.hour for x in occ()], [9, 9, 11, 9, 9, 9])
            w.delete(occ()[2]); self.assertEqual(len(occ()), 5); w.scope = lambda _: "rest"; o = occ()[3]; w.reschedule(o, o.a + timedelta(hours=5), o.b + timedelta(hours=5)); self.assertEqual([x.a.hour for x in occ()], [9, 9, 9, 14, 14], rr)
            w.delete(occ()[4]); self.assertEqual(len(occ()), 4); w.scope = lambda _: "all"; w.delete(occ()[0]); self.assertEqual(len(occ()), 1)
        clear()
        for v, _ in ui_cal.VIEWS:
            w.set_view(v); w.step(1); w.step(-1); QTest.qWait(30)
        d = ui_cal.EventDialog(w, dict(id=None, calendar_id=cal, uid="n", summary="", location="", description="", start="2027-01-05T09:00:00", end="2027-01-05T10:00:00", allday=0, tz="Europe/Berlin", rrule="", exdates=[], recurrence_id="", reminder=15, status="busy", private=0, category="", organizer="", attendees=[], sequence=0))
        from PySide6.QtCore import QDate, QTime
        d.t1.setTime(QTime(11, 0)); self.assertEqual(d.t2.time(), QTime(12, 0)); d.d1.setDate(QDate(2027, 1, 7)); self.assertEqual(d.d2.date(), QDate(2027, 1, 7)); d.allday.setChecked(True); d.ok(); self.assertEqual((d.e["start"], d.e["end"]), ("2027-01-07", "2027-01-08"))

    def test_6_settings(self):
        from zugpost.ui_settings import RuleDialog, Settings
        for p in ("Allgemein", "Ansicht", "Konten", "Regeln", "Daten"):
            x = Settings(self.w, p); x.show(); QTest.qWait(20); x.accept()
        r = RuleDialog(self.w, None, [{"field": "from", "op": "contains", "value": "bo@x.de"}]); r.accept(); self.assertEqual(self.s.one("SELECT COUNT(*) FROM rules")[0], 1)
        for k, v in (("columns", True), ("pane", "bottom"), ("theme", "dark"), ("density", "tight"), ("preview", 2), ("font_size", 12), ("threads", False), ("pane", "off"), ("columns", False), ("pane", "right")):
            self.s.set(k, v); self.w.apply_settings(); QTest.qWait(20)
        for i in range(5):
            self.w.go(i); QTest.qWait(20)

    def test_8_autoreply_and_send_only(self):
        s = self.s; H.got.clear(); s.set("autoreply", dict(on=True, text="Bin weg", subject="Abwesend", since=int(time.time()), log={})); self.deliver(mu.build(("Eva", "eva@x.de"), [("", "u@example.org")], [], [], "Frage", "Da?").as_bytes()); self.assertTrue(until(lambda: H.got)); self.assertIn(b"Auto-Submitted: auto-replied", H.got[0].content); self.assertEqual(H.got[0].rcpt_tos, ["eva@x.de"]); self.deliver(mu.build(("Eva", "eva@x.de"), [("", "u@example.org")], [], [], "Noch was", "Da?").as_bytes()); QTest.qWait(2500); self.assertEqual(len(H.got), 1); s.set("autoreply", {}); until(lambda: not self.w.engine.run)
        H.got.clear(); s.set("send_now", False); a = s.one("SELECT * FROM accounts WHERE id=?", self.a); self.w.enqueue(a, mu.build(("Uli", a["email"]), [("", "x@x.de")], [], [], "Wartet", "x"), ["x@x.de"]); QTest.qWait(2500); self.assertEqual(H.got, []); self.w.send_only(); self.assertTrue(until(lambda: H.got)); s.set("send_now", True); st = self.w.engine.state["Test"]; self.assertIn("abgeglichen", st)

    def test_9_idle(self):
        """Neue Nachricht kommt ohne Abruf an; nach einem Abbruch verbindet sich der Empfang neu."""
        e = self.w.engine; self.assertTrue(until(lambda: self.a in e.idlers and e.idlers[self.a].state == "aktiv"), {k: (d.state, d.is_alive()) for k, d in e.idlers.items()}); QTest.qWait(300)

        def arrives(subj, t=12):
            self.c.append("INBOX", None, None, mu.build(("Eva", "eva@x.de"), [("", "u@example.org")], [], [], subj, "Da?").as_bytes()); return until(lambda: self.s.one("SELECT 1 FROM messages WHERE subject=?", subj), t)
        e.t_sync.stop(); self.assertTrue(arrives("Sofort eins")); self.assertTrue(arrives("Sofort zwei")); d = e.idlers[self.a]

        def cut():
            old = d.c
            try:
                old.sock.shutdown(2)
            except OSError:  # der Testserver war schneller
                pass
            self.assertTrue(until(lambda: d.c is not old and d.state == "aktiv")); QTest.qWait(300)
        cut(); self.assertTrue(arrives("Sofort drei", 20)); net.Idler.RENEW = 1; cut(); QTest.qWait(3500); self.assertTrue(until(lambda: d.state == "aktiv")); self.assertTrue(arrives("Sofort vier", 20)); net.Idler.RENEW = 540; self.s.set("idle", False); e.idle(); self.assertEqual(e.idlers, {}); self.assertTrue(until(lambda: not d.is_alive(), 5)); self.s.set("idle", True); e.idle(); self.assertTrue(until(lambda: e.idlers[self.a].state == "aktiv")); self.w.set_offline(True); self.assertEqual(e.idlers, {}); self.w.set_offline(False); until(lambda: not e.run)

    def test_7_reminder(self):
        n = datetime.now().replace(second=0, microsecond=0) + timedelta(minutes=5); i = self.s.insert("events", calendar_id=1, uid="r", summary="Bald", start=n.isoformat(), end=(n + timedelta(hours=1)).isoformat(), tz="Europe/Berlin", reminder=15); got = []; self.w.engine.reminder.disconnect(); self.w.engine.reminder.connect(got.append); self.w.engine.minute(); self.w.engine.minute(); self.assertEqual(len(got), 1); self.s.run("DELETE FROM events WHERE id=?", i)


if __name__ == "__main__":
    unittest.main()
