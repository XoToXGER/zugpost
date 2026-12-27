"""Freigegebene Postfächer (Shared Mailboxes): eigenes Konto wählen, Adresse eintragen, fertig."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QFormLayout, QLineEdit, QVBoxLayout
from . import mailutil as mu, net
from .ui_common import *
from .ui_misc import boxes
from .ui_settings import PROVIDERS

NO = {"microsoft": "Private Konten bei outlook.com und live.de kennen keine freigegebenen Postfächer. Das gibt es nur bei Microsoft 365 und Exchange, also bei Firmen, Schulen und Vereinen.",
      "google": "Google öffnet delegierte Postfächer nur im Browser, nicht für Mailprogramme. Du kannst das andere Postfach nur als eigenes Konto einrichten."}


def owners(s):
    return s.all("SELECT * FROM accounts WHERE kind='imap' AND proto!='pop3' AND owner=0 ORDER BY position,id")


def kind(a):
    d = a["email"].split("@")[-1].lower(); p = next((k for k, v in PROVIDERS.items() if d in v[1]), "")
    return p if p in NO else "google" if "gmail" in (a["imap_host"] or "") else "365" if a["auth"] == "microsoft" else ""


class SharedDialog(QDialog):
    def __init__(self, main, acc=None):
        super().__init__(main); self.main, self.s, self.acc = main, main.store, dict(acc) if acc else {}; a = self.acc; self.setWindowTitle("Freigegebenes Postfach bearbeiten" if a else "Freigegebenes Postfach öffnen"); self.resize(560, 420); v = QVBoxLayout(self)
        v.addWidget(label("Ein freigegebenes Postfach wie info@ oder support@ nutzen mehrere Personen gemeinsam. Zugpost öffnet es mit deiner eigenen Anmeldung, ein weiteres Passwort brauchst du nicht.", "dim", True)); f = self.f = QFormLayout(); v.addLayout(f)
        self.own = combo([(x["id"], f"{x['name']}") for x in owners(self.s)], a.get("owner")); f.addRow("Über mein Konto", self.own); self.own.setEnabled(not a)
        self.mail = QComboBox(); self.mail.setEditable(True); self.mail.setEditText(a.get("email", "")); self.mail.lineEdit().setPlaceholderText("info@firma.example"); f.addRow("Adresse des Postfachs", self.mail); self.mail.setEnabled(not a)
        self.find = button("search", "Der Server nennt die Postfächer, die für dich freigegeben sind", self.search, "Freigegebene Postfächer suchen"); f.addRow("", self.find)
        self.real = QLineEdit(a.get("realname") or "", placeholderText="z. B. Support-Team"); f.addRow("Absendername", self.real); self.name = QLineEdit(a.get("name") or "", placeholderText="wie die Adresse"); f.addRow("Anzeigen als", self.name)
        self.days = combo([(30, "1 Monat"), (90, "3 Monate"), (365, "1 Jahr"), (0, "Alles")], a.get("sync_days", 90)); f.addRow("Nachrichten laden", self.days)
        self.how = combo([(0, "als dieses Postfach (Recht „Senden als“)"), (1, "in meinem Namen für das Postfach („im Auftrag von“)")], a.get("behalf", 0)); f.addRow("Senden", self.how)
        self.sent = QCheckBox("Gesendetes im freigegebenen Postfach ablegen, damit alle es sehen"); self.sent.setChecked(bool(a.get("save_sent", 1))); f.addRow("", self.sent)
        special = a and not a["root"] and a["auth"] != "microsoft"; self.login = QLineEdit(a["username"] if special else "", placeholderText="nur ausfüllen, wenn die IT dir einen genannt hat"); f.addRow("Anmeldename", self.login)
        self.hint = label("", "dim", True); v.addWidget(self.hint); self.msg = label("", wrap=True); self.msg.setTextInteractionFlags(Qt.TextSelectableByMouse); v.addWidget(self.msg); v.addStretch(); self.bb = boxes(self, "Prüfen und speichern"); v.addWidget(self.bb); self.force = None; self.own.currentIndexChanged.connect(self.show_kind); self.show_kind()

    def owner(self):
        return self.s.one("SELECT * FROM accounts WHERE id=?", self.own.currentData())

    def show_kind(self, *_):
        k = kind(self.owner()); self.f.setRowVisible(self.find, not k and not self.acc); self.f.setRowVisible(self.login, not k); self.msg.setText("")
        self.hint.setText(NO.get(k) or ("Voraussetzung bei Microsoft 365: Die IT hat dir für dieses Postfach „Vollzugriff“ und „Senden als“ gegeben, und zwar dir persönlich. Rechte über eine Gruppe reichen Microsoft beim Zugriff von Mailprogrammen oft nicht." if k == "365" else "Voraussetzung: Das Postfach ist auf dem Mailserver für dich freigegeben."))

    def search(self):
        o = dict(self.owner()); self.msg.setText("Der Server wird gefragt …"); self.find.setEnabled(False)

        def t(_):
            c = net.imap_connect(o)
            try:
                return net.shared_roots(c, o)
            finally:
                c.logout()

        def done(r):
            self.find.setEnabled(True); now = self.mail.currentText(); self.mail.clear(); self.mail.addItems(sorted(r, key=str.lower)); self.mail.setEditText(now or (sorted(r, key=str.lower)[0] if r else "")); self.msg.setText(f"{len(r)} Postfach/Postfächer gefunden. Wähle oben eines aus." if r else "Der Server nennt keine freigegebenen Postfächer. Trage die Adresse von Hand ein.")
        background(self.s, t, done, lambda e: (self.find.setEnabled(True), self.msg.setText(net.friendly(e))))

    def accept(self):
        e = self.mail.currentText().strip(); o = dict(self.owner()); k = kind(o)
        if k in NO:
            self.msg.setText("Mit diesem Konto geht das nicht."); return
        if not mu.valid_address(e):
            self.msg.setText("Bitte die Adresse des freigegebenen Postfachs eintragen."); return
        if self.s.one("SELECT 1 FROM accounts WHERE kind='imap' AND email=? COLLATE NOCASE AND id!=?", e, self.acc.get("id", 0)):
            self.msg.setText("Dieses Postfach ist schon eingerichtet."); return
        d = {k: o[k] for k in ("imap_host", "imap_port", "imap_sec", "smtp_host", "smtp_port", "smtp_sec", "auth", "oauth_client")}; login = self.login.text().strip()
        d.update(kind="imap", owner=o["id"], email=e, realname=self.real.text().strip(), name=self.name.text().strip() or e, sync_days=self.days.currentData(), save_sent=int(self.sent.isChecked()), behalf=self.how.currentData(), smtp_user=o["username"], color=self.acc.get("color") or o["color"], position=self.acc.get("position", o["position"]))
        key = (e.lower(), login, o["id"]); self.bb.setEnabled(False); self.msg.setText("Zugriff wird geprüft …")

        def t(_):
            d["username"], d["root"] = net.shared_find(o, e, login); x = dict(d, id=0)
            if o["auth"] == "microsoft":
                net.access_token(o)  # eigene Anmeldung abgelaufen? Dann sagt das die Meldung.
            try:
                c = net.imap_connect(x)
            except net.AuthError as err:
                raise net.AuthError(f"Der Server lässt dich nicht in „{e}“. Stimmt die Adresse, und hat die IT dir Vollzugriff gegeben? Neue Rechte wirken manchmal erst nach einer Stunde.\n({err})")
            c.logout()
            try:
                net.smtp_connect(x).quit()
            except Exception as err:
                return net.friendly(err)

        def done(err):
            self.bb.setEnabled(True)
            if err and self.force != key:
                self.force = key; self.msg.setText(f"Lesen klappt, Senden noch nicht: {err}\nZum Öffnen ohne Senden noch einmal auf „Prüfen und speichern“ klicken."); return
            if self.acc:
                self.s.update("accounts", self.acc["id"], **d)
            else:
                self.s.insert("accounts", **d)
            QDialog.accept(self)
        background(self.s, t, done, lambda x: (self.bb.setEnabled(True), self.msg.setText(net.friendly(x))))
