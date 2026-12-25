"""Ersetzt auf dem Handy das Paket keyring: Passwörter liegen verschlüsselt im Android-Schlüsselspeicher."""
from java import jarray, jboolean, jbyte, jclass

Secrets = jclass("de.zugpost.app.Secrets")


def get_password(service, name):
    return Secrets.get(name)


def set_password(service, name, value):
    Secrets.set(name, value)


def delete_password(service, name):
    Secrets.remove(name)


class Gcm:
    """AES-256-GCM über Android, mit derselben Schnittstelle wie AESGCM aus cryptography"""
    def __init__(self, key):
        self.k = key

    def run(self, enc, nonce, data, aad):
        r = Secrets.gcm(enc, self.k, nonce, data, aad)
        if r is None:
            raise ValueError("Prüfsumme falsch")
        return bytes(r)

    def encrypt(self, nonce, data, aad):
        return self.run(True, nonce, data, aad)

    def decrypt(self, nonce, data, aad):
        return self.run(False, nonce, data, aad)
