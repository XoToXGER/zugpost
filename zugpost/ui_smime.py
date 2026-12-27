"""Einstellungsseite „Verschlüsselung“: Zertifikate für S/MIME verwalten"""
import os
from datetime import datetime
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QInputDialog, QLineEdit, QListWidget, QListWidgetItem, QPushButton
from . import pgp, smime
from .ui_common import *

LIMIT = 1_000_000


def day(t):
    return ".".join(reversed(t.split("-")))


def line(r):
    late = r["until"] < datetime.now().strftime("%Y-%m-%d")
    return f"{r['email']}  ·  {r['name']}\n" + (f"abgelaufen am {day(r['until'])}" if late else f"gültig bis {day(r['until'])}") + f", ausgestellt von {r['issuer']}" + ("" if r["own"] or r["trusted"] else "  ·  noch nicht bestätigt")


def page(dlg, l):
    s = dlg.s; l.addWidget(label("Mit einem Zertifikat (S/MIME) unterschreibst du E-Mails und verschlüsselst sie. In Firmen vergibt es meist die IT, privat gibt es Zertifikate bei verschiedenen Anbietern. Betreff, Absender und Empfänger bleiben auch bei verschlüsselten Mails lesbar.", "dim", True))
    f = dlg.form(l); dlg.ch(f, "link_check", "Vor Links warnen, die woanders hinführen, als im Text steht", True)
    if pgp.available():
        dlg.co(f, "crypt_method", "Bevorzugt", [("smime", "S/MIME"), ("pgp", "PGP")], "smime")
    ws = {}

    def fill():
        for own, w in ws.items():
            w.clear()
            for r in s.all("SELECT * FROM certs WHERE own=? ORDER BY email,until DESC", own):
                i = QListWidgetItem(line(r)); i.setData(Qt.UserRole, r["id"]); w.addItem(i)

    def read(title, kinds):
        p, _ = QFileDialog.getOpenFileName(dlg, title, s.get("save_dir", os.path.expanduser("~")), kinds)
        if not p:
            return
        try:
            with open(p, "rb") as h:
                return h.read(LIMIT)
        except OSError as e:
            tell(dlg, "Zertifikat", f"Die Datei lässt sich nicht lesen: {e.strerror}", True)

    def mine():
        d = read("Eigenes Zertifikat", "Zertifikat mit Schlüssel (*.p12 *.pfx)")
        if d is None:
            return
        pw, ok = QInputDialog.getText(dlg, "Eigenes Zertifikat", "Passwort der Datei:", QLineEdit.Password)
        if not ok:
            return
        try:
            who, kept = smime.import_own(s, d, pw)
        except pgp.PGPError as e:
            tell(dlg, "Zertifikat", str(e), True); return
        fill(); tell(dlg, "Zertifikat", "Bereit für " + ", ".join(who) + "." + ("" if kept else " Der geheime Schlüssel ließ sich nicht im System-Schlüsselbund speichern und gilt nur bis zum Beenden."), not kept)

    def theirs():
        d = read("Zertifikat einer anderen Person", "Zertifikat (*.cer *.crt *.pem *.der)")
        if d is None:
            return
        try:
            who = smime.import_other(s, d)
        except pgp.PGPError as e:
            tell(dlg, "Zertifikat", str(e), True); return
        fill(); tell(dlg, "Zertifikat", "Du kannst jetzt verschlüsselt an " + ", ".join(who) + " schreiben.")

    def gone(own):
        i = ws[own].currentItem()
        if i and ask(dlg, "Zertifikat entfernen", "Das eigene Zertifikat und seinen geheimen Schlüssel entfernen? Damit verschlüsselte Mails kannst du danach nicht mehr lesen. Behalte die .p12-Datei gut geschützt auf." if own else "Dieses Zertifikat entfernen? Verschlüsselt schreiben geht dann erst wieder nach einer neuen signierten Mail.", "Entfernen", danger=True):
            smime.remove(s, i.data(Qt.UserRole)); fill()
    for own, title, add, go, h in ((1, "Eigene Zertifikate", "Importieren (.p12, .pfx) …", mine, 90), (0, "Zertifikate anderer Personen", "Importieren (.cer, .crt) …", theirs, 150)):
        dlg.part(f, title); w = ws[own] = QListWidget(); w.setMaximumHeight(h); w.setAccessibleName(title); w.setWordWrap(True); f.addRow(w); r = QHBoxLayout()
        for t, fn in ((add, go), ("Entfernen …", lambda _=0, own=own: gone(own))):
            b = QPushButton(t); b.clicked.connect(lambda _=0, fn=fn: fn()); r.addWidget(b)
        r.addStretch(); f.addRow(r)
    f.addRow(label("Zertifikate anderer merkt sich Zugpost automatisch, sobald du eine gültig signierte Mail öffnest. Ob ein Zertifikat zurückgerufen wurde, prüft Zugpost nicht. Geheime Schlüssel sind nicht in den Sicherungen enthalten.", "dim", True)); fill()
