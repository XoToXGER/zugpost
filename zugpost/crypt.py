"""Verschlüsselte Sicherungen: scrypt für das Passwort, AES-256-GCM in Blöcken für den Inhalt.

Datei: Kennung, Salz des Passworts (16), Salz der Datei (32), dann Blöcke zu 1 MiB mit je 16 Byte Prüfsumme.
Jede Datei hat einen eigenen Schlüssel (HKDF). Der Zähler im Nonce hält die Reihenfolge fest, sein letztes Byte markiert den letzten Block:
vertauschte, veränderte und abgeschnittene Dateien fallen dadurch auf."""
import base64, hashlib, os
from . import net
from .plat import ANDROID

MAGIC, CHUNK, TAG = b"ZUGPOST-SICHERUNG-1\n", 1 << 20, 16
HEAD = len(MAGIC) + 48
SUFFIX = ".zugpost"


class CryptError(OSError):
    pass


def derive(password, salt=None):
    """Hauptschlüssel aus dem Passwort: Salz (16) + Schlüssel (32)"""
    import unicodedata
    salt = salt or os.urandom(16)
    return salt + hashlib.scrypt(unicodedata.normalize("NFC", password).encode(), salt=salt, n=1 << 17, r=8, p=1, maxmem=1 << 28, dklen=32)


def cipher(master, head):
    if ANDROID:
        import hmac
        from keyring import Gcm
        prk = hmac.digest(head[-32:], master[16:], "sha256"); return Gcm(hmac.digest(prk, b"zugpost sicherung 1\x01", "sha256"))
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    return AESGCM(HKDF(hashes.SHA256(), 32, head[-32:], b"zugpost sicherung 1").derive(master[16:]))


class Writer:
    def __init__(self, f, master):
        self.f, self.buf, self.n = f, bytearray(), 0; self.head = MAGIC + master[:16] + os.urandom(32); self.c = cipher(master, self.head); f.write(self.head)

    def block(self, data, last):
        self.f.write(self.c.encrypt(self.n.to_bytes(11, "big") + bytes([last]), bytes(data), self.head)); self.n += 1

    def write(self, data):
        self.buf += data
        while len(self.buf) > CHUNK:
            self.block(self.buf[:CHUNK], 0); del self.buf[:CHUNK]
        return len(data)

    def close(self):
        """Letzten Block schreiben; ohne ihn gilt die Datei als unvollständig."""
        self.block(self.buf, 1); self.buf.clear()


class Reader:
    def __init__(self, f, master):
        self.f, self.n, self.buf, self.done = f, 0, b"", False; self.head = f.read(HEAD); self.c = cipher(master, self.head); self.next = f.read(CHUNK + TAG); self.fill()

    def fill(self):
        if ANDROID:
            InvalidTag = ValueError
        else:
            from cryptography.exceptions import InvalidTag
        cur, self.next = self.next, self.f.read(CHUNK + TAG); self.done = not self.next
        try:
            self.buf += self.c.decrypt(self.n.to_bytes(11, "big") + bytes([self.done]), cur, self.head)
        except (InvalidTag, ValueError):
            raise CryptError("Das Passwort stimmt nicht, oder die Datei ist beschädigt." if not self.n else "Die Sicherung ist beschädigt oder unvollständig.") from None
        self.n += 1

    def read(self, n=-1):
        while not self.done and (n < 0 or len(self.buf) < n):
            self.fill()
        n = len(self.buf) if n < 0 else n; out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def drain(self):
        while self.read(CHUNK):
            pass


def salt_of(path):
    """Salz einer verschlüsselten Sicherung; None bei unverschlüsselten Dateien"""
    with open(path, "rb") as f:
        h = f.read(HEAD)
    return h[len(MAGIC):len(MAGIC) + 16] if h.startswith(MAGIC) and len(h) == HEAD else None


def fits(path, master):
    """Öffnet dieser Schlüssel die Datei? Prüft nur den ersten Block."""
    if master[:16] != salt_of(path):
        return False
    with open(path, "rb") as f:
        try:
            Reader(f, master); return True
        except CryptError:
            return False


# --- Schlüssel im System-Schlüsselbund ------------------------------------
def slot(store):
    return "backup-" + hashlib.sha256(str(store.dir.resolve()).encode()).hexdigest()[:10]


def key(store):
    """None = Verschlüsselung aus; Fehler, wenn sie an ist, der Schlüssel hier aber fehlt. Nie stillschweigend im Klartext sichern."""
    if not store.get("backup_crypt"):
        return None
    try:
        k = base64.b64decode(net.secret_get(slot(store)) or "")
    except ValueError:
        k = b""
    if len(k) != 48:
        raise CryptError("Sicherungen sind mit Passwort eingerichtet, der Schlüssel fehlt aber im Schlüsselbund dieses Rechners. Lege das Passwort unter Einstellungen > Daten neu fest.")
    return k


def enable(store, master):
    """True, wenn der Schlüssel dauerhaft im Schlüsselbund liegt"""
    ok = net.secret_set(slot(store), base64.b64encode(master).decode()); store.set("backup_crypt", True); store.set("auto_backup_info", ""); store.set("auto_backup_try", 0); return ok


def disable(store):
    store.set("backup_crypt", False); store.set("backup_drop_plain", False); store.set("auto_backup_info", ""); net.secret_del(slot(store))


def weak(p):
    return "Bitte mindestens 10 Zeichen nehmen, am besten mehrere Wörter." if len(p) < 10 else "Das Passwort ist zu einfach." if len(set(p.lower())) < 5 else ""
