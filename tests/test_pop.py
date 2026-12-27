"""POP3-Abruf und Schutzmaßnahmen: python -m unittest tests.test_pop"""
import os, re, shutil, socketserver, sys, tempfile, threading, time, unittest
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from zugpost import ical, ki, mailutil as mu, net
from zugpost.store import Store


class Pop:
    """Kleiner POP3-Server"""
    def __init__(self):
        self.box, self.uidl, self.drop, self.log, me = {}, True, False, [], self

        class H(socketserver.StreamRequestHandler):
            def out(self, s):
                self.wfile.write((s if isinstance(s, bytes) else s.encode()) + b"\r\n")

            def many(self, b):
                self.out("+OK"); [self.out(b"." + l if l.startswith(b".") else l) for l in b.split(b"\r\n")]; self.out(".")

            def handle(self):
                self.out("+OK bereit"); keys = list(me.box); gone = set()
                for l in self.rfile:
                    c, _, a = l.decode().strip().partition(" "); c = c.upper(); me.log.append(c); n = a.split()
                    if c == "USER":
                        self.out("+OK")
                    elif c == "PASS":
                        self.out("+OK" if a == "geheim" else "-ERR falsches Passwort")
                    elif c == "STAT":
                        self.out(f"+OK {len(keys)} 1")
                    elif c == "UIDL":
                        self.many("\r\n".join(f"{i + 1} {k}" for i, k in enumerate(keys)).encode()) if me.uidl else self.out("-ERR")
                    elif c == "TOP":
                        self.many(me.box[keys[int(n[0]) - 1]].partition(b"\r\n\r\n")[0])
                    elif c == "RETR":
                        if me.drop and int(n[0]) == me.drop:
                            return
                        self.many(me.box[keys[int(n[0]) - 1]].removesuffix(b"\r\n"))
                    elif c == "DELE":
                        gone.add(keys[int(n[0]) - 1]); self.out("+OK")
                    elif c == "QUIT":
                        [me.box.pop(k) for k in gone]; self.out("+OK"); return
                    else:
                        self.out("-ERR")
        self.s = socketserver.ThreadingTCPServer(("127.0.0.1", 0), H); self.s.daemon_threads = True; self.port = self.s.server_address[1]; threading.Thread(target=self.s.serve_forever, daemon=True).start()

    def add(self, key, days=0, text="Hallo\r\n.Punkt\r\n..zwei"):
        self.box[key] = f"From: Ana <ana@example.org>\r\nSubject: {key}\r\nMessage-ID: <{key}@x>\r\nDate: {format_datetime(datetime.now(timezone.utc) - timedelta(days=days))}\r\n\r\n{text}\r\n".encode()


class PopTest(unittest.TestCase):
    def setUp(self):
        self.p = Pop(); self.d = tempfile.mkdtemp(); self.s = Store(self.d); self.i = self.s.insert("accounts", name="Pop", email="u@example.org", imap_host="127.0.0.1", imap_port=self.p.port, imap_sec="none", username="u", proto="pop3", sync_days=90); net._memory[f"pw-{self.i}"] = "geheim"

    def tearDown(self):
        self.p.s.shutdown(); self.p.s.server_close(); self.s.close(); shutil.rmtree(self.d, ignore_errors=os.name == "nt"); net._memory.clear()

    def sync(self):
        return net.Syncer(self.s, self.s.one("SELECT * FROM accounts WHERE id=?", self.i)).run()

    def subj(self, role="inbox"):
        return sorted(r[0] for r in self.s.all("SELECT m.subject FROM messages m JOIN folders f ON f.id=m.folder_id WHERE f.account_id=? AND f.role=? AND m.deleted=0", self.i, role))

    def test_abruf(self):
        for k, d in (("uralt", 400), ("alt", 200), ("neu", 3), ("heute", 0)):
            self.p.add(k, d)
        self.assertEqual(self.sync(), [], "erster Abruf meldet nichts als neu"); self.assertEqual(self.subj(), ["heute", "neu"]); self.assertEqual(len(self.p.box), 4)
        m = self.s.one("SELECT id FROM messages WHERE subject='heute'")[0]; self.assertIn(b"Hallo\r\n.Punkt\r\n..zwei\r\n", self.s.raw(m)); self.p.add("später"); self.assertEqual(len(self.sync()), 1); self.assertEqual(self.sync(), []); self.assertEqual(self.subj(), ["heute", "neu", "später"])
        self.assertEqual(self.p.log.count("RETR"), 3); self.assertEqual(self.p.log.count("DELE"), 0)
        self.s.delete(m); self.assertEqual(self.subj("trash"), ["heute"]); self.s.delete(m); self.assertIsNone(self.s.one("SELECT 1 FROM messages WHERE id=?", m)); self.assertIsNone(self.s.one("SELECT 1 FROM ops")); self.sync(); self.assertNotIn("heute", self.subj(), "endgültig Gelöschtes kommt nicht wieder")

    def test_loeschen(self):
        self.p.add("uralt", 400); self.p.add("a"); self.sync(); self.s.run("UPDATE accounts SET pop_keep=7"); self.sync(); self.assertEqual(len(self.p.box), 2)
        self.s.run("UPDATE pop SET loaded=loaded-8*86400 WHERE loaded>0"); self.sync(); self.assertEqual(list(self.p.box), ["uralt"], "nur Abgeholtes wird gelöscht"); self.assertEqual(self.subj(), ["a"])
        self.s.run("UPDATE accounts SET pop_keep=0"); self.p.add("b"); self.assertEqual(len(self.sync()), 1); self.assertEqual(list(self.p.box), ["uralt"]); self.assertEqual(self.subj(), ["a", "b"])

    def test_abbruch(self):
        """Reißt die Verbindung ab, wird nichts gelöscht und nichts doppelt geladen"""
        self.s.run("UPDATE accounts SET pop_keep=0,sync_days=0"); [self.p.add(k) for k in "abc"]; self.p.drop = 2
        with self.assertRaises(Exception):
            self.sync()
        self.assertEqual(len(self.p.box), 3); self.assertEqual(self.subj(), ["c"]); self.p.drop = False; self.sync(); self.assertEqual(self.subj(), ["a", "b", "c"]); self.assertEqual(self.p.box, {})

    def test_sonderfaelle(self):
        self.p.uidl = False; self.p.add("a"); self.sync(); self.sync(); self.assertEqual(self.subj(), ["a"]); net._memory[f"pw-{self.i}"] = "falsch"
        with self.assertRaisesRegex(net.AuthError, "falsches Passwort"):
            self.sync()
        a = dict(self.s.one("SELECT * FROM accounts WHERE id=?", self.i)); net._memory[f"pw-{self.i}"] = "geheim"
        with self.assertRaisesRegex(net.AuthError, "keine verschlüsselte"):
            net.pop_connect(a | {"imap_sec": "starttls"})
        with self.assertRaisesRegex(net.AuthError, "Unverschlüsselte"):
            import unittest.mock as um
            with um.patch.object(net.poplib, "POP3"):
                net.pop_connect(a | {"imap_host": "mail.example.org"})
        loc = self.s.one("SELECT id FROM accounts WHERE kind='local'")[0]; m = self.s.one("SELECT id FROM messages")[0]; self.s.move(m, self.s.folder_by_role(loc, "archive")["id"]); self.assertEqual(self.subj(), []); self.assertEqual(self.s.one("SELECT COUNT(*) FROM messages")[0], 1)
        self.assertEqual(net.discover("x@gmx.de", "pop3")[:3], ("pop.gmx.net", 995, "ssl"))


class Schutz(unittest.TestCase):
    def test_bremsen(self):
        """Absichtlich bösartige Mails dürfen nichts blockieren"""
        t = time.time()
        for b in ("<script>" * 40000, "<" * 200000, "<style " * 40000, "<!--" * 60000, "<a " * 40000 + "color-scheme" * 9000, " " * 200000, "url( " * 50000):
            for k in ("html", "plain"):
                raw = f"From: a@b.de\nSubject: x\nContent-Type: text/{k}\n\n{b}".encode(); mu.summarize(raw); c = mu.Content(mu.parse(raw)); mu.render_html(c, True); ki.parts(c)
        deep = "Subject: tief\nContent-Type: multipart/mixed; boundary=b0\n\n" + "".join(f"--b{i}\nContent-Type: multipart/mixed; boundary=b{i + 1}\n\n" for i in range(3000)); self.assertEqual(mu.summarize(deep.encode())["subject"], "tief")
        for h in (b"Subject: " + b"=?utf-8?q?a?= " * 50000, b"To: " + b'"' * 100000, b"Content-Type: text/html; " + b"a*0*=x; " * 20000, b"From: " + b"(" * 50000):
            mu.summarize(h + b"\n\nx")
        self.assertLess(time.time() - t, 40)

    def test_nachladen(self):
        """Nichts darf ohne Zustimmung ins Netz greifen, auch nicht über zusammengesetzte oder offene Elemente"""
        from types import SimpleNamespace as N
        for x in ("<li<link>nk rel=preconnect href=//t.er>", "a<link rel=dns-prefetch href=//t.er ", "<svg><style><p><link rel=preconnect href=//t.er></style></svg>", "<iframe src=//t.er>", "<META http-equiv=refresh content='0;url=//t.er'>", "<img src=x onerror=alert(1)>", "<style><!--</style><link rel=preload href=//t.er>--></style>"):
            h = mu.render_html(N(html=x, inline={}))[0].split("<body>")[1]; self.assertNotRegex(h, r"(?i)<(link|iframe|meta)\b|onerror", x)
        h, ext = mu.render_html(N(html="<p title='a>b'>x &lt; y</p><form>Name</form><img src=\"https://t.er/x.png\">", inline={})); self.assertTrue(ext); self.assertIn("x &lt; y", h); self.assertIn("Name", h); self.assertIn('title="a&gt;b"', h)
        self.assertFalse(mu.render_html(N(html="<a href='https://x.de'>x</a>", inline={}))[1])

    def test_links(self):
        w = lambda text, url: mu.link_warning(f'<p><a class=x href="{url}">{text}</a></p>', url)
        for t, u in (("www.sparkasse.de", "https://boese.example/x"), ("https://<b>bank</b>.de/login", "http://1.2.3.4/"), ("Hier", "https://bank.de@boese.example/"), ("x", "https://xn--pypal-4ve.com/"), ("firma.co.uk", "https://andere.co.uk/")):
            self.assertTrue(w(t, u), t)
        for t, u in (("www.bank.de", "https://login.bank.de/x?a=1&amp;b=2"), ("Hier klicken", "https://x.example/"), ("Rechnung.pdf", "https://x.example/"), ("info@bank.de", "https://x.example/"), ("https://bank.de/a", "https://bank.de/a")):
            self.assertEqual(w(t, u.replace("&amp;", "&")), "", t)

    def test_bcc(self):
        r = b"From: a@b\r\nBcc: x@y,\r\n z@y\r\nTo: c@d\r\nX-Lang: " + b"wort " * 60 + b"\r\n\r\nBcc: bleibt\r\n"; self.assertEqual(mu.strip_bcc(r), r.replace(b"Bcc: x@y,\r\n z@y\r\n", b"")); self.assertEqual(mu.strip_bcc(b"To: a\n\nx"), b"To: a\n\nx")

    def test_besprechung(self):
        e = lambda l="", d="": ical.meeting(dict(location=l, description=d))
        self.assertEqual(e(d="Los: <https://teams.microsoft.com/l/meetup-join/19%3ameeting_x/0?context=%7b%7d>")[0], "Teams-Besprechung beitreten"); self.assertEqual(e("https://us02web.zoom.us/j/123?pwd=a.")[1], "https://us02web.zoom.us/j/123?pwd=a"); self.assertEqual(e(d="https://meet.google.com/abc-defg-hij")[0], "Google-Meet-Besprechung beitreten")
        for x in ("https://zoom.us.boese.example/j/1", "https://boesezoom.us/j/1", "http://zoom.us/j/1", "https://teams.microsoft.com.x.de/l/meetup-join/1", ""):
            self.assertIsNone(e(x), x)

    def test_umleitung(self):
        import urllib.error, urllib.request
        with self.assertRaises(urllib.error.URLError):
            net.SafeRedirect().redirect_request(urllib.request.Request("https://a.de"), None, 302, "", {}, "http://a.de")


if __name__ == "__main__":
    unittest.main()
