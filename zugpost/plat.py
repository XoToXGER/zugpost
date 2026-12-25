"""Alles, was sich zwischen Linux, Windows und macOS unterscheidet."""
import os, re, shutil, subprocess, sys

WIN, MAC = sys.platform == "win32", sys.platform == "darwin"
ANDROID = bool(os.environ.get("ZUGPOST_ANDROID"))
QUIET = {"creationflags": 0x08000000} if WIN else {}  # kein Konsolenfenster
O_BINARY = getattr(os, "O_BINARY", 0)

if MAC:  # Programme aus dem Finder kennen den Suchpfad der Shell nicht
    os.environ["PATH"] = os.pathsep.join([os.environ.get("PATH", "/usr/bin:/bin")] + [p for p in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/local/MacGPG2/bin") if os.path.isdir(p)])


def data_home():
    if WIN:
        return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local"), "Zugpost")
    if MAC:
        return os.path.expanduser("~/Library/Application Support/Zugpost")
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "zugpost")


def timezone_name():
    """IANA-Name der Systemzeitzone oder None"""
    if ANDROID:
        return os.environ.get("TZ")
    try:
        from PySide6.QtCore import QTimeZone
        return bytes(QTimeZone.systemTimeZoneId()).decode()
    except Exception:
        return None


# --- Tasten ---------------------------------------------------------------
def seq(k):
    """macOS belegt einige Kürzel selbst (Beenden, Abmelden, Bildschirmfotos)."""
    if MAC and k:
        k = {"Ctrl+Q": "Ctrl+Shift+U", "Ctrl+Shift+Q": ""}.get(k, k); k = re.sub(r"^Ctrl\+Shift\+(\d)$", r"Ctrl+Alt+\1", k)
    return k


def keys(t):
    """Tastenbeschriftung passend zum System"""
    if not MAC:
        return t
    t = re.sub(r"Strg\+Umschalt\+(\d)", r"⌥⌘\1", t)
    for a, b in (("Strg+Umschalt+Q", "⌘Q"), ("Strg+Q", "⇧⌘U"), ("Strg+Umschalt+", "⇧⌘"), ("Strg+Alt+", "⌥⌘"), ("Strg+", "⌘"), ("Rücktaste", "⌫"), ("Entf", "⌦"), ("Eingabe", "↩")):
        t = t.replace(a, b)
    return t


# --- Hinweise auf Zusatzprogramme ----------------------------------------
def hint(what):
    if WIN:
        return {"spell": "Windows liefert die Rechtschreibprüfung mit. Fehlt Deutsch, füge es unter Einstellungen > Zeit und Sprache > Sprache hinzu.", "voice": "Windows konnte keine Stimme starten.", "pst": "Unter Windows gibt es dafür kein passendes Hilfsprogramm. Importiere die Datei mit Zugpost unter Linux oder macOS oder binde dasselbe Konto über IMAP ein."}[what]
    if MAC:
        return {"spell": "macOS liefert die Rechtschreibprüfung mit. Sprachen wählst du unter Systemeinstellungen > Tastatur.", "voice": "macOS konnte keine Stimme starten.", "pst": "Dafür wird libpst gebraucht, zum Beispiel über Homebrew:\nbrew install libpst"}[what]
    return "Dafür werden zusätzliche Pakete gebraucht:\nsudo pacman -S " + {"spell": "hunspell hunspell-de hunspell-en_us", "voice": "espeak-ng", "pst": "libpst"}[what]


# --- Dateien --------------------------------------------------------------
RISKY = ((".ps1", ".com", ".pif", ".cpl", ".hta", ".reg", ".chm", ".wsf", ".jse", ".vbe", ".url", ".img", ".vhd", ".docm", ".xlsm", ".pptm", ".library-ms", ".settingcontent-ms") if WIN else ()) + ((".app", ".command", ".pkg", ".dmg", ".tool", ".workflow", ".scpt", ".webloc", ".inetloc", ".terminal") if MAC else ())


def file_name(n):
    """Namen aus E-Mails so ändern, dass das System sie als einfache Datei anlegt."""
    if WIN:
        n = re.sub(r'[<>:"|?*]', "_", n).rstrip(". ")
        if re.match(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\.|$)", n):
            n = "_" + n
    return n


def mark_foreign(path):
    """Datei als aus dem Internet kommend markieren, damit das System vor dem Ausführen warnt."""
    try:
        if WIN:
            with open(path + ":Zone.Identifier", "w") as f:
                f.write("[ZoneTransfer]\nZoneId=3\n")
        elif MAC:
            import time
            subprocess.run(["/usr/bin/xattr", "-w", "com.apple.quarantine", f"0081;{int(time.time()):x};Zugpost;", path], stderr=subprocess.DEVNULL, timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass


# --- Töne und Vorlesen ----------------------------------------------------
def play(name):
    if WIN:
        import winsound
        try:
            winsound.PlaySound("MailBeep" if "message" in name else "SystemExclamation", winsound.SND_ALIAS | winsound.SND_ASYNC); return True
        except RuntimeError:
            return False
    if MAC:
        subprocess.Popen(["/usr/bin/afplay", f"/System/Library/Sounds/{'Glass' if 'message' in name else 'Ping'}.aiff"], stderr=subprocess.DEVNULL); return True
    f = f"/usr/share/sounds/freedesktop/stereo/{name}.oga"
    for c in (["pw-play", f], ["paplay", f], ["canberra-gtk-play", "-i", name]):
        if shutil.which(c[0]) and (os.path.exists(f) or c[0].startswith("canb")):
            subprocess.Popen(c, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); return True
    return False


SPEAK = "[Console]::InputEncoding=[Text.Encoding]::UTF8;Add-Type -AssemblyName System.Speech;$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;$v=$s.GetInstalledVoices()|?{$_.Enabled -and $_.VoiceInfo.Culture.Name -like '%s*'}|select -First 1;if($v){$s.SelectVoice($v.VoiceInfo.Name)};$s.Speak([Console]::In.ReadToEnd())"


def voice_command(lang):
    """Befehl, der den Text von der Standardeingabe vorliest, oder None"""
    lang = re.sub(r"[^a-z]", "", lang)
    if WIN:
        return ["powershell", "-NoProfile", "-NonInteractive", "-Command", SPEAK % lang]
    if MAC:
        try:
            t = subprocess.run(["/usr/bin/say", "-v", "?"], capture_output=True, text=True, timeout=10).stdout; m = re.search(rf"(?m)^(.+?)\s+{lang}_\w+\s+#", t)
        except (OSError, subprocess.SubprocessError):
            m = None
        return ["/usr/bin/say"] + (["-v", m[1]] if m else [])
    x = next((x for x in ("espeak-ng", "espeak", "spd-say") if shutil.which(x)), None)
    return x and ([x, "-l", lang, "-w", "-e"] if x == "spd-say" else [x, "-v", lang, "--stdin"])


# --- Rechtschreibung des Systems -----------------------------------------
class WinSpell:
    """Windows Spell Checking API, direkt über die COM-Funktionstabellen angesprochen"""
    def __init__(self):
        import ctypes as C, uuid
        self.C = C; self.ole = C.windll.ole32; self.ole.CoInitializeEx(None, 2); self.f = C.c_void_p(); g = lambda s: (C.c_ubyte * 16).from_buffer_copy(uuid.UUID(s).bytes_le); self.open = {}
        self.ole.CoTaskMemFree.argtypes = [C.c_void_p]
        if self.ole.CoCreateInstance(g("7AB36653-1796-484B-BDFA-E74F1DB7C1DC"), None, 1, g("8E018A9D-2415-4677-BF08-794EA61F94BB"), C.byref(self.f)) < 0:
            raise OSError("Rechtschreibprüfung nicht verfügbar")

    def call(self, o, i, types, *a):
        C = self.C; t = C.cast(C.cast(o, C.POINTER(C.c_void_p))[0], C.POINTER(C.c_void_p)); return C.WINFUNCTYPE(C.c_long, C.c_void_p, *types)(t[i])(o, *a)

    def out(self, o, i, *a):
        C = self.C; r = C.c_void_p(); h = self.call(o, i, [C.c_wchar_p] * len(a) + [C.c_void_p], *a, C.byref(r)); return r if h == 0 and r.value else None

    def free(self, o):
        self.call(o, 2, [])

    def strings(self, e, limit=500):
        C = self.C; out = []
        while e and len(out) < limit:
            p, n = C.c_void_p(), C.c_ulong()
            if self.call(e, 3, [C.c_ulong, C.c_void_p, C.c_void_p], 1, C.byref(p), C.byref(n)) != 0 or not p.value:
                break
            out.append(C.wstring_at(p.value)); self.ole.CoTaskMemFree(p)
        e and self.free(e); return out

    def languages(self):
        return [x.replace("-", "_") for x in self.strings(self.out(self.f, 3))]

    def checker(self, l):
        if l not in self.open:
            self.open[l] = self.out(self.f, 5, l.replace("_", "-"))
        return self.open[l]

    def good(self, w, l):
        c = self.checker(l); e = c and self.out(c, 4, w)
        if not e:
            return True
        x = self.out(e, 3); x and self.free(x); self.free(e); return not x

    def suggest(self, w, l):
        c = self.checker(l); return [x for x in self.strings(self.out(c, 5, w), 10) if x != w] if c else []


class MacSpell:
    def __init__(self):
        from AppKit import NSSpellChecker
        self.c = NSSpellChecker.sharedSpellChecker()

    def languages(self):
        return [str(x) for x in self.c.availableLanguages()]

    def good(self, w, l):
        r = self.c.checkSpellingOfString_startingAt_language_wrap_inSpellDocumentWithTag_wordCount_(w, 0, l, False, 0, None); r = r[0] if isinstance(r[0], tuple) or hasattr(r[0], "length") else r; return r[1] == 0

    def suggest(self, w, l):
        return [str(x) for x in self.c.guessesForWordRange_inString_language_inSpellDocumentWithTag_((0, len(w)), w, l, 0) or []][:10]


_spell = False


def system_spell():
    """Eingebaute Prüfung von Windows oder macOS; None unter Linux oder wenn sie fehlt"""
    global _spell
    if _spell is False:
        try:
            _spell = WinSpell() if WIN else MacSpell() if MAC else None
        except Exception:
            _spell = None
    return _spell


def startup():
    if WIN:
        import ctypes
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Zugpost.Zugpost")
        except (AttributeError, OSError):
            pass
