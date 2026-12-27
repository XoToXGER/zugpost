"""Einrichtungs-Assistent und Anmeldung bei Gmail über den Browser, gegen nachgebaute Server"""
import json, os, sys, tempfile, time, traceback, unittest, urllib.parse, urllib.request
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("ZUGPOST_NOWEB", "1")
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton
from fake_google import Google
from zugpost import app as A, gcal, net, ui_settings as C, ui_setup as W
from zugpost.store import Store

ME = "kim@gmail.com"; ID = "1a2b3c4d-0000-1111-2222-333344445555"


class Base(unittest.TestCase):
    def setUp(self):
        self.q = QApplication.instance() or QApplication([]); self.s = Store(tempfile.mkdtemp()); self.s.set("offline", True); self.keys = {}; self.err, self.hook = [], sys.excepthook; sys.excepthook = lambda *a: (self.err.append(a), traceback.print_exception(*a))
        for n, f in (("secret_get", lambda k: net._memory.get(k) or self.keys.get(k)), ("secret_set", lambda k, v: self.keys.__setitem__(k, v) or True), ("secret_del", lambda k: self.keys.pop(k, None))):
            p = mock.patch.object(net, n, f); p.start(); self.addCleanup(p.stop)
        net._memory.clear(); net._tokens.clear(); gcal._tok.clear(); self.w = A.Main(self.s)

    def tearDown(self):
        sys.excepthook = self.hook; net._memory.clear(); self.w.deleteLater(); self.assertEqual(self.err, [])

    def until(self, f):
        e = time.time() + 10
        while not f():
            self.assertLess(time.time(), e, "Zeit abgelaufen"); QTest.qWait(20)


class Assistent(Base):
    def tile(self, d, t):
        next(b for b in d.sc.widget().findChildren(QPushButton) if b.accessibleName() == t).click()

    def test_microsoft(self):
        d = W.Setup(self.w); d.show(); self.tile(d, "Microsoft privat"); self.tile(d, "Schritt für Schritt einrichten"); self.assertIn("Azure", d.head.text()); d.back.click(); self.assertEqual(d.head.text(), "Was für ein Konto ist es?"); self.tile(d, "Weitermachen: Microsoft privat"); [d.next.click() for _ in range(3)]; self.assertIn("IMAP", d.head.text()); d.reject()
        d = W.Setup(self.w); d.show(); self.tile(d, "Weitermachen: Microsoft privat"); self.assertIn("IMAP", d.head.text()); d.next.click(); self.assertFalse(d.err.text()); self.assertEqual(d.head.text(), "Client-ID eintragen")

    def test_client_id(self):
        d = W.Setup(self.w); d.show(); d.start("msprivat", 9); d.client.setText("falsch"); d.next.click(); self.assertIn("keine Client-ID", d.err.text()); self.assertIsNone(d.preset); d.client.setText(f" ID: {ID.upper()} "); d.next.click(); self.assertEqual((d.preset["client"], d.result()), (ID, 1)); self.assertFalse(self.s.get("setup_state"))
        d = W.Setup(self.w); self.tile(d, "Microsoft privat"); self.assertEqual(d.preset["client"], ID, "beim zweiten Konto schon da"); d = W.Setup(self.w); self.tile(d, "Microsoft 365 Firma oder Schule"); self.assertIsNone(d.preset, "Firma getrennt"); self.tile(d, "Die IT macht das"); self.assertIn("IMAP.AccessAsUser.All", d.text.toPlainText()); d.next.click(); d.client.setText(ID); d.next.click(); self.assertTrue(d.preset["m365"])
        x = C.AccountDialog(self.w, None, d.preset); x.show(); self.assertEqual((x.auth.currentData(), x.client.text(), x.srv["imap"][0].text(), x.srv["smtp"][0].text()), ("microsoft", ID, "outlook.office365.com", "smtp.office365.com")); x.w["email"].setText("ich@firma.example"); self.assertEqual((x.srv["smtp"][0].text(), x.auth.currentData()), ("smtp.office365.com", "microsoft")); self.assertFalse(x.pw.isVisible()); x.reject()

    def test_alle_seiten(self):
        for mode in ("light", "dark"):
            A.apply_theme(mode)
            for k, ss in W.STEPS.items():
                for i in range(len(ss)):
                    d = W.Setup(self.w); d.show(); d.start(k, i); QTest.qWait(5); self.assertTrue(all(u.startswith("https://") for _, u in ss[i][2])); d.reject()
        d = W.Setup(self.w); self.tile(d, "Anderer Anbieter"); self.assertEqual(d.preset, {}); d = W.Setup(self.w); self.tile(d, "Google"); self.tile(d, "Mit App-Passwort"); self.assertEqual(d.preset["auth"], "password"); d = W.Setup(self.w); d.start("google", 2); d.next.click(); self.assertIn("Datei", d.err.text())
        f = os.path.join(self.s.dir, "c.json"); open(f, "w").write(json.dumps({"installed": {"client_id": "c", "client_secret": "geheim"}}))
        with mock.patch.object(W.QFileDialog, "getOpenFileName", lambda *a: (f, "")):
            d.file()
        d.next.click(); self.assertEqual(d.preset["auth"], "google"); self.assertEqual(gcal.client(self.s), ("c", "geheim")); self.assertFalse(any("geheim" in str(tuple(r)) for r in self.s.all("SELECT * FROM settings"))); d = W.Setup(self.w); self.tile(d, "Google"); self.assertEqual(d.preset["auth"], "google", "Einrichtung entfällt")
        self.s.insert("accounts", name="a", email="a@x.example", realname="Kim"); d = W.Setup(self.w); self.tile(d, "Freigegebenes Postfach"); self.assertTrue(d.shared)


class Gmail(Base):
    def setUp(self):
        super().setUp(); self.g = Google(); self.form = []; self.scope = " ".join(gcal.SCOPES + [gcal.MAIL]); old = self.g.tok
        self.g.tok = lambda q: (self.form.append(q), {**old(q), "refresh_token": "R", "scope": self.scope})[1]
        for n, v in (("BASE", self.g.url), ("TOKEN", self.g.url + "/token"), ("REVOKE", self.g.url + "/revoke")):
            p = mock.patch.object(gcal, n, v); p.start(); self.addCleanup(p.stop)
        gcal.save_client("c", "s"); self.urls, self.seen, self.no = [], [], None

        def web(u):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query)); self.urls.append(q); import threading; threading.Thread(target=lambda: urllib.request.urlopen(q["redirect_uri"] + "?" + urllib.parse.urlencode({"state": q["state"], "code": "K"})).read(), daemon=True).start()

        def imap(acc):
            if self.no:
                raise self.no
            self.seen.append(net.xoauth(acc)); return mock.Mock()
        for o, n, f in ((C.webbrowser, "open", web), (net, "imap_connect", imap), (net, "smtp_connect", imap)):
            p = mock.patch.object(o, n, f); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        super().tearDown(); self.g.srv.shutdown(); self.g.srv.server_close()

    def test_anmelden(self):
        s = self.s; d = C.AccountDialog(self.w, None, dict(prov="google", auth="google")); d.show(); self.assertFalse(d.pw.isVisible()); self.assertTrue(d.gcal.isChecked()); d.w["email"].setText(ME); self.assertEqual(d.auth.currentData(), "google"); d.accept(); self.until(lambda: d.result()); a = s.one("SELECT * FROM accounts WHERE email=?", ME); self.assertEqual((a["auth"], a["imap_host"], a["save_sent"]), ("google", "imap.gmail.com", 0)); q = self.urls[0]; self.assertIn(gcal.MAIL, q["scope"]); self.assertEqual(q["login_hint"], ME); self.assertEqual(self.seen[0], f"user={ME}\x01auth=Bearer {self.g.token}\x01\x01")
        self.assertEqual(json.loads(self.keys[f"oauth-{a['id']}"])["refresh_token"], "R"); self.assertNotIn("oauth-neu", net._memory); self.until(lambda: s.get("google_accounts") == [ME]); gcal.disconnect(s, ME); self.assertFalse(self.g.revoked, "E-Mail bleibt angemeldet"); self.assertIn(f"oauth-{a['id']}", self.keys)
        net._tokens.clear(); self.assertTrue(net.access_token(a)); n = len(self.form); net.access_token(a); self.assertEqual(len(self.form), n, "Token wird wiederverwendet"); d = C.AccountDialog(self.w, a); d.show(); d.accept(); self.until(lambda: d.result()); self.assertEqual(len(self.urls), 1, "keine neue Anmeldung nötig"); d = C.AccountDialog(self.w, a); d.show(); d.relog.setChecked(True); d.accept(); self.until(lambda: d.result()); self.assertEqual(len(self.urls), 2)

    def test_umstellen_und_abbrechen(self):
        s = self.s; h = net.PRESETS["gmail.com"]; i = s.insert("accounts", name=ME, email=ME, username=ME, auth="password", imap_host=h[0], imap_port=h[1], imap_sec=h[2], smtp_host=h[3], smtp_port=h[4], smtp_sec=h[5]); self.keys[f"pw-{i}"] = "x"; row = lambda: s.one("SELECT * FROM accounts WHERE id=?", i); self.no = net.AuthError("falsches Konto"); d = C.AccountDialog(self.w, row()); d.show(); A.pick(d.auth, "google"); d.accept(); self.until(lambda: "falsches Konto" in d.msg.text()); d.reject(); self.assertEqual(row()["auth"], "password"); self.assertFalse(net._memory.get(f"oauth-{i}"))
        self.no = None; d = C.AccountDialog(self.w, row()); d.show(); A.pick(d.auth, "google"); d.gcal.setChecked(False); d.accept(); self.until(lambda: d.result()); self.assertEqual(row()["auth"], "google"); self.assertFalse(s.get("google_accounts"))
        self.scope = " ".join(gcal.SCOPES); d = C.AccountDialog(self.w, row()); d.show(); d.relog.setChecked(True); d.accept(); self.until(lambda: "Gmail fehlt" in d.msg.text()); d.reject()

    def test_abgelaufen(self):
        i = self.s.insert("accounts", name=ME, email=ME, username=ME, auth="google"); a = self.s.one("SELECT * FROM accounts WHERE id=?", i); self.assertRaisesRegex(net.AuthError, "Google", net.access_token, a); self.keys[f"oauth-{i}"] = json.dumps(dict(client_id="c", client_secret="s", refresh_token="alt"))
        with mock.patch.object(gcal, "request", side_effect=gcal.GError(400, "invalid_grant")), self.assertRaisesRegex(net.AuthError, "neu anmelden"):
            net.access_token(a)


if __name__ == "__main__":
    unittest.main()
