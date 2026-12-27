"""S/MIME: signieren, prüfen, ver- und entschlüsseln mit Zertifikaten. Die Rechenarbeit macht „cryptography“.

Eigene geheime Schlüssel liegen im Schlüsselbund, Zertifikate in der Datenbank."""
import base64, email, hashlib, re, ssl, warnings
from datetime import datetime, timedelta, timezone
from email import message_from_bytes, policy
from . import net, pgp
from .pgp import PGPError

TYPES = ("application/pkcs7-mime", "application/x-pkcs7-mime"); SIGS = ("application/pkcs7-signature", "application/x-pkcs7-signature")
DATA, SIGNED, ENVELOPED = "1.2.840.113549.1.7.1", "1.2.840.113549.1.7.2", "1.2.840.113549.1.7.3"
HASH = {"2.16.840.1.101.3.4.2.1": "SHA256", "2.16.840.1.101.3.4.2.2": "SHA384", "2.16.840.1.101.3.4.2.3": "SHA512"}
OLD = {"1.3.14.3.2.26", "1.2.840.113549.2.5"}  # SHA-1 und MD5 lassen sich fälschen


class SmimeError(PGPError):
    pass


def available():
    try:
        import cryptography  # noqa: F401
        return True
    except ImportError:
        return False


# --- Datenbank ------------------------------------------------------------
def migrate(store):
    store.db.execute("CREATE TABLE IF NOT EXISTS certs(id INTEGER PRIMARY KEY, email TEXT, name TEXT, der TEXT, fp TEXT, own INT DEFAULT 0, trusted INT DEFAULT 0, until TEXT DEFAULT '', issuer TEXT DEFAULT '', extra TEXT DEFAULT '', UNIQUE(fp,email))")


def load(der):
    from cryptography import x509
    with warnings.catch_warnings():
        warnings.simplefilter("ignore"); return x509.load_der_x509_certificate(der)


def b64(cert):
    from cryptography.hazmat.primitives.serialization import Encoding
    return base64.b64encode(cert.public_bytes(Encoding.DER)).decode()


def x_pem(cert):
    """Zertifikat zum Weitergeben"""
    from cryptography.hazmat.primitives.serialization import Encoding
    return cert.public_bytes(Encoding.PEM)


def fingerprint(cert):
    return hashlib.sha256(base64.b64decode(b64(cert))).hexdigest()


def emails(cert):
    """Adressen, für die das Zertifikat ausgestellt ist"""
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    out = []
    try:
        out += cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.RFC822Name)
    except (x509.ExtensionNotFound, ValueError):
        pass
    try:
        out += [str(a.value) for a in cert.subject.get_attributes_for_oid(NameOID.EMAIL_ADDRESS)]
    except ValueError:
        pass
    return list(dict.fromkeys(e.strip().lower() for e in out if "@" in e))


def common(name):
    from cryptography.x509.oid import NameOID
    for o in (NameOID.COMMON_NAME, NameOID.ORGANIZATION_NAME, NameOID.EMAIL_ADDRESS):
        if a := name.get_attributes_for_oid(o):
            return str(a[0].value)
    return "ohne Namen"


def usage(cert, *kinds):
    """Darf das Zertifikat dafür benutzt werden? Ohne Angabe: ja"""
    from cryptography import x509
    try:
        u = cert.extensions.get_extension_for_class(x509.KeyUsage).value; return any(getattr(u, k) for k in kinds)
    except x509.ExtensionNotFound:
        return True
    except ValueError:
        return False


def for_mail(cert):
    from cryptography import x509
    from cryptography.x509.oid import ExtendedKeyUsageOID as E
    try:
        u = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value; return E.EMAIL_PROTECTION in u or E.ANY_EXTENDED_KEY_USAGE in u
    except x509.ExtensionNotFound:
        return True
    except ValueError:
        return False


def is_ca(cert):
    from cryptography import x509
    try:
        return cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    except (x509.ExtensionNotFound, ValueError):
        return False


def valid_now(cert):
    n = datetime.now(timezone.utc); return cert.not_valid_before_utc <= n <= cert.not_valid_after_utc


def keep(store, cert, own=0, trusted=0, extra=()):
    """Zertifikat merken; einmal gegebenes Vertrauen bleibt."""
    for e in emails(cert):
        store.run("""INSERT INTO certs(email,name,der,fp,own,trusted,until,issuer,extra) VALUES(?,?,?,?,?,?,?,?,?)
          ON CONFLICT(fp,email) DO UPDATE SET own=max(own,excluded.own),trusted=max(trusted,excluded.trusted),extra=CASE WHEN excluded.extra!='' THEN excluded.extra ELSE extra END""",
                  e, common(cert.subject), b64(cert), fingerprint(cert), int(own), int(trusted), cert.not_valid_after_utc.strftime("%Y-%m-%d"), common(cert.issuer), "\n".join(b64(x) for x in extra))


def own_cert(store, addr):
    """Eigenes, gültiges Zertifikat zum Unterschreiben: (Zeile, Zertifikat) oder None"""
    for r in store.all("SELECT * FROM certs WHERE own=1 AND email=? COLLATE NOCASE ORDER BY until DESC", addr):
        c = load(base64.b64decode(r["der"]))
        if valid_now(c) and usage(c, "digital_signature", "content_commitment"):
            return r, c


def theirs(store, addr):
    """Bestätigtes Zertifikat zum Verschlüsseln an diese Adresse"""
    from cryptography.hazmat.primitives.asymmetric import rsa
    for r in store.all("SELECT * FROM certs WHERE email=? COLLATE NOCASE AND (own=1 OR trusted=1) ORDER BY until DESC", addr):
        c = load(base64.b64decode(r["der"]))
        if valid_now(c) and usage(c, "key_encipherment") and isinstance(c.public_key(), rsa.RSAPublicKey):
            return c


def ready(store, addr):
    return bool(available() and own_cert(store, addr))


def key_of(fp):
    from cryptography.hazmat.primitives.serialization import load_der_private_key
    v = net.secret_get(f"smime-{fp}")
    if not v:
        raise SmimeError("Der geheime Schlüssel zu deinem Zertifikat fehlt im Schlüsselbund. Bitte das Zertifikat noch einmal importieren.")
    return load_der_private_key(base64.b64decode(v), None)


def import_own(store, data, password):
    """PKCS#12-Datei (.p12/.pfx) mit geheimem Schlüssel übernehmen: (Adressen, dauerhaft gespeichert)"""
    from cryptography.hazmat.primitives.asymmetric import ec, rsa
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, pkcs12
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore"); key, cert, more = pkcs12.load_key_and_certificates(data, password.encode() if password else None)
    except ValueError as e:
        raise SmimeError("Das Passwort stimmt nicht, oder die Datei ist kein Zertifikat mit Schlüssel (.p12 oder .pfx).") from e
    except Exception as e:
        raise SmimeError("Diese Datei ist mit einem veralteten Verfahren geschützt. Bitte das Zertifikat neu exportieren, mit AES-256.") from e
    if not key or not cert:
        raise SmimeError("In der Datei fehlt der geheime Schlüssel. Bitte beim Export „mit privatem Schlüssel“ wählen.")
    if not emails(cert):
        raise SmimeError("Das Zertifikat enthält keine E-Mail-Adresse und eignet sich deshalb nicht für E-Mails.")
    if not isinstance(key, (rsa.RSAPrivateKey, ec.EllipticCurvePrivateKey)):
        raise SmimeError("Diese Schlüsselart wird nicht unterstützt.")
    ok = net.secret_set(f"smime-{fingerprint(cert)}", base64.b64encode(key.private_bytes(Encoding.DER, PrivateFormat.PKCS8, NoEncryption())).decode()); keep(store, cert, 1, 1, more); return emails(cert), ok


def import_other(store, data):
    """Zertifikat einer anderen Person (.cer, .crt, .pem). Wer es selbst importiert, vertraut ihm."""
    from cryptography import x509
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore"); c = x509.load_pem_x509_certificate(data) if b"-----BEGIN" in data else x509.load_der_x509_certificate(data)
    except ValueError as e:
        raise SmimeError("Das ist keine Zertifikatsdatei (.cer, .crt oder .pem).") from e
    if not emails(c) or is_ca(c):
        raise SmimeError("Das Zertifikat gehört zu keiner E-Mail-Adresse.")
    keep(store, c, 0, 1); return emails(c)


def remove(store, id_):
    r = store.one("SELECT * FROM certs WHERE id=?", id_)
    if r:
        store.run("DELETE FROM certs WHERE id=?", id_); store.one("SELECT 1 FROM certs WHERE fp=? AND own=1", r["fp"]) or r["own"] and net.secret_del(f"smime-{r['fp']}")


# --- ASN.1 lesen (auch mit offener Länge, wie Thunderbird sie schreibt) ---
class Node:
    __slots__ = ("tag", "body", "raw", "kids")

    def __init__(self, tag, body, raw, kids):
        self.tag, self.body, self.raw, self.kids = tag, body, raw, kids

    def octets(self):
        """Inhalt eines OCTET STRING; zusammengesetzte Teile werden verbunden"""
        return b"".join(k.octets() for k in self.kids) if self.tag & 0x20 else self.body

    def __getitem__(self, i):
        try:
            return self.kids[i]
        except IndexError:
            raise ValueError("unvollständig") from None


def ber(d, i=0, deep=0):
    if deep > 24 or i + 2 > len(d):
        raise ValueError("ungültig")
    a, tag, n = i, d[i], d[i + 1]; i += 2
    if tag & 0x1f == 0x1f:
        raise ValueError("ungültig")
    if n == 0x80:
        if not tag & 0x20:
            raise ValueError("ungültig")
        kids = []; s = i
        while d[i:i + 2] != b"\0\0":
            k, i = ber(d, i, deep + 1); kids.append(k)
        return Node(tag, d[s:i], d[a:i + 2], kids), i + 2
    if n > 0x80:
        k = n & 0x7f
        if k > 5 or i + k > len(d):
            raise ValueError("ungültig")
        n = int.from_bytes(d[i:i + k], "big"); i += k
    e = i + n
    if e > len(d):
        raise ValueError("abgeschnitten")
    kids, s = [], i
    if tag & 0x20:
        while i < e:
            k, i = ber(d, i, deep + 1); kids.append(k)
        if i != e:
            raise ValueError("ungültig")
    return Node(tag, d[s:e], d[a:e], kids), e


def oid(n):
    if n.tag != 6 or not n.body:
        raise ValueError("ungültig")
    out, v = [], 0
    for b in n.body:
        v = v << 7 | b & 0x7f
        if not b & 0x80:
            out.append(v); v = 0
    f = min(out[0] // 40, 2); return ".".join(map(str, [f, out[0] - 40 * f] + out[1:]))


def content(der, want):
    try:
        n, _ = ber(der)
        if oid(n[0]) != want:
            raise ValueError("anderer Inhalt")
        return n[1][0]
    except (ValueError, RecursionError) as e:
        raise SmimeError("Die S/MIME-Daten sind beschädigt.") from e


def kind_of(der):
    try:
        return oid(ber(der)[0][0])
    except (ValueError, RecursionError):
        return ""


# --- Prüfen ---------------------------------------------------------------
def roots():
    from cryptography import x509
    out = []
    for d in ssl.create_default_context().get_ca_certs(binary_form=True):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore"); out.append(x509.load_der_x509_certificate(d))
        except ValueError:
            pass
    return out


def chain(cert, others, at=None, anchors=None):
    """Führt eine lückenlose Kette zu einem Aussteller, dem das System vertraut?"""
    now = at or datetime.now(timezone.utc); anchors = roots() if anchors is None else anchors; known = {fingerprint(c) for c in anchors}; todo, seen = [(cert, 0)], set()
    pool = [c for c in others if is_ca(c)]
    while todo:
        c, depth = todo.pop(); f = fingerprint(c)
        if f in seen or depth > 6 or not c.not_valid_before_utc <= now <= c.not_valid_after_utc:
            continue
        seen.add(f)
        if f in known and (depth == 0 or is_ca(c)):
            return True
        for up in anchors + pool:
            if up.subject != c.issuer or not is_ca(up) and fingerprint(up) not in known or not usage(up, "key_cert_sign") or not up.not_valid_before_utc <= now <= up.not_valid_after_utc or not depth_ok(up, depth) or up in pool and not for_mail(up):
                continue
            if c.signature_hash_algorithm is not None and c.signature_hash_algorithm.name in ("sha1", "md5"):
                continue
            try:
                c.verify_directly_issued_by(up)
            except Exception:
                continue
            todo.append((up, depth + 1))
    return False


def depth_ok(up, below):
    from cryptography import x509
    try:
        n = up.extensions.get_extension_for_class(x509.BasicConstraints).value.path_length; return n is None or below <= n
    except (x509.ExtensionNotFound, ValueError):
        return True


def check(der, data=None):
    """Rechnerische Prüfung: (Zertifikat, alle Zertifikate, Inhalt). Fehler: SmimeError; ValueError bei falscher Unterschrift."""
    from cryptography import x509
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa
    sd = content(der, SIGNED)
    try:
        enc = sd[2]; what = oid(enc[0]); inner = enc[1][0].octets() if len(enc.kids) > 1 else None; certs = []
        rest = sd.kids[3:]
        for n in rest:
            if n.tag == 0xA0:
                for c in n.kids:
                    try:
                        certs.append(load(c.raw))
                    except ValueError:
                        pass
        infos = rest[-1].kids
        if not infos or rest[-1].tag != 0x31:
            raise SmimeError("Es ist keine Unterschrift enthalten.")
        if data is not None and inner is not None:
            raise SmimeError("Der Aufbau der Signatur ist widersprüchlich.")
        data = inner if data is None else data
        if data is None:
            raise SmimeError("Der unterschriebene Inhalt fehlt.")
        si = infos[0]; sid, dig, j = si[1], oid(si[2][0]), 3; attrs = None
        if si[j].tag == 0xA0:
            attrs = si[j]; j += 1
        alg, sig = si[j], si[j + 1].octets(); algo = oid(alg[0])
        cert = None
        for c in certs:
            if sid.tag == 0x30:
                hit = int.from_bytes(sid[1].body, "big", signed=True) == c.serial_number and sid[0].raw == c.issuer.public_bytes()
            else:
                try:
                    hit = c.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value.digest == sid.body
                except (x509.ExtensionNotFound, ValueError):
                    hit = False
            if hit:
                cert = c; break
        if cert is None:
            raise SmimeError("Das Zertifikat zur Unterschrift liegt nicht bei.")
        if dig in OLD:
            raise SmimeError("Die Signatur benutzt ein veraltetes, unsicheres Verfahren.")
        if dig not in HASH:
            raise SmimeError("Das Verfahren der Signatur ist nicht bekannt.")
        h = getattr(hashes, HASH[dig])()

        def digest(b):
            x = hashes.Hash(h); x.update(b); return x.finalize()
        if attrs:
            got = {oid(a[0]): a[1][0] for a in attrs.kids}
            if len(got) != len(attrs.kids) or "1.2.840.113549.1.9.4" not in got or oid(got["1.2.840.113549.1.9.3"]) != what:
                raise SmimeError("Der Aufbau der Signatur ist widersprüchlich.")
            if got["1.2.840.113549.1.9.4"].octets() != digest(data):
                raise ValueError("Inhalt verändert")
            body = b"\x31" + attrs.raw[1:]
        else:
            if what != DATA:
                raise SmimeError("Der Aufbau der Signatur ist widersprüchlich.")
            body = data
    except SmimeError:
        raise
    except (ValueError, KeyError, RecursionError) as e:
        if str(e) == "Inhalt verändert":
            raise
        raise SmimeError("Die Signatur ist beschädigt.") from e
    k = cert.public_key()
    try:
        if isinstance(k, rsa.RSAPublicKey):
            if algo == "1.2.840.113549.1.1.10":
                k.verify(sig, body, padding.PSS(padding.MGF1(h), padding.PSS.AUTO), h)
            elif algo.startswith("1.2.840.113549.1.1."):
                k.verify(sig, body, padding.PKCS1v15(), h)
            else:
                raise SmimeError("Das Verfahren der Signatur ist nicht bekannt.")
        elif isinstance(k, ec.EllipticCurvePublicKey):
            k.verify(sig, body, ec.ECDSA(h))
        elif isinstance(k, ed25519.Ed25519PublicKey):
            k.verify(sig, body)
        else:
            raise SmimeError("Das Verfahren der Signatur ist nicht bekannt.")
    except InvalidSignature:
        raise ValueError("Unterschrift falsch") from None
    return cert, certs, data


def verdict(store, der, sender, data=None, anchors=None):
    """(Stufe, Text, Kennung zum Bestätigen oder None, Inhalt). Merkt sich geprüfte Zertifikate zum Verschlüsseln."""
    try:
        cert, certs, data = check(der, data)
    except SmimeError as e:
        return "unklar", str(e), None, None
    except ValueError:
        return "schlecht", "Signatur ungültig: Die Nachricht wurde verändert.", None, None
    who = common(cert.subject); fits = bool(sender) and sender.lower() in emails(cert); fp = fingerprint(cert); mine = store and store.one("SELECT 1 FROM certs WHERE fp=? AND trusted=1", fp)
    if not fits:
        return "unklar", f"Signiert von {who}, aber das Zertifikat gehört nicht zur Absenderadresse.", None, data
    if not usage(cert, "digital_signature", "content_commitment") or not for_mail(cert) or is_ca(cert):
        return "unklar", f"Signiert von {who}, aber das Zertifikat ist nicht für E-Mails gedacht.", None, data
    if not valid_now(cert):
        return "unklar", f"Signiert von {who}. Das Zertifikat ist abgelaufen oder noch nicht gültig ({cert.not_valid_before_utc:%d.%m.%Y} bis {cert.not_valid_after_utc:%d.%m.%Y}).", None, data
    ok = mine or chain(cert, certs, anchors=anchors)
    if store:
        for c in [cert] + [c for c in certs if c is not cert and sender.lower() in emails(c) and not is_ca(c)]:  # Outlook legt oft ein zweites Zertifikat zum Verschlüsseln bei
            keep(store, c, 0, ok and (c is cert or chain(c, certs, anchors=anchors)))
    if ok:
        return "gut", f"Signatur gültig: {who}, bestätigt von {common(cert.issuer)}" if not mine else f"Signatur gültig: {who}", None, data
    return "unklar", f"Unverändert und signiert von {who}. Den Aussteller „{common(cert.issuer)}“ kennt dein System aber nicht.", fp, data


def trust(store, fp):
    store.run("UPDATE certs SET trusted=1 WHERE fp=?", fp)


# --- Nachrichten ----------------------------------------------------------
def kind(m):
    """„signed“, „opaque“ (Inhalt steckt in der Signatur), „encrypted“ oder None für eine gelesene Nachricht"""
    ct = m.get_content_type()
    if ct in TYPES or ct == "application/octet-stream" and str(m.get_filename() or "").lower().endswith(".p7m"):
        t = str(m.get_param("smime-type") or "").lower()
        if t in ("signed-data", "enveloped-data"):
            return "opaque" if t == "signed-data" else "encrypted"
        k = kind_of(m.get_payload(decode=True) or b""); return {SIGNED: "opaque", ENVELOPED: "encrypted"}.get(k)
    if ct == "multipart/signed":
        ps = m.get_payload()
        if isinstance(ps, list) and len(ps) > 1 and ps[1].get_content_type() in SIGS:
            return "signed"


def verify(store, raw, sender, anchors=None):
    body, sig = pgp.split_signed(raw)
    return verdict(store, sig, sender, body, anchors)[:3]


def unlock(store, der):
    """Entschlüsseln mit einem der eigenen Zertifikate"""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography import x509
    ed = content(der, ENVELOPED)
    try:
        ks = [k for k in ed.kids if k.tag != 0xA0 and k.tag != 0xA1]; rcpt = next(k for k in ks if k.tag == 0x31); eci = next(k for k in ks if k.tag == 0x30); alg = oid(eci[1][0]); iv = eci[1][1].octets(); data = eci[2].octets() if len(eci.kids) > 2 else b""
        mine = [(r, load(base64.b64decode(r["der"]))) for r in store.all("SELECT * FROM certs WHERE own=1")]; key = None; found = False
        for ri in rcpt.kids:
            if ri.tag != 0x30:
                continue
            sid = ri[1]
            for r, c in mine:
                if sid.tag == 0x30:
                    hit = int.from_bytes(sid[1].body, "big", signed=True) == c.serial_number and sid[0].raw == c.issuer.public_bytes()
                else:
                    try:
                        hit = c.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value.digest == sid.body
                    except (x509.ExtensionNotFound, ValueError):
                        hit = False
                if not hit:
                    continue
                found = True; k = key_of(r["fp"])
                if not isinstance(k, rsa.RSAPrivateKey):
                    continue
                ka = oid(ri[2][0]); pad = [padding.PKCS1v15()]
                if ka == "1.2.840.113549.1.1.7":
                    pad = [padding.OAEP(padding.MGF1(h()), h(), None) for h in (hashes.SHA256, hashes.SHA1, hashes.SHA512)]
                for p in pad:
                    try:
                        key = k.decrypt(ri[3].octets(), p); break
                    except ValueError:
                        pass
            if key:
                break
    except (ValueError, StopIteration, RecursionError) as e:
        raise SmimeError("Die verschlüsselten Daten sind beschädigt.") from e
    if not found:
        raise SmimeError("Diese Nachricht ist mit S/MIME verschlüsselt, aber für keines deiner Zertifikate. Dein Zertifikat importierst du unter Einstellungen > Verschlüsselung.")
    try:
        size = {"2.16.840.1.101.3.4.1.2": 16, "2.16.840.1.101.3.4.1.22": 24, "2.16.840.1.101.3.4.1.42": 32}.get(alg)
        if size and key and len(key) == size:
            a = algorithms.AES(key)
        elif alg == "1.2.840.113549.3.7" and key and len(key) == 24:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                from cryptography.hazmat.decrepit.ciphers.algorithms import TripleDES
                a = TripleDES(key)
        elif size or alg == "1.2.840.113549.3.7":
            raise ValueError
        else:
            raise SmimeError("Dieses Verschlüsselungsverfahren unterstützt Zugpost nicht.")
        d = Cipher(a, modes.CBC(iv)).decryptor(); out = d.update(data) + d.finalize(); n = out[-1] if out else 0
        if not 0 < n <= a.block_size // 8 or out[-n:] != bytes([n]) * n:
            raise ValueError
        return out[:-n]
    except (ValueError, ImportError) as e:
        raise SmimeError("Die Nachricht lässt sich nicht entschlüsseln.") from e


def open_mail(store, raw, sender, anchors=None):
    """Alle Hüllen öffnen: {raw, encrypted, verdict, fp}"""
    out = dict(raw=raw, encrypted=False, verdict=None, fp=None)
    for _ in range(4):
        m = message_from_bytes(out["raw"], policy=policy.compat32); k = kind(m)
        if k == "encrypted":
            out.update(raw=unlock(store, m.get_payload(decode=True) or b""), encrypted=True, verdict=None, fp=None)
        elif k == "opaque":
            a, t, fp, inner = verdict(store, m.get_payload(decode=True) or b"", sender, None, anchors); out.update(verdict=(a, t), fp=fp)
            if inner is None:
                try:  # trotz ungültiger Unterschrift lesbar machen
                    inner = content(m.get_payload(decode=True) or b"", SIGNED)[2][1][0].octets()
                except (ValueError, PGPError):
                    raise SmimeError(t) from None
            out["raw"] = inner
        elif k == "signed":
            a, t, fp = verify(store, out["raw"], sender, anchors); out.update(verdict=(a, t), fp=fp); break
        else:
            break
    return out


def sign(store, msg, addr):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.serialization import pkcs7
    x = own_cert(store, addr)
    if not x:
        raise SmimeError(f"Für {addr} ist kein gültiges Zertifikat hinterlegt (Einstellungen > Verschlüsselung).")
    r, cert = x; heads, part = pgp.inner(msg)
    if not part.endswith(b"\r\n"):
        part += b"\r\n"
    b = pkcs7.PKCS7SignatureBuilder().set_data(part).add_signer(cert, key_of(r["fp"]), hashes.SHA256())
    for e in filter(None, r["extra"].split("\n")):
        b = b.add_certificate(load(base64.b64decode(e)))
    der = b.sign(serialization.Encoding.DER, [pkcs7.PKCS7Options.Binary, pkcs7.PKCS7Options.DetachedSignature])
    return pgp.wrap_signed(heads, part, "application/pkcs7-signature", "sha-256", 'Content-Type: application/pkcs7-signature; name="smime.p7s"\r\nContent-Transfer-Encoding: base64\r\nContent-Disposition: attachment; filename="smime.p7s"', base64.encodebytes(der))


def encrypt(store, msg, rcpts, addr, do_sign):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.ciphers import algorithms
    from cryptography.hazmat.primitives.serialization import pkcs7
    certs, miss = [], []
    for a in dict.fromkeys(x.lower() for x in rcpts):
        c = theirs(store, a); certs.append(c) if c else miss.append(a)
    if miss:
        raise SmimeError("Für diese Empfänger fehlt ein bestätigtes Zertifikat: " + ", ".join(miss) + ".\n\nLass dir von ihnen eine signierte E-Mail schicken, dann merkt sich Zugpost das Zertifikat.")
    me = theirs(store, addr)
    if not me:
        raise SmimeError(f"Dein Zertifikat für {addr} eignet sich nicht zum Verschlüsseln. Du könntest deine eigene Nachricht später nicht mehr lesen.")
    heads, part = pgp.inner(msg)
    if do_sign:
        part = pgp.inner_raw(sign(store, msg, addr))
    b = pkcs7.PKCS7EnvelopeBuilder().set_data(part).set_content_encryption_algorithm(algorithms.AES256)
    seen = set()
    for c in certs + [me]:
        if (f := fingerprint(c)) not in seen:
            seen.add(f); b = b.add_recipient(c)
    der = b.encrypt(serialization.Encoding.DER, [pkcs7.PKCS7Options.Binary])
    top = email.message.Message()
    for k, v in heads:
        top[k] = v
    top["MIME-Version"] = "1.0"; top["Content-Type"] = 'application/pkcs7-mime; smime-type=enveloped-data; name="smime.p7m"'; top["Content-Transfer-Encoding"] = "base64"; top["Content-Disposition"] = 'attachment; filename="smime.p7m"'
    top.set_payload(base64.encodebytes(der).decode()); return re.sub(rb"\r?\n", b"\r\n", top.as_bytes(policy=policy.compat32.clone(max_line_length=None)))


def expiring(store, days=30):
    """Eigene Zertifikate, die bald ablaufen"""
    return store.all("SELECT * FROM certs WHERE own=1 AND until<=? AND until>=?", (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%d"), datetime.now().strftime("%Y-%m-%d"))
