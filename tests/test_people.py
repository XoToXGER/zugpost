"""Outlook-Kontakte: Abgleich gegen den nachgebauten Server."""
import json, os, random, sys, tempfile, time, unittest, uuid
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fake_graph import ME, Graph
from zugpost import gcal, msgraph as M, mspeople as P, net
from zugpost.store import Store

ACC = ME + M.MARK; mail = lambda *a: [{"address": x, "name": x} for x in a]


class Kontakte(unittest.TestCase):
    def setUp(self):
        self.g = g = Graph(); d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(d.cleanup); self.s = Store(d.name); self.addCleanup(self.s.close); self.addCleanup(g.srv.server_close); self.addCleanup(g.srv.shutdown); gcal._tok.clear(); self.err = []
        for t in (mock.patch.object(M, "BASE", g.url), mock.patch.object(net, "ms_call", lambda *a: {"access_token": g.token, "expires_in": 3600}), mock.patch.object(net, "secret_get", lambda k: json.dumps(dict(client="c", user=ME, refresh="R"))), mock.patch.object(net, "secret_set", lambda *a: True)):
            t.start(); self.addCleanup(t.stop)
        P.configure(self.s, ACC, on=True)

    def sync(self, n=1):
        for _ in range(n):
            y = P.People(M.Sync(self.s, ACC, sleep=lambda t: None)).run()
        self.err = y.errors; return y

    def new(self, name, **kw):
        kw = {k: json.dumps(v) if isinstance(v, list) else v for k, v in kw.items()}; u = str(uuid.uuid4()); self.s.insert("contacts", uid=u, name=name, **kw); return u

    def c(self, name):
        r = self.s.all("SELECT * FROM contacts WHERE name=?", name); self.assertEqual(len(r), 1, name); return P.local(r[0])

    def set(self, name, **kw):
        self.s.run("UPDATE contacts SET " + ",".join(f"{k}=?" for k in kw) + " WHERE name=?", *[json.dumps(v) if isinstance(v, list) else v for v in kw.values()], name)

    def quiet(self):
        """Ohne Änderung wird nur gelesen, und nur die knappe Liste"""
        self.g.log.clear(); y = self.sync(); self.assertEqual({m for m, _ in self.g.log}, {"GET"}); self.assertFalse(y.changed); self.assertFalse([x for x in self.g.log if "/contacts/" in x[1]])

    def test_holen(self):
        for i in range(7): self.g.person(displayName=f"P{i}", emailAddresses=mail(f"p{i}@x.de"))
        i = self.g.person("F/1", displayName="Bo Berg", givenName="Bo", surname="Berg", mobilePhone="0171 1", homePhones=["030 1"], businessPhones=["030 2"], companyName="Berg AG", jobTitle="Chefin", businessAddress=dict(street="Weg 1", postalCode="14467", city="Potsdam"), birthday="1980-02-03T11:59:00Z", personalNotes="Hallo\r\nWelt"); self.sync()
        self.assertEqual(self.c("Bo Berg"), dict(name="Bo Berg", first="Bo", last="Berg", org="Berg AG", title="Chefin", address="Weg 1, 14467 Potsdam", birthday="1980-02-03", notes="Hallo\nWelt", emails=[], phones=["0171 1", "030 1", "030 2"])); self.assertEqual(self.s.one("SELECT COUNT(*) FROM contacts")[0], 8); self.quiet()
        self.g.edit(i, jobTitle="Rente"); self.sync(); self.assertEqual(self.c("Bo Berg")["title"], "Rente"); del self.g.P[i]; self.sync(); self.assertIsNone(self.s.one("SELECT 1 FROM contacts WHERE name='Bo Berg'")); self.quiet()

    def test_senden_schont_faecher(self):
        i = self.g.person(displayName="Bo", emailAddresses=[{"address": "bo@x.de", "name": "Bo B."}], homePhones=["030 1"], businessPhones=["030 2"], businessAddress=dict(street="Weg 1", postalCode="14467", city="Potsdam", countryOrRegion="Deutschland")); self.sync(); self.set("Bo", phones=["030 2", "0171 5"], emails=["bo@x.de", "b2@x.de", "b3@x.de", "b4@x.de"], address="Neuer Weg 2, 10115 Berlin"); self.sync(); e = self.g.P[i]
        self.assertEqual((e["mobilePhone"], e["homePhones"], e["businessPhones"], e["assistantName"]), ("0171 5", [], ["030 2"], "bleibt")); self.assertEqual([a["name"] for a in e["emailAddresses"]], ["Bo B.", "Bo", "Bo"]); self.assertEqual(e["businessAddress"], dict(street="Neuer Weg 2", postalCode="10115", city="Berlin", state="", countryOrRegion="")); self.assertEqual(e["homeAddress"], {})
        self.assertEqual(len(self.c("Bo")["emails"]), 4, "die vierte Adresse bleibt hier"); self.quiet(); self.set("Bo", birthday="1990-12-31"); self.sync(); self.assertEqual(self.g.P[i]["birthday"], "1990-12-31T11:59:00Z"); self.set("Bo", birthday=""); self.sync(); self.assertIsNone(self.g.P[i]["birthday"]); self.quiet()

    def test_beide(self):
        i = self.g.person(displayName="Bo", emailAddresses=mail("a@x.de", "b@x.de"), jobTitle="Alt"); self.sync(); self.set("Bo", org="Hier AG", title="Hier", emails=["b@x.de", "c@x.de"]); self.g.edit(i, personalNotes="Dort", jobTitle="Dort", emailAddresses=mail("a@x.de", "b@x.de", "d@x.de")); self.sync(); c = self.c("Bo")
        self.assertEqual((c["org"], c["title"], c["emails"]), ("Hier AG", "Dort", ["b@x.de", "d@x.de", "c@x.de"])); self.assertIn("Position bis zum Abgleich", c["notes"]); self.assertTrue(c["notes"].startswith("Dort\n") and c["notes"].endswith(": Hier")); e = self.g.P[i]; self.assertEqual((e["companyName"], e["personalNotes"], [a["address"] for a in e["emailAddresses"]]), ("Hier AG", c["notes"], c["emails"])); self.quiet()

    def test_verbinden(self):
        """Erster Abgleich mit vorhandenen Kontakten: gleiche Personen werden eins, Zweifelsfälle bleiben getrennt, nichts geht ungefragt hinaus"""
        i = self.g.person(displayName="Bo Berg", emailAddresses=mail("BO@x.de"), jobTitle="Chefin"); self.g.person(displayName="Al", emailAddresses=mail("al@x.de"), companyName="Eins"); self.new("bo berg", emails=["bo@x.de"], phones=["030 7"], org="Berg AG"); self.new("Al", emails=["al@x.de"], org="Zwei"); self.new("Nur hier", emails=["geheim@x.de"]); self.sync()
        c = self.c("bo berg"); self.assertEqual((c["title"], c["org"], c["phones"]), ("Chefin", "Berg AG", ["030 7"])); self.assertEqual((self.g.P[i]["companyName"], self.g.P[i]["homePhones"], self.g.P[i]["displayName"]), ("Berg AG", ["030 7"], "Bo Berg")); self.assertEqual(self.s.one("SELECT COUNT(*) FROM contacts WHERE name='Al'")[0], 2); self.assertEqual(len(self.g.P), 2); self.quiet()
        P.configure(self.s, ACC, up=True); self.sync(); self.assertEqual({e["displayName"] for e in self.g.P.values()}, {"Bo Berg", "Al", "Nur hier"}); self.assertEqual(len(self.g.P), 4); self.quiet()

    def test_loeschen(self):
        i, j = (self.g.person(displayName=n) for n in ("Eins", "Zwei")); self.sync(); self.s.run("DELETE FROM contacts"); self.g.edit(j, jobTitle="Neu"); self.sync(); self.assertNotIn(i, self.g.P); self.assertEqual(self.c("Zwei")["title"], "Neu", "dort geändert: kommt zurück"); self.quiet()
        self.set("Zwei", org="Hier"); del self.g.P[j]; self.sync(); self.assertEqual(self.c("Zwei")["org"], "Hier"); self.assertIn("bleibt hier", self.err[0]); self.assertEqual(self.g.P, {}); self.quiet()

    def test_viele_loeschungen(self):
        [self.g.person(displayName=f"P{i}") for i in range(20)]; self.sync(); alt = dict(self.g.P); self.g.P.clear(); self.sync(); self.assertEqual(self.s.one("SELECT COUNT(*) FROM contacts")[0], 20); self.assertEqual(P.held(self.s, ACC), [20, "dort"]); self.assertIn("20 Kontakte", self.err[0])
        self.g.P.update(alt); self.sync(); self.assertIsNone(P.held(self.s, ACC)); self.s.run("DELETE FROM contacts"); self.sync(); self.assertEqual(len(self.g.P), 20); self.assertEqual(P.held(self.s, ACC), [20, "hier"]); P.allow(self.s, ACC); self.sync(); self.assertEqual(self.g.P, {}); self.assertIsNone(P.held(self.s, ACC)); self.quiet()

    def test_waehrenddessen(self):
        """Der Kontakt wird bearbeitet, während die Anfrage läuft"""
        i = self.g.person(displayName="Bo"); self.sync(); self.g.edit(i, jobTitle="Dort"); self.set("Bo", org="Hier")
        self.g.hook = lambda m, p: m == "PATCH" and (self.set("Bo", notes="Neu"), self.s.close()); self.sync(); self.g.hook = None; self.sync(); c = self.c("Bo"); self.assertEqual((c["title"], c["org"], c["notes"]), ("Dort", "Hier", "Neu")); self.assertEqual(self.g.P[i]["personalNotes"], "Neu"); self.quiet()

    def test_antwort_verloren(self):
        """Kontakt kam an, die Antwort nicht; danach ändern beide Seiten: trotzdem kein Doppel"""
        P.configure(self.s, ACC, up=True); self.new("Bo", emails=["bo@x.de"]); http = M.Sync.http

        def lost(y, m, p, b=None):
            r = http(y, m, p, b)
            if m == "POST": raise OSError("weg")
            return r
        with mock.patch.object(M.Sync, "http", lost), self.assertRaises(OSError):
            self.sync()
        self.set("Bo", org="Hier"); i = next(iter(self.g.P)); self.g.edit(i, companyName="Dort", jobTitle="Neu"); self.sync(); c = self.c("Bo"); self.assertEqual((c["org"], c["title"]), ("Dort", "Neu")); self.assertIn("Firma bis zum Abgleich", c["notes"]); self.assertEqual(len(self.g.P), 1); self.quiet()

    def test_trennen(self):
        self.g.person(displayName="Bo", emailAddresses=mail("bo@x.de")); self.sync(); P.forget(self.s, ACC); self.assertEqual(self.s.one("SELECT COUNT(*) FROM contacts")[0], 1); self.sync(); self.c("Bo"); self.assertEqual(len(self.g.P), 1); self.assertFalse(P.options(self.s, ACC)["on"])

    def test_zufall(self):
        """Beide Seiten ändern wild, die Verbindung stockt; am Ende ist alles gleich und nichts doppelt"""
        for seed in range(int(os.environ.get("RUNDEN", 15))):
            self.doCleanups(); self.setUp(); R = random.Random(seed); self.g.rnd = random.Random(seed); P.configure(self.s, ACC, up=True); n = 0
            for _ in range(60):
                n += 1; k = R.random(); hs = [r[0] for r in self.s.all("SELECT name FROM contacts")]; ds = list(self.g.P); f = R.choice(["org", "title", "notes"])
                if k < .15: self.new(f"H{n}", emails=[f"h{n}@x.de"])
                elif k < .3: self.g.person(R.choice(["", "F/1"]), displayName=f"D{n}", emailAddresses=mail(f"d{n}@x.de"))
                elif k < .45 and hs: self.set(R.choice(hs), **{f: f"h{n}"})
                elif k < .55 and hs: self.set(R.choice(hs), phones=[f"030 {x}" for x in R.sample(range(1, 5), R.randint(0, 2))])
                elif k < .7 and ds: self.g.edit(R.choice(ds), **{P.PLAIN[f]: f"d{n}"})
                elif k < .75 and hs: self.s.run("DELETE FROM contacts WHERE name=?", R.choice(hs))
                elif k < .8 and ds: del self.g.P[R.choice(ds)]
                else:
                    self.g.faults = R.choice([0, .2, .4])
                    try: self.sync()
                    except (gcal.GError, OSError): pass
                    self.g.faults = 0
            self.sync(3); key = lambda r: json.dumps({**r, "phones": sorted(r["phones"])}, sort_keys=True); a = sorted(key(P.local(c)) for c in self.s.all("SELECT * FROM contacts")); b = sorted(key(P.read(e)) for e in self.g.P.values()); self.assertEqual(a, b, seed); self.assertEqual(len({json.loads(x)["name"] for x in a}), len(a), "nichts doppelt")


if __name__ == "__main__":
    unittest.main()
