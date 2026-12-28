"""Lesereihenfolge gescannter Briefe, mit erfundenen Beispielen."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from zugpost.layout import arrange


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


if __name__ == "__main__":
    unittest.main()
