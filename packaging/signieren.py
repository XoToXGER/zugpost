"""Verzeichnis aller Dateien eines Updates mit dem Schlüssel aus UPDATE_SIGNKEY unterschreiben: python packaging/signieren.py <version> <ordner>"""
import base64, hashlib, json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_der_private_key
from zugpost import update as U


def make(version, folder, key):
    k = load_der_private_key(base64.b64decode(key.strip()), None)
    if base64.b64encode(k.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode() != U.KEY:
        raise SystemExit("UPDATE_SIGNKEY passt nicht zum öffentlichen Schlüssel in zugpost/update.py")
    fs = {p.name: dict(sha256=hashlib.sha256(p.read_bytes()).hexdigest(), groesse=p.stat().st_size) for p in sorted(Path(folder).iterdir()) if not p.name.endswith(U.SIGN)}
    t = json.dumps(dict(version=version, dateien=fs), ensure_ascii=False, sort_keys=True); out = json.dumps(dict(inhalt=t, signatur=base64.b64encode(k.sign(U.MARK + t.encode())).decode())); assert U.signed(out, U.number(version)) == fs
    Path(folder, f"Zugpost-{version}{U.SIGN}").write_text(out, encoding="utf-8"); return len(fs)


if __name__ == "__main__":
    if not os.environ.get("UPDATE_SIGNKEY"):
        raise SystemExit("Das Geheimnis UPDATE_SIGNKEY fehlt")
    print(make(sys.argv[1], sys.argv[2], os.environ["UPDATE_SIGNKEY"]), "Dateien unterschrieben")
