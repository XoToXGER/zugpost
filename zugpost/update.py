"""Neue Versionen suchen, laden, prüfen und installieren. Quelle ist nur die eigene Ablage auf GitHub."""
import base64, hashlib, json, os, platform, re, shutil, subprocess, sys, urllib.error, urllib.parse, urllib.request
from pathlib import Path
from . import VERSION, net, plat

REPO = "XoToXGER/zugpost-updates"; API = f"https://api.github.com/repos/{REPO}/releases/latest"; PAGE = f"https://github.com/{REPO}/releases/latest"; FILES = f"https://github.com/{REPO}/releases/download/"; LIMIT = 600_000_000
KEY = "qu3GaKKFQfjxQyQF5ogrRcJ4e5HVPbhe+q41u9w65HY="  # öffentlicher Teil des Update-Schlüssels (Ed25519); der geheime liegt nur beim Herausgeber
SIGN, MARK = "-Signatur.json", b"zugpost-update-1\n"


class Problem(Exception):
    """Verständliche Meldung für das Fenster"""


class _Https(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlparse(newurl).scheme != "https" and urllib.parse.urlparse(API).scheme == "https":
            raise Problem("Die Umleitung führt zu einer ungesicherten Adresse.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, timeout=20):
    return urllib.request.build_opener(_Https).open(urllib.request.Request(url, headers={"User-Agent": "Zugpost", "Accept": "application/octet-stream" if url.startswith(FILES) else "application/vnd.github+json"}), timeout=timeout)


def number(v):
    m = re.fullmatch(r"v?(\d+)\.(\d+)(?:\.(\d+))?", (v or "").strip()); return tuple(int(x or 0) for x in m.groups()) if m else ()


def news(text, since=None):
    """Aus der Änderungsliste nur die Abschnitte, die neuer als „since“ sind; ohne Abschnitte der ganze Text"""
    ps = re.split(r"(?m)^(?=## \d+\.\d+)", text or ""); ps = [(number(m[1]), p.strip()) for p in ps if (m := re.match(r"## (\d+\.\d+(?:\.\d+)?)", p))]
    return "\n\n".join(p for v, p in ps if v > number(since or VERSION)) if ps else (text or "").strip()


def packaged():
    """Lässt sich diese Installation selbst aktualisieren?"""
    if plat.WIN or plat.MAC:
        return bool(getattr(sys, "frozen", False))
    return str(Path(__file__).resolve()).startswith("/usr/share/zugpost/") and bool(shutil.which("pacman"))


def suffix():
    if plat.ANDROID:
        return "-Android.apk"
    if plat.WIN:
        return "-Windows.exe"
    if plat.MAC:
        return "-macOS-AppleSilicon.dmg" if platform.machine() == "arm64" else None
    return "-any.pkg.tar.zst"


def signed(blob, version):
    """Verzeichnis der Dateien aus der Signaturdatei, wenn sie vom Herausgeber stammt und zu genau dieser Version gehört"""
    from . import ed25519
    try:
        j = json.loads(blob); t = j["inhalt"].encode()
        if not ed25519.verify(base64.b64decode(KEY), base64.b64decode(j["signatur"]), MARK + t):
            raise ValueError
        m = json.loads(t)
        if number(m["version"]) != version or not isinstance(m["dateien"], dict):
            raise ValueError
        return m["dateien"]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Problem("Dieses Update trägt keine gültige Signatur des Herausgebers. Es wird nicht installiert.") from None


def signature(assets, version):
    a = next((a for a in assets if str(a.get("name", "")).endswith(SIGN) and str(a.get("browser_download_url", "")).startswith(FILES)), None)
    if not a:
        raise Problem("Bei diesem Update fehlt die Signatur des Herausgebers. Es wird nicht installiert.")
    try:
        with fetch(a["browser_download_url"]) as f:
            return signed(f.read(100_000), version)
    except OSError as e:
        raise Problem("Die Signatur des Updates lässt sich nicht laden. Versuch es später noch einmal.") from e


def check():
    """None, wenn alles aktuell ist, sonst {version, notes, name, url, size, sha}"""
    try:
        with fetch(API) as f:
            j = json.loads(f.read(2_000_000))
    except urllib.error.HTTPError as e:
        raise Problem("Es ist noch keine Version veröffentlicht." if e.code == 404 else "GitHub nimmt gerade keine weiteren Anfragen an. Versuch es in einer Stunde noch einmal." if e.code in (403, 429) else f"GitHub meldet einen Fehler ({e.code}).") from e
    except (OSError, ValueError) as e:
        raise Problem("GitHub ist nicht erreichbar. " + net.friendly(getattr(e, "reason", e) if isinstance(getattr(e, "reason", None), Exception) else e)) from e
    v = number(j.get("tag_name"))
    if not v or v <= number(VERSION):
        return None
    end = suffix(); a = next((a for a in j.get("assets") or [] if end and re.fullmatch(r"[\w.-]+", a.get("name", "")) and a["name"].endswith(end)), None); out = dict(version=".".join(map(str, v)), notes=str(j.get("body") or "")[:20000], name=None)
    if plat.ANDROID:  # die App wird nicht zu jeder PC-Version neu gebaut: Es zählt die Nummer im Dateinamen
        n = number((re.search(r"-(\d+\.\d+\.\d+)-Android\.apk$", a["name"]) or [0, ""])[1]) if a else ()
        if n <= number(VERSION):
            return None
        out["version"] = ".".join(map(str, n))
    if a:
        d = re.fullmatch(r"sha256:([0-9a-f]{64})", a.get("digest") or ""); url = a.get("browser_download_url", "")
        if url.startswith(FILES) and 0 < a.get("size", 0) < LIMIT:
            f = signature(j["assets"], v).get(a["name"])
            if not isinstance(f, dict) or f.get("groesse") != a["size"] or not re.fullmatch("[0-9a-f]{64}", str(f.get("sha256"))) or d and d[1] != f["sha256"]:
                raise Problem("Die Datei passt nicht zur Signatur des Herausgebers. Sie wird nicht installiert.")
            out.update(name=a["name"], url=url, size=a["size"], sha=f["sha256"])
    return out


def folder(store):
    d = store.dir / "update"; d.mkdir(exist_ok=True); return d


def tidy(store):
    """Alte Installationsdateien entfernen"""
    shutil.rmtree(store.dir / "update", ignore_errors=True)


def download(store, u, note=lambda p: None, stop=lambda: False):
    """Datei laden und die Prüfsumme vergleichen; erst danach bekommt sie ihren richtigen Namen."""
    d = folder(store); p, t = d / u["name"], d / "laden.tmp"; h, n = hashlib.sha256(), 0
    if p.exists() and p.stat().st_size == u["size"] and hashlib.sha256(p.read_bytes()).hexdigest() == u["sha"]:
        return p
    try:
        with fetch(u["url"], 60) as f, open(t, "wb") as o:
            while b := f.read(262144):
                if stop():
                    return None  # aufgeräumt wird unten, wenn die Datei zu ist
                n += len(b); h.update(b); o.write(b); note(min(100, n * 100 // u["size"]))
                if n > u["size"]:
                    break
    except urllib.error.HTTPError as e:
        raise Problem(f"Der Download ist fehlgeschlagen ({e.code}).") from e
    except OSError as e:
        raise Problem("Der Download wurde unterbrochen. " + net.friendly(getattr(e, "reason", e) if isinstance(getattr(e, "reason", None), Exception) else e)) from e
    finally:
        if n != u["size"] or h.hexdigest() != u["sha"]:
            t.unlink(missing_ok=True)
    if not t.exists():
        raise Problem("Die geladene Datei ist unvollständig oder verändert und wurde gelöscht. Es wurde nichts installiert.")
    os.replace(t, p); return p


def install(p):
    """Installation starten. 'quit': Zugpost wird beendet, 'restart': fertig, Neustart nötig, 'open': du machst den letzten Schritt."""
    if plat.WIN:
        subprocess.Popen([str(p), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NEUSTART=1"], close_fds=True); return "quit"
    if plat.MAC:
        subprocess.run(["/usr/bin/open", str(p)], check=True, timeout=60); return "open"
    if not shutil.which("pkexec"):
        raise Problem(f"Zum Installieren fehlt das Programm „polkit“. Im Terminal geht es so:\nsudo pacman -U {p}")
    r = subprocess.run(["pkexec", "/usr/bin/pacman", "-U", "--noconfirm", str(p)], capture_output=True, text=True, env={**os.environ, "LC_ALL": "C.UTF-8"})
    if r.returncode in (126, 127):
        raise Problem("Die Installation wurde nicht freigegeben. Es wurde nichts geändert.")
    if r.returncode:
        raise Problem("pacman hat die Installation abgebrochen:\n" + (r.stderr or r.stdout).strip()[-600:])
    return "restart"


def restart():
    """Nur Linux: laufendes Zugpost beenden und das neue starten"""
    subprocess.Popen(["/bin/sh", "-c", "/usr/bin/zugpost --quit; exec /usr/bin/zugpost"], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
