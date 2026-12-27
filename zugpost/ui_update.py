"""Fenster „Auf Updates prüfen“"""
import threading
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QProgressBar, QPushButton, QTextBrowser, QVBoxLayout
from . import VERSION, plat, update as U
from .ui_common import *
from .ui_ki import guarded


class UpdateDialog(QDialog):
    def __init__(self, main, found=None):
        super().__init__(main); self.main, self.s, self.u, self.path = main, main.store, None, None; self.stop = threading.Event(); self.setAttribute(Qt.WA_DeleteOnClose); self.setWindowTitle("Updates"); self.resize(560, 420); v = QVBoxLayout(self); v.setContentsMargins(18, 14, 18, 14); self.head = label("Suche nach Updates …", "h1", True); v.addWidget(self.head); self.info = label(f"Installiert ist Version {VERSION}.", "dim", True); v.addWidget(self.info)
        self.notes = QTextBrowser(); self.notes.setOpenExternalLinks(True); v.addWidget(self.notes, 1); self.bar = QProgressBar(); v.addWidget(self.bar); self.quiet = QCheckBox("Beim Start nicht mehr nach Updates suchen"); self.quiet.setToolTip("Wieder einschalten: Einstellungen > Allgemein"); self.quiet.setChecked(not self.s.get("update_start", True)); self.quiet.toggled.connect(lambda on: self.s.set("update_start", not on)); self.quiet.setVisible(bool(found)); v.addWidget(self.quiet); h = QHBoxLayout(); v.addLayout(h); h.addStretch(); self.go = QPushButton("Herunterladen"); self.go.setObjectName("primary"); self.go.clicked.connect(self.load); h.addWidget(self.go); self.no = QPushButton("Schließen"); self.no.clicked.connect(self.reject); h.addWidget(self.no); [x.hide() for x in (self.notes, self.bar, self.go)]; self.finished.connect(self.stop.set); self.show()
        self.found(found) if found else guarded(self, lambda _: U.check(), self.found, self.bad)

    def bad(self, e):
        self.bar.hide(); self.no.setEnabled(True); self.head.setText("Das hat nicht geklappt"); self.info.setText(str(e) if isinstance(e, U.Problem) else f"Fehlgeschlagen: {e}"); self.go.setEnabled(True); self.go.setVisible(bool(self.u)); self.go.setText("Noch einmal versuchen")

    def found(self, u):
        if not u:
            self.head.setText("Zugpost ist aktuell"); return
        self.u = u; self.head.setText(f"Version {u['version']} ist verfügbar"); self.notes.setMarkdown(U.news(u["notes"]) or "Keine Angaben zu den Änderungen."); self.notes.show(); self.go.show(); self.no.setText("Überspringen"); can = u["name"] and U.packaged()
        self.info.setText(f"Installiert ist Version {VERSION}. " + (f"Download: {size_text(u['size'])}. " + ("Nach dem Download öffnet sich das Paket, und du ziehst Zugpost in „Programme“." if plat.MAC else "Danach installiert sich die neue Version, und Zugpost startet neu. Angefangene Nachrichten werden als Entwurf gespeichert." if plat.WIN else "Danach wird sie installiert, dafür fragt das System nach deinem Passwort.") if can else "Diese Installation kann sich nicht selbst aktualisieren. Du kannst die Datei auf der Projektseite laden."))
        if not can:
            self.go.setText("Projektseite öffnen"); self.go.clicked.disconnect(); self.go.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(U.PAGE)))

    def load(self):
        self.go.setEnabled(False); self.go.setText("Herunterladen"); self.quiet.hide(); self.head.setText(f"Version {self.u['version']} wird geladen …"); self.bar.setRange(0, 100); self.bar.setValue(0); self.bar.show(); self.no.setText("Abbrechen")
        from shiboken6 import isValid
        ok = lambda f: lambda x: isValid(self) and self.isVisible() and f(x)
        background(self.s, lambda note: U.download(self.s, self.u, note, self.stop.is_set), ok(self.loaded), ok(self.bad), ok(self.bar.setValue))

    def loaded(self, p):
        if not p:
            return
        self.head.setText("Wird installiert …"); self.bar.setRange(0, 0); self.no.setEnabled(False); guarded(self, lambda _: U.install(p), self.done_, self.bad)

    def done_(self, how):
        self.bar.hide(); self.no.setEnabled(True); self.no.setText("Schließen")
        if how == "quit":
            self.head.setText("Zugpost wird gleich neu gestartet …"); return
        if how == "open":
            self.head.setText("Fast fertig"); self.info.setText("Ziehe Zugpost im geöffneten Fenster in „Programme“ und bestätige das Ersetzen. Beende Zugpost vorher und starte es danach neu."); self.go.hide(); return
        self.head.setText(f"Version {self.u['version']} ist installiert"); self.info.setText("Starte Zugpost neu, damit sie benutzt wird."); self.no.setText("Später"); self.go.setText("Jetzt neu starten"); self.go.setEnabled(True); self.go.clicked.disconnect(); self.go.clicked.connect(lambda: (U.restart(), self.accept()))
