"""Update-Funktion gegen einen nachgestellten GitHub-Server"""
import base64, hashlib, http.server, json, os, sys, tempfile, threading, time, traceback, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("ZUGPOST_NOWEB", "1")
from zugpost import plat, update as U
from zugpost.store import Store

DATA = os.urandom(700_000)
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat
KEY = Ed25519PrivateKey.generate(); PUB = base64.b64encode(KEY.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()


def sig(version, name, data=DATA, key=KEY, **k):
    t = json.dumps(dict(version=version, dateien={name: dict(sha256=hashlib.sha256(data).hexdigest(), groesse=len(data))} | k)); return json.dumps(dict(inhalt=t, signatur=base64.b64encode(key.sign(U.MARK + t.encode())).decode())).encode()


class Fall(unittest.TestCase):
    def setUp(self):
        me = self; self.rel, self.code, self.body = {}, 200, DATA

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                b = json.dumps(me.rel).encode() if self.path == "/latest" else me.sig if self.path.endswith(U.SIGN) else me.body; self.send_response(me.code); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)
        self.f = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); self.f.daemon_threads = True; threading.Thread(target=self.f.serve_forever, daemon=True).start(); u = f"http://127.0.0.1:{self.f.server_port}"; self.u = u
        for p in (mock.patch.object(U, "KEY", PUB), mock.patch.object(U, "API", u + "/latest"), mock.patch.object(U, "FILES", u + "/d/"), mock.patch.object(U, "suffix", lambda: "-Windows.exe"), mock.patch.object(U, "packaged", lambda: True)):
            p.start(); self.addCleanup(p.stop)
        self.s = Store(tempfile.mkdtemp()); self.release("v99.1.0")

    def tearDown(self):
        self.f.shutdown(); self.f.server_close(); self.s.close()

    def release(self, tag, **k):
        n = f"Zugpost-{tag[1:]}-Windows.exe"; self.sig = sig(tag[1:], n); self.rel = {"tag_name": tag, "body": "**Neu:** alles", "assets": [{"name": "x.dmg"}, {"name": f"Zugpost-{tag[1:]}-Windows.exe", "size": len(DATA), "digest": "sha256:" + hashlib.sha256(DATA).hexdigest(), "browser_download_url": self.u + "/d/x", **k}, {"name": f"Zugpost-{tag[1:]}{U.SIGN}", "browser_download_url": self.u + "/d/x" + U.SIGN}]}

    def test_suchen(self):
        r = U.check(); self.assertEqual((r["version"], r["name"]), ("99.1.0", "Zugpost-99.1.0-Windows.exe")); self.assertGreater(U.number("v0.13.0"), U.number("0.9.9")); self.assertEqual(U.number("quatsch"), ())
        for t in ("v" + U.VERSION, "v0.1.0", "neu", None):
            self.rel["tag_name"] = t; self.assertIsNone(U.check(), t)
        for k in (dict(browser_download_url="https://boese.example/x"), dict(size=0), dict(name="../../x-Windows.exe")):
            self.release("v99.1.0", **k); self.assertIsNone(U.check()["name"], k)
        for c, w in ((404, "noch keine"), (403, "Stunde"), (500, "500")):
            self.code = c
            with self.assertRaisesRegex(U.Problem, w):
                U.check()
        with mock.patch.object(U, "API", "http://127.0.0.1:9/"), self.assertRaisesRegex(U.Problem, "nicht erreichbar"):
            U.check()

    def test_signatur(self):
        n = "Zugpost-99.1.0-Windows.exe"; self.release("v99.1.0", digest=None); self.assertEqual(U.check()["sha"], hashlib.sha256(DATA).hexdigest())
        for what, x in (("fremder Schlüssel", sig("99.1.0", n, key=Ed25519PrivateKey.generate())), ("andere Version", sig("99.0.9", n)), ("andere Datei", sig("99.1.0", "anders.exe")), ("anderer Inhalt", sig("99.1.0", n, DATA[::-1])), ("verändert", self.sig.replace(b"99.1", b"99.2")), ("Unsinn", b"[]"), ("leer", b"")):
            self.release("v99.1.0"); self.sig = x
            with self.assertRaisesRegex(U.Problem, "ignatur", msg=what):
                U.check()
        self.release("v99.1.0"); self.rel["assets"].pop()
        with self.assertRaisesRegex(U.Problem, "fehlt die Signatur"):
            U.check()
        self.release("v99.1.0", digest="sha256:" + "0" * 64)
        with self.assertRaisesRegex(U.Problem, "passt nicht"):
            U.check()

    def test_unterschreiben(self):
        """Werkzeug für den Bau: nur mit dem richtigen Schlüssel, Ergebnis besteht die Prüfung im Programm"""
        import importlib.util
        sp = importlib.util.spec_from_file_location("signieren", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "packaging", "signieren.py")); S = importlib.util.module_from_spec(sp); sp.loader.exec_module(S); d = tempfile.mkdtemp()
        open(os.path.join(d, "a.exe"), "wb").write(DATA); g = lambda k: base64.b64encode(k.private_bytes(Encoding.DER, PrivateFormat.PKCS8, NoEncryption())).decode(); self.assertEqual(S.make("99.1.0", d, g(KEY)), 1)
        self.assertEqual(U.signed(open(os.path.join(d, "Zugpost-99.1.0" + U.SIGN), "rb").read(), (99, 1, 0))["a.exe"]["groesse"], len(DATA))
        with self.assertRaises(SystemExit):
            S.make("99.1.0", d, g(Ed25519PrivateKey.generate()))

    def test_laden(self):
        r = U.check(); seen = []; p = U.download(self.s, r, seen.append); self.assertEqual(p.read_bytes(), DATA); self.assertEqual(seen[-1], 100); self.code = 500; self.assertEqual(U.download(self.s, r), p, "schon geladen"); U.tidy(self.s); self.assertFalse(p.exists()); self.assertRaises(U.Problem, U.download, self.s, r); self.code = 200
        for b in (DATA[:-1] + b"!", DATA[:1000], DATA + b"x"):
            self.body = b
            with self.assertRaisesRegex(U.Problem, "nichts installiert"):
                U.download(self.s, r)
            self.assertEqual(os.listdir(U.folder(self.s)), [])
        self.body = DATA; self.assertIsNone(U.download(self.s, r, stop=lambda: True)); self.assertEqual(os.listdir(U.folder(self.s)), [])

    def test_installieren(self):
        with mock.patch.object(plat, "WIN", True), mock.patch.object(U.subprocess, "Popen") as p:
            self.assertEqual(U.install("x.exe"), "quit"); self.assertIn("/NEUSTART=1", p.call_args[0][0])
        with mock.patch.object(plat, "WIN", False), mock.patch.object(plat, "MAC", False), mock.patch.object(U.shutil, "which", lambda x: "/usr/bin/" + x), mock.patch.object(U.subprocess, "run") as r:
            for c, w in ((126, "nicht freigegeben"), (1, "Konflikt")):
                r.return_value = mock.Mock(returncode=c, stderr="Konflikt", stdout="")
                with self.assertRaisesRegex(U.Problem, w):
                    U.install("x")
            r.return_value.returncode = 0; self.assertEqual(U.install("/a/x"), "restart"); self.assertEqual(r.call_args[0][0], ["pkexec", "/usr/bin/pacman", "-U", "--noconfirm", "/a/x"])
        with mock.patch.object(plat, "WIN", False), mock.patch.object(plat, "MAC", False), mock.patch.object(U.shutil, "which", lambda x: None), self.assertRaisesRegex(U.Problem, "sudo pacman -U"):
            U.install("/a/x")

    def test_fenster(self):
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication
        from zugpost import app as A
        from zugpost import ui_common as C
        from zugpost.ui_update import UpdateDialog
        q = QApplication.instance() or QApplication([]); err, hook = [], sys.excepthook; sys.excepthook = lambda *a: (err.append(a), traceback.print_exception(*a)); A.apply_theme("light"); w = A.Main(self.s); w.show(); w.engine.sync = lambda *a: None

        def until(f):
            e = time.time() + 10
            while not f():
                self.assertLess(time.time(), e, "Zeit abgelaufen"); QTest.qWait(20)
        got = []
        try:
            with mock.patch.object(U, "install", lambda p: got.append(p.read_bytes()) or "restart"), mock.patch.object(U, "restart", lambda: got.append("neu")):
                w.check_updates(); d = w.findChild(UpdateDialog); until(lambda: "99.1.0 ist verfügbar" in d.head.text()); self.assertIn("alles", d.notes.toPlainText()); d.go.click(); until(lambda: "ist installiert" in d.head.text()); self.assertEqual(got, [DATA]); d.go.click(); self.assertEqual(got[1:], ["neu"]); QTest.qWait(50)
                self.release("v" + U.VERSION); d = UpdateDialog(w); until(lambda: "aktuell" in d.head.text()); self.assertTrue(d.go.isHidden()); d.close(); self.code = 404; d = UpdateDialog(w); until(lambda: "nicht geklappt" in d.head.text()); self.assertTrue(d.go.isHidden()); d.close(); self.code = 200
                self.release("v99.2.0"); self.body = b"x"; d = UpdateDialog(w); until(lambda: d.go.isVisible()); d.go.click(); until(lambda: "nicht geklappt" in d.head.text()); self.body = DATA; d.go.click(); until(lambda: "ist installiert" in d.head.text()); d.close()
                # Beim Start
                show = lambda: [x for x in w.findChildren(UpdateDialog) if x.isVisible()]; QTest.qWait(50); self.assertEqual(show(), []); self.release("v99.3.0"); self.rel["body"] = "## 99.3.0\n\n### Neu\n\n- Drei\n\n## 99.2.0\n\n### Behoben\n\n- Zwei\n\n## 0.1.0\n\n- Uralt"; w.engine.offline = True; w.start_check(); until(lambda: not C._live); QTest.qWait(30); self.assertEqual(show(), [], "offline still"); w.engine.offline = False; w.start_check(); until(show); d = show()[0]
                t = d.notes.toPlainText(); self.assertTrue("Drei" in t and "Zwei" in t and "Behoben" in t); self.assertNotIn("Uralt", t); self.assertEqual((d.go.text(), d.no.text(), d.quiet.isVisible()), ("Herunterladen", "Überspringen", True)); w.start_check(); until(lambda: not C._live); QTest.qWait(30); self.assertEqual(len(show()), 1, "nicht doppelt"); d.no.click(); QTest.qWait(50); w.start_check(); until(show); d = show()[0]; d.quiet.click(); d.no.click(); QTest.qWait(50); self.assertFalse(self.s.get("update_start")); w.start_check(); until(lambda: not C._live); QTest.qWait(30); self.assertEqual(show(), [], "abgeschaltet")
                self.s.set("update_start", True); self.code = 500; w.start_check(); until(lambda: not C._live); QTest.qWait(30); self.assertEqual(show(), [], "Fehler still"); self.code = 200; from zugpost import ui_ribbon; p = ui_ribbon.paper(w, "Neuigkeiten", "NEUIGKEITEN.md"); from PySide6.QtWidgets import QTextBrowser; self.assertIn(U.VERSION, p.findChild(QTextBrowser).toPlainText()); p.close()
            self.assertEqual(err, [])
        finally:
            sys.excepthook = hook; w.quit()


if __name__ == "__main__":
    unittest.main()
