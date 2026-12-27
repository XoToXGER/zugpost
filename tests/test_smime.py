"""S/MIME: python -m unittest tests.test_smime"""
import base64, os, shutil, subprocess, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from email import message_from_bytes
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization as ser
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID as E, NameOID
from zugpost import mailutil as mu, net, pgp, smime
from zugpost.store import Store

nm = lambda t: x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, t)]); NOW = datetime.now(timezone.utc)


def issue(name, addr="", ca=None, is_ca=False, curve=False, start=-1, days=300, eku=E.EMAIL_PROTECTION, path=None):
    k = ec.generate_private_key(ec.SECP256R1()) if curve else rsa.generate_private_key(65537, 2048); s = NOW + timedelta(days=start)
    b = x509.CertificateBuilder().subject_name(nm(name)).issuer_name(ca[1].subject if ca else nm(name)).public_key(k.public_key()).serial_number(x509.random_serial_number()).not_valid_before(s).not_valid_after(s + timedelta(days=days)).add_extension(x509.BasicConstraints(is_ca, path), True)
    b = b.add_extension(x509.KeyUsage(not is_ca, False, not is_ca, False, False, is_ca, is_ca, False, False), True).add_extension(x509.SubjectKeyIdentifier.from_public_key(k.public_key()), False)
    if addr:
        b = b.add_extension(x509.SubjectAlternativeName([x509.RFC822Name(addr)]), False).add_extension(x509.ExtendedKeyUsage([eku]), False)
    return k, b.sign(ca[0] if ca else k, hashes.SHA256())


def p12(k, c, more=(), pw=b"test"):
    return pkcs12.serialize_key_and_certificates(b"x", k, c, more or None, ser.BestAvailableEncryption(pw))


class T(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = issue("Wurzel", is_ca=True); cls.mid = issue("Zwischenstelle", ca=cls.root, is_ca=True, path=0); cls.ana = issue("Ana Beispiel", "ana@example.org", cls.mid); cls.bob = issue("Bob", "bob@example.org", cls.mid)

    def setUp(self):
        net._memory.clear(); self.d = [tempfile.mkdtemp() for _ in "ab"]; self.a, self.b = (Store(d) for d in self.d); self.anch = [self.root[1]]
        smime.import_own(self.a, p12(*self.ana, [self.mid[1]]), "test"); smime.import_own(self.b, p12(*self.bob, [self.mid[1]]), "test")

    def tearDown(self):
        [s.close() for s in (self.a, self.b)]; [shutil.rmtree(d, ignore_errors=os.name == "nt") for d in self.d]; net._memory.clear()

    def msg(self, frm="ana@example.org", text="Grüße\n.punkt\nFrom hier \n"):
        return mu.build(("Ana", frm), [("Bob", "bob@example.org")], [], [], "Prüfung", text, "<p>Grüße</p>", [("a.txt", "text/plain", b"x\ny\n")])

    def test_signieren(self):
        raw = smime.sign(self.a, self.msg(), "ana@example.org"); m = message_from_bytes(raw); self.assertEqual(smime.kind(m), "signed")
        v = smime.verify(self.b, raw, "ana@example.org", self.anch); self.assertEqual(v[0], "gut", v)
        self.assertEqual(smime.verify(self.b, raw.replace(b"\r\n", b"\n"), "ana@example.org", self.anch)[0], "gut")
        self.assertEqual(smime.verify(self.b, raw.replace(b"punkt", b"Punkt"), "ana@example.org", self.anch)[0], "schlecht")
        self.assertEqual(smime.verify(self.b, raw, "chef@example.org", self.anch)[0], "unklar")
        self.assertIn("Grüße", mu.Content(mu.parse(raw)).text); self.assertIsNotNone(smime.theirs(self.b, "ana@example.org"))

    def test_unbekannter_aussteller(self):
        raw = smime.sign(self.a, self.msg(), "ana@example.org"); v = smime.verify(self.b, raw, "ana@example.org", []); self.assertEqual(v[0], "unklar"); self.assertTrue(v[2]); self.assertIsNone(smime.theirs(self.b, "ana@example.org"))
        smime.trust(self.b, v[2]); self.assertEqual(smime.verify(self.b, raw, "ana@example.org", [])[0], "gut"); self.assertIsNotNone(smime.theirs(self.b, "ana@example.org"))

    def test_fremder_teil(self):
        """Ein angehängter, nicht unterschriebener Teil darf nie als geprüft gelten"""
        raw = smime.sign(self.a, self.msg(), "ana@example.org"); b = message_from_bytes(raw).get_boundary().encode(); bad = raw.replace(b"\r\n--" + b + b"--", b"\r\n--" + b + b"\r\nContent-Type: text/plain\r\n\r\nUeberweise 1000 Euro\r\n--" + b + b"--")
        self.assertNotEqual(bad, raw); self.assertIn("Ueberweise", mu.Content(mu.parse(bad)).text)
        with self.assertRaises(pgp.PGPError):
            smime.verify(self.b, bad, "ana@example.org", self.anch)
        self.assertEqual(pgp.verify(bad, "ana@example.org")[0], "schlecht")

    def test_falsche_kette(self):
        fake = issue("Zwischenstelle", is_ca=True); mal = issue("Ana Beispiel", "ana@example.org", fake); leaf = issue("Bob", "ana@example.org", self.bob)  # Bobs Zertifikat ist keine Zertifizierungsstelle
        for x, more in ((mal, [fake[1], self.mid[1]]), (leaf, [self.bob[1], self.mid[1]])):
            self.assertFalse(smime.chain(x[1], more, anchors=self.anch))
        self.assertTrue(smime.chain(self.ana[1], [self.mid[1]], anchors=self.anch)); self.assertFalse(smime.chain(self.ana[1], [self.mid[1]], NOW + timedelta(days=900), self.anch))
        sub = issue("Unterstelle", ca=self.mid, is_ca=True); self.assertFalse(smime.chain(issue("X", "x@example.org", sub)[1], [sub[1], self.mid[1]], anchors=self.anch), "Pfadlänge")
        old = issue("Alt", "ana@example.org", self.mid, start=-50, days=20); smime.import_own(self.a, p12(*old), "test"); self.assertEqual(smime.own_cert(self.a, "ana@example.org")[1], self.ana[1])
        web = issue("Web", "web@example.org", self.mid, eku=E.SERVER_AUTH); smime.import_own(self.a, p12(*web), "test"); self.assertIn("nicht für E-Mails", smime.verify(self.b, smime.sign(self.a, self.msg("web@example.org"), "web@example.org"), "web@example.org", self.anch)[1])

    def test_verschluesseln(self):
        with self.assertRaisesRegex(smime.SmimeError, "bob@example.org"):
            smime.encrypt(self.a, self.msg(), ["bob@example.org"], "ana@example.org", True)
        smime.import_other(self.a, self.bob[1].public_bytes(ser.Encoding.PEM))
        for sig in (True, False):
            raw = smime.encrypt(self.a, self.msg(), ["bob@example.org"], "ana@example.org", sig); self.assertNotIn(b"punkt", raw); self.assertEqual(str(mu.parse(raw)["Subject"]), "Prüfung"); self.assertEqual(smime.kind(mu.parse(raw)), "encrypted")
            for s in (self.a, self.b):
                o = smime.open_mail(s, raw, "ana@example.org", self.anch); self.assertTrue(o["encrypted"]); self.assertEqual(o["verdict"] and o["verdict"][0], "gut" if sig else None); c = mu.Content(mu.parse(o["raw"])); self.assertIn("Grüße\n.punkt", c.text.replace("\r", "")); self.assertEqual(c.attachments[0]["data"], b"x\ny\n")
        self.b.run("DELETE FROM certs")
        with self.assertRaisesRegex(smime.SmimeError, "keines deiner Zertifikate"):
            smime.open_mail(self.b, raw, "ana@example.org")

    def test_ec(self):
        x = issue("Eva", "eva@example.org", self.mid, curve=True); smime.import_own(self.a, p12(*x, [self.mid[1]]), "test"); self.assertEqual(smime.verify(self.b, smime.sign(self.a, self.msg("eva@example.org"), "eva@example.org"), "eva@example.org", self.anch)[0], "gut")
        with self.assertRaisesRegex(smime.SmimeError, "eignet sich nicht"):
            smime.import_other(self.a, self.bob[1].public_bytes(ser.Encoding.DER)); smime.encrypt(self.a, self.msg(), ["bob@example.org"], "eva@example.org", True)

    def test_import(self):
        for d, pw, t in ((p12(*self.ana), "falsch", "Passwort"), (b"quatsch", "", "Passwort"), (p12(*issue("ohne")), "test", "keine E-Mail-Adresse")):
            with self.assertRaisesRegex(smime.SmimeError, t):
                smime.import_own(self.a, d, pw)
        with self.assertRaises(smime.SmimeError):
            smime.import_other(self.a, b"-----BEGIN CERTIFICATE-----\nxx\n-----END CERTIFICATE-----")

    def test_kaputt(self):
        import random
        random.seed(3); der = message_from_bytes(smime.sign(self.a, self.msg(), "ana@example.org")).get_payload()[1].get_payload(decode=True)
        for _ in range(1500):
            b = bytearray(der); p = random.randrange(len(b)); b[p] ^= 1 << random.randrange(8)
            if random.random() < .3:
                del b[p:]
            self.assertNotEqual(smime.verdict(None, bytes(b), "ana@example.org", b"anderer Inhalt", self.anch)[0], "gut")
        self.assertEqual(smime.verdict(None, b"\x30\x80" * 5000, "a@b", b"", [])[0], "unklar")

    @unittest.skipUnless(shutil.which("openssl") and os.name != "nt" and sys.platform != "darwin", "openssl fehlt")
    def test_openssl(self):
        """Gegenprobe mit OpenSSL in beide Richtungen, auch mit offener Länge und eingebettetem Inhalt"""
        t = self.d[0]; P = lambda n: os.path.join(t, n)
        for n, x in (("ana", self.ana), ("bob", self.bob)):
            open(P(n + ".pem"), "wb").write(x[1].public_bytes(ser.Encoding.PEM) + x[0].private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()))
        open(P("root.pem"), "wb").write(self.root[1].public_bytes(ser.Encoding.PEM)); open(P("mid.pem"), "wb").write(self.mid[1].public_bytes(ser.Encoding.PEM))
        run = lambda *a, i=b"": subprocess.run(["openssl", "cms", *a], input=i, capture_output=True); raw = smime.sign(self.a, self.msg(), "ana@example.org")
        r = run("-verify", "-CAfile", P("root.pem"), "-purpose", "any", i=raw); self.assertEqual(r.returncode, 0, r.stderr); smime.import_other(self.a, self.bob[1].public_bytes(ser.Encoding.PEM))
        r = run("-decrypt", "-recip", P("bob.pem"), i=smime.encrypt(self.a, self.msg(), ["bob@example.org"], "ana@example.org", True)); self.assertEqual(r.returncode, 0, r.stderr); self.assertIn(b"multipart/signed", r.stdout)
        text = b"Content-Type: text/plain; charset=utf-8\r\n\r\nHallo von OpenSSL\r\n"; H = b"From: ana@example.org\r\nSubject: x\r\n"
        for extra in ([], ["-nodetach"], ["-nodetach", "-stream", "-indef"], ["-keyid"], ["-keyopt", "rsa_padding_mode:pss"], ["-md", "sha512"], ["-noattr"]):
            r = run("-sign", "-signer", P("ana.pem"), "-certfile", P("mid.pem"), "-binary", *extra, i=text); self.assertEqual(r.returncode, 0, r.stderr)
            o = smime.open_mail(self.b, H + r.stdout, "ana@example.org", self.anch); self.assertEqual(o["verdict"][0], "gut", (extra, o["verdict"])); self.assertIn("Hallo von OpenSSL", mu.Content(mu.parse(o["raw"])).text)
        for extra in (["-aes256"], ["-aes128", "-stream", "-indef"], ["-des3"], ["-aes256", "-keyid"], ["-aes256", "-recip", P("bob.pem"), "-keyopt", "rsa_padding_mode:oaep"]):
            r = run("-encrypt", *extra, *([] if "-recip" in extra else ["-recip", P("bob.pem")]), "-binary", i=text) if "-keyid" not in extra else run("-encrypt", "-aes256", "-keyid", "-recip", P("bob.pem"), "-binary", i=text); self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("Hallo von OpenSSL", mu.Content(mu.parse(smime.open_mail(self.b, H + r.stdout, "ana@example.org")["raw"])).text, extra)
        self.assertIn("veraltet", smime.open_mail(self.b, H + run("-sign", "-signer", P("ana.pem"), "-binary", "-md", "sha1", i=text).stdout, "ana@example.org", self.anch)["verdict"][1])


if __name__ == "__main__":
    unittest.main()
