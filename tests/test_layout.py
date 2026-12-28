"""Lesereihenfolge gescannter Briefe, mit erfundenen Beispielen."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from zugpost.layout import arrange, title


def z(t, x, y, w=None, h=20):
    return (t, x, y, x + (w or len(t) * 10), y + h)


class Reihenfolge(unittest.TestCase):
    def test_adresse_neben_infoblock(self):
        """Anschrift links, Angaben des Amts rechts in engerem Zeilenabstand"""
        l = [z("Stadt Lindental", 900, 40), z("Stadt Lindental, Amtsweg 2, 12345 Lindental", 80, 300, 380, 14), z("Kim Muster", 80, 345), z("Musterweg 1", 80, 392), z("12345 Lindental", 80, 430)]
        r = [z("Ihre Antwort an Stadt Lindental", 850, 300), z("Amt für Beispiele", 1000, 326), z("Amtsweg 2", 1000, 352), z("Auskunft erteilt", 850, 378, 140), z("Frau Beispiel", 1000, 378), z("Telefon", 850, 404, 80), z("0555 123", 1000, 404), z("Datum", 850, 430, 60), z("06.10.2026", 1000, 430)]
        t = arrange(r + l + [z("Gebührenbescheid", 80, 560), z("Sehr geehrte Damen und Herren, dies ist eine lange Zeile über die ganze Breite des Briefs", 80, 640)]); n = [t.index(x) for x in ("Kim Muster", "Musterweg 1\n12345 Lindental", "Ihre Antwort", "Amt für", "Auskunft erteilt  Frau Beispiel", "Telefon  0555 123", "Datum  06.10.2026", "Gebührenbescheid", "Sehr geehrte")]; self.assertEqual(n, sorted(n), t)

    def test_tabelle_bleibt_zeilenweise(self):
        t = arrange([z("Bezeichnung", 80, 100), z("Betrag (EUR)", 900, 100), z("Grundpreis", 80, 140), z("12,50 €", 950, 138), z("Verbrauch 210 kWh", 80, 180), z("73,50 €", 950, 181), z("Summe", 80, 220), z("86,00 €", 950, 221)])
        self.assertEqual(t.split("\n"), ["Bezeichnung  Betrag (EUR)", "Grundpreis  12,50 €", "Verbrauch 210 kWh  73,50 €", "Summe  86,00 €"])

    def test_fusszeile_mit_drei_spalten(self):
        f = [("Telefon: 0555 1230", "Telefax: 0555 1231", "post@lindental.example"), ("Stadt Lindental", "Amtsweg 2", "12345 Lindental"), ("Stadtkasse Lindental", "IBAN: DE00 1234 5678", "BIC: BEISPIEL1")]
        t = arrange([z(x, 200 + 420 * i, 1800 + 22 * k, h=16) for i, s in enumerate(f) for k, x in enumerate(s)]); self.assertEqual(t.split("\n\n"), ["\n".join(s) for s in f])

    def test_einfaches(self):
        self.assertEqual(arrange([]), ""); self.assertEqual(arrange([("|", 0, 0, 5, 5), ("  ", 0, 9, 5, 19), (None, 0, 0, 1, 1)]), ""); self.assertEqual(arrange([z("zwei", 80, 130), z("eins", 80, 100)]), "eins\nzwei")
        self.assertEqual(arrange([z("Herm", 80, 100), z("Kim Muster", 80, 130), z("Intemet: Sle finden Herm Beispiel", 80, 160)]), "Herrn\nKim Muster\nInternet: Sie finden Herm Beispiel")
        self.assertEqual(arrange([z("Rechnung Nr. 7", 80, 100), z("5. Januar 2027", 900, 103)]), "Rechnung Nr. 7  5. Januar 2027")


class Titel(unittest.TestCase):
    def brief(self, *mehr):
        return [z("AVL", 900, 40, h=90), z("AVL Allgemeine Versicherung Lindenthal 30125 Lindental", 80, 300, 460, 14), z("Herrn", 80, 345), z("Kim Muster", 80, 372), z("12345 Lindental", 80, 400), z("Es berät Sie", 900, 300), z("Telefon 0555 123", 900, 330), z("12.12.2026", 900, 600), *mehr]

    def test_lesbarste_stelle(self):
        """In der kleinen Absenderzeile verlesen, am Ende des Briefs richtig"""
        p = [self.brief(z("Ihr neuer Beitrag", 80, 800, h=24), z("Guten Tag Herr Muster,", 82, 900, h=24), z("heute geht es um Ihren Beitrag.", 80, 960, h=24)), [z("AVL Allgemeine Versicherung Lindental", 80, 400, h=26), z("Ihr Serviceteam", 80, 440)]]
        self.assertEqual(title(p), "AVL Allgemeine Versicherung Lindental, Ihr neuer Beitrag")

    def test_amt(self):
        p = [[z("Stadt", 900, 40, h=40), z("Lindental", 900, 84, h=40), z("Stadt Lindental, Amtsweg 2, 12345 Lindental", 80, 300, 400, 16), z("Kim Muster", 80, 350), z("Ihre Antwort an Stadt Lindental", 800, 300), z("Datum", 800, 500), z("Gebührenbescheid", 80, 640, h=26), z("Sehr geehrte Frau Muster,", 80, 720, h=26), z("für die Leistung erhebe ich einen Betrag.", 80, 780, h=26)]]
        self.assertEqual(title(p), "Stadt Lindental, Gebührenbescheid")

    def test_ohne_anrede(self):
        p = [[z("Gärtnerei Grünfink", 80, 40, h=50), z("Kim Muster", 80, 300), z("12345 Lindental", 80, 330), z("Rechnung Nr. 4711", 80, 500, h=28), z("Bezeichnung", 80, 600), z("Summe", 80, 1500)]]; self.assertEqual(title(p), "Gärtnerei Grünfink, Rechnung Nr. 4711")

    def test_nichts(self):
        self.assertEqual(title([]), ""); self.assertEqual(title([[]]), ""); self.assertEqual(title([[z("123 45", 0, 0)]]), ""); self.assertEqual(title([self.brief()])[:14], "AVL Allgemeine")


if __name__ == "__main__":
    unittest.main()
