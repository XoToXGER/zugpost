"""Bilder des Selbsttests (Beispieldaten) ins Protokoll schreiben."""
import base64, glob, os, sys
for f in sorted(glob.glob(os.path.join(sys.argv[1], "*.jpg"))):
    b = base64.b64encode(open(f, "rb").read()).decode(); print("BILD-ANFANG", os.path.basename(f)); [print(b[i:i + 4000]) for i in range(0, len(b), 4000)]; print("BILD-ENDE")
