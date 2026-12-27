"""KI auf diesem PC: Hardware ansehen, Ollama laden, bei Bedarf starten, Modell holen. Nichts davon geschieht ohne Auftrag aus den Einstellungen."""
import atexit, ctypes, hashlib, json, os, platform, re, shutil, signal, socket, subprocess, sys, tarfile, threading, time, urllib.error, urllib.request, zlib
from pathlib import Path
from . import ki, net, plat
from . import ollama_files as F
from .update import Problem, fetch

GB = 1_000_000_000
DEFAULT = "http://127.0.0.1:11434"
# (Modell, Download, nötiger Grafikspeicher, Beschreibung); das Größte, das passt, wird vorgeschlagen
MODELS = [("gemma3:27b", 17 * GB, 20 * GB, "sehr gründlich"), ("gemma3:12b", 8.2 * GB, 10 * GB, "gründlich"), ("gemma3:4b", 3.4 * GB, 4.6 * GB, "ordentlich"), ("gemma3:1b", 0.8 * GB, 1.8 * GB, "nur grob, macht öfter Fehler")]
SLOW = 8  # Wortteile je Sekunde, darunter macht es keinen Spaß


# --- Hardware ----------------------------------------------------------------
def run(*a):
    try:
        return subprocess.run(a, capture_output=True, text=True, timeout=10, errors="replace", **plat.QUIET).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def nvidia():
    """[(Name, Speicher, Treiber, Fähigkeit)] laut Treiberprogramm von NVIDIA"""
    out = []
    for l in run("nvidia-smi", "--query-gpu=name,memory.total,driver_version,compute_cap", "--format=csv,noheader,nounits").splitlines():
        p = [x.strip() for x in l.split(",")]
        try:
            out.append((p[0], int(float(p[1])) * 1024 * 1024, float(p[2].split(".")[0]), float(p[3])))
        except (IndexError, ValueError):
            pass
    return out


def cards_win():
    import winreg
    out = []; k = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    for i in range(32):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, f"{k}\\{i:04d}") as h:
                name = str(winreg.QueryValueEx(h, "DriverDesc")[0]); m = winreg.QueryValueEx(h, "HardwareInformation.qwMemorySize")[0]
                out.append((name, int.from_bytes(m, "little") if isinstance(m, bytes) else int(m)))
        except (OSError, ValueError, TypeError):
            pass
    return out


def cards_linux(root="/sys/class/drm"):
    out = []
    for d in sorted(Path(root).glob("card[0-9]*")):
        try:
            m = int((d / "device/mem_info_vram_total").read_text())  # so meldet es der Treiber von AMD
        except (OSError, ValueError):
            continue
        s = ""
        try:
            s = os.path.basename(os.path.realpath(d / "device")); s = next((l.split('"')[5] for l in run("lspci", "-mm", "-s", s).splitlines() if l.count('"') >= 6), "")
        except (OSError, IndexError):
            pass
        out.append((("AMD " + (re.search(r"\[([^\]]+)\]", s) or [0, s])[1]).strip() if s else "AMD-Grafikkarte", m))
    return out


def memory():
    if plat.WIN:
        class M(ctypes.Structure):
            _fields_ = [("n", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(x, ctypes.c_ulonglong) for x in "total avail pt pa vt va ve".split()]
        m = M(); m.n = ctypes.sizeof(M); ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)); return m.total
    try:
        return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (ValueError, OSError):
        return 0


def hardware(store):
    """{gpu, vram, ram, cores, free, kind}; kind: cuda_v13 | cuda_v12 | vulkan | metal | cpu"""
    h = dict(gpu="", vram=0, ram=memory(), cores=os.cpu_count() or 1, free=shutil.disk_usage(store.dir).free, kind="cpu")
    if plat.MAC:
        if platform.machine() == "arm64":  # Grafik und Programme teilen sich den Speicher
            h.update(gpu=run("/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string").strip() or "Apple-Chip", vram=int(h["ram"] * .66), kind="metal")
        return h
    nv = max(nvidia(), key=lambda x: x[1], default=None); rest = max((c for c in (cards_win() if plat.WIN else cards_linux()) if "nvidia" not in c[0].lower()), key=lambda c: c[1], default=None)
    if nv and nv[3] >= 5 and (not rest or nv[1] >= rest[1]):
        h.update(gpu=nv[0], vram=nv[1], kind="cuda_v13" if nv[2] >= 580 and nv[3] >= 7.5 else "cuda_v12")
    elif rest and rest[1] >= 3 * GB:  # darunter ist es fast immer Grafik im Prozessor ohne eigenen Speicher
        h.update(gpu=rest[0], vram=rest[1], kind="vulkan")
    return h


def advice(h):
    """[(Modell, Download, Beschreibung, passt, schnell)], das empfohlene zuerst markiert: (Liste, Nummer der Empfehlung oder None)"""
    out, best = [], None
    for n, (name, size, need, text) in enumerate(MODELS):
        fast = h["vram"] >= need; fits = fast or h["ram"] >= need + 5 * GB; room = h["free"] >= size + 3 * GB + engine_size(h); out.append((name, size, text, fits and room, fast))
        if best is None and room and (fast or fits and name in ("gemma3:4b", "gemma3:1b") and (name == "gemma3:1b" or h["cores"] >= 6)):
            best = n
    return out, best


# --- Programm ----------------------------------------------------------------
def home(store):
    return store.dir / "ollama"


def binary(store):
    """Pfad zum Programm: das von Zugpost geladene oder unter Linux und macOS ein installiertes"""
    p = home(store) / "programm" / ("ollama.exe" if plat.WIN else "ollama")
    if p.is_file():
        return str(p)
    return None if plat.WIN else shutil.which("ollama")


def parts(h):
    return F.PARTS["basis"] + F.PARTS.get(h["kind"], [])


def engine_size(h):
    if plat.WIN:
        return sum(p[3] for p in parts(h))
    return F.MAC[1] * 4 if plat.MAC else 0


def engine_load(h):
    """So viel wird für das Programm geladen; 0: Größe unbekannt, macht die Paketverwaltung"""
    return sum(p[2] for p in parts(h)) if plat.WIN else F.MAC[1] if plat.MAC else 0


def supported():
    if plat.WIN:
        return platform.machine().lower() in ("amd64", "x86_64")
    return plat.MAC or bool(shutil.which("pacman")) or bool(shutil.which("ollama"))


def pieces(ps, gap=2_000_000):
    """Benachbarte Dateien in einem Rutsch laden"""
    out = []
    for p in sorted(ps, key=lambda p: p[1]):
        if out and p[1] - (out[-1][-1][1] + out[-1][-1][2]) < gap:
            out[-1].append(p)
        else:
            out.append([p])
    return out


def _range(url, a, b):
    r = urllib.request.Request(url, headers={"User-Agent": "Zugpost", "Range": f"bytes={a}-{b - 1}"}); f = urllib.request.build_opener(*_openers()).open(r, timeout=60)
    if f.status != 206:
        f.close(); raise Problem("Der Server liefert das Paket nicht in Teilen aus. Versuch es später noch einmal.")
    return f


def _openers():
    from .update import _Https
    return (_Https,)


def _take(f, n, stop):
    while n:
        if stop():
            raise Stopped
        b = f.read(min(262144, n))
        if not b:
            raise Problem("Der Download wurde unterbrochen.")
        n -= len(b); yield b


class Stopped(Exception):
    pass


def fetch_win(d, h, note, stop, url=None):
    ps = parts(h); total = sum(p[2] for p in ps); done = 0
    for run_ in pieces(ps):
        a = run_[0][1]; b = run_[-1][1] + run_[-1][2]
        with _range(url or F.BASE + F.WIN, a, b) as f:
            at = a
            for name, off, packed, size, how, sha in run_:
                for _ in _take(f, off - at, stop):
                    pass
                t = d / name; t.parent.mkdir(parents=True, exist_ok=True); z = zlib.decompressobj(-15) if how == 8 else None; s = hashlib.sha256(); n = 0
                with open(t, "wb") as o:
                    for c in _take(f, packed, stop):
                        done += len(c); c = z.decompress(c) if z else c; n += len(c)
                        if n > size:
                            break
                        s.update(c); o.write(c); note((done, total))
                    c = z.flush() if z else b""; s.update(c); o.write(c)
                if s.hexdigest() != sha:
                    raise Problem("Eine geladene Datei ist verändert oder unvollständig. Es wurde nichts eingerichtet.")
                at = off + packed


def fetch_mac(d, note, stop, url=None, spec=F.MAC):
    name, size, sha = spec; t = d / "laden.tmp"; s = hashlib.sha256(); n = 0
    with fetch(url or F.BASE + name, 60) as f, open(t, "wb") as o:
        for b in _take(f, size, stop):
            n += len(b); s.update(b); o.write(b); note((n, size))
    if s.hexdigest() != sha:
        raise Problem("Die geladene Datei ist verändert oder unvollständig. Es wurde nichts eingerichtet.")
    with tarfile.open(t) as z:
        z.extractall(d, filter="data")
    t.unlink()


def fetch_linux(h):
    """Über die Paketverwaltung: Ollama samt Baustein für die Grafikkarte"""
    want = ["ollama"] + {"cuda_v13": ["ollama-cuda"], "cuda_v12": ["ollama-cuda"], "vulkan": ["ollama-vulkan"]}.get(h["kind"], [])
    if not shutil.which("pacman"):
        if shutil.which("ollama"):
            return
        raise Problem("Auf diesem System kann Zugpost Ollama nicht selbst einrichten. Installiere es von ollama.com und versuch es dann noch einmal.")
    if all(subprocess.run(["pacman", "-Q", w], capture_output=True).returncode == 0 for w in want):
        return
    if not shutil.which("pkexec"):
        raise Problem("Zum Installieren fehlt das Programm „polkit“. Im Terminal geht es so:\nsudo pacman -S " + " ".join(want))
    r = subprocess.run(["pkexec", "/usr/bin/pacman", "-S", "--needed", "--noconfirm", *want], capture_output=True, text=True, env={**os.environ, "LC_ALL": "C.UTF-8"})
    if r.returncode in (126, 127):
        raise Problem("Die Installation wurde nicht freigegeben. Es wurde nichts geändert.")
    if r.returncode:
        raise Problem("pacman konnte Ollama nicht installieren. Oft hilft es, das System vorher zu aktualisieren (sudo pacman -Syu).\n" + (r.stderr or r.stdout).strip()[-400:])


def install(store, h, note=lambda p: None, stop=lambda: False):
    """Programm bereitstellen. Fertig ist es erst, wenn alles geprüft an seinem Platz liegt."""
    if not (plat.WIN or plat.MAC):
        return fetch_linux(h)
    d, t = home(store) / "programm", home(store) / "neu"; mark = d / "fassung.txt"; want = f"{F.VERSION} {h['kind']}"
    try:
        if binary(store) and mark.read_text() == want:
            return
    except OSError:
        pass
    halt(); shutil.rmtree(t, ignore_errors=True); t.mkdir(parents=True)
    try:
        fetch_win(t, h, note, stop) if plat.WIN else fetch_mac(t, note, stop); (t / "fassung.txt").write_text(want); shutil.rmtree(d, ignore_errors=True); os.replace(t, d)
    except urllib.error.HTTPError as e:
        raise Problem(f"Der Download ist fehlgeschlagen ({e.code}).") from e
    except (OSError, zlib.error, tarfile.TarError) as e:
        raise Problem("Der Download hat nicht geklappt. " + net.friendly(getattr(e, "reason", e) if isinstance(getattr(e, "reason", None), Exception) else e)) from e
    finally:
        shutil.rmtree(t, ignore_errors=True)


def remove(store):
    """Programm und Modelle löschen; ein über die Paketverwaltung installiertes Ollama bleibt"""
    halt(); shutil.rmtree(home(store), ignore_errors=True); store.set("ai_own", False)
    if store.get("ai_kind") == "local":
        store.set("ai_local", ""); store.set("ai_url", "")


def used(store):
    d = home(store); return sum(f.stat().st_size for f in d.rglob("*") if f.is_file() and not f.is_symlink()) if d.exists() else 0


# --- Laufender Dienst ----------------------------------------------------------
_lock = threading.Lock(); _now = {}


def alive(url, t=3):
    try:
        return bool(ki.call(url + "/api/version", timeout=t).get("version"))
    except (ki.Later, urllib.error.HTTPError, AttributeError):
        return False


def _job(p):
    """Windows beendet Ollama samt seinen Helfern mit Zugpost, auch nach einem Absturz"""
    class B(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("flags", ctypes.c_uint32), ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("e", ctypes.c_uint32), ("f", ctypes.c_size_t), ("g", ctypes.c_uint32), ("h", ctypes.c_uint32)]

    class X(ctypes.Structure):
        _fields_ = [("basic", B), ("io", ctypes.c_uint64 * 6), ("m", ctypes.c_size_t * 4)]
    k = ctypes.WinDLL("kernel32", use_last_error=True); k.CreateJobObjectW.restype = ctypes.c_void_p; k.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]; k.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]; k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]; k.CloseHandle.argtypes = [ctypes.c_void_p]
    j = k.CreateJobObjectW(None, None); x = X(); x.basic.flags = 0x2000
    if not j or not k.SetInformationJobObject(j, 9, ctypes.byref(x), ctypes.sizeof(x)) or not k.AssignProcessToJobObject(j, int(p._handle)):
        j and k.CloseHandle(j); return None
    return lambda: k.CloseHandle(j)


def _leftover(f):
    """Unter Linux und macOS einen nach einem Absturz übrig gebliebenen eigenen Dienst beenden"""
    try:
        pid, exe = f.read_text().split("\n")[:2]; cmd = run("ps", "-o", "command=", "-p", str(int(pid)))
        if exe and cmd.startswith(exe) and " serve" in cmd:
            os.killpg(int(pid), signal.SIGTERM)
    except (OSError, ValueError):
        pass


def ensure(store):
    """Adresse des eigenen Dienstes; startet ihn beim ersten Gebrauch"""
    with _lock:
        if _now and _now["p"].poll() is None and _now["dir"] == str(store.dir):
            return _now["url"]
        exe = binary(store)
        if not exe:
            raise ki.Pause("Die KI auf diesem PC ist nicht eingerichtet. Das geht unter Einstellungen > KI-Assistent.")
        _halt(); d = home(store); d.mkdir(exist_ok=True); pid = d / "dienst.txt"; plat.WIN or _leftover(pid)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
        env = {k: v for k, v in os.environ.items() if not k.startswith(("OLLAMA_", "DYLD_")) and k not in ("LD_LIBRARY_PATH", "_MEIPASS2")}
        if os.environ.get("LD_LIBRARY_PATH_ORIG"):
            env["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH_ORIG"]
        env.update(OLLAMA_HOST=f"127.0.0.1:{port}", OLLAMA_MODELS=str(d / "modelle"), OLLAMA_NUM_PARALLEL="1", OLLAMA_MAX_LOADED_MODELS="1", OLLAMA_CONTEXT_LENGTH="8192", OLLAMA_NO_CLOUD="1", OLLAMA_NOHISTORY="1")
        with open(d / "protokoll.txt", "wb") as log:
            try:
                p = subprocess.Popen([exe, "serve"], cwd=d, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, **(plat.QUIET if plat.WIN else {"start_new_session": True}))
            except OSError as e:
                raise ki.Later(f"Die KI auf diesem PC lässt sich nicht starten: {e}") from e
        _now.update(p=p, dir=str(store.dir), url=f"http://127.0.0.1:{port}", job=_job(p) if plat.WIN else None, pid=pid); plat.WIN or pid.write_text(f"{p.pid}\n{exe}\n")
        end = time.time() + 40
        while time.time() < end and p.poll() is None:
            if alive(_now["url"], 2):
                return _now["url"]
            time.sleep(.2)
        _halt(); raise ki.Later("Die KI auf diesem PC ist nicht gestartet. Einzelheiten stehen in " + str(d / "protokoll.txt"))


def _halt():
    if not _now:
        return
    p, job = _now["p"], _now["job"]
    try:
        if plat.WIN:
            job() if job else subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, **plat.QUIET)
        elif p.poll() is None:
            os.killpg(p.pid, signal.SIGTERM)
        p.wait(6)
    except (OSError, subprocess.SubprocessError):
        try:
            p.kill() if plat.WIN else os.killpg(p.pid, signal.SIGKILL); p.wait(3)
        except (OSError, subprocess.SubprocessError):
            pass
    _now["pid"].unlink(missing_ok=True); _now.clear()


def halt():
    with _lock:
        _halt()


atexit.register(halt)


# --- Modell ------------------------------------------------------------------
def pull(url, model, note=lambda p: None, stop=lambda: False):
    """Modell laden; ein abgebrochener Download geht beim nächsten Mal dort weiter"""
    r = urllib.request.Request(url + "/api/pull", json.dumps({"model": model, "stream": True}).encode(), {"content-type": "application/json", "User-Agent": "Zugpost"}); part, ok = {}, False
    try:
        with urllib.request.build_opener(ki._NoRedirect).open(r, timeout=120) as f:
            for l in f:
                if stop():
                    raise Stopped
                j = json.loads(l)
                if j.get("error"):
                    raise Problem("Das Modell lässt sich nicht laden: " + str(j["error"])[:300])
                if j.get("total"):
                    part[j.get("digest")] = (j.get("completed") or 0, j["total"]); note((sum(a for a, _ in part.values()), sum(b for _, b in part.values())))
                ok = ok or j.get("status") == "success"
    except urllib.error.HTTPError as e:
        raise Problem(f"Das Modell lässt sich nicht laden ({e.code}): {e.read(300).decode('utf-8', 'replace')}") from e
    except (OSError, ValueError) as e:
        raise Problem("Der Download des Modells wurde unterbrochen. Beim nächsten Versuch geht es an derselben Stelle weiter.") from e
    if not ok:
        raise Problem("Der Download des Modells ist nicht vollständig. Versuch es noch einmal, er geht an derselben Stelle weiter.")


def share(url, model):
    """Anteil des Modells auf der Grafikkarte, 0..1; None, wenn es gerade nicht geladen ist"""
    try:
        p = next((p for p in ki.call(url + "/api/ps", timeout=10).get("models") or [] if p.get("name") == model or p.get("model") == model), None)
    except (ki.Later, urllib.error.HTTPError, AttributeError):
        return None
    return round((p.get("size_vram") or 0) / max(p.get("size") or 1, 1), 2) if p else None


def fresh(store):
    """Bringt dieses Zugpost eine neuere Fassung von Ollama mit als die eingerichtete?"""
    try:
        return bool(store.get("ai_own")) and (plat.WIN or plat.MAC) and (home(store) / "programm" / "fassung.txt").read_text().split()[0] != F.VERSION
    except (OSError, IndexError):
        return False


def measure(url, model):
    """(Wortteile je Sekunde, Anteil auf der Grafikkarte 0..1)"""
    try:
        r = ki.call(url + "/api/generate", {"model": model, "prompt": "Nenne zwanzig deutsche Städte, getrennt mit Komma.", "stream": False, "think": False, "options": {"num_predict": 80, "num_ctx": 8192, "temperature": 0}}, timeout=300); ps = ki.call(url + "/api/ps", timeout=10).get("models") or [{}]
    except urllib.error.HTTPError as e:
        raise Problem("Das Modell startet auf diesem PC nicht: " + getattr(e, "text", str(e.code))) from e
    return round(r.get("eval_count", 0) / max(r.get("eval_duration", 0) / 1e9, .001), 1), round((ps[0].get("size_vram") or 0) / max(ps[0].get("size") or 1, 1), 2)
