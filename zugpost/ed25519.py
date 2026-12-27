"""Ed25519-Signaturen prüfen (RFC 8032), nur zum Prüfen und nur mit öffentlichen Daten. Für Android, wo „cryptography“ fehlt."""
import hashlib

P = 2 ** 255 - 19; L = 2 ** 252 + 27742317777372353535851937790883648493; D = -121665 * pow(121666, P - 2, P) % P; I = pow(2, (P - 1) // 4, P)


def _x(y, sign):
    if y >= P:
        return None
    x2 = (y * y - 1) * pow(D * y * y + 1, P - 2, P) % P
    if not x2:
        return None if sign else 0
    x = pow(x2, (P + 3) // 8, P)
    if (x * x - x2) % P:
        x = x * I % P
    if (x * x - x2) % P:
        return None
    return P - x if x & 1 != sign else x


def _add(a, b):
    A, B = (a[1] - a[0]) * (b[1] - b[0]) % P, (a[1] + a[0]) * (b[1] + b[0]) % P; C, E = 2 * a[3] * b[3] * D % P, 2 * a[2] * b[2] % P; e, f, g, h = B - A, E - C, E + C, B + A
    return e * f % P, g * h % P, f * g % P, e * h % P


def _mul(s, p):
    q = (0, 1, 1, 0)
    while s:
        if s & 1:
            q = _add(q, p)
        p = _add(p, p); s >>= 1
    return q


def _point(b):
    y = int.from_bytes(b, "little"); sign = y >> 255; y &= (1 << 255) - 1; x = _x(y, sign); return None if x is None else (x, y, 1, x * y % P)


_G = _point((4 * pow(5, P - 2, P) % P).to_bytes(32, "little"))


def verify(key, sig, msg):
    """True nur bei gültiger Unterschrift"""
    if len(key) != 32 or len(sig) != 64:
        return False
    a, r, s = _point(key), _point(sig[:32]), int.from_bytes(sig[32:], "little")
    if a is None or r is None or s >= L:
        return False
    h = int.from_bytes(hashlib.sha512(sig[:32] + key + msg).digest(), "little") % L; x, y = _mul(s, _G), _add(r, _mul(h, a)); return (x[0] * y[2] - y[0] * x[2]) % P == 0 and (x[1] * y[2] - y[1] * x[2]) % P == 0
