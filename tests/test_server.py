"""Abgleich gegen echte Testserver (braucht: pip install pymap aiosmtpd)."""
import imaplib, os, shutil, subprocess, sys, tempfile, time, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from zugpost import mailutil as mu, net
from zugpost.store import Store
try:
    import aiosmtpd, pymap  # noqa
    HAVE = True
except ImportError:
    HAVE = False


@unittest.skipUnless(HAVE, "Testserver fehlen")
class T(unittest.TestCase):
    def setUp(self):
        self.p = subprocess.Popen(["pymap", "--host", "127.0.0.1", "--port", "11143", "--no-tls", "--no-service", "admin", "--no-service", "managesieve", "dict", "--demo-user", "u", "--demo-password", "p"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                self.c = imaplib.IMAP4("127.0.0.1", 11143); break
            except OSError:
                time.sleep(.1)
        self.c.login("u", "p")
        self.d = tempfile.mkdtemp(); self.s = Store(self.d)
        i = self.s.insert("accounts", kind="imap", name="Test", email="u@example.org", imap_host="127.0.0.1", imap_port=11143, imap_sec="none", smtp_host="127.0.0.1", smtp_port=11025, smtp_sec="none", username="u")
        net._memory[f"pw-{i}"] = "p"; self.aid = i

    def tearDown(self):
        self.p.terminate(); self.p.wait(); shutil.rmtree(self.d)

    def put(self, subj, box="INBOX"):
        raw = mu.build(("Ana", "ana@example.org"), [("", "u@example.org")], [], [], subj, "Text").as_bytes()
        self.assertEqual(self.c.append(box, None, None, raw)[0], "OK")

    def sync(self):
        return net.Syncer(self.s, self.s.one("SELECT * FROM accounts WHERE id=?", self.aid)).run()

    def server(self, box):
        self.c.select(net.quote(net.utf7_enc(box)))
        r = self.c.uid("SEARCH", "ALL")[1][0].split()
        return [(int(u), self.c.uid("FETCH", u.decode(), "(FLAGS BODY.PEEK[HEADER.FIELDS (SUBJECT)])")[1][0]) for u in r]

    def test_all(self):
        s = self.s
        for i in range(20):
            self.put(f"Mail {i}")
        self.c.create(net.quote(net.utf7_enc("Büro & Co")))
        self.assertEqual(self.sync(), [])  # erster Abgleich meldet nichts als „neu“
        inbox = s.folder_by_role(self.aid, "inbox")
        rows = lambda f: s.all("SELECT * FROM messages WHERE folder_id=? AND deleted=0 ORDER BY uid", f)
        self.assertEqual(len(rows(inbox["id"])), 20)
        for r in ("trash", "sent", "drafts", "archive", "junk"):
            self.assertIsNotNone(s.folder_by_role(self.aid, r), r)
        buero = s.one("SELECT * FROM folders WHERE name='Büro & Co'")
        self.put("Neu"); new = self.sync(); self.assertEqual(len(new), 1)
        ms = rows(inbox["id"])
        # Änderungen offline: lesen, zweimal verschieben, löschen
        s.set_flag(ms[0]["id"], "seen", 1); s.set_flag(ms[1]["id"], "flagged", 1)
        s.move(ms[2]["id"], buero["id"]); s.set_flag(ms[2]["id"], "seen", 1); s.move(ms[2]["id"], s.folder_by_role(self.aid, "archive")["id"])
        s.delete(ms[3]["id"]); s.delete(ms[4]["id"]); s.delete(ms[4]["id"])
        self.sync()
        self.assertEqual(s.all("SELECT * FROM ops"), [])
        srv = self.server("INBOX"); self.assertEqual(len(srv), 18)
        self.assertIn(b"\\Seen", srv[0][1][0] + b""); self.assertIn(b"\\Flagged", srv[1][1][0])
        a = self.server("Archive"); self.assertEqual(len(a), 1); self.assertIn(b"\\Seen", a[0][1][0]); self.assertIn(b"Mail 2", a[0][1][1])
        self.assertEqual(self.server("Büro & Co"), []); self.assertEqual(len(self.server("Trash")), 1)
        self.sync()
        self.assertEqual(s.one("SELECT COUNT(*) FROM messages")[0], 20)  # keine Doppelten
        # Auf dem Server gelöscht und gelesen
        self.c.select("INBOX"); u = str(ms[5]["uid"]); self.c.uid("STORE", u, "+FLAGS", "(\\Deleted)"); self.c.expunge()
        self.c.uid("STORE", str(ms[6]["uid"]), "+FLAGS", "(\\Seen)"); self.sync()
        self.assertIsNone(s.one("SELECT 1 FROM messages WHERE id=?", ms[5]["id"])); self.assertEqual(s.one("SELECT seen FROM messages WHERE id=?", ms[6]["id"])[0], 1)
        # Entwurf hochladen, und zwischen Server und lokal verschieben
        dr = s.folder_by_role(self.aid, "drafts")["id"]
        mid, _ = s.add_message(dr, mu.build(("U", "u@example.org"), [], [], [], "Entwurf ä", "x").as_bytes()); s.op(mid, "append"); self.sync(); self.sync()
        self.assertEqual(len(self.server("Drafts")), 1); self.assertEqual(len(rows(dr)), 1)
        loc = s.one("SELECT id FROM accounts WHERE kind='local'")[0]; la = s.folder_by_role(loc, "archive")["id"]
        s.move(ms[7]["id"], la); self.sync(); self.assertEqual(len(self.server("INBOX")), 16); self.assertEqual(len(rows(la)), 1)
        s.move(rows(la)[0]["id"], buero["id"]); self.assertEqual(len(rows(la)), 0); self.sync(); self.sync()
        self.assertEqual(len(self.server("Büro & Co")), 1); self.assertEqual(len(rows(buero["id"])), 1)
        self.assertEqual(s.one("SELECT COUNT(*) FROM messages WHERE deleted=1")[0], 0)

    def test_smtp(self):
        from aiosmtpd.controller import Controller
        got = []

        class H:
            async def handle_DATA(self, server, session, env):
                got.append(env); return "250 OK"
        c = Controller(H(), hostname="127.0.0.1", port=11025); c.start()
        try:
            acc = self.s.one("SELECT * FROM accounts WHERE id=?", self.aid)
            m = mu.build(("Ü", "u@example.org"), [("", "a@x.de")], [], [("", "b@x.de")], "Grüße", ".Punkt\n\nEnde").as_bytes()
            net.send_raw(acc, "u@example.org", ["a@x.de", "b@x.de"], m)
        finally:
            c.stop()
        self.assertEqual(got[0].rcpt_tos, ["a@x.de", "b@x.de"]); self.assertNotIn(b"b@x.de", got[0].content)
        self.assertEqual(mu.Content(mu.parse(got[0].content)).text.replace("\r", "").strip(), ".Punkt\n\nEnde")

    def test_bad_login(self):
        net._memory[f"pw-{self.aid}"] = "falsch"
        with self.assertRaises(net.AuthError):
            self.sync()


if __name__ == "__main__":
    unittest.main()
