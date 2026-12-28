"""Funktionen aus 0.3.0: Logik und Oberfläche ohne Netz."""
import json, os, shutil, stat, sys, tempfile, time, traceback, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("ZUGPOST_NOWEB", "1")
if hasattr(time, "tzset"):
    os.environ["TZ"] = "Europe/Berlin"; time.tzset()
from datetime import date, datetime, timedelta
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog
from zugpost import app as A, extras as E, ical, mailutil as mu, plat, rules, ui_backup, ui_cal, ui_compose, ui_extra as X, ui_mail, ui_misc, ui_settings
from zugpost.store import Store

errors = []; sys.excepthook = lambda *a: (errors.append(a), traceback.print_exception(*a)); said = []; answer = [True]


def patch():
    for m in (A, ui_backup, ui_cal, ui_compose, X, ui_mail, ui_misc, ui_settings):
        m.ask = lambda *a, **k: answer[0]; m.tell = lambda p, t, x, bad=False: said.append(x)


def mail(frm, to, subj, text, ref="", days=0, extra=None, atts=()):
    m = mu.build(frm, to, [], [], subj, text, attachments=atts, in_reply_to=ref, extra=extra); del m["Date"]; from email.utils import format_datetime; m["Date"] = format_datetime((datetime.now() - timedelta(days=days)).astimezone()); return m


ME, BO = ("Uli", "u@example.org"), ("Bo", "bo@x.de")


def setup():
    s = Store(tempfile.mkdtemp()); a = s.insert("accounts", name="Test", email=ME[1], realname="Uli", kind="imap", signature="Gruß\nUli"); f = {}
    for n, r in (("INBOX", "inbox"), ("Sent", "sent"), ("Drafts", "drafts"), ("Archive", "archive"), ("Trash", "trash"), ("Junk", "junk"), ("Projekt", ""), ("Projekt/Alt", "")):
        f[r or n] = s.insert("folders", account_id=a, path=n, name=n, role=r)
    return s, a, f


def warte(f, t=40):  # die Mac-Rechner bei GitHub sind manchmal sehr langsam
    e = time.time() + t
    while not f() and time.time() < e:
        QTest.qWait(20)
    return f()


class Logik(unittest.TestCase):
    def test_feiertage(self):
        h = E.holidays(2027, "NW"); self.assertEqual(h[date(2027, 3, 26)], "Karfreitag"); self.assertEqual(h[date(2027, 5, 27)], "Fronleichnam"); self.assertIn(date(2027, 11, 1), h); self.assertNotIn(date(2027, 10, 31), h); self.assertEqual(len(h), 11)
        self.assertEqual([d for d, n in E.holidays(2026, "SN").items() if "Buß" in n], [date(2026, 11, 18)]); self.assertEqual(E.holidays(2023, "SN")[date(2023, 11, 22)], "Buß- und Bettag"); self.assertEqual({k: len(E.holidays(2027, k)) for k in ("DE", "BE", "BY", "BB", "HH", "SL", "AT")}, dict(DE=9, BE=10, BY=12, BB=12, HH=10, SL=12, AT=13)); self.assertEqual(E.holidays(2027, ""), {})

    def test_aufraeumen(self):
        s, a, f = setup(); m1 = mail(BO, [ME], "Plan", "Treffen wir uns um drei?\nOder später?", days=3); m2 = mail(ME, [BO], "Re: Plan", "Um vier.\n\nAm 1.1. um 10:00 schrieb Bo:\n> Treffen wir uns um drei?\n> Oder später?", m1["Message-ID"], 2); m3 = mail(BO, [ME], "Re: Plan", "Gut.\n\nAm 2.1. um 10:00 schrieb Uli:\n> Um vier um fünf.", m2["Message-ID"], 1)
        ids = [s.add_message(f["inbox"], m.as_bytes(), seen=1)[0] for m in (m1, m2, m3)]; self.assertEqual(E.redundant(s, ids), ids[:1]); s.update("messages", ids[0], seen=0); self.assertEqual(E.redundant(s, ids), []); s.set("clean_keep_unread", False); self.assertEqual(E.redundant(s, ids), ids[:1]); s.move(ids[1], f["trash"]); self.assertEqual(E.redundant(s, ids), [])
        x = mail(BO, [ME], "A", "Siehe Datei", days=2, atts=[("a.txt", "text/plain", b"x")]); y = mail(ME, [BO], "Re: A", "Ok\n\nBo schrieb am 1.1.:\n> Siehe Datei", x["Message-ID"], 1); i = [s.add_message(f["inbox"], m.as_bytes(), seen=1)[0] for m in (x, y)]; self.assertEqual(E.redundant(s, i), [])

    def test_abwesenheit(self):
        s, a, f = setup(); put = lambda m, r="inbox": s.add_message(f[r], m.as_bytes())[0]; n = int(time.time()); s.set("autoreply", dict(on=True, text="Bin weg", subject="Abwesend", since=n - 1000, log={})); out = lambda: s.all("SELECT * FROM outbox")
        self.assertEqual(E.autoreply(s, [put(mail(BO, [ME], "Hallo", "x"))]), 1); r = mu.parse(bytes(out()[0]["raw"])); self.assertEqual((r["Auto-Submitted"], r["Subject"], json.loads(out()[0]["rcpts"])), ("auto-replied", "Abwesend: Hallo", ["bo@x.de"])); self.assertEqual(E.autoreply(s, [put(mail(BO, [ME], "Nochmal", "x"))]), 0)
        no = [mail(("L", "l@x.de"), [ME], "Liste", "x", extra={"List-Id": "<l.x.de>"}), mail(("R", "r@x.de"), [ME], "Auto", "x", extra={"Auto-Submitted": "auto-generated"}), mail(("N", "noreply-7@x.de"), [ME], "N", "x"), mail(("B", "bulk@x.de"), [ME], "B", "x", extra={"Precedence": "bulk"}), mail(("C", "c@x.de"), [("", "alle@x.de")], "nicht direkt", "x"), mail(ME, [ME], "selbst", "x"), mail(("O", "old@x.de"), [ME], "alt", "x", days=2), mail(("M", "MAILER-DAEMON@x.de"), [ME], "Unzustellbar", "x")]
        self.assertEqual(E.autoreply(s, [put(m) for m in no]), 0); self.assertEqual(E.autoreply(s, [put(mail(("J", "j@x.de"), [ME], "Spam", "x"), "junk")]), 0); s.set("autoreply", dict(s.get("autoreply"), to=n - 5)); self.assertEqual(E.autoreply(s, [put(mail(("Z", "z@x.de"), [ME], "zu spät", "x"))]), 0)
        s.set("autoreply", dict(s.get("autoreply"), to=0, contacts=True)); z = put(mail(("Z", "z@x.de"), [ME], "Kontakt", "x")); self.assertEqual(E.autoreply(s, [z]), 0); s.insert("contacts", uid="z", name="Z", emails='["Z@x.de"]'); self.assertEqual(E.autoreply(s, [z]), 1); s.set("autoreply", dict(s.get("autoreply"), on=False)); self.assertEqual(E.autoreply(s, [put(mail(("Y", "y@x.de"), [ME], "aus", "x"))]), 0)

    def test_archiv_regeln_kopie(self):
        s, a, f = setup(); ids = [s.add_message(f["inbox"], mail(BO, [ME], f"M{d}", "x", days=d).as_bytes(), seen=int(d != 300))[0] for d in (1, 200, 300, 400)]; s.set_flag(ids[3], "flagged", True); self.assertEqual(E.auto_archive(s), []); s.set("autoarchive", 3); self.assertEqual(E.auto_archive(s), [ids[1]]); self.assertEqual(E.auto_archive(s), [])
        s.insert("rules", name="r", match_all=1, conditions=json.dumps([dict(field="important")]), actions=json.dumps([dict(do="copy", value=str(f["Projekt"])), dict(do="alert")])); m = mu.build(BO, [ME], [], [], "Eilig", "x", importance=1); i = s.add_message(f["inbox"], m.as_bytes())[0]; self.assertEqual(rules.apply(s, [i, ids[0]]), [i, ids[0]]); self.assertEqual(s.get("alerts"), [i]); self.assertEqual([r[0] for r in s.all("SELECT subject FROM messages WHERE folder_id=?", f["Projekt"])], ["Eilig"])

    def test_rss(self):
        s, a, f = setup(); rss = b'<?xml version="1.0"?><rss version="2.0"><channel><title>Blog</title><item><title>Eins &amp;amp; Zwei</title><link>https://b.de/1</link><guid>1</guid><pubDate>Tue, 01 Dec 2026 10:00:00 +0100</pubDate><description>&lt;p&gt;Text &lt;script&gt;x()&lt;/script&gt;&lt;/p&gt;</description></item><item><title>Zwei</title><link>javascript:alert(1)</link></item></channel></rss>'
        t, it = E.parse_feed(rss); self.assertEqual((t, it[0]["title"], len(it)), ("Blog", "Eins & Zwei", 2)); i = s.insert("feeds", name="Blog", url="https://b.de/rss", folder_id=E.local_folder(s, "RSS-Feeds/Blog")); self.assertEqual(len(E.store_feed(s, i, it)), 2); self.assertEqual(E.store_feed(s, i, it), []); r = s.one("SELECT * FROM messages WHERE subject='Eins & Zwei'"); self.assertEqual((r["sender"], datetime.fromtimestamp(r["date"]).day), ("feed@b.de", 1)); h, _ = mu.render_html(mu.Content(mu.parse(s.raw(r["id"])))); self.assertNotIn("<script", h); self.assertNotIn("javascript:", "".join(mu.render_html(mu.Content(mu.parse(s.raw(x[0]))))[0] for x in s.all("SELECT id FROM messages WHERE folder_id=?", s.one("SELECT folder_id FROM feeds")[0])))
        t, it = E.parse_feed(b'<feed xmlns="http://www.w3.org/2005/Atom"><title>At</title><entry><id>a</id><title>X</title><link rel="self" href="https://n"/><link href="https://j"/><updated>2026-12-01T10:00:00Z</updated><summary>s</summary></entry></feed>'); self.assertEqual((t, it[0]["link"], it[0]["body"]), ("At", "https://j", "s"))
        for bad in (b"<html><body/></html>", b'<!DOCTYPE x [<!ENTITY a "b">]><rss/>'):
            self.assertRaises(ValueError, E.parse_feed, bad)

    def test_csv(self):
        d = "Vorname;Nachname;Firma;E-Mail-Adresse;E-Mail 2: Adresse;Telefon geschäftlich;Mobiltelefon;Fax geschäftlich;Geburtstag;Ort geschäftlich;Notizen\nJörg;Maß;ACME;joerg@x.de;j2@x.de;0123 456;0170 1;0999 999;24.12.1980;Köln;\"a\nb\"\n;;;;;;;;;;\n".encode("cp1252"); c = E.parse_contacts_csv(d); self.assertEqual(len(c), 1); self.assertEqual((c[0]["name"], c[0]["emails"], c[0]["phones"], c[0]["birthday"], c[0]["address"], c[0]["notes"]), ("Jörg Maß", ["joerg@x.de", "j2@x.de"], ["0123 456", "0170 1"], "1980-12-24", "Köln", "a\nb"))
        self.assertEqual(E.parse_contacts_csv(b"First Name,Last Name,E-mail Address,Birthday\nAnn,Lee,ann@x.org,0/0/00\n")[0]["name"], "Ann Lee")

    @unittest.skipIf(plat.WIN, "readpst gibt es unter Windows nicht")
    def test_pst(self):
        t = tempfile.mkdtemp(); p = os.path.join(t, "readpst"); open(p, "w").write('#!/bin/sh\nd="$4"\nmkdir -p "$d/Archiv/Unter"\nprintf "From: a@x.de\\nSubject: Alt\\n\\nHallo" > "$d/Archiv/Unter/1.eml"\necho x > "$d/Archiv/2.vcf"\n'); os.chmod(p, 0o755); old = os.environ["PATH"]; os.environ["PATH"] = t + ":" + old
        try:
            r = list(E.pst_messages("x.pst", tempfile.mkdtemp())); self.assertEqual([x[0] for x in r], ["Archiv/Unter"]); self.assertIn(b"Alt", r[0][1])
        finally:
            os.environ["PATH"] = old

    @unittest.skipUnless(plat.WIN or plat.MAC, "nur mit eingebauter Prüfung")
    def test_systempruefung(self):
        have = E.dictionaries(); self.assertTrue(have); en = next(x for x in have if x.startswith("en")); p = E.speller(en, ["Zugpost"]); t = "This is a mistkae in Zugpost and house"; self.assertEqual([t[a:a + n] for a, n in p.wrong(t)], ["mistkae"]); self.assertIn("mistake", p.ask("mistkae")); p.close(); self.assertIsNone(p.ask("mistkae"))

    def test_dateinamen(self):
        old = plat.WIN; plat.WIN = True
        try:
            self.assertEqual([plat.file_name(x) for x in ("a:b?.txt", "CON", "nul.txt", "ok. ", "a.txt:x.exe")], ["a_b_.txt", "_CON", "_nul.txt", "ok", "a.txt_x.exe"])
        finally:
            plat.WIN = old

    def test_langer_schluessel(self):
        """Windows speichert lange Zugangsdaten in Teilen."""
        import types; from zugpost import net
        d = {}; k = types.SimpleNamespace(set_password=lambda s, u, v: d.__setitem__(u, v), get_password=lambda s, u: d.get(u), delete_password=lambda s, u: d.pop(u)); old, sys.modules["keyring"], w, net.WIN = sys.modules.get("keyring"), k, net.WIN, True
        try:
            v = "ä" + "x" * 2500; self.assertTrue(net.secret_set("t", v)); net._memory.clear(); self.assertEqual(net.secret_get("t"), v); self.assertEqual(len(d), 4); net.secret_del("t"); self.assertEqual(d, {})
        finally:
            net.WIN = w; sys.modules.pop("keyring"); old and sys.modules.__setitem__("keyring", old)

    def test_autosicherung(self):
        import tarfile; from zugpost.store import restore_backup
        s, a, f = setup(); i = s.add_message(f["inbox"], mail(BO, [ME], "Sicher", "x").as_bytes())[0]; t0 = datetime(2026, 1, 1, 8); d = E.backup_dir(s); self.assertTrue(d.endswith("-Sicherungen")); fs = [E.scheduled_backup(s, t0 + timedelta(days=7 * k)) for k in range(5)]; open(os.path.join(d, "Eigene.tar.gz"), "w").close()
        self.assertEqual(sorted(os.listdir(d)), sorted(["Eigene.tar.gz"] + [os.path.basename(x) for x in fs[2:]])); n = tempfile.mkdtemp() + "/neu"; restore_backup(fs[-1], n); z = Store(n); self.assertIn(b"Sicher", z.raw(i)); z.close(); s.set("auto_backup_dir", "/gibt/es/nicht"); self.assertRaises(OSError, E.scheduled_backup, s)

    def test_umstieg(self):
        """Datenbank ohne die neuen Spalten wird ergänzt, Daten bleiben."""
        s, a, f = setup(); i = s.add_message(f["inbox"], mail(BO, [ME], "Bleibt", "x").as_bytes())[0]; s.run("DROP TABLE feeds")
        for t, c, _ in E.COLUMNS:
            s.run(f"ALTER TABLE {t} DROP COLUMN {c}")
        d = s.dir; s.close(); s = Store(d); self.assertEqual(tuple(s.one("SELECT subject,due,remind FROM messages WHERE id=?", i)), ("Bleibt", "", 0)); s.one("SELECT * FROM feeds"); s.one("SELECT dsn FROM outbox")

    @unittest.skipUnless(not plat.system_spell() and "de_DE" in E.dictionaries(), "hunspell mit deutschem Wörterbuch fehlt")
    def test_rechtschreibung(self):
        p = E.Speller("de_DE,en_US", ["Zugpost"]); t = "Das ist ein Fehlre in Zugpost, schöne Straße and house. USB"; self.assertEqual([t[a:a + n] for a, n in p.wrong(t)], ["Fehlre"]); self.assertIn("Fehler", p.ask("Fehlre")); p.close(); self.assertIsNone(p.ask("Fehlre")); self.assertEqual(E.Speller("gibtesnicht").wrong("abc xyz"), [])


class Fenster(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        patch(); c.q = QApplication.instance() or QApplication([]); c.s, c.a, c.f = setup(); A.apply_theme("light"); c.w = A.Main(c.s); c.w.engine.offline = True; c.w.show()

    @classmethod
    def tearDownClass(c):
        c.s.run("DELETE FROM outbox"); [setattr(x, "dirty", False) for x in c.w.composers]; c.w.quit()

    def setUp(self):
        self.w.go(0); self.w.mail.reader.clear(); answer[0] = True; said.clear(); self.s.run("DELETE FROM outbox"); [self.s.drop_message(r[0]) for r in self.s.all("SELECT id FROM messages")]; self.s.run("DELETE FROM ops")
        for w in list(self.w.composers):
            w.dirty = False; w.close()

    def tearDown(self):
        self.q.processEvents(); self.assertEqual(errors, [])

    def put(self, subj="Hallo", text="Text", folder="inbox", **k):
        i = self.s.add_message(self.f[folder], mail(k.pop("frm", BO), k.pop("to", [ME]), subj, text, **k).as_bytes(), uid=int(time.time_ns() % 10**9))[0]; self.w.refresh(); return i

    def pick(self, i, folder="inbox"):
        self.w.mail.select_key(["folder", self.f[folder]]); self.w.mail.go(i); self.assertEqual(self.w.mail.current_id(), i)

    def folder(self, i):
        return self.s.one("SELECT f.role||f.name FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.id=?", i)[0]

    def test_quickstep(self):
        i = self.put(); self.pick(i); self.s.set_flag(i, "flagged", True); X.run_step(self.w.mail, X.STEPS[0]); r = self.s.one("SELECT * FROM messages WHERE id=?", i); self.assertEqual((r["seen"], r["flagged"], self.folder(i)), (1, 0, "archiveArchive")); i = self.put("Frage"); self.pick(i); X.run_step(self.w.mail, X.STEPS[1]); c = list(self.w.composers)[0]; self.assertEqual((c.subj.text(), mu.split_addresses(c.to.text())), ("Re: Frage", [BO])); self.assertEqual(self.folder(i), "trashTrash")
        c.dirty = False; c.close(); i = self.put("Weiter"); self.pick(i); X.run_step(self.w.mail, dict(name="W", key="", acts=[dict(do="category", value="Arbeit"), dict(do="copy", value=self.f["Projekt"]), dict(do="forward", value="chef@x.de")])); self.assertEqual(self.w.last_window.to.text(), "chef@x.de"); self.assertEqual(self.s.one("SELECT categories FROM messages WHERE id=?", i)[0], "Arbeit"); self.assertEqual(self.s.one("SELECT COUNT(*) FROM messages WHERE subject='Weiter'")[0], 2)
        d = X.StepDialog(self.w, dict(name="A", key="", acts=[dict(do="move", value=self.f["Projekt"])])); d.accept(); self.assertEqual(d.r["acts"], [dict(do="move", value=self.f["Projekt"])])

    def test_nachverfolgung(self):
        i = self.put(); X.set_due(self.s, [i], date.today().isoformat(), int(time.time()) - 5); got = []; self.w.engine.reminder.connect(got.append); self.w.engine.minute(); self.w.engine.minute(); self.w.engine.reminder.disconnect(got.append); self.assertEqual(len(got), 1); self.assertIn("Hallo", got[0][0][0]); self.assertTrue(self.w.reminders.isVisible()); self.w.reminders.dismiss(); self.assertFalse(self.w.reminders.isVisible())
        w, a = self.s.search_sql("ist:fällig"); self.assertEqual(len(self.s.all(f"SELECT m.id FROM messages m JOIN folders f ON f.id=m.folder_id WHERE {w}", *a)), 1); self.pick(i); self.w.mail.set_sort(9, False); self.assertEqual(self.w.mail.model.rows[0][1], "Heute"); self.w.mail.set_sort(2, True); self.w.mail.toggle_flag(); self.assertEqual(tuple(self.s.one("SELECT flagged,due FROM messages WHERE id=?", i)), (0, ""))
        self.s.set("task_remind", True); self.s.set("task_hour", 0); t = self.s.insert("tasks", title="Steuer", due=date.today().isoformat()); got = []; self.w.engine.reminder.connect(got.append); self.w.engine.minute(); self.w.engine.minute(); self.assertEqual(len(got), 1); self.s.run("DELETE FROM tasks WHERE id=?", t); self.s.set("task_remind", False); self.w.reminders.rows.clear(); self.w.reminders.fill()

    def test_gruppen_und_sortierung(self):
        a, b = self.put("Alt", days=40), self.put("Neu", atts=[("x.bin", "application/octet-stream", b"0" * 200000)]); m = self.w.mail; self.pick(b)
        for c in range(len(ui_mail.COLS)):
            for d in (False, True):
                m.set_sort(c, d); self.assertEqual(m.model.total, 2); [m.model.data(m.model.index(r, k)) for r in range(m.model.rowCount()) for k in range(len(ui_mail.COLS))]
        m.set_sort(2, True); h = [x[1] for x in m.model.rows if x[0] == "h"]; self.assertEqual(h[0], "Heute"); r = m.list.visualRect(m.model.index(0, 0)); QTest.mouseClick(m.list.viewport(), Qt.LeftButton, pos=r.center()); self.assertEqual([x[0] for x in m.model.rows], ["h", "h", "m"]); self.assertEqual(m.model.rows[0][2], 1); self.s.set("columns", True); self.w.apply_settings(); self.w.grab(); self.s.set("groups", False); self.s.set("columns", False); self.w.apply_settings(); self.assertNotIn("h", [x[0] for x in m.model.rows]); m.reset_view(); self.assertIn("h", [x[0] for x in m.model.rows])

    def test_suche(self):
        a, b, c = self.put("Rechnung eins", "Betrag"), self.put("Rechnung zwei", folder="Projekt/Alt"), self.put("Rechnung drei", folder="trash"); m = self.w.mail; m.select_key(["folder", self.f["Projekt"]]); n = lambda: sum(x[0] == "m" for x in m.model.rows)
        m.search_all("rechnung"); self.assertEqual(n(), 2); self.assertTrue(m.scope.isVisible())
        for k, v in (("folder", 0), ("tree", 1), ("account", 2)):
            ui_mail.pick(m.scope, k); self.assertEqual(n(), v, k)
        ui_mail.pick(m.scope, "all"); self.s.set("search_trash", True); m.reload(); self.assertEqual(n(), 3); self.s.set("search_trash", False); m.reload(); m.go(a); m.reader.show_message(a); self.s.set("highlight", True); m.q.setText("betrag"); m.reload(); m.reader.show_message(a); self.assertEqual(len(m.reader.view.marks), 1); m.q.clear(); m.reload()
        self.put("An mich"); self.put("Verteiler", "Uli soll das machen", to=[("", "x@x.de")]); m.select_key(["folder", self.f["inbox"]])
        for k, v in (("ich", 2), ("wir", 1)):
            ui_mail.pick(m.filter, k); m.reload(); self.assertGreaterEqual(n(), v)
        ui_mail.pick(m.filter, "wir"); self.assertEqual([x[1]["subject"] for x in m.model.rows if x[0] == "m"], ["Verteiler"]); ui_mail.pick(m.filter, "")

    def test_ordner(self):
        s = self.s; m = self.w.mail; L = s.one("SELECT id FROM accounts WHERE kind='local'")[0]; a = s.insert("folders", account_id=L, path="A", name="A"); b = s.insert("folders", account_id=L, path="A/B", name="A/B"); z = s.insert("folders", account_id=L, path="Z", name="Z"); i = s.add_message(b, mail(BO, [ME], "drin", "x").as_bytes())[0]; g = lambda k: s.one("SELECT * FROM folders WHERE id=?", k)
        m.copy_folder(g(b), g(z)); self.assertEqual(s.one("SELECT COUNT(*) FROM messages m JOIN folders f ON f.id=m.folder_id WHERE f.name='Z/B' AND subject='drin'")[0], 1); m.move_folder(g(a), g(z)); self.assertEqual((g(a)["name"], g(b)["name"], g(b)["path"]), ("Z/A", "Z/A/B", "Z/A/B")); m.move_folder(g(b), g(z)); self.assertEqual(g(b)["name"], "Z/A/B"); self.assertIn("gibt es schon", said[-1]); X.folder_props(m, g(b)); self.assertIn("Nachrichten: 1", said[-1]); m.trash_all(g(b)); self.assertEqual(self.folder(i), "trashPapierkorb"); from PySide6.QtWidgets import QMenu; q = QMenu(); m.folder_targets(q, g(a), None); self.assertNotIn("Z/A/B", [x.text() for x in q.actions()]); X.empty_trash(self.w); self.assertIsNone(s.one("SELECT 1 FROM messages WHERE id=?", i)); [s.run("DELETE FROM folders WHERE id=?", x) for x in (a, b, z)]; s.run("DELETE FROM folders WHERE name LIKE 'Z/%'")

    def test_schreiben(self):
        s = self.s; s.set("signatures", {"Kurz": "U."}); s.set("sig_use", {str(self.a): ["n:Kurz", "none"]}); s.set("def_importance", 1); s.set("def_sensitivity", "Private"); s.set("def_dsn", True); self.w.compose(to="bo", subject="Test"); c = self.w.last_window; self.assertIn("U.", c.body.toPlainText()); self.assertNotIn("Gruß", c.body.toPlainText()); s.insert("contacts", uid="b", name="Bo", first="Bo", emails='["bo@x.de"]'); c.opts["Reply-To"] = "chef@x.de"; c.opts["expires"] = int(time.time()) + 9999
        c.named = "none"; c.swap_signature(); self.assertNotIn("U.", c.body.toPlainText()); c.named = "acc"; c.swap_signature(); self.assertIn("Gruß", c.body.toPlainText()); c.send(); o = s.one("SELECT * FROM outbox"); r = mu.parse(bytes(o["raw"])); self.assertEqual((json.loads(o["rcpts"]), o["dsn"], r["Importance"], r["Sensitivity"], r["Reply-To"]), (["bo@x.de"], 1, "high", "Private", "chef@x.de")); self.assertTrue(r["Expires"]); [s.run("DELETE FROM settings WHERE key=?", k) for k in ("sig_use", "def_importance", "def_sensitivity", "def_dsn")]; s.run("DELETE FROM contacts")
        i = self.put("Zitat", "Zeile eins\nZeile zwei"); self.pick(i)
        for st, want in (("prefix", "> Zeile eins"), ("include", "Zeile eins"), ("indent", "Zeile eins"), ("none", None), ("attach", None)):
            s.set("quote_reply", st); self.w.mail.reply("reply"); c = self.w.last_window; t = c.body.toPlainText(); self.assertIn(want, t) if want else self.assertNotIn("Zeile", t); self.assertEqual(len(c.atts), int(st == "attach")); c.dirty = False; c.close()
        s.set("quote_reply", "indent"); self.w.mail.forward_attached(); c = self.w.last_window; self.assertEqual(c.atts[0][0], "Zitat.eml"); self.assertIn(b"Zeile eins", c.atts[0][2]); X.AddressPicker(c).accept(); X.MessageOptions(c).accept()
        s.set("send_now", False); self.w.engine.offline = False; s.insert("outbox", account_id=999, raw=b"", sender="", rcpts="[]", subject="", send_at=0); self.w.engine.outbox(); self.assertEqual(s.one("SELECT status FROM outbox WHERE account_id=999")[0], "wartet"); self.w.engine.force = True; self.w.engine.outbox(); self.assertEqual(s.one("SELECT status FROM outbox WHERE account_id=999")[0], "Fehler"); self.w.engine.offline = True; s.set("send_now", True)

    @unittest.skipUnless(not plat.system_spell() and "de_DE" in E.dictionaries(), "hunspell mit deutschem Wörterbuch fehlt")
    def test_pruefung_im_fenster(self):
        i = self.put("Z", "Dies hier ist auch falshc"); self.pick(i); self.w.mail.reply("reply"); c = self.w.last_window; cur = c.body.textCursor(); cur.insertText("Das ist flasch und gut"); t = c.body.document().toPlainText(); self.assertEqual([t[a:a + n] for a, n in X.mistakes(c.body, self.w)], ["flasch"]); self.assertTrue(any(f.format.underlineColor().name() == "#d0342c" for f in c.body.document().firstBlock().layout().formats())); d = X.SpellDialog(c); self.assertTrue(d.next()); d.e.setText("falsch"); d.change(); self.assertIn("Das ist falsch und gut", c.body.toPlainText()); self.assertTrue(c.check_spelling(True)); self.w.learn("Zugpostig"); self.assertIsNone(self.w.speller().ask("Zugpostig")); self.assertNotIn("d0342c", c.make()[1].as_string())

    def test_kalender(self):
        s, c = self.s, self.w.cal; self.w.go(1); s.set("holidays", "BY"); s.set("second_tz", "America/New_York"); s.set("second_tz_label", "NY"); s.set("third_tz", "Asia/Tokyo"); n = datetime.now().replace(minute=0, second=0, microsecond=0); k = s.insert("calendars", name="Zwei", color="#aa0000")
        for cal, h in ((1, 9), (1, 9), (k, 22)):
            s.insert("events", calendar_id=cal, uid=f"p{cal}{h}{time.time_ns()}", summary="Plan", start=n.replace(hour=h).isoformat(), end=n.replace(hour=h + 1).isoformat(), tz="Europe/Berlin", reminder=15)
        for v, _ in ui_cal.VIEWS:
            c.set_view(v); self.w.grab()
        c.goto(date.today()); c.set_view("plan"); self.w.grab(); self.assertGreaterEqual(len(c.plan.hit), 3); self.assertGreaterEqual(c.plan.hours()[1], 23); c.goto(date(2027, 1, 6)); self.assertEqual([o.e["summary"] for o in c.occ], ["Heilige Drei Könige"]); self.assertTrue(c.readonly(c.occ[0])); s.set("end_early_short", 5); s.set("end_early_long", 10); self.assertEqual(c.shorten(n, n + timedelta(minutes=30)), n + timedelta(minutes=25)); self.assertEqual(c.shorten(n, n + timedelta(hours=1)), n + timedelta(minutes=50)); [s.run("DELETE FROM settings WHERE key=?", x) for x in ("end_early_short", "end_early_long", "second_tz", "third_tz", "holidays")]; s.run("DELETE FROM events"); s.run("DELETE FROM calendars WHERE id=?", k); c.load_cals()
        e = ui_cal.EventDialog(c, dict(id=None, calendar_id=1, uid="n", summary="", location="", description="", start="2027-01-05T09:00:00", end="2027-01-05T10:00:00", allday=0, tz="Europe/Berlin", rrule="", exdates=[], recurrence_id="", reminder=15, status="busy", private=0, category="", organizer="", attendees=[], sequence=0)); e.online(); self.assertTrue(e.loc.text().startswith("https://meet.jit.si/")); e.reject()

    def inv(self, uid, h, org="bo@x.de", method="REQUEST", at=ME[1], **kw):
        d = (datetime.now() + timedelta(days=2)).replace(hour=h, minute=0, second=0, microsecond=0); e = dict(uid=uid, summary="Runde", location="", description="", start=d.isoformat(), end=(d + timedelta(hours=1)).isoformat(), allday=0, tz="Europe/Berlin", rrule="", exdates=[], recurrence_id="", reminder=-1, status="busy", private=0, category="", organizer=org, attendees=[dict(email=at, name="U")], sequence=0); e.update(kw); m = mu.build(("", at if method == "COUNTER" else org), [ME], [], [], "Runde", "x", calendar=(ical.write_ics([e], method), method)); i = self.s.add_message(self.f["inbox"], m.as_bytes())[0]; self.w.refresh(); return i, e

    def test_besprechungen(self):
        s, c = self.s, self.w.cal; i, e = self.inv("a1", 9); c.auto_answer([i]); self.assertIsNone(s.one("SELECT 1 FROM events")); s.set("auto_invites", "accept"); c.auto_answer([i]); self.assertIsNone(s.one("SELECT 1 FROM events")); s.insert("contacts", uid="b", name="Bo", emails='["bo@x.de"]'); c.auto_answer([i]); self.assertEqual(s.one("SELECT partstat FROM events")[0], "ACCEPTED"); self.assertEqual(s.one("SELECT COUNT(*) FROM outbox")[0], 1); c.auto_answer([i]); self.assertEqual(s.one("SELECT COUNT(*) FROM outbox")[0], 1)
        j, _ = self.inv("a2", 9); c.auto_answer([j]); self.assertEqual(s.one("SELECT COUNT(*) FROM events")[0], 1); s.set("auto_invites", "decline"); c.auto_answer([j]); self.assertIn("Abgelehnt", s.one("SELECT subject FROM outbox ORDER BY id DESC")[0]); s.set("auto_invites", ""); s.run("DELETE FROM contacts"); s.run("DELETE FROM outbox")
        self.w.go(0); self.pick(i); s.set("invite_delete", True); r = self.w.mail.reader; r.rsvp(ical.parse_ics(r.c.calendar[0])[1], "TENTATIVE"); self.assertEqual(self.folder(i), "trashTrash"); s.set("invite_delete", False); self.pick(j); old = X.ProposeDialog.exec; X.ProposeDialog.exec = lambda d: (d.a.setDateTime(d.a.dateTime().addSecs(7200)), True)[1]
        try:
            r.propose(ical.parse_ics(r.c.calendar[0])[1][0])
        finally:
            X.ProposeDialog.exec = old
        o = mu.Content(mu.parse(bytes(s.one("SELECT raw FROM outbox ORDER BY id DESC")[0]))); self.assertEqual(o.calendar[1], "COUNTER"); self.assertIn("T110000", o.calendar[0].replace("T100000Z", "T110000")); s.run("DELETE FROM events")
        _, m = self.inv("mine", 14, ME[1], at="bo@x.de"); k = c.store_event({**m, "calendar_id": 1}); x, n = self.inv("mine", 16, ME[1], "COUNTER", "bo@x.de"); self.pick(x); s.run("DELETE FROM outbox"); r.accept_counter(k, ical.parse_ics(r.c.calendar[0])[1][0]); self.assertEqual(s.one("SELECT start,sequence FROM events WHERE id=?", k)[:], (n["start"], 1)); self.assertIn("Einladung", s.one("SELECT subject FROM outbox")[0]); s.run("DELETE FROM events"); s.run("DELETE FROM outbox")

    def test_kontakte(self):
        p = self.w.people; p.import_csv("Vorname;Nachname;E-Mail-Adresse\nAna;Zorn;ana@x.de\nBea;Alt;bea@x.de\n".encode()); p.import_csv("Vorname;Nachname;E-Mail-Adresse;Firma\nAna;Zorn;ANA@x.de;ACME\n".encode()); self.assertEqual(self.s.one("SELECT COUNT(*) FROM contacts")[0], 2); self.assertEqual(self.s.one("SELECT org FROM contacts WHERE last='Zorn'")[0], "ACME"); self.s.set("name_order", "last"); self.s.set("contact_sort", "last"); p.refresh(); self.assertEqual([p.l.item(k).text() for k in range(p.l.count())], ["Alt, Bea", "Zorn, Ana"]); [self.s.run("DELETE FROM settings WHERE key=?", k) for k in ("name_order", "contact_sort")]; self.s.run("DELETE FROM contacts")

    def test_leiste_und_einstellungen(self):
        i = self.put("Offen"); X.set_due(self.s, [i], "2026-01-02"); t = self.s.insert("tasks", title="Müll"); self.s.set("taskbar", True); self.w.apply_settings(); b = self.w.side; self.assertTrue(b.isVisible()); x = [b.l.item(k).text() for k in range(b.l.count())]; self.assertTrue(any("Offen\nFällig 02.01.2026" == y for y in x)); [b.l.item(k).setCheckState(Qt.Checked) for k in range(b.l.count()) if b.l.item(k).text().startswith(("Offen", "Müll"))]; QTest.qWait(50); self.assertEqual((self.s.one("SELECT flagged FROM messages WHERE id=?", i)[0], self.s.one("SELECT done FROM tasks WHERE id=?", t)[0]), (0, 1)); self.s.set("taskbar", False); self.w.apply_settings()
        for n in ("Allgemein", "Ansicht", "Symbolleiste", "Schreiben", "Rechtschreibung", "Signaturen", "Kalender", "Kontakte und Aufgaben", "Erinnerungen", "Suchen", "Konten", "Abwesenheit", "Regeln", "QuickSteps", "Aufräumen", "Kategorien", "Vorlagen", "Blockiert", "Daten", "Hilfe"):
            d = ui_settings.Settings(self.w, n); d.show(); self.q.processEvents(); d.grab(); d.accept()
        m = self.w.mail; self.s.set("toolbar", ["reply", "aloud"]); m.fill_toolbar(); self.assertEqual([a.text() for a in m.tb.actions() if a.text()], ["Antworten", "Vorlesen oder anhalten"]); self.s.set("toolbar_labels", True); m.fill_toolbar(); self.w.grab(); self.s.set("toolbar", ui_mail.TOOLBAR); self.s.set("toolbar_labels", False); m.fill_toolbar(); from PySide6.QtWidgets import QMenu
        for f in (m.fill_view, m.fill_clean, m.fill_steps, m.fill_more, m.fill_cats, m.fill_snooze, lambda q: X.fill_due(m, q)):
            q = QMenu(); f(q); self.assertGreater(len(q.actions()), 2)
        for d in (X.SizeDialog(self.w), X.ArchiveDialog(self.w), X.FeedDialog(self.w), X.SyncStatus(self.w), X.RemindWindow(self.w), X.DueDialog(self.w), X.Immersive(self.w, "T", "Text " * 200)):
            d.show(); self.q.processEvents(); d.grab(); d.close()

    def test_speichern(self):
        i = self.put("Datei", "Größe"); self.pick(i); m = self.w.mail; t = tempfile.mkdtemp(); old = ui_mail.QFileDialog.getSaveFileName
        try:
            for x, h in ((".pdf", "PDF (*.pdf)"), (".html", "Webseite (*.html)"), (".txt", "Nur Text (*.txt)"), (".eml", "Nachricht (*.eml)")):
                ui_mail.QFileDialog.getSaveFileName = lambda *a, h=h: (t + "/D.eml", h); m.export(); d = open(t + "/D" + x, "rb").read(); self.assertTrue(d[:4] == b"%PDF" if x == ".pdf" else len(d) > 20)
            self.assertIn("Größe", open(t + "/D.txt").read())
        finally:
            ui_mail.QFileDialog.getSaveFileName = old

    def test_menueband(self):
        from zugpost import ui_ribbon as R; w, s = self.w, self.s; self.assertEqual(len(w.ribbons), 5); self.assertFalse(w.mail.tb.isVisible()); seen = set()
        for k, _, tabs in R.MODULES:
            for t, gs in tabs(w):
                for g, cs in gs:
                    for c in cs:
                        self.assertIn(c.icon, R.U.P); self.assertNotIn(f"{k}/{t}/{g}/{c.name}", seen); seen.add(f"{k}/{t}/{g}/{c.name}"); self.assertTrue(c.go or c.menu); c.check and c.check(); c.when and c.when()
        from PySide6.QtWidgets import QMenu; i = self.put("Band"); self.pick(i); QTest.qWait(80); r = w.ribbons[0]
        for b in r.buttons:
            if b.cmd.menu:
                m = QMenu(); b.cmd.menu(m)
        f = lambda n: next(b for b in r.buttons if b.cmd.name == n); self.assertTrue(warte(f("Antworten").isEnabled)); f = lambda n: next(b for b in w.ribbons[0].buttons if b.cmd.name == n); f("Anheften").click(); self.assertEqual(s.one("SELECT pinned FROM messages WHERE id=?", i)[0], 1); f("Archivieren").click(); self.assertEqual(self.folder(i), "archiveArchive"); QTest.qWait(80)
        r.search.setText("band"); self.assertEqual(w.mail.q.text(), "band"); r.search.clear(); p = r.st.widget(0); p.fit(600); self.assertTrue(any(g.level == 2 for g in p.groups)); p.fit(99999); self.assertTrue(all(g.level == 0 for g in p.groups)); p.fit(p.width())
        h = w.rib.height(); r.toggle(); self.assertLess(w.rib.height(), h); r.clicked(0); self.assertEqual(w.rib.height(), h); r.used(); self.assertLess(w.rib.height(), h); r.toggle(); self.assertEqual(w.rib.height(), h)
        s.set("ribbon_hidden", ["mail/Start/QuickSteps", "mail/Start/Antworten/Als Anlage"]); w.build_ribbon(); n = [b.cmd.name for b in w.ribbons[0].buttons]; self.assertNotIn("Erledigt", n); self.assertNotIn("Als Anlage", n); s.set("ribbon_hidden", []); s.set("ribbon", False); w.build_ribbon(); self.assertTrue(w.mail.tb.isVisible()); self.assertEqual(w.ribbons, []); w.go(1); w.go(0); s.set("ribbon", True); w.build_ribbon(); self.assertFalse(w.mail.tb.isVisible())
        w.compose(to="a@x.de"); c = w.last_window; c.ribbon.build_all(); f = lambda n: next(b for b in c.ribbon.buttons if b.cmd.name == n); f("Wichtigkeit: hoch").click(); self.assertEqual(c.importance, 1); self.assertTrue(f("Wichtigkeit: hoch").isChecked()); f("Wichtigkeit: hoch").click(); self.assertEqual(c.importance, 0); f("Übermittlungsbestätigung").click(); self.assertTrue(c.opts["dsn"]); f("Bcc").click(); self.assertTrue(c.bcc.isVisible()); R.manual(w); [d.close() for d in w.findChildren(QDialog)]
        for k in (2, 3, 4):
            w.go(k); QTest.qWait(60)
        t = s.insert("tasks", title="Band"); w.go(3); w.tasks.refresh(); w.tasks.t.selectRow(0); b = next(b for b in w.ribbons[3].buttons if b.cmd.name == "Erledigt"); [QTest.qWait(20) for _ in range(250) if not b.isEnabled()]; b.click(); self.assertEqual(s.one("SELECT done FROM tasks WHERE id=?", t)[0], 1); s.run("DELETE FROM tasks")

    def test_kontoerkennung(self):
        d = ui_settings.AccountDialog(self.w); h = lambda: (d.srv["imap"][0].text(), d.srv["smtp"][0].text(), d.auth.currentData()); d.show()
        for a, want in (("a@gmail.com", ("imap.gmail.com", "smtp.gmail.com", "password")), ("a@gmx.de", ("imap.gmx.net", "mail.gmx.net", "password")), ("a@live.de", ("outlook.office365.com", "smtp-mail.outlook.com", "microsoft")), ("a@firma.example", ("", "", "password")), ("a@googlemail.com", ("imap.gmail.com", "smtp.gmail.com", "password"))):
            d.w["email"].setText(a); self.assertEqual(h(), want); self.assertEqual(d.w["username"].text(), a)
        self.assertFalse(d.srv["imap"][0].isVisible()); d.pw.setText("normales"); d.accept(); self.assertIn("App-Passwort", d.msg.text()); d.w["email"].setText("a@firma.example"); ui_mail.pick(d.prov, "google"); self.assertEqual(h()[0], "imap.gmail.com"); d.srv["imap"][0].setText("eigener.server"); d.w["email"].setText("b@gmx.de"); self.assertEqual(h()[0], "eigener.server"); d.reject()

    def test_zweiter_start(self):
        from PySide6.QtCore import QCoreApplication; import subprocess; v = A.listen(self.w, self.s.dir); r = subprocess.Popen([sys.executable, "-c", "import sys; from PySide6.QtCore import QCoreApplication; q = QCoreApplication([]); from zugpost.app import call_running; sys.exit(0 if call_running(sys.argv[1], 'mailto:neu@x.de?subject=Hallo') else 1)", str(self.s.dir)], cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        e = time.time() + 30
        while r.poll() is None and time.time() < e:
            QTest.qWait(50)
        QTest.qWait(300); self.assertEqual(r.returncode, 0); c = [x for x in self.w.composers if x.to.text() == "neu@x.de"]; self.assertEqual(c[0].subj.text(), "Hallo"); v.close()

    def bild(self, w=2400, h=1200, fmt="JPG", alpha=False):
        from PySide6.QtCore import QBuffer, QByteArray; from PySide6.QtGui import QColor, QImage; i = QImage(w, h, QImage.Format_ARGB32 if alpha else QImage.Format_RGB32); i.fill(QColor(200, 80, 40, 120 if alpha else 255)); b = QByteArray(); f = QBuffer(b); f.open(QBuffer.WriteOnly); i.save(f, fmt); return bytes(b)

    def test_bilder(self):
        s, w = self.s, self.w; w.compose(to="bo@x.de", subject="Foto"); c = w.last_window; c.body.textCursor().insertText("Vorher "); self.assertTrue(c.body.insert_image(self.bild(), "image/jpeg", "Urlaub.jpg")); self.assertFalse(c.body.insert_image(b"kein Bild", "image/png", "x.png")); cid = list(c.body.images)[0]; self.assertEqual(c.body.images[cid][3].width(), 1600)
        m = c.make()[1]; r = mu.parse(m.as_bytes()); types = [p.get_content_type() for p in r.walk()]; self.assertEqual(types, ["multipart/alternative", "text/plain", "multipart/related", "text/html", "image/jpeg"]); k = mu.Content(r); self.assertEqual(k.visible_attachments(), []); self.assertIn(f"cid:{cid}", k.html); self.assertIn("data:image/jpeg;base64", mu.render_html(k)[0]); self.assertIn("[Bild]", k.text); self.assertIn('width="600"', k.html)
        c.add_attachment("a.txt", "text/plain", b"x"); k = mu.Content(mu.parse(c.make()[1].as_bytes())); self.assertEqual([a["name"] for a in k.visible_attachments()], ["a.txt"]); c.save_draft(); i = c.draft_id; c.dirty = False; c.close(); d = ui_compose.reply_window(w, i, "draft"); self.assertEqual(list(d.body.images), [cid]); self.assertEqual([x[0] for x in d.atts], ["a.txt"]); self.assertIn(f"cid:{cid}", d.make()[1].as_string().replace("=\r\n", "").replace("=\n", "").replace("=3D", "=")); self.assertFalse(d.body.loadResource(2, __import__("PySide6.QtCore").QtCore.QUrl.fromLocalFile("/etc/hostname")).width())
        d.a_plain.setChecked(True); k = mu.Content(mu.parse(d.make()[1].as_bytes())); self.assertIsNone(k.html); self.assertEqual(sorted(a["name"] for a in k.visible_attachments()), ["Urlaub.jpg", "a.txt"]); h = d.body.embed(d.body.toHtml()); self.assertIn("data:image/jpeg", h); w.compose(); e = w.last_window; e.use_template(dict(subject="", body=h)); self.assertEqual(len(e.body.used_images(e.body.toHtml())), 1); self.assertNotIn("data:image", e.body.toHtml())
        from PySide6.QtCore import QMimeData; from PySide6.QtGui import QImage, QTextCursor; q = QMimeData(); q.setImageData(QImage.fromData(self.bild(50, 40, "PNG", True))); w.compose(); g = w.last_window; g.body.insertFromMimeData(q); self.assertEqual([x[0] for x in g.body.images.values()], ["image/png"]); self.assertEqual(g.atts, []); g.show(); self.q.processEvents(); t = g.body.document().toPlainText().index("\ufffc"); z = QTextCursor(g.body.document()); z.setPosition(t); a = g.body.cursorRect(z).center(); p = g.body.image_at(a + QPoint(10, 0)); self.assertIsNotNone(p); from PySide6.QtWidgets import QMenu; n = QMenu(); g.body.image_menu(n, p); [x.trigger() for x in n.actions() if "Anhang" in x.text()]; self.assertEqual(len(g.atts), 1); self.assertEqual(g.body.used_images(g.body.toHtml()), [])
        for x in (d, e, g):
            x.dirty = False; x.close()

    def test_tabellen(self):
        from zugpost import ui_insert as I; from PySide6.QtGui import QKeyEvent; from PySide6.QtWidgets import QMenu; self.w.compose(to="bo@x.de"); c = self.w.last_window; b = c.body; t = b.insert_table(2, 3); tab = lambda k=Qt.Key_Tab: b.keyPressEvent(QKeyEvent(QEvent.KeyPress, k, Qt.NoModifier))
        for x in ("Name", "Menge", "Preis", "Beet", "2", "9,50"):
            b.textCursor().insertText(x); tab()
        self.assertEqual((t.rows(), t.columns()), (3, 3)); b.textCursor().insertText("Erde"); tab(Qt.Key_Backtab); self.assertEqual(t.cellAt(b.textCursor()).row(), 1); b.head_row(t); r = mu.parse(c.make()[1].as_bytes()); k = mu.Content(r); self.assertIn("Name | Menge | Preis\nBeet | 2 | 9,50\nErde | ", k.text.replace("\r", "")); self.assertEqual(k.html.count("<td"), 9); self.assertIn("Gruß", k.text)
        m = QMenu(); b.table_menu(m); f = lambda n: next(a for a in m.actions() if a.text() == n); f("Spalte rechts einfügen").trigger(); self.assertEqual(t.columns(), 4); f("Zeile darunter einfügen").trigger(); self.assertEqual(t.rows(), 4); f("Zeile löschen").trigger(); self.assertEqual(t.rows(), 3); f("Tabelle löschen").trigger(); self.assertNotIn("Beet", b.toPlainText()); m = QMenu(); I.fill_table(c, m); p = m.actions()[0].defaultWidget(); got = []; p.picked.connect(lambda *x: got.append(x)); QTest.mouseClick(p, Qt.LeftButton, pos=QPoint(6 + 2 * 20 + 5, 28 + 20 + 5)); self.assertEqual(got, [(2, 3)]); c.dirty = False; c.close()

    def test_signatur(self):
        from zugpost import ui_signature as G; s, w = self.s, self.w; uri = G.data_uri(self.bild(900, 900, "PNG", True), "image/png"); F = dict(name="Kim <b>S", role="Chef", company="A & B", mail="kim@example.org", mobile="+49 (170) 1", web="www.a.example", small="Zeile 1\nZeile 2", logo=uri, links=[["Seite", "a.example/x"], ["böse", "javascript:alert(1)"]], badges=[dict(src=uri, link="https://b.example")])
        for st, _ in G.STYLES:
            h = G.render({**F, "style": st, "greeting": "Gruß!"}); self.assertEqual(h.count(f'name="{G.MARK}"'), 1); self.assertNotIn("javascript", h); self.assertNotIn("<b>S", h); self.assertIn("tel:+491701", h); self.assertEqual(h.count("<table"), 1)
        self.assertIn("E-Mail: kim@example.org", G.text(F)); G.save(s, "Firma", F); G.save(s, "Privat", dict(name="Kim privat", greeting="Bis bald")); t = s.get("signatures"); t["Text"] = "nur Text"; s.set("signatures", t); s.set("sig_use", {str(self.a): ["n:Firma", "n:Privat"]})
        w.compose(to="bo@x.de", subject="S"); c = w.last_window; c.body.textCursor().insertText("Mein Fehlre"); n = lambda x: c.body.toPlainText().count(x); self.assertEqual(n("Chef"), 1); k = mu.Content(mu.parse(c.make()[1].as_bytes())); self.assertIn("-- \nKim <b>S\nChef", k.text.replace("\r", "")); self.assertEqual(len(k.inline), 2); self.assertNotIn("underline", k.html); self.assertIn('style="text-decoration:none"', k.html); self.assertEqual(k.visible_attachments(), [])
        for nm, has, no in (("n:Privat", "Bis bald", "Chef"), ("n:Text", "nur Text", "Bis bald"), ("acc", "Gruß\nUli", "nur Text"), ("none", "Mein", "Uli"), ("n:Firma", "Chef", "Bis bald"), ("n:Privat", "Bis bald", "Chef")):
            c.named = nm; c.swap_signature(); self.assertEqual(n(has), 1, nm); self.assertEqual(n(no), 0, nm); self.assertEqual(n("Mein Fehlre"), 1)
        c.save_draft(); i = c.draft_id; c.dirty = False; c.close(); c = ui_compose.reply_window(w, i, "draft"); self.assertEqual(n("Bis bald"), 1); c.named = "n:Firma"; c.cur_sig = None; c.swap_signature(); self.assertEqual((n("Bis bald"), n("Chef"), n("Mein Fehlre")), (0, 1, 1)); c.dirty = False; c.close()
        i = self.put("Frage", "Alter Text"); self.pick(i); w.mail.reply("reply"); c = w.last_window; t = c.body.toPlainText(); self.assertLess(t.index("Bis bald"), t.index("schrieb Bo")); c.named = "n:Firma"; c.swap_signature(); t = c.body.toPlainText(); self.assertNotIn("Bis bald", t); self.assertLess(t.index("Chef"), t.index("schrieb Bo")); self.assertIn("Alter Text", t); c.named = "none"; c.swap_signature(); self.assertNotIn("Chef", c.body.toPlainText()); self.assertIn("Alter Text", c.body.toPlainText()); c.dirty = False; c.close()
        got = []; raw = self.bild(300, 100); h = '<html><body><!--StartFragment--><script>x()</script><table><tr><td><img src="https://bild.example/l.png" width="120" alt="Logo"></td><td onclick="x"><b>Kim</b><a href="javascript:x">a</a><a href="https://ok.example">ok</a><img src="file:///etc/passwd"></td></tr></table><!--EndFragment--></body></html>'; o = G.adopt(h); self.assertNotIn("<img", o); o = G.adopt(h, lambda u: (got.append(u), raw)[1]); self.assertEqual(got, ["https://bild.example/l.png"]); self.assertIn('width="120" height="40"', o); self.assertIn("data:image/", o)
        for x in ("script", "javascript", "onclick", "file:", "bild.example"):
            self.assertNotIn(x, o)
        d = G.Designer(w, "Firma"); d.show(); d.w["role"].setText("Leitung"); d.title.setText("Büro"); d.draw(); self.assertIn("Leitung", d.view.toPlainText()); d.copy(); self.assertTrue(self.q.clipboard().mimeData().hasHtml()); d.accept(); self.assertIn("Büro", s.get("signature_cards")); self.assertNotIn("Firma", s.get("signatures")); self.assertEqual(s.get("sig_use")[str(self.a)], ["n:Büro", "n:Privat"])
        m = G.mime(); m.setHtml("<p>Fremde <b>Signatur</b></p>"); self.q.clipboard().setMimeData(m); d = G.Designer(w); d.show(); d.paste(); self.assertTrue(warte(lambda: d.foreign)); d.accept(); self.assertIn("Bezeichnung", d.err.text()); d.title.setText("Kopiert"); d.accept(); self.assertIn("Fremde", s.get("signatures")["Kopiert"]); x = ui_settings.Settings(w, "Signaturen"); x.show(); self.q.processEvents(); x.accept(); [s.run("DELETE FROM settings WHERE key=?", k) for k in ("sig_use", "signatures", "signature_cards")]

    def gemeinsam(self, mode, auth="password"):
        from tests.fake_mail import Box, Server; from zugpost import net; s = self.s; v = Server(mode); self.addCleanup(v.stop); u = "uli@firma.example"
        v.boxes[u] = Box("INBOX", "Sent", "Drafts", "Trash", "Junk", "Archive"); i = s.insert("accounts", kind="imap", name=u, email=u, realname="Uli Ü", username=u, auth=auth, oauth_client="x", imap_host="127.0.0.1", imap_port=v.ports[0], imap_sec="none", smtp_host="127.0.0.1", smtp_port=v.ports[1], smtp_sec="none")
        net._memory[f"pw-{i}"] = "geheim"; net._tokens[i] = ("tok:" + u, time.time() + 9999); self.addCleanup(lambda: [self.w.engine.remove_account(r[0]) for r in s.all("SELECT id FROM accounts WHERE id=?", i)]); return v, i, net

    def test_freigabe_365(self):
        from tests.fake_mail import Box; from zugpost import ui_shared as U; s, w = self.s, self.w; v, i, net = self.gemeinsam("365", "microsoft"); e = "info@firma.example"; b = v.boxes[e] = Box("INBOX", "Gesendete Elemente", "Entwürfe".replace("ü", "&APw-"), "Gelöschte Elemente".replace("ö", "&APY-")); b.add("INBOX", mail(BO, [("Info", e)], "Frage ans Team", "Hallo").as_bytes())
        d = U.SharedDialog(w); d.show(); pick = d.own.findData(i); d.own.setCurrentIndex(pick); self.assertIn("Vollzugriff", d.hint.text()); d.mail.setEditText(e); d.real.setText("Team Info"); d.accept(); self.assertTrue(warte(lambda: "lässt dich nicht" in d.msg.text())); v.rights.add(("uli@firma.example", e)); v.smtp_off = True; d.accept(); self.assertTrue(warte(lambda: "Lesen klappt" in d.msg.text())); self.assertIn("Authentifiziertes SMTP", d.msg.text()); v.smtp_off = False; d.accept(); self.assertTrue(warte(lambda: d.result()))
        a = s.one("SELECT * FROM accounts WHERE email=?", e); self.assertEqual((a["owner"], a["username"], a["smtp_user"], a["root"]), (i, e, "uli@firma.example", "")); get = lambda: net.Syncer(s, s.one("SELECT * FROM accounts WHERE id=?", a["id"])).run(); get(); self.assertNotIn("create", [x[0] for x in v.log]); m = s.one("SELECT m.* FROM messages m JOIN folders f ON f.id=m.folder_id WHERE f.account_id=?", a["id"]); self.assertEqual(m["subject"], "Frage ans Team")
        self.assertEqual({r[0] for r in s.all("SELECT role FROM folders WHERE account_id=?", a["id"])}, {"inbox", "sent", "drafts", "trash"}); s.set("autoreply", dict(on=True, text="weg", since=0, log={})); self.assertEqual(E.autoreply(s, [m["id"]]), 0); s.set("autoreply", {})
        c = ui_compose.reply_window(w, m["id"], "reply"); self.assertEqual(c.frm.currentData(), a["id"]); c.body.textCursor().insertText("Gern"); s.set("undo_seconds", 0); w.engine.offline = False; c.send(int(time.time()) - 1); w.engine.outbox(); self.assertTrue(warte(lambda: v.sent and not s.one("SELECT 1 FROM outbox"))); who, frm, raw = v.sent[-1]; self.assertEqual((who, frm), ("uli@firma.example", e)); self.assertIn(b"From: Team Info <info@firma.example>", raw); self.assertNotIn(b"\nSender:", raw)
        get(); self.assertEqual(len(b.f["Gesendete Elemente"]), 1); self.assertIn("\\Answered", next(iter(b.f["INBOX"].values()))[1]); s.update("accounts", a["id"], behalf=1); q = lambda: (s.insert("outbox", account_id=a["id"], raw=mail(("Team Info", e), [BO], "Zwei", "x").as_bytes(), sender=e, rcpts='["bo@x.de"]', subject="Zwei", send_at=0), w.engine.outbox()); q(); self.assertTrue(warte(lambda: len(v.sent) == 2 and not s.one("SELECT 1 FROM outbox"))); self.assertEqual(v.sent[-1][1], "uli@firma.example"); self.assertIn("uli@firma.example", mu.hdr(mu.parse(v.sent[-1][2]), "Sender")); self.assertIn("Uli Ü", mu.hdr(mu.parse(v.sent[-1][2]), "Sender"))
        s.update("accounts", a["id"], behalf=0); v.sendas = False; q(); self.assertTrue(warte(lambda: s.one("SELECT 1 FROM outbox WHERE status='Fehler'"))); self.assertIn("Senden als", s.one("SELECT error FROM outbox")[0]); s.run("DELETE FROM outbox"); w.engine.offline = True
        d = U.SharedDialog(w); d.own.setCurrentIndex(d.own.findData(i)); d.mail.setEditText(e.upper()); d.accept(); self.assertIn("schon eingerichtet", d.msg.text()); d.reject(); d = U.SharedDialog(w, s.one("SELECT * FROM accounts WHERE id=?", a["id"])); d.name.setText("Info-Postfach"); d.accept(); self.assertTrue(warte(lambda: d.result())); self.assertEqual(s.one("SELECT COUNT(*),MAX(name) FROM accounts WHERE owner=?", i)[1], "Info-Postfach"); x = ui_settings.Settings(w, "Konten"); x.show(); self.q.processEvents(); x.reject(); w.engine.remove_account(i); self.assertIsNone(s.one("SELECT 1 FROM accounts WHERE id=?", a["id"]))

    def test_freigabe_ordner(self):
        from zugpost import ui_shared as U; s, w = self.s, self.w; v, i, net = self.gemeinsam("ordner"); b = v.boxes["uli@firma.example"]; [b.f.__setitem__(n, {}) for n in ("Andere", "Andere/info", "Andere/info/Sent", "Andere/info/Kunden", "Andere/vertrieb", "Andere/vertrieb/INBOX", "Andere/infothek")]; g = lambda t: mail(BO, [ME], t, "x").as_bytes(); b.add("Andere/info", g("An info")); b.add("Andere/vertrieb/INBOX", g("An vertrieb")); b.add("INBOX", g("An mich")); sync = lambda a: net.Syncer(s, s.one("SELECT * FROM accounts WHERE id=?", a)).run()
        sync(i); d = U.SharedDialog(w); d.show(); d.own.setCurrentIndex(d.own.findData(i)); d.search(); self.assertTrue(warte(lambda: "gefunden" in d.msg.text())); self.assertEqual([d.mail.itemText(k) for k in range(d.mail.count())], ["info@firma.example", "infothek@firma.example", "vertrieb@firma.example"]); ids = {}
        d.mail.setEditText("fehlt@firma.example"); d.accept(); self.assertTrue(warte(lambda: "Freigegeben sind" in d.msg.text())); d.reject()
        for n, box in (("info", "Andere/info"), ("vertrieb", "Andere/vertrieb/INBOX")):
            d = U.SharedDialog(w); d.own.setCurrentIndex(d.own.findData(i)); d.mail.setEditText(n + "@firma.example"); d.accept(); self.assertTrue(warte(lambda: d.result()), d.msg.text()); a = ids[n] = s.one("SELECT id FROM accounts WHERE email=?", n + "@firma.example")[0]; sync(a); f = s.folder_by_role(a, "inbox"); self.assertEqual((f["path"], f["name"]), (box, "INBOX")); self.assertEqual([r[0] for r in s.all("SELECT subject FROM messages WHERE folder_id=?", f["id"])], ["An " + n])
        self.assertEqual({r[0] for r in s.all("SELECT name FROM folders WHERE account_id=?", ids["info"])}, {"INBOX", "Sent", "Kunden"}); sync(i); self.assertEqual({r[0] for r in s.all("SELECT name FROM folders WHERE account_id=? AND name LIKE 'Andere%'", i)}, {"Andere", "Andere/infothek"}); self.assertEqual(w.mail.path_for(ids["info"], "Neu/Büro"), "Andere/info/Neu/B&APw-ro")
        m = s.one("SELECT id FROM messages WHERE subject='An info'")[0]; s.delete(m); [sync(x) for x in (ids["info"], i, ids["info"])]; self.assertEqual(len(b.f["Andere/info"]), 0); self.assertEqual(len(b.f["Trash"]), 1); w.engine.offline = True; w.mail.refresh()

    def test_sicherung_passwort(self):
        import io; from unittest import mock; from zugpost import crypt as C, net, ui_backup as B; from zugpost.store import restore_backup, check_backup; s, w = self.s, self.w; d = tempfile.mkdtemp(); s.set("auto_backup_dir", d); self.addCleanup(lambda: (net._memory.pop(C.slot(s), None), [s.run("DELETE FROM settings WHERE key=?", k) for k in ("auto_backup_dir", "backup_crypt", "backup_drop_plain", "backup_asked", "auto_backup_last", "auto_backup_try", "auto_backup_info")]))
        k = C.derive("Pferd Batterie"); self.assertEqual(k, C.derive("Pferd Batterie", k[:16])); self.assertNotEqual(k[16:], C.derive("pferd Batterie", k[:16])[16:])
        for n in (0, 1, C.CHUNK - 1, C.CHUNK, C.CHUNK + 1, 2 * C.CHUNK, 2 * C.CHUNK + 5):
            x = os.urandom(n); f = io.BytesIO(); o = C.Writer(f, k); [o.write(x[i:i + 700001]) for i in range(0, n, 700001)]; o.close(); z = f.getvalue(); self.assertEqual(C.Reader(io.BytesIO(z), k).read(), x)
        cut = C.HEAD + C.CHUNK + 16; blk = z[C.HEAD:cut]; two = z[cut:cut + C.CHUNK + 16]
        for bad in (z[:cut], z[:-1], z[:C.HEAD] + two + blk + z[cut + C.CHUNK + 16:], z[:C.HEAD] + two + z[cut + C.CHUNK + 16:], z[:cut + 9] + bytes([z[cut + 9] ^ 1]) + z[cut + 10:], z[:30] + bytes([z[30] ^ 1]) + z[31:], z + b"x", z[:C.HEAD]):
            with self.assertRaises(C.CryptError):
                C.Reader(io.BytesIO(bad), k).read()
        i = self.put("Geheimwort", "streng vertraulich"); alt = E.scheduled_backup(s, datetime(2026, 1, 1)); eig = os.path.join(d, "Eigene.tar.gz"); shutil.copy(alt, eig); self.assertTrue(alt.endswith(".tar.gz")); self.assertEqual(E.plain_backups(s), [alt])
        q = B.CryptDialog(w, True); q.show(); self.assertFalse(q.drop.isChecked()); self.assertTrue(q.drop.isVisible())
        for p, r, n, t in (("kurz", "kurz", True, "10 Zeichen"), ("aaaaaaaaaaaa", "aaaaaaaaaaaa", True, "einfach"), ("Pferd Batterie", "Pferd", True, "nicht gleich"), ("Pferd Batterie", "Pferd Batterie", False, "notiert")):
            q.p.setText(p); q.q.setText(r); q.noted.setChecked(n); q.accept(); self.assertIn(t, q.msg.text()); self.assertFalse(s.get("backup_crypt"))
        q.noted.setChecked(True); q.drop.setChecked(True); q.accept(); self.assertTrue(s.get("backup_crypt")); self.assertTrue(warte(lambda: not w.engine.saving, 15)); self.assertEqual(s.get("auto_backup_info", ""), ""); fs = sorted(os.listdir(d)); self.assertEqual(len(fs), 2); self.assertEqual(fs[0], "Eigene.tar.gz"); neu = os.path.join(d, fs[1]); self.assertTrue(neu.endswith(".zugpost")); self.assertNotIn("Pferd", json.dumps([list(r) for r in s.all("SELECT * FROM settings")])); self.assertNotIn(b"\x1f\x8b\x08", open(neu, "rb").read()[:200])
        key = C.key(s); t = tempfile.mkdtemp() + "/neu"; restore_backup(neu, t, key); z = Store(t); self.assertIn(b"vertraulich", z.raw(i)); z.close(); old = os.listdir(t); raw = open(neu, "rb").read(); open(neu + "x", "wb").write(raw[:-20])
        for kk in (key, None, C.derive("falsch falsch", key[:16])):
            with self.assertRaises(OSError):
                restore_backup(neu + "x", t, kk)
        self.assertEqual(os.listdir(t), old); self.assertEqual(len(os.listdir(os.path.dirname(t))), 1); restore_backup(eig, t); os.remove(neu + "x")
        self.assertIsNone(B.unlock(w, s, eig)); self.assertEqual(B.unlock(w, s, neu), key); mem = net._memory.pop(C.slot(s)); ps = iter([("falsch", True), ("Pferd Batterie", True)])
        with mock.patch.object(net, "secret_get", lambda k: None), mock.patch.object(B.QInputDialog, "getText", lambda *a: next(ps)):
            self.assertEqual(B.unlock(w, s, neu), key); n = len(os.listdir(d))
            with self.assertRaisesRegex(OSError, "Schlüsselbund"):
                E.scheduled_backup(s)
            self.assertEqual(len(os.listdir(d)), n); said.clear(); w.backup(); self.assertIn("Schlüssel fehlt", said[-1])
        with mock.patch.object(B.QInputDialog, "getText", lambda *a: ("", False)):
            net._memory[C.slot(s)] = ""; self.assertIs(B.unlock(w, s, neu), False)
        net._memory[C.slot(s)] = mem; x = ui_settings.Settings(w, "Daten"); x.show(); self.assertIn("ändern", x.b_crypt.text()); x.reject(); s.set("auto_backup_keep", 2); [E.scheduled_backup(s, datetime(2027, 1, m)) for m in (1, 2, 3)]; self.assertEqual(len([f for f in os.listdir(d) if "Automatik" in f]), 2); s.run("DELETE FROM settings WHERE key='auto_backup_keep'"); self.assertTrue(B.turn_off(w, s)); self.assertIsNone(C.key(s)); self.assertTrue(E.scheduled_backup(s).endswith(".tar.gz"))
        with mock.patch.object(B.CryptDialog, "exec", lambda me: said.append("gefragt")):
            said.clear(); B.first_question(w); B.first_question(w); self.assertEqual(said, ["gefragt"])
        self.assertTrue(A.probe_crypt(s))

    def test_ms_verzeichnis(self):
        from zugpost import net; log = []; alt = net.http; self.addCleanup(lambda: (setattr(net, "http", alt), net._tenant.clear())); ant = {}

        def http(u, data=None, limit=0):
            t, w = u.split("/")[3], u.split("/")[-1]; log.append((t, w)); return json.dumps(ant.get(t, {"device_code": "d", "refresh_token": "r", "access_token": "a"})).encode()
        net.http = http; net._tenant.clear(); net.ms_start("c", "uli@firma.example"); net.ms_poll("c", "d", "uli@firma.example"); net.ms_start("c", "uli@live.de"); net.ms_start("c", ""); self.assertEqual([x[0] for x in log], ["firma.example", "firma.example", "common", "common"]); log.clear()
        ant["alias.example"] = {"error": "invalid_request", "error_description": "AADSTS90002: Tenant not found"}; net.ms_start("c", "u@alias.example"); net.ms_poll("c", "d", "u@alias.example"); self.assertEqual([x[0] for x in log], ["alias.example", "common", "common"])
        ant["firma.example"] = {"error": "invalid_grant", "error_description": "AADSTS53003: Blocked by CA\nTrace"}
        with self.assertRaisesRegex(net.AuthError, "Sicherheitsregel.*AADSTS53003"):
            net.ms_start("c", "uli@firma.example")
        ant["firma.example"] = {"error": "x", "error_description": "AADSTS99999: Neu\nTrace"}
        with self.assertRaisesRegex(net.AuthError, "^AADSTS99999: Neu$"):
            net.ms_start("c", "uli@firma.example")

    def test_freigabe_exchange(self):
        from tests.fake_mail import Box; from zugpost import ui_shared as U; s, w = self.s, self.w; v, i, net = self.gemeinsam("exchange"); o = s.one("SELECT * FROM accounts WHERE id=?", i); v.boxes["info@firma.example"] = Box("INBOX"); v.rights.add(("uli@firma.example", "info@firma.example")); self.assertEqual(net.shared_find(o, "info@firma.example"), ("uli@firma.example\\info", "")); d = U.SharedDialog(w); d.own.setCurrentIndex(d.own.findData(i)); d.mail.setEditText("info@firma.example"); d.accept(); self.assertTrue(warte(lambda: d.result()), d.msg.text())
        for m, t in (("u@live.de", "Private Konten"), ("u@gmail.com", "Google")):
            s.update("accounts", i, email=m); d = U.SharedDialog(w); d.own.setCurrentIndex(d.own.findData(i)); self.assertIn(t, d.hint.text()); d.mail.setEditText("a@b.de"); d.accept(); self.assertIn("geht das nicht", d.msg.text()); d.reject()

    def test_vorschau(self):
        from zugpost import ui_insert as I; from PySide6.QtGui import QPainter, QPdfWriter; f = tempfile.mktemp(".pdf"); w = QPdfWriter(f); q = QPainter(w); q.drawText(300, 300, "Seite eins"); w.newPage(); q.drawText(300, 300, "Seite zwei"); q.end(); pdf = open(f, "rb").read(); i = self.put("Anlagen", atts=[("Rechnung.pdf", "application/pdf", pdf), ("Foto.jpg", "image/jpeg", self.bild(800, 600)), ("Liste.csv", "text/csv", "Käse;2\n".encode("cp1252")), ("böse.exe", "application/octet-stream", b"MZ\0"), ("falsch.pdf", "application/pdf", b"%PDF-1.4 kaputt"), ("kein.png", "image/png", b"xx")])
        self.pick(i); r = self.w.mail.reader; r.show_message(i); A = {a["name"]: a for a in r.c.visible_attachments()}; self.assertEqual({n: I.kind(a) for n, a in A.items()}, {"Rechnung.pdf": "pdf", "Foto.jpg": "image", "Liste.csv": "text", "böse.exe": "", "falsch.pdf": "pdf", "kein.png": "image"}); r.preview(A["Rechnung.pdf"]); p = r.pre; self.assertTrue(p.isVisible()); self.assertFalse(r.view.isVisible()); self.assertEqual(p.doc.pageCount(), 2); [p.zoom(x) for x in (1.25, 1.25, 0)]; self.w.grab(); p.step(1); self.assertIsNotNone(p.pix); [p.zoom(x) for x in (1.25, 0)]; self.w.grab(); p.step(1); self.assertIn("Käse;2", p.txt.toPlainText()); p.step(1); self.assertIn("nicht anzeigen", p.txt.toPlainText()); p.step(1); self.assertIn("nicht anzeigen", p.txt.toPlainText()); p.close_it(); self.assertTrue(r.view.isVisible()); r.preview(A["Foto.jpg"]); r.show_message(i); self.assertFalse(p.isVisible())

    def test_archivdialog(self):
        a, b = self.put("alt", days=400), self.put("neu"); d = X.ArchiveDialog(self.w, self.f["inbox"]); self.assertEqual(d.ids(), [a]); d.accept(); self.assertEqual(self.folder(a), "archiveArchive"); self.assertEqual(self.folder(b), "inboxINBOX")


if __name__ == "__main__":
    unittest.main()
