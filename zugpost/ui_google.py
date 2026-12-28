"""Google-Verbindung einrichten und Konflikte entscheiden."""
import json, os, webbrowser
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout
from . import gcal, net
from .ui_common import *

STEPS = [("Bei Google Cloud ein Projekt anlegen und darin die Google Calendar API einschalten.", "API-Seite öffnen", "https://console.cloud.google.com/apis/library/calendar-json.googleapis.com"),
         ("Zustimmungsbildschirm einrichten: beliebiger Name, Zielgruppe „Extern“. Danach unter Zielgruppe „App veröffentlichen“. Bleibt die App auf „Test“, läuft die Anmeldung alle 7 Tage ab.", "Anmeldung einrichten", "https://console.cloud.google.com/auth/overview"),
         ("Client vom Typ „Desktop-App“ erstellen und die JSON-Datei herunterladen.", "Clients öffnen", "https://console.cloud.google.com/auth/clients")]


class GoogleDialog(QDialog):
    def __init__(self, main):
        super().__init__(main); self.main, self.s, self.login = main, main.store, None; self.setWindowTitle("Google-Kalender"); self.resize(600, 480); v = QVBoxLayout(self); self.acc = self.s.get("google_accounts", [])
        if self.acc:
            v.addWidget(label("Verbunden", "h1")); self.l = QListWidget(); self.l.setMaximumHeight(90); [self.l.addItem(a) for a in self.acc]; self.l.setCurrentRow(0); v.addWidget(self.l); h = QHBoxLayout(); v.addLayout(h)
            for t, f in (("Neu anmelden", self.again), ("Verbindung trennen …", self.off)):
                b = QPushButton(t); b.clicked.connect(lambda _=0, f=f: f()); h.addWidget(b)
            h.addStretch()
        v.addWidget(label("Einmalige Einrichtung bei Google" if not self.acc else "Weiteres Konto verbinden", "h1"))
        for i, (t, b, u) in enumerate(STEPS):
            h = QHBoxLayout(); v.addLayout(h); h.addWidget(label(f"{i + 1}. {t}", wrap=True), 1); x = QPushButton(b); x.setFixedWidth(150); x.clicked.connect(lambda _=0, u=u: webbrowser.open(u)); h.addWidget(x)
        v.addWidget(label("4. Datei auswählen und im Browser anmelden. Google warnt vor einer nicht geprüften App: Das ist deine eigene. Über „Erweitert“ geht es weiter. Setze beide Häkchen für den Kalender.", wrap=True)); self.b = QPushButton("Datei wählen und verbinden …"); self.b.setObjectName("primary"); self.b.clicked.connect(self.pick); v.addWidget(self.b); self.msg = label("", wrap=True); self.msg.setTextInteractionFlags(Qt.TextSelectableByMouse); v.addWidget(self.msg); v.addStretch()
        h = QHBoxLayout(); h.addStretch(); c = QPushButton("Schließen"); c.clicked.connect(self.reject); h.addWidget(c); v.addLayout(h)

    def pick(self):
        f, _ = QFileDialog.getOpenFileName(self, "Client-Datei von Google", self.s.get("save_dir", os.path.expanduser("~")), "Client-Datei (*.json)")
        if f:
            try:
                self.start(*gcal.read_client(f))
            except gcal.GAuthError as e:
                self.msg.setText(str(e))

    def again(self):
        a = self.l.currentItem().text()
        try:
            c = gcal.creds(a); self.start(c["client_id"], c["client_secret"], a)
        except gcal.GAuthError:
            self.msg.setText("Die Zugangsdaten fehlen. Bitte die Client-Datei erneut auswählen.")

    def start(self, cid, sec, hint=""):
        self.login = gcal.Login(cid, sec, hint); self.b.setEnabled(False); self.msg.setText("Warte auf die Anmeldung im Browser …"); webbrowser.open(self.login.url)

        def done(r):
            acc, ok = r; gcal.note(self.s, acc, ""); self.b.setEnabled(True); self.msg.setText(f"Verbunden mit {acc}. Die Termine werden geladen.")
            if hint and acc != hint:
                tell(self, "Anderes Konto", f"Du hast dich mit {acc} angemeldet, nicht mit {hint}.")
            if not ok:
                tell(self, "Schlüsselbund", "Die Anmeldung konnte nicht dauerhaft gespeichert werden und gilt nur bis zum Beenden. Richte KWallet oder den GNOME-Schlüsselbund ein.", True)
            self.main.engine.google()

        def fail(e):
            self.b.setEnabled(True); self.msg.setText(str(e) if isinstance(e, (gcal.GAuthError, gcal.GError)) else net.friendly(e))
        lo = self.login; background(self.s, lambda _: gcal.connect(self.s, cid, sec, lo.wait()), done, fail)

    def off(self):
        a = self.l.currentItem().text(); n = gcal.pending(self.s)
        if ask(self, "Verbindung trennen", f"{a} trennen? Die Termine verschwinden hier, bei Google bleiben sie erhalten." + (f"\n{n} noch nicht übertragene Änderung(en) gehen verloren." if n else ""), "Trennen", danger=True):
            self.main.engine.google_stop(); background(self.s, lambda _: gcal.disconnect(self.s, a), lambda _: (self.main.cal.load_cals(), self.main.cal.refresh(), self.main.cal.show_state(), self.accept()), lambda e: self.msg.setText(str(e)))

    def done(self, r):
        if self.login:
            self.login.cancelled = True
        super().done(r)


class ConflictDialog(QDialog):
    def __init__(self, main):
        super().__init__(main); self.main, self.s = main, main.store; self.setWindowTitle("Konflikte im Kalender"); self.resize(620, 420); v = QVBoxLayout(self); v.addWidget(label("Diese Änderungen konnten nicht übernommen werden. Im Kalender steht derzeit die Fassung vom Server. Deine ist hier gesichert.", wrap=True)); self.l = QListWidget(); self.l.setWordWrap(True); self.l.currentItemChanged.connect(self.show_one); v.addWidget(self.l); self.t = label("", wrap=True); v.addWidget(self.t); h = QHBoxLayout(); v.addLayout(h)
        for t, m in (("Meine Fassung übernehmen", True), ("Fassung vom Server behalten", False)):
            b = QPushButton(t); b.clicked.connect(lambda _=0, m=m: self.decide(m)); h.addWidget(b)
        h.addStretch(); c = QPushButton("Später"); c.clicked.connect(self.reject); h.addWidget(c); self.fill()

    def fill(self):
        self.l.clear()
        for c in self.s.all("SELECT * FROM gconflicts ORDER BY id"):
            i = QListWidgetItem(f"{json.loads(c['mine'])['summary']}\n{c['reason']}"); i.setData(Qt.UserRole, c["id"]); self.l.addItem(i)
        self.l.setCurrentRow(0) if self.l.count() else self.accept()

    def show_one(self, *_):
        c = self.s.one("SELECT * FROM gconflicts WHERE id=?", self.l.currentItem().data(Qt.UserRole)) if self.l.currentItem() else None
        if c:
            d = lambda e: f"{e['summary']}, {self.main.cal.describe(e)}" + (f", {e['location']}" if e["location"] else ""); g = self.s.one("SELECT * FROM events WHERE calendar_id=? AND gid=?", c["calendar_id"], c["gid"]) if c["gid"] else None; self.t.setText(f"Deine Fassung: {d(json.loads(c['mine']))}\nBei {gcal.service(self.s, c['calendar_id']) or 'Google'}: {d(g) if g else 'nicht vorhanden'}")

    def decide(self, mine):
        if self.l.currentItem():
            gcal.resolve(self.s, self.l.currentItem().data(Qt.UserRole), mine); self.fill(); self.main.cal.load_cals(); self.main.cal.refresh()
