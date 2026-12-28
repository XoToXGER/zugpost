import json
"""Bilder des Selbsttests (Beispieldaten) ins Protokoll schreiben."""
import base64, glob, os, sys
for f in sorted(glob.glob(os.path.join(sys.argv[1], "*.jpg"))):
    b = base64.b64encode(open(f, "rb").read()).decode(); print("BILD-ANFANG", os.path.basename(f)); [print(b[i:i + 4000]) for i in range(0, len(b), 4000)]; print("BILD-ENDE")
for f in glob.glob(os.path.join(sys.argv[1], "*.json")):  # Der eingebaute Browser muss HTML-Mails zeigen können
    if json.load(open(f, encoding="utf-8")).get("html") != "Grüße aus HTML":
        sys.exit("HTML-Mails werden im gebauten Programm nicht angezeigt")
    if json.load(open(f, encoding="utf-8")).get("modules") != ["ki", "ms"]:
        sys.exit("Im gebauten Programm fehlen Module")
