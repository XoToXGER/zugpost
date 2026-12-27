"""Fenster „KI auf diesem PC einrichten“"""
import threading, time
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QButtonGroup, QDialog, QHBoxLayout, QProgressBar, QPushButton, QRadioButton, QVBoxLayout, QWidget
from . import ki, ollama as O
from .ui_common import *

gb = lambda n: f"{n / O.GB:.0f} GB" if n >= 9.95 * O.GB else f"{n / O.GB:.1f} GB".replace(".", ",") if n >= O.GB else f"{max(1, round(n / 1e6))} MB"
gib = lambda n: f"{round(n / 1024 ** 3)} GB"  # so stehen Arbeits- und Grafikspeicher auf der Verpackung


class SetupDialog(QDialog):
    """Hardware ansehen, Modell vorschlagen, nach Zustimmung laden und messen"""
    def __init__(self, parent, store, done=None, model=None):
        super().__init__(parent); self.s, self.done_, self.stop, self.h, self.there, self.work, self.model = store, done, threading.Event(), None, False, False, model; self.setAttribute(Qt.WA_DeleteOnClose); self.setWindowTitle("KI auf diesem PC aktualisieren" if model else "KI auf diesem PC einrichten"); self.setMinimumWidth(560); v = QVBoxLayout(self); v.setContentsMargins(18, 14, 18, 14); v.setSpacing(8)
        self.head = label("Dein PC wird angesehen …", "h1", True); v.addWidget(self.head); self.info = label("", "dim", True); v.addWidget(self.info); self.box = QWidget(); self.bl = QVBoxLayout(self.box); self.bl.setContentsMargins(0, 6, 0, 6); self.bl.setSpacing(4); v.addWidget(self.box); self.group = QButtonGroup(self); self.group.idClicked.connect(lambda _: self.cost())
        self.st = label("", "", True); v.addWidget(self.st); self.bar = QProgressBar(); self.bar.setAccessibleName("Fortschritt"); self.bar.hide(); v.addWidget(self.bar); v.addStretch(); b = QHBoxLayout(); v.addLayout(b); b.addStretch(); self.go = QPushButton("Herunterladen und einrichten"); self.go.setObjectName("primary"); self.go.hide(); self.go.clicked.connect(self.start); b.addWidget(self.go); self.no = QPushButton("Schließen"); self.no.clicked.connect(self.reject); b.addWidget(self.no); self.finished.connect(self.stop.set)
        self.job(lambda _: (O.hardware(store), O.alive(O.DEFAULT, 2)), self.seen, self.bad); self.show()

    def job(self, fn, ok, bad, note=None):
        from shiboken6 import isValid
        g = lambda f: lambda x: isValid(self) and self.isVisible() and f(x)
        background(self.s, fn, g(ok), g(bad), g(note) if note else None)

    def seen(self, r):
        self.h, self.there = r; h = self.h; rows, best = O.advice(h)
        pc = (f"{h['gpu']} mit {gib(h['vram'])} Grafikspeicher" if h["kind"] in ("vulkan", "cuda_v12", "cuda_v13") else h["gpu"] if h["kind"] == "metal" else "Keine passende Grafikkarte gefunden") + f", {gib(h['ram'])} Arbeitsspeicher, {gb(h['free'])} frei."
        self.setMinimumWidth(600); self.info.setText(pc + (" Auf diesem PC läuft schon Ollama, Zugpost benutzt es mit." if self.there else ""))
        if not self.there and not O.supported():
            self.head.setText("Hier geht es nicht von selbst"); self.st.setText("Auf diesem System kann Zugpost Ollama nicht selbst einrichten. Installiere es von ollama.com und öffne dieses Fenster dann noch einmal."); return
        for n, (name, size, text, fits, fast) in enumerate(rows):
            b = QRadioButton(f"{name}   {gb(size)}, {text}" + ("" if fast or not fits else ", langsam: " + ("zu groß für die Grafikkarte" if h["vram"] >= 3 * O.GB else "ohne Grafikkarte")) + ("" if fits else " (passt nicht auf diesen PC)") + ("   Empfohlen" if n == best else "")); b.setEnabled(fits); b.setMinimumHeight(26); f = b.font(); f.setBold(n == best); b.setFont(f); self.group.addButton(b, n); self.bl.addWidget(b); b.setChecked(n == best)
        self.rows = rows
        if self.model:  # Aktualisieren: gleiches Modell, geladen wird nur, was sich geändert hat
            self.box.hide(); self.start(); return
        if best is None:
            self.head.setText("Dieser PC ist dafür zu klein"); self.st.setText("Es fehlt an Arbeitsspeicher oder an freiem Platz. Du kannst stattdessen Claude benutzen oder ein Ollama auf einem anderen Rechner eintragen."); any(r[3] for r in rows) or self.adjustSize(); return
        self.head.setText("Dein PC ist gut geeignet" if rows[best][4] else "Es geht, wird aber langsam"); self.go.show(); self.cost(); self.adjustSize()

    def cost(self):
        n = self.group.checkedId()
        if n < 0:
            return
        e = 0 if self.there or O.binary(self.s) and not (O.plat.WIN or O.plat.MAC) else O.engine_load(self.h); self.st.setText(f"Geladen werden etwa {gb(self.rows[n][1] + e)}: das kostenlose Programm Ollama und das Modell von Google (Gemma, es gelten Googles Nutzungsbedingungen). Deine Mails bleiben danach auf diesem PC. Die KI startet nur bei Bedarf und endet mit Zugpost." if not self.there else f"Geladen werden etwa {gb(self.rows[n][1])} für das Modell von Google (Gemma, es gelten Googles Nutzungsbedingungen). Deine Mails bleiben danach auf diesem PC."); self.go.setEnabled(True)

    def start(self):
        n = self.group.checkedId(); model = self.model or self.rows[n][0]; self.stop.clear(); self.work = True; self.go.hide(); [b.setEnabled(False) for b in self.group.buttons()]; self.no.setText("Abbrechen"); self.bar.setRange(0, 0); self.bar.show(); self.head.setText("Wird aktualisiert …" if self.model else "Wird eingerichtet …"); s, h, there, stop = self.s, self.h, self.there, self.stop.is_set

        def work(note):
            last = [0.0]

            def step(text):
                def f(p):
                    if time.time() - last[0] > .2 or p[0] >= p[1]:
                        last[0] = time.time(); note((text, p))
                return f
            if not there:
                note(("Ollama wird geladen und geprüft …" if O.plat.WIN or O.plat.MAC else "Ollama wird installiert. Das System fragt nach deinem Passwort …", None)); O.install(s, h, step("Ollama wird geladen und geprüft"), stop)
                note(("Ollama wird gestartet …", None))
            old = s.get("ai_own", False)
            url = O.DEFAULT if there else O.ensure(s); note(("Das Modell wird geladen …", None)); O.pull(url, model, step(f"{model} wird geladen"), stop)
            if stop():
                raise O.Stopped
            note(("Das Tempo wird gemessen …", None)); r = O.measure(url, model); s.set("ai_own", not there); s.set("ai_url", O.DEFAULT if there else ""); s.set("ai_local", model); s.set("ai_kind", "local"); s.set("ai_speed", {"tempo": r[0], "gpu": r[1], "modell": model}); return model, r
        self.job(work, self.ready, self.bad, self.say)

    def say(self, x):
        t, p = x
        if p:
            self.bar.setRange(0, 1000); self.bar.setValue(int(p[0] * 1000 / max(p[1], 1))); t += f": {gb(p[0])} von {gb(p[1])}"
        else:
            self.bar.setRange(0, 0)
        self.st.setText(t)

    def ready(self, r):
        model, (speed, gpu) = r; self.work = False; self.bar.hide(); self.no.setText("Fertig"); self.go.hide(); ids = [m[0] for m in O.MODELS]; small = ids.index(model) + 1 if model in ids else len(ids)
        where = "auf der Grafikkarte" if gpu > .95 else f"zu {round(gpu * 100)} % auf der Grafikkarte, der Rest auf dem Prozessor" if gpu > .05 else "auf dem Prozessor"
        self.head.setText("Alles ist auf dem neuesten Stand" if self.model else "Fertig eingerichtet" if speed >= O.SLOW else "Eingerichtet, aber langsam"); self.st.setText(f"{model} läuft {where} und schafft etwa {speed:.0f} Wortteile in der Sekunde." + ("" if speed >= O.SLOW or small >= len(ids) else f" Mit {ids[small]} geht es schneller.") + ("" if gpu > .05 or self.h["kind"] == "cpu" else " Die Grafikkarte wird nicht benutzt. Oft hilft es, ihren Treiber zu aktualisieren."))
        if speed < O.SLOW and small < len(ids) and not self.model:
            self.go.setText(f"{ids[small]} nehmen"); self.go.show(); self.go.setEnabled(True); self.go.clicked.disconnect(); self.go.clicked.connect(lambda: self.again(small))
        self.done_ and self.done_()

    def again(self, n):
        self.group.button(n).setChecked(True); self.go.setText("Herunterladen und einrichten"); self.go.clicked.disconnect(); self.go.clicked.connect(self.start); self.start()

    def bad(self, e):
        self.work = False; self.bar.hide(); self.no.setText("Schließen"); self.head.setText("Abgebrochen" if isinstance(e, O.Stopped) else "Das hat nicht geklappt"); self.st.setText("Es wurde nichts umgestellt." if isinstance(e, O.Stopped) else str(e) if isinstance(e, (O.Problem, ki.Pause, ki.Later)) else f"Fehlgeschlagen: {e}")
        if self.h and self.group.buttons():
            [self.group.button(n).setEnabled(r[3]) for n, r in enumerate(self.rows)]; self.go.setText("Noch einmal versuchen"); self.go.show(); self.go.setEnabled(True)
