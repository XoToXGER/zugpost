"""Verknüpfung von Mails mit Terminen und Aufgaben."""
import os, sys, tempfile, unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ["ZUGPOST_NOWEB"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from zugpost import bezug, extras, ki, mailutil as mu
from zugpost.store import Store

TAG = (datetime.now() + timedelta(days=3)).replace(hour=10, minute=0, second=0, microsecond=0)


class Kern(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(d.cleanup); self.s = s = Store(d.name); self.addCleanup(s.close); self.dir = d.name
        self.a, self.b = (extras.local_folder(s, n) for n in ("Eins", "Zwei")); self.mid = self.mail("Bitte Rechnung prüfen")

    def mail(self, subj, **kw):
        return self.s.add_message(self.a, mu.build(("Bo Beispiel", "bo@x.example"), [("", "kim@x.example")], [], [], subj, "Text").as_bytes())[0]

    def termin(self, **kw):
        return self.s.insert("events", **{**dict(calendar_id=1, uid="u1", summary="Prüfung", start=TAG.isoformat(), end=(TAG + timedelta(hours=1)).isoformat()), **bezug.link(self.s, self.mid), **kw})

    def test_link(self):
        s = self.s; t = s.insert("tasks", title="Prüfen", **bezug.link(s, self.mid)); r = lambda: s.one("SELECT * FROM tasks WHERE id=?", t); self.assertEqual(bezug.show(s, r()), dict(id=self.mid, text="Bo Beispiel · Bitte Rechnung prüfen", gone=False, trash=False))
        s.move(self.mid, self.b); self.assertEqual(bezug.find(s, r())["id"], self.mid)
        # anderes Programm oder anderes Konto: neue Nummer, gleiche Kennung
        raw = s.raw(self.mid); s.drop_message(self.mid); self.assertTrue(bezug.show(s, r())["gone"]); neu = self.mail("Etwas ganz anderes"); self.assertIsNone(bezug.find(s, r()), "neu vergebene Nummern führen nicht zur falschen Mail"); wieder = s.add_message(self.b, raw)[0]; self.assertEqual(bezug.find(s, r())["id"], wieder); self.assertEqual(bezug.made(s, neu), [])
        self.assertIsNone(bezug.show(s, s.one("SELECT * FROM tasks WHERE id=?", s.insert("tasks", title="Ohne")))); self.assertEqual(bezug.link(s, 999), {}); self.assertEqual(bezug.link(s, None), {})

    def test_ohne_kennung(self):
        s = self.s; s.run("UPDATE messages SET msgid='' WHERE id=?", self.mid); t = s.insert("tasks", title="Prüfen", **bezug.link(s, self.mid)); r = s.one("SELECT * FROM tasks WHERE id=?", t); self.assertEqual(bezug.find(s, r)["id"], self.mid); self.assertEqual(len(bezug.made(s, self.mid)), 1); s.run("UPDATE messages SET subject='Anders' WHERE id=?", self.mid); self.assertIsNone(bezug.find(s, r)); self.assertEqual(bezug.made(s, self.mid), [])

    def test_papierkorb(self):
        s = self.s; self.termin(); s.run("UPDATE folders SET role='trash' WHERE id=?", self.b); s.move(self.mid, self.b); e = s.one("SELECT * FROM events"); self.assertTrue(bezug.show(s, e)["trash"]); kopie = s.add_message(self.a, s.raw(self.mid))[0]; self.assertEqual(bezug.find(s, e)["id"], kopie)

    def test_rueckverweis(self):
        s = self.s; t = s.insert("tasks", title="Prüfen", due="2027-02-03", **bezug.link(s, self.mid)); self.termin(rrule="FREQ=WEEKLY"); self.termin(recurrence_id=TAG.isoformat()); x = bezug.made(s, self.mid); self.assertEqual([i["kind"] for i in x], ["task", "event"], "Ausnahmen einer Serie zählen nicht extra"); self.assertEqual(bezug.text(x[0]), "Aufgabe: Prüfen, fällig 03.02.2027"); self.assertIn(f"{TAG:%d.%m.%Y}", bezug.text(x[1])); s.update("tasks", t, done=1); self.assertEqual(bezug.text(bezug.made(s, self.mid)[0]), "Aufgabe: Prüfen, erledigt")

    def test_warnung(self):
        s = self.s; o = self.mail("Andere"); self.assertEqual(bezug.warn(s, [self.mid, o]), ""); t = s.insert("tasks", title="Prüfen", **bezug.link(s, self.mid)); self.assertEqual(bezug.warn(s, [o]), ""); self.assertEqual(bezug.warn(s, [self.mid]), "Damit verknüpft: Aufgabe „Prüfen“"); s.update("tasks", t, done=1); self.assertEqual(bezug.warn(s, [self.mid]), "", "Erledigtes warnt nicht"); self.termin(end="2020-01-01T10:00:00"); self.assertEqual(bezug.warn(s, [self.mid]), "", "Vergangenes auch nicht")

    def test_alte_aufgaben(self):
        s = self.s; t = s.insert("tasks", title="Alt", msg_id=self.mid); w = s.insert("tasks", title="Verwaist", msg_id=4711); bezug.migrate(s); self.assertEqual(bezug.find(s, s.one("SELECT * FROM tasks WHERE id=?", t))["id"], self.mid); self.assertIsNone(s.one("SELECT msg_id FROM tasks WHERE id=?", w)[0])

    def test_ki(self):
        s = self.s; h = s.insert("hints", msg_id=self.mid, title="Prüfen", status="open"); t = ki.accept(s, h); self.assertEqual(bezug.find(s, s.one("SELECT * FROM tasks WHERE id=?", t))["id"], self.mid)


class Fenster(unittest.TestCase):
    def setUp(self):
        from PySide6.QtWidgets import QApplication
        from zugpost import app as A; from zugpost.demo import fill
        self.q = QApplication.instance() or QApplication([]); d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(d.cleanup); self.s = s = Store(d.name); self.addCleanup(s.close); fill(s); self.err = []; hook = sys.excepthook; sys.excepthook = lambda *a: self.err.append(a); self.addCleanup(setattr, sys, "excepthook", hook)
        self.w = w = A.Main(s); w.engine.offline = True; w.show(); w.go(0); w.mail.select_key(["unified"]); self.mid = s.one("SELECT id FROM messages WHERE subject LIKE 'Zugverbindung%'")[0]; w.mail.go(self.mid)

    def tearDown(self):
        from PySide6.QtTest import QTest
        self.w.mail.read_timer.stop(); self.w.quit(); self.w.deleteLater(); QTest.qWait(50); self.assertEqual(self.err, [])

    def dialog(self, klasse, tun, los):
        """Dialog öffnen, etwas darin tun und speichern"""
        def exec_(d):
            d.show(); self.q.processEvents(); tun(d); return 1
        with mock.patch.object(klasse, "exec", exec_):
            return los()

    def zeile(self, d):
        from PySide6.QtWidgets import QToolButton
        return d.findChild(QToolButton, "maillink")

    def test_termin(self):
        from zugpost import ui_cal; from PySide6.QtWidgets import QDialog
        w, s = self.w, self.s; auf = []

        def tun(d):
            z = self.zeile(d); self.assertIn("Zugverbindung", z.text()); z.click(); self.q.processEvents(); f = [x for x in d.findChildren(QDialog) if x.isVisible()]; auf.append(f[0].windowTitle()); f[0].close(); d.ok()
        n = s.one("SELECT COUNT(*) FROM events")[0]; self.dialog(ui_cal.EventDialog, tun, lambda: w.event_from_mail(self.mid)); self.assertEqual(s.one("SELECT COUNT(*) FROM events")[0], n + 1); self.assertIn("Zugverbindung", auf[0]); e = s.one("SELECT * FROM events WHERE mail!=''"); self.assertEqual(bezug.find(s, e)["id"], self.mid)
        w.go(1); w.cal.goto(datetime.fromisoformat(e["start"]).date()); o = next(o for o in w.cal.occ if o.e["id"] == e["id"]); self.assertIn("Mail: ", w.cal.tip(o)); self.dialog(ui_cal.EventDialog, lambda d: (d.title.setText("Bahn"), d.ok()), lambda: w.cal.edit(o)); e = s.one("SELECT * FROM events WHERE id=?", e["id"]); self.assertEqual(e["summary"], "Bahn"); self.assertTrue(e["mail"], "Bearbeiten löst die Verknüpfung nicht")
        w.go(0); w.mail.go(self.mid); r = w.mail.reader; r.show_message(self.mid); self.assertIsNotNone(r.mdw); s.run("DELETE FROM events WHERE id=?", e["id"]); r.show_message(self.mid); self.assertIsNone(r.mdw)

    def test_aufgabe(self):
        from PySide6.QtWidgets import QDialog
        w, s = self.w, self.s; self.dialog(QDialog, lambda d: self.assertIsNotNone(self.zeile(d)), lambda: w.task_from_mail(self.mid)); t = s.one("SELECT * FROM tasks WHERE mail!=''"); self.assertEqual(t["msg_id"], self.mid); self.assertIsNotNone(w.mail.reader.mdw, "erscheint sofort über der Mail")
        i = next(k for k, r in enumerate(w.tasks.rows) if r["id"] == t["id"]); self.assertFalse(w.tasks.t.item(i, 1).icon().isNull()); w.open_made(dict(kind="task", id=99999)); said = []
        with mock.patch.object(w, "say", said.append):
            w.mail.delete({self.mid})
        self.assertIn("Damit verknüpft: Aufgabe", " ".join(said)); texte = []
        with mock.patch("zugpost.ui_mail.ask", lambda *a, **k: texte.append(a[2])):
            w.mail.delete({self.mid})
        self.assertIn("bleiben", texte[0]); s.expunge(self.mid); s.drop_message(self.mid); self.dialog(QDialog, lambda d: self.assertFalse(self.zeile(d).isEnabled()), lambda: w.tasks.edit(s.one("SELECT * FROM tasks WHERE id=?", t["id"])))


if __name__ == "__main__":
    unittest.main()
