"""Einrichtungs-Assistent: fragt nach der Art des Kontos und führt bei Google und Microsoft durch die einmalige Einrichtung."""
import os, re, webbrowser
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QHBoxLayout, QLineEdit, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QVBoxLayout, QWidget
from . import gcal
from .ui_common import *
from .ui_ki import hint

GUID = re.compile(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
RIGHTS = "IMAP.AccessAsUser.All, SMTP.Send, offline_access"
MAIL = """Hallo,

für meine E-Mails möchte ich das Programm Zugpost nutzen. Damit es sich bei unserem Microsoft 365 anmelden darf, muss es dort einmal registriert werden. Das kann nur die Administration, deshalb bitte ich euch um Hilfe. Es dauert etwa 10 Minuten.

1. App-Registrierung (https://entra.microsoft.com > App-Registrierungen > Neue Registrierung)
   - Name: Zugpost
   - Kontotyp: nur Konten in diesem Organisationsverzeichnis
   - Umleitungs-URI: leer lassen
2. Authentifizierung: „Öffentliche Clientflüsse zulassen“ auf Ja (Anmeldung mit Gerätecode)
3. API-Berechtigungen > Microsoft Graph > Delegierte Berechtigungen: {rights}
   Danach bitte die Administratorzustimmung erteilen.
4. Für mein Postfach IMAP und „Authentifiziertes SMTP“ einschalten.

Danach brauche ich nur die „Anwendungs-ID (Client)“ der Registrierung.

Zur Einordnung: Zugpost ist ein Mailprogramm auf meinem Rechner und verbindet sich direkt mit Microsoft. Es bekommt kein Client-Geheimnis und nur delegierte Rechte. Es sieht also ausschließlich Postfächer, auf die ich selbst Zugriff habe. Falls eine Regel für bedingten Zugriff die Anmeldung per Gerätecode sperrt, sagt mir bitte Bescheid, was bei euch möglich ist.

Vielen Dank und viele Grüße
{name}"""

# Ein Schritt: (Überschrift, [Absätze], [(Knopf, Adresse)], [(Beschriftung, Text zum Kopieren)], Eingabe am Ende)
REG = "https://entra.microsoft.com/#view/Microsoft_AAD_RegisteredApps/ApplicationsListBlade"
WORK = [("Name", "Zugpost")]
FLOW = ("Anmeldung mit Code erlauben", ["Öffne in deiner neuen App-Registrierung links „Authentifizierung“.", "Stelle „Öffentliche Clientflüsse zulassen“ auf „Ja“ und speichere. Je nach Ansicht findest du den Schalter ganz unten oder unter „Einstellungen“."], [("App-Registrierungen öffnen", REG)], [], None)
ID = ("Client-ID eintragen", ["Auf der Übersichtsseite der App-Registrierung steht die „Anwendungs-ID (Client)“. Kopiere sie und füge sie hier ein. Sie ist kein Passwort, du darfst sie weitergeben."], [("App-Registrierungen öffnen", REG)], [], "client")
STEPS = {
    "google": [
        ("Projekt bei Google anlegen", ["Google verlangt, dass jedes Mailprogramm angemeldet ist. Du legst dafür einmalig ein eigenes kostenloses Projekt an. Danach brauchst du kein App-Passwort mehr.", "Melde dich mit deinem Google-Konto an, erstelle das Projekt und schalte die beiden Schnittstellen ein."], [("1. Projekt erstellen", "https://console.cloud.google.com/projectcreate"), ("2. Gmail API einschalten", "https://console.cloud.google.com/apis/library/gmail.googleapis.com"), ("3. Google Calendar API einschalten", "https://console.cloud.google.com/apis/library/calendar-json.googleapis.com")], [("Projektname", "Zugpost")], None),
        ("Anmeldeseite einrichten", ["Trage als App-Namen „Zugpost“ und als Kontakt deine eigene Adresse ein. Wähle als Zielgruppe „Extern“.", "Wichtig: Klicke danach unter „Zielgruppe“ auf „App veröffentlichen“. Sonst läuft deine Anmeldung alle 7 Tage ab. Eine Prüfung durch Google musst du nicht beantragen."], [("1. Anmeldeseite einrichten", "https://console.cloud.google.com/auth/overview"), ("2. App veröffentlichen", "https://console.cloud.google.com/auth/audience")], [("App-Name", "Zugpost")], None),
        ("Zugangsdatei herunterladen", ["Wähle „Client erstellen“ und als Typ „Desktop-App“. Lade danach die JSON-Datei herunter.", "Wähle die Datei hier aus. Zugpost legt die Angaben im Schlüsselspeicher deines Systems ab, danach kannst du sie löschen. Gib sie nicht weiter."], [("Client erstellen", "https://console.cloud.google.com/auth/clients")], [("Name", "Zugpost")], "gfile")],
    "msprivat": [
        ("Kostenloses Azure-Konto anlegen", ["Microsoft verlangt, dass jedes Mailprogramm registriert ist. Du machst das einmal, danach gilt es für alle deine Microsoft-Konten.", "Die Registrierung geht nur mit einem Azure-Konto. Es ist kostenlos, Microsoft fragt aber meist eine Kreditkarte zur Prüfung ab. Melde dich mit deinem Microsoft-Konto an. Hast du schon ein Azure-Konto, geh einfach weiter."], [("Azure-Konto anlegen", "https://azure.microsoft.com/free")], [], None),
        ("Zugpost registrieren", ["Klicke auf „Neue Registrierung“ und trage den Namen ein.", "Wähle als Kontotyp die Möglichkeit mit Organisationen und persönlichen Microsoft-Konten. Die Umleitungs-URI lässt du leer. Klicke dann auf „Registrieren“."], [("App-Registrierungen öffnen", REG)], WORK, None),
        FLOW,
        ("IMAP im Postfach einschalten", ["Öffne dein Postfach im Browser: Einstellungen > E-Mail > Weiterleitung und IMAP. Schalte dort IMAP ein.", "Hast du mehrere Microsoft-Konten, mach das bei jedem."], [("Outlook.com öffnen", "https://outlook.live.com/mail/")], [], None),
        ID],
    "msadmin": [
        ("Zugpost registrieren", ["Melde dich mit deinem Administratorkonto an und klicke auf „Neue Registrierung“.", "Kontotyp: nur Konten in diesem Organisationsverzeichnis. Willst du mit derselben ID auch private Konten nutzen, wähle Organisationen und persönliche Microsoft-Konten. Die Umleitungs-URI bleibt leer."], [("App-Registrierungen öffnen", REG)], WORK, None),
        FLOW,
        ("Berechtigungen geben", ["Öffne in der App-Registrierung „API-Berechtigungen“ > „Berechtigung hinzufügen“ > Microsoft Graph > „Delegierte Berechtigungen“. Suche die drei Namen und hake sie an.", "Klicke danach auf „Administratorzustimmung erteilen“."], [("App-Registrierungen öffnen", REG)], [(x, x) for x in RIGHTS.split(", ")], None),
        ("Postfach freigeben", ["Öffne im Admin Center Benutzer > Aktive Benutzer, wähle dich aus und öffne den Reiter „E-Mail“. Unter „E-Mail-Apps verwalten“ hakst du IMAP und „Authentifiziertes SMTP“ an.", "Sperrt eine Regel für bedingten Zugriff den Gerätecode, brauchst du dort eine Ausnahme."], [("Admin Center öffnen", "https://admin.microsoft.com/#/users")], [], None),
        ID],
    "msit": [
        ("Mail an deine IT", ["Nur die IT deiner Firma oder Schule kann Zugpost freigeben. Die Mail mit allen Angaben ist fertig. Passe sie gern an."], [], [], "itmail"),
        ("Client-ID eintragen", ["Sobald die IT dir die „Anwendungs-ID (Client)“ geschickt hat, fügst du sie hier ein. Bis dahin kannst du das Fenster schließen, Zugpost merkt sich die Stelle."], [], [], "client")]}
NAME = {"google": "Google", "msprivat": "Microsoft privat", "msadmin": "Microsoft 365 als Administrator", "msit": "Microsoft 365 über deine IT"}


class Setup(QDialog):
    """exec() == 1: weiter mit self.preset im Kontofenster; self.shared: freigegebenes Postfach gewünscht"""
    def __init__(self, main):
        super().__init__(main); self.main, self.s, self.kind, self.step, self.preset, self.shared = main, main.store, None, 0, None, False; self.setWindowTitle("E-Mail-Konto hinzufügen"); self.resize(620, 560); v = QVBoxLayout(self); v.setContentsMargins(20, 16, 20, 14); self.head = label("", "h1", True); v.addWidget(self.head); self.bar = QProgressBar(); self.bar.setTextVisible(False); self.bar.setFixedHeight(5); v.addWidget(self.bar); self.sc = QScrollArea(); self.sc.setWidgetResizable(True); self.sc.setFrameShape(QScrollArea.NoFrame); v.addWidget(self.sc, 1); self.err = label("", wrap=True); v.addWidget(self.err)
        h = QHBoxLayout(); v.addLayout(h); self.back = QPushButton("Zurück"); self.back.clicked.connect(self.prev); h.addWidget(self.back); h.addStretch(); c = QPushButton("Schließen"); c.clicked.connect(self.reject); h.addWidget(c); self.next = QPushButton("Weiter"); self.next.setObjectName("primary"); self.next.setDefault(True); self.next.clicked.connect(self.forward); h.addWidget(self.next); self.choose()

    def page(self, title, step=None, of=0):
        w = QWidget(); l = QVBoxLayout(w); l.setContentsMargins(0, 8, 8, 0); l.setSpacing(10); self.head.setText(title); self.err.setText(""); self.bar.setVisible(step is not None); self.next.setVisible(step is not None); self.back.setVisible(step is not None or self.kind is not None)
        if step is not None:
            self.bar.setRange(0, of); self.bar.setValue(step + 1); l.addWidget(label(f"{NAME[self.kind]}, Schritt {step + 1} von {of}", "dim"))
        self.sc.setWidget(w); return l

    def tile(self, l, title, text, go):
        b = QPushButton(); b.setAccessibleName(title); b.setAccessibleDescription(text); b.setCursor(Qt.PointingHandCursor); b.setStyleSheet("text-align:left"); h = QVBoxLayout(b); h.setContentsMargins(14, 9, 14, 9); h.setSpacing(1); t = label(title); f = t.font(); f.setBold(True); t.setFont(f); d = label(text, "dim", True)
        for x in (t, d):
            x.setAttribute(Qt.WA_TransparentForMouseEvents); h.addWidget(x)
        b.setMinimumHeight(62); b.clicked.connect(go); l.addWidget(b); return b

    # Auswahl
    def choose(self):
        self.kind = None; l = self.page("Was für ein Konto ist es?"); st = self.s.get("setup_state") or {}
        if st.get("kind") in STEPS:
            self.tile(l, f"Weitermachen: {NAME[st['kind']]}", f"Du warst bei Schritt {st['step'] + 1} von {len(STEPS[st['kind']])}.", lambda: self.start(st["kind"], st["step"]))
        self.tile(l, "Google", "Gmail und Google Workspace, auf Wunsch gleich mit Kalender", lambda: self.finish("google") if gcal.client(self.s) else self.google())
        self.tile(l, "Microsoft privat", "outlook.de, outlook.com, live.de, Hotmail, Microsoft 365 Personal, Family und Single", lambda: self.known("msprivat")); self.tile(l, "Microsoft 365 Firma oder Schule", "Konto mit der Adresse deiner Firma, Schule oder deines Vereins", self.company)
        self.tile(l, "Anderer Anbieter", "GMX, WEB.DE, T-Online, iCloud, eigener Server und alle anderen", lambda: self.finish("other"))
        if self.s.one("SELECT 1 FROM accounts WHERE kind='imap'"):
            self.tile(l, "Freigegebenes Postfach", "zum Beispiel info@ oder support@, das mehrere gemeinsam nutzen", self.pick_shared)
        l.addStretch()

    def pick_shared(self):
        self.shared = True; self.reject()

    def google(self):
        self.kind = "google"; l = self.page("Google: Wie möchtest du dich anmelden?"); self.tile(l, "Über Google anmelden", "Einmalig etwa 10 Minuten Einrichtung, danach nur noch im Browser bestätigen. Kalender und E-Mail mit einer Anmeldung.", lambda: self.start("google")); self.tile(l, "Mit App-Passwort", "Schneller eingerichtet, dafür erstellst du bei Google einen Code mit 16 Buchstaben.", lambda: self.finish("googlepw")); self.tile(l, "Ich habe die Zugangsdatei schon", "Die JSON-Datei von einer früheren Einrichtung auswählen", lambda: self.start("google", 2)); l.addStretch()

    def last_id(self, firm):
        rs = self.s.all("SELECT oauth_client,email FROM accounts WHERE auth='microsoft' AND oauth_client!='' ORDER BY id DESC"); own = self.s.get("setup_ids", {}).get("firm" if firm else "home"); from .ui_settings import PROVIDERS; home = PROVIDERS["microsoft"][1]
        return next((r[0] for r in rs if (r[1].split("@")[-1].lower() not in home) == firm), own)

    def known(self, kind):
        x = self.last_id(False)
        if x:
            self.finish(kind, x)
        else:
            self.has_id(kind)

    def has_id(self, kind):
        self.kind = kind; l = self.page("Microsoft: einmalige Einrichtung"); l.addWidget(hint("Microsoft lässt Mailprogramme nur mit einer Client-ID zu. Sie gehört dir und gilt für alle deine privaten Microsoft-Konten.")); self.tile(l, "Schritt für Schritt einrichten", "Zugpost führt dich durch 5 Schritte, etwa 15 Minuten.", lambda: self.start(kind)); self.tile(l, "Ich habe schon eine Client-ID", "Direkt eintragen und anmelden", lambda: self.start(kind, len(STEPS[kind]) - 1)); l.addStretch()

    def company(self):
        x = self.last_id(True)
        if x:
            self.finish("msit", x); return
        self.kind = "msit"; l = self.page("Microsoft 365: Wer richtet das ein?"); l.addWidget(hint("Zugpost muss in Microsoft 365 einmal freigegeben werden. Die Anmeldung machst du danach selbst.")); self.tile(l, "Die IT macht das", "Zugpost schreibt dir eine fertige Mail mit allen Angaben.", lambda: self.start("msit")); self.tile(l, "Ich bin selbst Administrator", "Zugpost führt dich durch 5 Schritte, etwa 15 Minuten.", lambda: self.start("msadmin")); self.tile(l, "Ich habe die Client-ID schon", "Direkt eintragen und anmelden", lambda: self.start("msit", 1)); l.addStretch()

    # Schritte
    def start(self, kind, step=0):
        self.kind = kind; self.step = max(0, min(step, len(STEPS[kind]) - 1)); self.show_step()

    def show_step(self):
        ss = STEPS[self.kind]; title, texts, links, copies, end = ss[self.step]; l = self.page(title, self.step, len(ss)); self.end = end; self.s.set("setup_state", {"kind": self.kind, "step": self.step}); self.next.setText("Weiter zur Anmeldung" if self.step == len(ss) - 1 else "Weiter")
        for t in texts:
            x = label(t, wrap=True); x.setTextInteractionFlags(Qt.TextSelectableByMouse); l.addWidget(x)
        for t, u in links:
            b = QPushButton(t + "  ↗"); b.setToolTip(u); b.setMaximumWidth(340); b.clicked.connect(lambda _=0, u=u: webbrowser.open(u)); l.addWidget(b)
        for t, c in copies:
            h = QHBoxLayout(); e = QLineEdit(c); e.setReadOnly(True); e.setMaximumWidth(260); e.setAccessibleName(t); t != c and h.addWidget(label(t + ":")); h.addWidget(e); h.addWidget(self.copier(lambda c=c: c)); h.addStretch(); l.addLayout(h)
        if end == "client":
            self.client = QLineEdit(placeholderText="z. B. 1a2b3c4d-0000-1111-2222-333344445555"); self.client.setAccessibleName("Client-ID"); l.addWidget(self.client); self.client.setFocus()
        elif end == "gfile":
            b = QPushButton("Zugangsdatei auswählen …"); b.setMaximumWidth(340); b.clicked.connect(self.file); l.addWidget(b); self.fl = label("Ist hinterlegt." if gcal.client(self.s) else "", "dim", True); l.addWidget(self.fl)
        elif end == "itmail":
            r = self.s.one("SELECT realname FROM accounts WHERE kind='imap' AND realname!='' ORDER BY position,id"); self.text = QPlainTextEdit(MAIL.format(rights=RIGHTS, name=r[0] if r else "")); self.text.setMinimumHeight(260); self.text.setAccessibleName("Mail an die IT"); l.addWidget(self.text, 1); h = QHBoxLayout(); l.addLayout(h); h.addWidget(self.copier(lambda: self.text.toPlainText(), "Text kopieren"))
            if r:
                b = QPushButton("In Zugpost als E-Mail öffnen"); b.clicked.connect(self.write); h.addWidget(b)
            h.addStretch()
        l.addStretch()

    def copier(self, get, text="Kopieren"):
        b = QPushButton(text); b.clicked.connect(lambda: (QApplication.clipboard().setText(get()), b.setText("Kopiert"))); return b

    def write(self):
        self.step = 1; self.s.set("setup_state", {"kind": "msit", "step": 1}); t = self.text.toPlainText(); self.reject(); self.main.compose(subject="Bitte um Freigabe: E-Mail-Programm Zugpost für Microsoft 365", body_text=t)

    def file(self):
        f, _ = QFileDialog.getOpenFileName(self, "Zugangsdatei von Google", self.s.get("save_dir", os.path.expanduser("~")), "Zugangsdatei (*.json)")
        if f:
            try:
                gcal.save_client(*gcal.read_client(f)); self.fl.setText("Passt, die Zugangsdatei ist hinterlegt."); self.err.setText("")
            except gcal.GAuthError as e:
                self.err.setText(str(e))

    def prev(self):
        if self.bar.isHidden() or not self.step:
            self.google() if self.kind == "google" and not self.bar.isHidden() else self.choose()
        else:
            self.step -= 1; self.show_step()

    def forward(self):
        if self.end == "client":
            m = GUID.search(self.client.text())
            if not m:
                self.err.setText("Das ist keine Client-ID. Sie besteht aus 32 Zeichen in fünf Gruppen mit Bindestrichen, zum Beispiel 1a2b3c4d-0000-1111-2222-333344445555."); return
            a = self.s.get("setup_ids", {}); a["home" if self.kind == "msprivat" else "firm"] = m[0].lower(); self.s.set("setup_ids", a); self.s.set("setup_state", None); self.finish(self.kind, m[0].lower()); return
        if self.end == "gfile":
            if not gcal.client(self.s):
                self.err.setText("Bitte wähle zuerst die heruntergeladene Datei aus."); return
            self.s.set("setup_state", None); self.finish("google"); return
        self.step += 1; self.show_step()

    def finish(self, kind, client=""):
        self.preset = {"google": dict(prov="google", auth="google"), "googlepw": dict(prov="google", auth="password"), "msprivat": dict(prov="microsoft", auth="microsoft", client=client), "msit": dict(prov="microsoft", auth="microsoft", client=client, m365=True), "msadmin": dict(prov="microsoft", auth="microsoft", client=client, m365=True), "other": {}}[kind]; self.accept()


def add(main, parent=None):
    """Assistent und danach das Kontofenster; True, wenn ein Konto dazugekommen ist"""
    from .ui_settings import AccountDialog
    d = Setup(main)
    if not d.exec():
        if d.shared:
            main.add_shared()
        return False
    return bool(AccountDialog(main, None, d.preset or None).exec())
