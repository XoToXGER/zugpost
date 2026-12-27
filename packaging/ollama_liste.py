"""Neue Ollama-Fassung hinterlegen: python packaging/ollama_liste.py VERSION PAKET.zip MACPAKET.tgz -> zugpost/ollama_files.py
Vorher die Pakete mit sha256sum.txt der Veröffentlichung vergleichen."""
import hashlib, os, struct, sys, zipfile

v, win, mac = sys.argv[1:4]; z = zipfile.ZipFile(win); f = open(win, "rb"); out = {"basis": [], "cuda_v12": [], "cuda_v13": []}
for i in sorted(z.infolist(), key=lambda i: i.header_offset):
    if i.is_dir() or "llama-quantize" in i.filename:
        continue
    f.seek(i.header_offset); h = f.read(30); n, m = struct.unpack("<HH", h[26:30]); assert i.compress_type in (0, 8); d = hashlib.sha256()
    with z.open(i) as g:
        while b := g.read(1 << 20):
            d.update(b)
    out[next((k for k in ("cuda_v12", "cuda_v13") if f"/{k}/" in i.filename), "basis")].append((i.filename, i.header_offset + 30 + n + m, i.compress_size, i.file_size, i.compress_type, d.hexdigest()))
p = os.path.join(os.path.dirname(__file__), "..", "zugpost", "ollama_files.py"); kopf = open(p, encoding="utf-8").read().split("VERSION =")[0]
with open(p, "w", encoding="utf-8") as o:
    o.write(kopf + f'VERSION = "{v}"\nBASE = f"https://github.com/ollama/ollama/releases/download/v{{VERSION}}/"\nMAC = ("ollama-darwin.tgz", {os.path.getsize(mac)}, "{hashlib.sha256(open(mac, "rb").read()).hexdigest()}")\nWIN = "ollama-windows-amd64.zip"\nPARTS = {{\n')
    for k, l in out.items():
        o.write(f'    "{k}": [\n' + "".join(f"        {t!r},\n".replace("'", '"') for t in l) + "    ],\n")
    o.write("}\n")
