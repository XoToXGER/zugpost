"""Kerntests: python -m unittest discover tests"""
import json, os, re, shutil, subprocess, sys, tempfile, time, unittest
from datetime import datetime, timedelta
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

if hasattr(time, "tzset"):
    os.environ["TZ"] = "Europe/Berlin"; time.tzset()
from zugpost import ical, mailutil as mu, pgp, rules
from zugpost.store import Store, restore_backup


def mk(subj="Hallo", frm=("Ana Beispiel", "ana@example.org"), text="Guten Tag", **k):
    return mu.build(frm, [("Ich", "ich@example.org")], [], [], subj, text, **k).as_bytes()


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.s = Store(self.d)
        self.loc = self.s.one("SELECT id FROM accounts WHERE kind='local'")[0]
        self.inbox = self.s.folder_by_role(self.loc, "inbox")["id"]

    def tearDown(self):
        self.s.close(); shutil.rmtree(self.d, ignore_errors=os.name == "nt")

    def test_mime(self):
        m = mu.build(("Jörg, Müller", "j@x.de"), [("Zoë", "z@x.de")], [], [("", "geheim@x.de")], "Grüße\r\nBcc: boese@x.de", "Text äöü", "<p>Text <img src='cid:a'></p>",
                     [("Bericht.pdf", "application/pdf", b"%PDF")], 1)
        raw = m.as_bytes()
        s = mu.summarize(raw)
        self.assertEqual((s["sender_name"], s["sender"], s["has_att"], s["importance"]), ("Jörg, Müller", "j@x.de", 1, 1))
        self.assertIn("Grüße", s["subject"])
        self.assertNotIn(b"geheim@", mu.strip_bcc(raw)); self.assertEqual(str(mu.parse(raw)["Bcc"]), "geheim@x.de")
        self.assertIn("Text äöü", mu.Content(mu.parse(mu.strip_bcc(raw))).text)

    def test_dunkelstil(self):
        """Dunkel-Stile in Mails dürfen auf weißem Grund nicht greifen, Text bleibt unberührt"""
        from types import SimpleNamespace as N
        h = mu.render_html(N(html='<style>:root{color-scheme:light dark}@media (prefers-color-scheme: dark){p{color:#fff!important}}</style><style media="(prefers-color-scheme:dark)">b{color:#fff}</style><p style="color-scheme:dark">color-scheme: dark</p>', text="", inline={}))[0]
        self.assertNotIn("prefers-color-scheme", h); self.assertNotIn("light dark", h); self.assertIn(">color-scheme: dark</p>", h); self.assertEqual(h.count("color-scheme:light"), 3)

    def test_html_safe(self):
        raw = mk(html_body='<img src="https://t.example/p.gif"><script>x()</script><a href="https://a.de" onclick="y()">L</a><iframe src="x"></iframe><meta http-equiv=refresh content="0;url=http://b">')
        h, ext = mu.render_html(mu.Content(mu.parse(raw)))
        self.assertTrue(ext)
        for bad in ("<script", "onclick", "<iframe", "refresh"):
            self.assertNotIn(bad, h)
        self.assertNotIn("https:", re.search(r'content="(.*?)"', h)[1])

    def test_broken_mail(self):
        for raw in (b"", b"\xff\xfe\x00", b"From: =?utf-8?q?=FF?= <x>\nDate: murks\nContent-Type: text/plain; charset=nix\n\n\xe4", b"Content-Type: multipart/mixed\n\nkaputt"):
            mid, _ = self.s.add_message(self.inbox, raw)
            mu.render_html(mu.Content(mu.parse(raw)))

    def test_search(self):
        a, _ = self.s.add_message(self.inbox, mk("Rechnung März", text="Bitte überweisen"))
        b, _ = self.s.add_message(self.inbox, mk("Urlaub", ("Bo", "bo@example.org"), "Strand"), seen=1)

        def q(t):
            w, ar = self.s.search_sql(t)
            return [r[0] for r in self.s.all("SELECT m.id FROM messages m WHERE " + w, *ar)]
        self.assertEqual(q("rechn"), [a]); self.assertEqual(q("uberweisen"), [a]); self.assertEqual(q("von:bo"), [b]); self.assertEqual(q("ist:ungelesen"), [a])
        self.assertEqual(q("-rechnung"), [b]); self.assertEqual(q('"bitte überweisen"'), [a]); self.assertEqual(q("vor:01.01.2020"), [])
        for x in ('"', "AND OR", "a* ( )", "foo:bar", "-", "NEAR(", "größer:abc"):
            q(x)

    def test_thread_rules(self):
        a, _ = self.s.add_message(self.inbox, mk("A")); ida = self.s.one("SELECT msgid FROM messages WHERE id=?", a)[0]
        b, _ = self.s.add_message(self.inbox, mk("Re: A", in_reply_to=ida))
        t = {r[0] for r in self.s.all("SELECT thread FROM messages")}
        self.assertEqual(len(t), 1)
        arch = self.s.folder_by_role(self.loc, "archive")["id"]
        self.s.insert("rules", name="r", conditions=json.dumps([{"field": "subject", "op": "starts", "value": "re:"}]), actions=json.dumps([{"do": "category", "value": "Arbeit"}, {"do": "move", "value": arch}]))
        self.assertEqual(rules.apply(self.s, [a, b]), [a])
        m = self.s.one("SELECT * FROM messages WHERE id=?", b)
        self.assertEqual((m["folder_id"], m["categories"]), (arch, "Arbeit"))
        self.s.set("blocked", ["ana@example.org"]); self.assertEqual(rules.apply(self.s, [a]), [])
        self.s.delete(a); self.s.delete(a); self.assertIsNone(self.s.one("SELECT 1 FROM messages WHERE id=?", a)); self.assertFalse(self.s.raw_path(a).exists())

    def test_backup(self):
        a, _ = self.s.add_message(self.inbox, mk("Sicher"))
        f = self.d + "/b.tgz"; self.s.backup(f)
        os.name == "nt" or self.assertEqual(os.stat(f).st_mode & 0o77, 0)
        t = self.d + "/neu"; restore_backup(f, t)
        self.assertIn(b"Sicher", Store(t).raw(a))
        self.s.close(); restore_backup(f, self.d + "/neu2")

    def test_ics(self):
        ev = dict(uid="u1", summary="Jour fixe; Büro, 2", location="Raum\nA", description="x" * 200 + "äöü", start="2026-03-23T09:00:00", end="2026-03-23T10:00:00", allday=0, tz="Europe/Berlin",
                  rrule="FREQ=WEEKLY;COUNT=3", exdates=["2026-03-30T09:00:00"], recurrence_id="", reminder=15, status="tentative", private=1, category="Arbeit", organizer="a@x.de", attendees=[{"email": "b@x.de", "name": "B, C"}], sequence=2)
        t = ical.write_ics([ev], "REQUEST")
        self.assertTrue(all(len(l.encode()) <= 75 for l in t.split("\r\n")))
        me, (g,) = ical.parse_ics(t)
        for k in ("uid", "summary", "location", "description", "start", "end", "tz", "rrule", "exdates", "status", "private", "category", "organizer", "sequence"):
            self.assertEqual(g[k], ev[k], k)
        self.assertEqual(me, "REQUEST"); self.assertEqual(g["attendees"][0]["name"], "B, C")
        occ = ical.expand(ev, datetime(2026, 3, 1), datetime(2026, 5, 1))  # über die Zeitumstellung hinweg 9 Uhr
        self.assertEqual([o[0] for o in occ], [datetime(2026, 3, 23, 9), datetime(2026, 4, 6, 9)])

    def test_ics_outlook(self):
        t = "BEGIN:VCALENDAR\r\nMETHOD:REQUEST\r\nBEGIN:VEVENT\r\nUID:z\r\nDTSTART;TZID=\"Eastern Standard Time\":20260701T090000\r\nDURATION:PT30M\r\nSUMMARY:NY\r\nEND:VEVENT\r\nEND:VCALENDAR"
        _, (e,) = ical.parse_ics(t)
        self.assertEqual(ical.expand(e, datetime(2026, 7, 1), datetime(2026, 7, 2))[0][:2], (datetime(2026, 7, 1, 15), datetime(2026, 7, 1, 15, 30)))
        e2 = dict(e, start="2026-12-24", end="2026-12-25", allday=1, tz="", rrule="FREQ=YEARLY;UNTIL=20281231")
        self.assertEqual(len(ical.expand(e2, datetime(2026, 1, 1), datetime(2030, 1, 1))), 3)
        self.assertEqual(ical.expand(dict(e, rrule="FREQ=UNSINN"), datetime(2026, 7, 1), datetime(2026, 7, 2))[0][0], datetime(2026, 7, 1, 15))

    def test_vcf(self):
        c = ical.parse_vcf("BEGIN:VCARD\nVERSION:3.0\nN:Müller;Jörg;;;\nitem1.EMAIL;TYPE=WORK:j@x.de\nTEL:+49 30 1\nBDAY:1980-02-29\nEND:VCARD")[0]
        self.assertEqual((c["name"], c["emails"], c["birthday"]), ("Jörg Müller", ["j@x.de"], "1980-02-29"))
        c2 = {**c, "emails": json.dumps(c["emails"]), "phones": json.dumps(c["phones"])}
        self.assertEqual(ical.parse_vcf(ical.write_vcf([c2]))[0], c)

    @unittest.skipUnless(pgp.available(), "gpg fehlt")
    @unittest.skipIf(os.name == "nt", "das gpg des Prüfrechners kommt mit Windows-Pfaden nicht zurecht")
    def test_pgp(self):
        os.environ["GNUPGHOME"] = h = tempfile.mkdtemp(); os.chmod(h, 0o700)
        subprocess.run(["gpg", "--batch", "--passphrase", "", "--quick-gen-key", "Ana <ana@example.org>", "default", "default", "never"], capture_output=True, check=True)
        msg = mu.build(("Ana", "ana@example.org"), [("", "ana@example.org")], [], [("", "bcc@x.de")], "Geheim ä", "Zeile eins \nFrom hier -- Ümlaut", "<p>Hallo</p>", [("a.txt", "text/plain", b"x")])
        raw = pgp.sign(msg, "ana@example.org")
        self.assertEqual(pgp.verify(raw, "ana@example.org")[0], "gut"); self.assertEqual(pgp.verify(mu.strip_bcc(raw), "ana@example.org")[0], "gut")
        self.assertEqual(pgp.verify(raw, "fremd@example.org")[0], "unklar"); self.assertEqual(pgp.verify(raw.replace(b"eins", b"zwei"), "ana@example.org")[0], "schlecht")
        self.assertEqual(mu.summarize(raw)["subject"], "Geheim ä")
        enc = pgp.encrypt(msg, ["ana@example.org"], "ana@example.org", True)
        self.assertNotIn(b"Zeile eins", enc)
        out, mime, v = pgp.decrypt(enc, "ana@example.org")
        self.assertTrue(mime); self.assertEqual(v[0], "gut"); self.assertIn("Zeile eins", mu.Content(mu.parse(out)).text)
        with self.assertRaises(pgp.PGPError):
            pgp.encrypt(msg, ["niemand@x.de"], "ana@example.org", False)
        shutil.rmtree(h, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
