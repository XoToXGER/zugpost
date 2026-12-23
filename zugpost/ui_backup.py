"""Sicherungen mit Passwort schützen: Frage beim ersten Start und Dialog in den Einstellungen."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QInputDialog, QLineEdit, QVBoxLayout
from . import crypt, extras
from .ui_common import *

WHAT = [("Worum es geht", "Zugpost legt regelmäßig Sicherungen an. Jede enthält alle Nachrichten, Kalender, Kontakte und Notizen in einer einzigen Datei. Ohne Verschlüsselung kann jeder sie öffnen, der die Datei bekommt."),
        ("Was die Verschlüsselung bewirkt", "Neue Sicherungen lassen sich nur noch mit deinem Passwort öffnen (AES-256). Veränderte oder unvollständige Dateien erkennt Zugpost beim Zurückspielen."),
        ("Wovor sie schützt", "Vor fremdem Zugriff auf Sicherungen, die auf einem USB-Stick, einer externen Festplatte oder in einem Cloud-Ordner liegen, verloren gehen oder gestohlen werden."),
        ("Wovor sie nicht schützt", "Die Nachrichten auf diesem Rechner selbst bleiben unverschlüsselt. Dagegen hilft die Verschlüsselung der Festplatte, zum Beispiel BitLocker, LUKS oder FileVault. Mails werden dadurch auch nicht verschlüsselt verschickt.")]


class CryptDialog(QDialog):
    def __init__(self, main, first=False):
        super().__init__(main); self.main, self.s = main, main.store; on = self.s.get("backup_crypt"); self.setWindowTitle("Sicherungen mit Passwort schützen"); self.resize(600, 0); v = QVBoxLayout(self); v.setSpacing(8)
        v.addWidget(label("Neues Passwort für Sicherungen" if on else "Sicherungen mit einem Passwort schützen?", "h1", True))
        for t, x in WHAT if not on else [("Gut zu wissen", "Das neue Passwort gilt für alle Sicherungen ab jetzt. Ältere Dateien öffnest du weiter mit dem Passwort, mit dem sie angelegt wurden.")]:
            w = label(f"<b>{t}</b><br>{x}", wrap=True); w.setTextFormat(Qt.RichText); v.addWidget(w)
        f = QFormLayout(); v.addLayout(f); self.p, self.q = (QLineEdit(echoMode=QLineEdit.Password) for _ in "12"); self.p.setPlaceholderText("mindestens 10 Zeichen, am besten mehrere Wörter"); f.addRow("Passwort", self.p); f.addRow("Wiederholen", self.q); show = QCheckBox("Passwort anzeigen"); show.toggled.connect(lambda x: [e.setEchoMode(QLineEdit.Normal if x else QLineEdit.Password) for e in (self.p, self.q)]); f.addRow("", show)
        self.noted = QCheckBox("Ich habe das Passwort notiert oder in einem Passwortmanager gespeichert."); v.addWidget(self.noted); v.addWidget(label("Ohne das Passwort kann niemand die Sicherungen öffnen, auch du nicht. Es gibt keine Möglichkeit, es zurückzusetzen.", "dim", True))
        self.old = extras.plain_backups(self.s); n = len(self.old); self.drop = QCheckBox(f"Die {n} alten unverschlüsselten automatischen Sicherungen löschen" if n != 1 else "Die alte unverschlüsselte automatische Sicherung löschen"); why = label("Das passiert erst, wenn die erste verschlüsselte angelegt und geprüft ist.", "dim", True); why.setVisible(n > 0); self.drop.setVisible(bool(self.old)); v.addWidget(self.drop); v.addWidget(why)
        self.msg = label("", wrap=True); v.addWidget(self.msg); bb = QDialogButtonBox(); self.go = bb.addButton("Passwort ändern" if on else "Verschlüsselung einrichten", QDialogButtonBox.AcceptRole); no = bb.addButton("Jetzt nicht" if first else "Abbrechen", QDialogButtonBox.RejectRole); no.setAutoDefault(False); bb.accepted.connect(self.accept); bb.rejected.connect(self.reject); v.addWidget(bb)
        if first:
            v.addWidget(label("Du kannst das jederzeit nachholen: Einstellungen > Daten > Sicherungen mit Passwort.", "dim", True))

    def showEvent(self, e):
        super().showEvent(e); self.fit()

    def fit(self):
        """Umbrochene Texte ganz zeigen: Qt rechnet Fenster sonst zu niedrig."""
        self.ensurePolished(); l = self.layout(); b = 620 - l.contentsMargins().left() - l.contentsMargins().right()
        for x in self.findChildren(QLabel):
            if x.wordWrap():
                x.setFixedHeight(x.heightForWidth(b) if x.text() else 0)
        l.activate(); self.setFixedWidth(620); self.resize(620, l.minimumSize().height())

    def accept(self):
        p = self.p.text(); e = crypt.weak(p) or ("Die beiden Passwörter sind nicht gleich." if p != self.q.text() else "" if self.noted.isChecked() else "Bitte bestätige, dass du das Passwort notiert hast.")
        if e:
            self.msg.setText(e); self.fit(); return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            ok = crypt.enable(self.s, crypt.derive(p))
        finally:
            QApplication.restoreOverrideCursor()
        self.s.set("backup_drop_plain", self.drop.isVisibleTo(self) and self.drop.isChecked()); self.p.clear(); self.q.clear()
        if not ok:
            tell(self, "Schlüsselbund", "Der Schlüssel konnte nicht im System-Schlüsselbund gespeichert werden. Automatische Sicherungen klappen deshalb nur bis zum Beenden von Zugpost. Richte KWallet oder GNOME-Schlüsselbund ein und lege das Passwort dann neu fest.", True)
        if self.s.get("auto_backup", 7) and self.s.one("SELECT 1 FROM messages UNION SELECT 1 FROM events UNION SELECT 1 FROM contacts"):
            self.main.engine.auto_backup(True)
        super().accept()


def first_question(main):
    """Einmal fragen, auch nach einem Update von einer älteren Version."""
    if main.store.get("backup_asked") or main.store.get("backup_crypt"):
        return
    d = CryptDialog(main, True); d.exec(); main.store.set("backup_asked", True)


def turn_off(parent, s):
    if ask(parent, "Verschlüsselung ausschalten", "Neue Sicherungen sind dann wieder für jeden lesbar, der die Datei bekommt. Vorhandene verschlüsselte Sicherungen öffnest du weiter mit deinem Passwort.", "Ausschalten", danger=True):
        crypt.disable(s); return True


def unlock(parent, store, path):
    """Schlüssel für eine Sicherung: None = unverschlüsselt, False = abgebrochen"""
    salt = crypt.salt_of(path)
    if salt is None:
        return None
    try:
        k = crypt.key(store)
    except OSError:
        k = None
    if k and crypt.fits(path, k):
        return k
    text = "Diese Sicherung ist verschlüsselt.\nPasswort:"
    while True:
        p, ok = QInputDialog.getText(parent, "Sicherung öffnen", text, QLineEdit.Password)
        if not ok:
            return False
        k = crypt.derive(p, salt)
        if crypt.fits(path, k):
            return k
        text = "Das Passwort stimmt nicht, oder die Datei ist beschädigt.\nPasswort:"
