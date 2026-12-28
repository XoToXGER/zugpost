"""Outlook-Kalender verbinden und trennen."""
import time, webbrowser
from PySide6.QtWidgets import QDialog, QFormLayout, QHBoxLayout, QLineEdit, QListWidget, QPushButton, QVBoxLayout
from . import gcal, msgraph, net
from .ui_common import *


class OutlookDialog(QDialog):
    closed = False

    def __init__(self, main):
        super().__init__(main); self.main, self.s = main, main.store; self.setWindowTitle("Outlook-Kalender"); self.resize(560, 380); v = QVBoxLayout(self); self.acc = msgraph.accounts(self.s)
        if self.acc:
            v.addWidget(label("Verbunden", "h1")); self.l = QListWidget(); self.l.setMaximumHeight(90); [self.l.addItem(a) for a in self.acc]; self.l.setCurrentRow(0); v.addWidget(self.l); h = QHBoxLayout(); v.addLayout(h)
            for t, f in (("Neu anmelden", self.again), ("Verbindung trennen …", self.off)):
                b = QPushButton(t); b.clicked.connect(lambda _=0, f=f: f()); h.addWidget(b)
            h.addStretch()
        v.addWidget(label("Weiteres Konto verbinden" if self.acc else "Konto verbinden", "h1")); v.addWidget(label("Termine gleichen sich danach in beide Richtungen ab. Microsoft fragt dich im Browser, ob Zugpost deine Kalender lesen und ändern darf. Bei einem Firmenkonto muss das eventuell erst die IT freigeben.", wrap=True))
        f = QFormLayout(); v.addLayout(f); self.known = [a for a in self.s.all("SELECT * FROM accounts WHERE auth='microsoft' AND owner=0 ORDER BY position,id") if a["oauth_client"]]; free = [a for a in self.known if (a["username"] or a["email"]).lower() + msgraph.MARK not in self.acc]
        self.pick = combo([(a["id"], a["username"] or a["email"]) for a in free] + [(0, "Anderes Konto …")], free[0]["id"] if free else 0); f.addRow("Konto", self.pick); self.mail = QLineEdit(placeholderText="name@outlook.com"); f.addRow("Adresse", self.mail); self.client = QLineEdit(self.known[0]["oauth_client"] if self.known else "", placeholderText="Anwendungs-ID aus der App-Registrierung"); f.addRow("Client-ID", self.client)
        self.f = f; self.pick.currentIndexChanged.connect(self.chosen); self.chosen(); self.b = QPushButton("Anmelden und verbinden"); self.b.setObjectName("primary"); self.b.clicked.connect(self.go); v.addWidget(self.b); self.msg = label("", wrap=True); self.msg.setTextInteractionFlags(Qt.TextSelectableByMouse); v.addWidget(self.msg); v.addStretch()
        h = QHBoxLayout(); h.addStretch(); c = QPushButton("Schließen"); c.clicked.connect(self.reject); h.addWidget(c); v.addLayout(h)

    def chosen(self, *_):
        [self.f.setRowVisible(w, not self.pick.currentData()) for w in (self.mail, self.client)]

    def go(self):
        a = next((a for a in self.known if a["id"] == self.pick.currentData()), None); user, cl = (a["username"] or a["email"], a["oauth_client"]) if a else (self.mail.text().strip(), self.client.text().strip())
        if "@" not in user or not cl:
            self.msg.setText("Bitte Adresse und Client-ID eintragen. Die Client-ID bekommst du beim Einrichten deines Microsoft-Kontos unter Einstellungen > Konten."); return
        self.start(cl, user)

    def again(self):
        import json
        try:
            c = json.loads(net.secret_get(f"graph-{self.l.currentItem().text()}") or ""); self.start(c["client"], c["user"])
        except (ValueError, KeyError):
            self.msg.setText("Die Angaben zur Anmeldung fehlen. Trenne die Verbindung und richte sie neu ein.")

    def start(self, cl, user):
        self.b.setEnabled(False); self.msg.setText("Anmeldung wird vorbereitet …")

        def started(r):
            self.msg.setText(f"Öffne {r['verification_uri']} und gib dort den Code {r['user_code']} ein, er liegt schon in der Zwischenablage. Melde dich mit {user} an. Ist im Browser ein anderes Microsoft-Konto angemeldet, nimm ein privates Fenster. Zugpost wartet auf die Bestätigung.")
            QApplication.clipboard().setText(r["user_code"]); webbrowser.open(r["verification_uri"]); end = time.time() + int(r.get("expires_in", 900))

            def wait(_):
                while time.time() < end and not self.closed:
                    time.sleep(int(r.get("interval", 5)) + 1); t = net.ms_poll(cl, r["device_code"], user)
                    if t:
                        return msgraph.connect(self.s, cl, user, t)
                raise net.AuthError("Die Anmeldung wurde nicht rechtzeitig bestätigt.")
            background(self.s, wait, done, fail)

        def done(r):
            acc, ok = r; gcal.note(self.s, acc, ""); self.main.engine.google()
            if self.closed:
                return
            self.b.setEnabled(True); self.msg.setText(f"Verbunden mit {acc}. Die Termine werden geladen.")
            if not ok:
                tell(self, "Schlüsselbund", "Die Anmeldung konnte nicht dauerhaft gespeichert werden und gilt nur bis zum Beenden. Richte KWallet oder den GNOME-Schlüsselbund ein.", True)

        def fail(e):
            if not self.closed:
                self.b.setEnabled(True); self.msg.setText(str(e) if isinstance(e, (gcal.GAuthError, gcal.GError, net.AuthError)) else net.friendly(e))
        background(self.s, lambda _: net.ms_start(cl, user, msgraph.SCOPE), started, fail)

    def off(self):
        a = self.l.currentItem().text(); n = self.s.one("SELECT COUNT(*) FROM events WHERE dirty=1 AND calendar_id IN (SELECT id FROM calendars WHERE gacc=?)", a)[0]
        if ask(self, "Verbindung trennen", f"{a} trennen? Die Termine verschwinden hier, in Outlook bleiben sie erhalten." + (f"\n{n} noch nicht übertragene Änderung(en) gehen verloren." if n else ""), "Trennen", danger=True):
            self.main.engine.google_stop(); background(self.s, lambda _: msgraph.disconnect(self.s, a), lambda _: self.accept(), lambda e: self.msg.setText(str(e)))

    def done(self, r):
        self.closed = True; super().done(r)
