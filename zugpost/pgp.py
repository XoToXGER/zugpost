"""PGP/MIME über das installierte GnuPG. Passphrasen fragt gpg-agent selbst ab."""
import re, secrets, shutil, subprocess
from .plat import QUIET
from email import message_from_bytes, policy
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart


class PGPError(Exception):
    pass


def available():
    return shutil.which("gpg") is not None


def gpg(args, data):
    p = subprocess.run(["gpg", "--batch", "--no-tty", "--status-fd", "2", *args], input=data, capture_output=True, timeout=180, **QUIET)
    return p.returncode, p.stdout, p.stderr.decode("utf-8", "replace")


def has_keys(addrs):
    """Liegt für alle Adressen ein öffentlicher Schlüssel vor?"""
    return all(gpg(["--list-keys", f"<{a}>"], b"")[0] == 0 for a in addrs)


def inner(msg):
    """Trennt Inhaltsteil und Kopfzeilen."""
    raw = msg.as_bytes(policy=policy.SMTP)
    full = message_from_bytes(raw, policy=policy.compat32)
    heads = [(k, v) for k, v in full.items() if not k.lower().startswith("content-") and k.lower() != "mime-version"]
    for k in {k for k, _ in heads} | {"MIME-Version"}:
        del full[k]
    part = re.sub(rb"\r?\n", b"\r\n", full.as_bytes(policy=policy.compat32.clone(max_line_length=None)))
    return heads, part


def finish(heads, top):
    for k, v in heads:
        top[k] = v
    return re.sub(rb"\r?\n", b"\r\n", top.as_bytes(policy=policy.compat32.clone(max_line_length=None)))


def sign(msg, key):
    heads, part = inner(msg)
    if not part.endswith(b"\r\n"):
        part += b"\r\n"
    rc, sig, err = gpg(["--armor", "--digest-algo", "SHA256", "--local-user", key, "--detach-sign"], part)
    if rc:
        raise PGPError(reason(err, "Signieren fehlgeschlagen"))
    return wrap_signed(heads, part, "application/pgp-signature", "pgp-sha256", 'Content-Type: application/pgp-signature; name="signature.asc"', sig)


def wrap_signed(heads, part, protocol, micalg, sighead, sig):
    """multipart/signed zusammensetzen, ohne den unterschriebenen Teil noch einmal anzufassen"""
    top = MIMEMultipart("signed", protocol=protocol, micalg=micalg)
    b = "=_zp" + secrets.token_hex(16)
    top.set_boundary(b)
    for k, v in heads:
        top[k] = v
    head = "".join(f"{k}: {v}\r\n" for k, v in top.items()).encode("utf-8", "surrogateescape")
    head = re.sub(rb"(?<!\r)\n", b"\r\n", head)
    return (head + b"\r\n--" + b.encode() + b"\r\n" + part + b"\r\n--" + b.encode() + b"\r\n" + sighead.encode() + b"\r\n\r\n" + re.sub(rb"\r?\n", b"\r\n", sig) + b"\r\n--" + b.encode() + b"--\r\n")


def inner_raw(raw):
    """Fertige Nachricht auf ihren Inhalt mit Content-Kopfzeilen kürzen, Rest unverändert"""
    head, _, body = raw.partition(b"\r\n\r\n"); hs = re.split(rb"\r\n(?![ \t])", head)
    return b"\r\n".join(h for h in hs if h.lower().startswith(b"content-")) + b"\r\n\r\n" + body


def split_signed(raw):
    """(unterschriebener Teil, Unterschrift). Genau diese zwei Teile sind erlaubt: Ein dritter würde angezeigt, ohne geprüft zu sein."""
    b = message_from_bytes(raw, policy=policy.compat32).get_boundary()
    if not b:
        raise PGPError("Signatur nicht lesbar.")
    raw = re.sub(rb"\r?\n", b"\r\n", raw); head, _, body = raw.partition(b"\r\n\r\n")
    ps = re.split(rb"(?:\A|\r\n)--" + re.escape(b.encode()) + rb"(--)?[ \t]*(?=\r\n|\Z)", b"\r\n" + body)
    if len(ps) != 7 or ps[1] or ps[3] or not ps[5]:
        raise PGPError("Achtung: Die Nachricht enthält Teile, die nicht zur Signatur gehören, oder ist unvollständig. Verlass dich nicht auf den Absender.")
    return ps[2][2:], message_from_bytes(ps[4][2:]).get_payload(decode=True) or b""


def encrypt(msg, rcpts, key, do_sign):
    heads, part = inner(msg)
    args = ["--armor", "--trust-model", "pgp"]
    for r in dict.fromkeys(rcpts + [key]):
        args += ["--recipient", f"<{r}>" if "@" in r else r]
    if do_sign:
        args += ["--local-user", key, "--sign"]
    rc, out, err = gpg(args + ["--encrypt"], part)
    if rc:
        raise PGPError(reason(err, "Verschlüsseln fehlgeschlagen"))
    top = MIMEMultipart("encrypted", protocol="application/pgp-encrypted")
    top.attach(MIMEApplication(b"", "pgp-encrypted", lambda m: m.set_payload("Version: 1\n")))
    e = MIMEApplication(b"", "octet-stream", lambda m: m.set_payload(out.decode()), name="encrypted.asc")
    e["Content-Disposition"] = 'inline; filename="encrypted.asc"'
    top.attach(e)
    return finish(heads, top)


def reason(err, default):
    if "INV_RECP" in err or "No public key" in err:
        who = re.findall(r"INV_RECP \d+ (.+)", err)
        return "Für diese Empfänger fehlt ein vertrauenswürdiger öffentlicher Schlüssel: " + ", ".join(who or ["?"])
    if "NO_SECKEY" in err or "No secret key" in err:
        return "Der passende geheime Schlüssel ist nicht vorhanden."
    return default + ": " + (re.sub(r"\[GNUPG:\].*\n?", "", err).strip().splitlines() or ["unbekannter Fehler"])[-1]


def verdict(err, sender):
    """(stufe, text) – 'gut' nur bei gültiger Signatur eines vertrauten Schlüssels, der zum Absender gehört."""
    good = re.search(r"GOODSIG \w+ (.+)", err)
    if "BADSIG" in err:
        return "schlecht", "Signatur ungültig: Die Nachricht wurde verändert."
    if good and "VALIDSIG" in err:
        fits = sender and sender.lower() in [x.lower() for x in re.findall(r"<([^>]+)>", good[1])]
        trusted = "TRUST_FULLY" in err or "TRUST_ULTIMATE" in err
        if fits and trusted:
            return "gut", f"Signatur gültig: {good[1]}"
        why = "gehört nicht zur Absenderadresse" if not fits else "ist noch nicht als vertrauenswürdig bestätigt"
        return "unklar", f"Signiert von {good[1]}, aber der Schlüssel {why}."
    if "NO_PUBKEY" in err:
        return "unklar", "Signiert, aber der öffentliche Schlüssel fehlt."
    return None


def verify(raw, sender):
    import os, tempfile
    try:
        body, sig = split_signed(raw)
    except PGPError as e:
        return "schlecht", str(e)
    if b"PGP SIGNATURE" not in sig:
        return "unklar", "Diese Art von Signatur ist nicht bekannt."
    fd, p = tempfile.mkstemp()
    try:
        os.write(fd, sig); os.close(fd)
        rc, _, err = gpg(["--verify", p, "-"], body)
    finally:
        os.unlink(p)
    return verdict(err, sender) or ("unklar", "Signatur konnte nicht geprüft werden.")


def decrypt(raw, sender):
    """-> (entschlüsselter MIME-Teil oder Klartext, ist_mime, signatururteil)"""
    m = message_from_bytes(raw, policy=policy.compat32)
    data, mime = None, False
    if m.get_content_type() == "multipart/encrypted":
        ps = m.get_payload()
        data, mime = (ps[1].get_payload(decode=True) if isinstance(ps, list) and len(ps) > 1 else None), True
    else:
        for p in m.walk():
            if p.get_content_type() == "text/plain":
                g = re.search(rb"-----BEGIN PGP MESSAGE-----.*?-----END PGP MESSAGE-----", p.get_payload(decode=True) or b"", re.S)
                if g:
                    data = g[0]
                    break
    if not data:
        raise PGPError("Kein verschlüsselter Inhalt gefunden.")
    rc, out, err = gpg(["--decrypt"], data)
    if "DECRYPTION_OKAY" not in err:
        raise PGPError(reason(err, "Entschlüsseln fehlgeschlagen"))
    return out, mime, verdict(err, sender)
