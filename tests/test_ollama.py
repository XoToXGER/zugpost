"""KI auf diesem PC: Vorschläge, geprüfter Download, Modell laden. Mit ZUGPOST_NETZ=1 zusätzlich gegen das echte Ollama."""
import hashlib, http.server, io, json, os, re, shutil, subprocess, tarfile, tempfile, threading, time, unittest, zlib
from pathlib import Path
from unittest import mock
from zugpost import extras, ki, ollama as O, plat, store


class Web(http.server.ThreadingHTTPServer):
    def __init__(self):
        me = self; self.blob, self.lines, self.ranges, self.whole = b"", [], [], False

        class H(http.server.BaseHTTPRequestHandler):
            log_message = lambda *a: None

            def do_GET(self):
                a, b = map(int, re.fullmatch(r"bytes=(\d+)-(\d+)", self.headers.get("Range", "bytes=0-99999999")).groups()); me.ranges.append((a, b)); d = me.blob[a:b + 1]; self.send_response(200 if me.whole else 206); self.send_header("content-length", str(len(d))); self.end_headers(); self.wfile.write(d)

            def do_POST(self):
                self.rfile.read(int(self.headers["content-length"])); d = b"".join(json.dumps(x).encode() + b"\n" for x in me.lines); self.send_response(200); self.send_header("content-length", str(len(d))); self.end_headers(); self.wfile.write(d)
        super().__init__(("127.0.0.1", 0), H); threading.Thread(target=self.serve_forever, daemon=True).start(); self.url = f"http://127.0.0.1:{self.server_port}"


HW = dict(gpu="", vram=0, ram=34 * O.GB, cores=8, free=500 * O.GB, kind="cpu")


class Local(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(self.d.cleanup); self.s = store.Store(self.d.name); self.addCleanup(self.s.close); self.addCleanup(O.halt); self.w = Web(); self.addCleanup(self.w.server_close); self.addCleanup(self.w.shutdown)

    def test_vorschlag(self):
        for h, want in ((dict(vram=17 * O.GB, kind="vulkan"), "gemma3:12b"), (dict(vram=25 * O.GB, kind="cuda_v13"), "gemma3:27b"), (dict(vram=8 * O.GB, kind="vulkan"), "gemma3:4b"), ({}, "gemma3:4b"), (dict(cores=2), "gemma3:1b"), (dict(vram=17 * O.GB, free=8 * O.GB, kind="vulkan"), "gemma3:4b"), (dict(ram=4 * O.GB), None), (dict(free=2 * O.GB), None)):
            rows, n = O.advice({**HW, **h}); self.assertEqual(rows[n][0] if n is not None else None, want, h)
        h = O.hardware(self.s); self.assertGreater(h["ram"], O.GB); self.assertGreater(h["free"], 0); self.assertIn(h["kind"], ("cpu", "vulkan", "metal", "cuda_v12", "cuda_v13"))

    def test_karten(self):
        with mock.patch.object(O, "nvidia", lambda: [("RTX 4070", 12 * O.GB, 591, 8.9)]), mock.patch.object(O, "cards_linux", lambda: [("AMD iGPU", O.GB // 2)]), mock.patch.object(O, "cards_win", lambda: [("AMD iGPU", O.GB // 2)]), mock.patch.object(plat, "MAC", False):
            self.assertEqual(O.hardware(self.s)["kind"], "cuda_v13")
            with mock.patch.object(O, "nvidia", lambda: [("GTX 1080", 8 * O.GB, 575, 6.1)]):
                self.assertEqual(O.hardware(self.s)["kind"], "cuda_v12")
            with mock.patch.object(O, "nvidia", lambda: []):
                self.assertEqual(O.hardware(self.s)["kind"], "cpu", "Grafik im Prozessor zählt nicht")
        p = Path(self.d.name) / "drm/card1/device"; p.mkdir(parents=True); (p / "mem_info_vram_total").write_text("17095983104\n"); self.assertEqual(O.cards_linux(p.parent.parent)[0][1], 17095983104)

    def pack(self):
        out, ps = bytearray(os.urandom(500)), []
        for n, how in (("ollama.exe", 8), ("lib/a.dll", 0), ("lib/b.dll", 8)):
            t = os.urandom(300_000) + bytes(200_000); z = zlib.compressobj(9, zlib.DEFLATED, -15); c = z.compress(t) + z.flush() if how else t; ps.append((n, len(out), len(c), len(t), how, hashlib.sha256(t).hexdigest())); out += c + os.urandom(50 if n != "lib/a.dll" else 3_000_000)
        return bytes(out), ps

    def test_teile(self):
        """Nur das Nötige laden, jede Datei prüfen, bei Fehlern nichts hinterlassen"""
        self.w.blob, ps = self.pack(); d = Path(self.d.name) / "x"; d.mkdir(); seen = []
        with mock.patch.dict(O.F.PARTS, basis=ps):
            O.fetch_win(d, HW, seen.append, lambda: False, self.w.url); self.assertEqual(len(self.w.ranges), 2, "die große Lücke wird übersprungen"); self.assertEqual([hashlib.sha256((d / p[0]).read_bytes()).hexdigest() for p in ps], [p[5] for p in ps]); self.assertEqual(seen[-1][0], seen[-1][1]); self.assertRaises(O.Stopped, O.fetch_win, d, HW, seen.append, lambda: True, self.w.url)
            good = self.w.blob; self.w.blob = good[:ps[1][1] + 5] + b"!" + good[ps[1][1] + 6:]; self.assertRaises(O.Problem, O.fetch_win, d, HW, seen.append, lambda: False, self.w.url); self.w.whole = True; self.assertRaises(O.Problem, O.fetch_win, d, HW, seen.append, lambda: False, self.w.url); self.w.whole = False
            with mock.patch.object(plat, "WIN", True), mock.patch.object(O.F, "BASE", self.w.url + "/"):
                self.assertRaises(O.Problem, O.install, self.s, HW); self.assertFalse((O.home(self.s) / "programm").exists()); self.assertFalse((O.home(self.s) / "neu").exists()); self.w.blob = good; O.install(self.s, HW); self.assertTrue(O.binary(self.s).endswith("ollama.exe")); n = len(self.w.ranges); O.install(self.s, HW); self.assertEqual(len(self.w.ranges), n, "schon da")

    def test_mac(self):
        b = io.BytesIO(); t = tarfile.open(fileobj=b, mode="w:gz"); i = tarfile.TarInfo("ollama"); i.size = 4; t.addfile(i, io.BytesIO(b"prog")); t.close(); self.w.blob = b.getvalue(); d = Path(self.d.name) / "m"; d.mkdir(); spec = ("p.tgz", len(self.w.blob), hashlib.sha256(self.w.blob).hexdigest())
        with mock.patch("zugpost.update.API", "http://x"):
            O.fetch_mac(d, lambda p: None, lambda: False, self.w.url, spec); self.assertEqual((d / "ollama").read_bytes(), b"prog"); self.assertRaises(O.Problem, O.fetch_mac, d, lambda p: None, lambda: False, self.w.url, (*spec[:2], "0" * 64))

    def test_modell(self):
        got = []; self.w.lines = [{"status": "pulling manifest"}, {"digest": "a", "total": 100, "completed": 40}, {"digest": "b", "total": 10}, {"digest": "a", "total": 100, "completed": 100}, {"status": "success"}]; O.pull(self.w.url, "m", got.append); self.assertEqual(got[-1], (100, 110)); self.assertRaises(O.Stopped, O.pull, self.w.url, "m", got.append, lambda: True)
        self.w.lines = [{"status": "x"}]; self.assertRaises(O.Problem, O.pull, self.w.url, "m"); self.w.lines = [{"error": "gibt es nicht"}]; self.assertRaisesRegex(O.Problem, "gibt es nicht", O.pull, self.w.url, "m")

    def test_nicht_da(self):
        s = self.s; s.set("ai_own", True); s.set("ai_local", "m")
        with mock.patch.object(O, "binary", lambda s: None):
            self.assertRaises(ki.Pause, ki.local, s, "x")
        with mock.patch.object(plat, "ANDROID", True):
            s.set("ai_url", "http://192.168.1.2:11434"); self.assertEqual(ki.base(s), "http://192.168.1.2:11434", "Sicherung vom PC auf dem Handy")
        big = O.home(s) / "modelle"; big.mkdir(parents=True); (big / "x").write_bytes(b"1" * 5000); self.assertEqual(O.used(s), 5000); O.remove(s); self.assertFalse(O.home(s).exists()); self.assertFalse(s.get("ai_own"))

    @unittest.skipUnless(os.environ.get("ZUGPOST_NETZ") and shutil.which("pacman"), "nur auf dem Baurechner")
    def test_pakete(self):
        for p in ("ollama", "ollama-vulkan", "ollama-cuda"):
            self.assertEqual(subprocess.run(["pacman", "-Si", p], capture_output=True).returncode, 0, p)

    @unittest.skipUnless(os.environ.get("ZUGPOST_NETZ") and (plat.WIN or plat.MAC), "nur auf den Baurechnern")
    def test_echt(self):
        """Das echte Programm laden, prüfen, starten und samt Helfern wieder beenden"""
        s = self.s; h = {**HW, "kind": "metal" if plat.MAC else "vulkan"}; O.install(s, h); u = O.ensure(s); self.assertTrue(O.alive(u)); s.set("ai_own", True); self.assertEqual(ki.models(s), []); p = O._now["p"]; O.halt(); self.assertIsNotNone(p.poll()); time.sleep(1); self.assertFalse(O.alive(u, 1)); print("Ollama", O.F.VERSION, "läuft hier:", round(O.used(s) / 1e6), "MB"); O.remove(s); self.assertFalse(O.home(s).exists())


if __name__ == "__main__":
    unittest.main()
