import json, os, re, time, webbrowser
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QDialog, QFileDialog, QFontComboBox, QFormLayout, QHBoxLayout, QInputDialog, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QStackedWidget, QVBoxLayout, QWidget)
from . import APP, VERSION, extras, gcal, mailutil as mu, net, plat, rules, modules, ui_extra as X, ui_smime
from .ui_common import *
from .ui_misc import boxes

SEC = [("ssl", "SSL/TLS"), ("starttls", "STARTTLS"), ("none", "Keine (nur eigener Rechner)")]

PROVIDERS = {"google": ("Google Mail", ("gmail.com", "googlemail.com")), "microsoft": ("Outlook.com, live.de, Hotmail", ("outlook.com", "outlook.de", "hotmail.com", "hotmail.de", "live.com", "live.de", "msn.com")), "gmx": ("GMX", ("gmx.de", "gmx.net")), "webde": ("WEB.DE", ("web.de",)), "tonline": ("T-Online", ("t-online.de",)), "icloud": ("iCloud", ("icloud.com", "me.com"))}


class AccountDialog(QDialog):
    def __init__(self, main, acc=None, preset=None):
        super().__init__(main); self.main, self.s, self.acc = main, main.store, dict(acc) if acc else {}; a = self.acc; self.glogin = None; self.fresh = False; self.setWindowTitle("Konto bearbeiten" if acc else "E-Mail-Konto hinzufügen"); self.resize(560, 560); v = QVBoxLayout(self); f = QFormLayout(); v.addLayout(f); self.w = {}
        L = lambda k, t, ph="", d="": (self.w.__setitem__(k, QLineEdit(str(a.get(k) or d), placeholderText=ph)), f.addRow(t, self.w[k]))
        L("realname", "Dein Name"); L("email", "E-Mail-Adresse", "name@example.org"); self.prov = combo([("", "Automatisch erkennen")] + [(k, v[0]) for k, v in PROVIDERS.items()] + [("other", "Anderer Anbieter")], ""); f.addRow("Anbieter", self.prov); self.auth = combo([("password", "Passwort oder App-Passwort"), ("google", "Über Google anmelden"), ("microsoft", "Über Microsoft anmelden")], a.get("auth", "password")); f.addRow("Anmeldung", self.auth); self.pw = QLineEdit(echoMode=QLineEdit.Password); self.pw.setPlaceholderText("unverändert lassen" if acc else ""); f.addRow("Passwort", self.pw); self.f, self.auto, self.warned = f, None, False
        self.relog = QCheckBox("Beim Speichern neu anmelden"); f.addRow("", self.relog); self.gfile = QPushButton("Zugangsdatei von Google wählen …"); self.gfile.setMaximumWidth(290); self.gfile.clicked.connect(self.pick_client); f.addRow("", self.gfile); self.gcal = QCheckBox("Auch den Google-Kalender verbinden"); self.gcal.setChecked(not acc or a.get("email") in self.s.get("google_accounts", [])); f.addRow("", self.gcal)
        self.w["email"].textChanged.connect(self.known); self.w["email"].editingFinished.connect(self.guess); self.prov.currentIndexChanged.connect(self.known); self.link = QPushButton("App-Passwort bei Google erstellen …"); self.link.setMaximumWidth(290); self.link.clicked.connect(lambda: webbrowser.open("https://myaccount.google.com/apppasswords")); f.addRow("", self.link)
        last = self.s.one("SELECT oauth_client FROM accounts WHERE oauth_client!='' LIMIT 1"); self.client = QLineEdit(a.get("oauth_client") or (last[0] if last else ""), placeholderText="Anwendungs-ID aus Microsoft Entra, siehe Anleitung"); f.addRow("Client-ID", self.client); self.hint = label("", "dim", True); self.hint.setTextInteractionFlags(Qt.TextSelectableByMouse); f.addRow("", self.hint); self.auth.currentIndexChanged.connect(self.show_auth)
        self.srv = {}
        for p, t, d in (("imap", "Posteingang (IMAP)", 993), ("smtp", "Postausgang (SMTP)", 465)):
            h = QHBoxLayout(); x = self.srv[p] = (QLineEdit(a.get(p + "_host") or ""), QSpinBox(minimum=1, maximum=65535, value=a.get(p + "_port") or d), combo(SEC, a.get(p + "_sec", "ssl"))); h.addWidget(x[0], 1); h.addWidget(x[1]); h.addWidget(x[2]); w = QWidget(); w.setLayout(h); h.setContentsMargins(0, 0, 0, 0); f.addRow(t, w); self.rows = getattr(self, "rows", []) + [w]
        L("username", "Benutzername", "meist die E-Mail-Adresse"); self.imaprow = self.rows[0]; self.rows.append(self.w["username"]); self.more = QCheckBox("Serverdaten anzeigen"); self.more.toggled.connect(self.show_servers); f.insertRow(f.getWidgetPosition(self.rows[0])[0], "", self.more); L("name", "Kontoname"); self.days = combo([(30, "1 Monat"), (90, "3 Monate"), (365, "1 Jahr"), (0, "Alles")], a.get("sync_days", 90)); f.addRow("Nachrichten laden", self.days); self.proto = combo([("imap", "IMAP: Ordner und Status überall gleich (empfohlen)"), ("pop3", "POP3: nur den Posteingang auf diesen Rechner holen")], a.get("proto", "imap")); f.insertRow(f.getWidgetPosition(self.auth)[0] + 1, "Abruf", self.proto); self.proto.setEnabled(not acc); self.keepon = combo([(-1, "Immer auf dem Server lassen"), (30, "Nach 30 Tagen löschen"), (14, "Nach 14 Tagen löschen"), (7, "Nach 7 Tagen löschen"), (0, "Sofort nach dem Abruf löschen")], a.get("pop_keep", -1)); f.insertRow(f.getWidgetPosition(self.days)[0] + 1, "Auf dem Server", self.keepon); self.proto.currentIndexChanged.connect(self.known); self.sent = QCheckBox("Gesendete Nachrichten im Ordner „Gesendet“ ablegen"); self.sent.setChecked(bool(a.get("save_sent", 1))); f.addRow("", self.sent)
        self.sig = QPlainTextEdit(a.get("signature", "")); self.sig.setMaximumHeight(90); f.addRow("Signatur", self.sig); self.msg = label("", wrap=True); v.addWidget(self.msg); self.bb = boxes(self, "Prüfen und speichern"); v.addWidget(self.bb); self.more.setChecked(True); self.show_auth()
        if preset:  # vom Einrichtungs-Assistenten
            self.known(); pick(self.prov, preset["prov"]); pick(self.auth, preset["auth"]); preset.get("client") and self.client.setText(preset["client"])
            if preset.get("m365"):
                h, p, x = self.srv["smtp"]; h.setText("smtp.office365.com"); p.setValue(587); pick(x, "starttls")
            self.f.setRowVisible(self.prov, False); self.show_auth()

    def show_servers(self, on):
        [self.f.setRowVisible(w, on) for w in self.rows]

    def pop(self):
        return self.proto.currentData() == "pop3"

    def provider(self):
        """Gewählter oder an der Adresse erkannter Anbieter"""
        d = self.w["email"].text().strip().split("@")[-1].lower(); return self.prov.currentData() or next((k for k, v in PROVIDERS.items() if d in v[1]), "")

    def show_auth(self, *_):
        ms = self.auth.currentData() == "microsoft"; go = self.auth.currentData() == "google"; self.f.setRowVisible(self.pw, not ms and not go); p = self.provider(); self.f.setRowVisible(self.client, ms); self.f.setRowVisible(self.auth, not self.pop() and (ms or go or p in ("", "other", "microsoft", "google"))); self.f.setRowVisible(self.proto, not ms and not go or self.pop()); self.f.setRowVisible(self.keepon, self.pop()); self.f.setRowVisible(self.sent, not self.pop()); self.f.labelForField(self.imaprow).setText("Posteingang (POP3)" if self.pop() else "Posteingang (IMAP)"); self.f.setRowVisible(self.link, p == "google" and not ms and not go); self.f.setRowVisible(self.gfile, go); self.f.setRowVisible(self.gcal, go); self.f.setRowVisible(self.relog, bool(self.acc) and (ms or go)); self.gfile.setText("Andere Zugangsdatei wählen …" if go and gcal.client(self.s) else "Zugangsdatei von Google wählen …")
        self.f.labelForField(self.pw).setText("App-Passwort" if p in ("google", "icloud") else "Passwort"); self.pw.setPlaceholderText("unverändert lassen" if self.acc else "16 Buchstaben von Google" if p == "google" else "")
        if self.pop():
            self.hint.setText({"microsoft": "Microsoft erlaubt POP3 nicht mehr mit Passwort. Nimm für dieses Konto IMAP.", "icloud": "Apple bietet kein POP3 an. Nimm für dieses Konto IMAP."}.get(p, "POP3 holt nur den Posteingang. Ordner, gelesene und verschobene Mails gleichen sich nicht mit anderen Geräten ab. Einschalten musst du POP3 meist in den Einstellungen des Postfachs beim Anbieter." + (" Google nimmt hier nur ein App-Passwort." if p == "google" else ""))); return
        self.hint.setText("Microsoft-Konten erlauben keine Anmeldung per Passwort. Bei einem Firmenkonto bekommst du die Client-ID von deiner IT. Privat brauchst du einmalig eine eigene, die dann für alle deine Microsoft-Konten gilt. Außerdem muss IMAP auf outlook.com eingeschaltet sein. Die Schritte stehen in der LIESMICH-Datei." if ms else ("Zum Speichern öffnet sich der Browser, und du meldest dich bei Google an. Google warnt vor einer nicht geprüften App: Das ist deine eigene. Über „Erweitert“ geht es weiter. Setze dann alle Häkchen." if gcal.client(self.s) else "Dafür brauchst du einmalig eine Zugangsdatei von Google. Der Assistent unter Datei > Konto hinzufügen führt dich dorthin.") if go else {"google": "Google Mail erkannt, die Server sind schon eingetragen. Google nimmt hier nicht dein normales Passwort, sondern ein App-Passwort. Dafür muss die Bestätigung in zwei Schritten eingeschaltet sein. Ohne App-Passwort geht es mit „Über Google anmelden“.", "icloud": "iCloud erkannt, die Server sind schon eingetragen. Apple verlangt ein app-spezifisches Passwort (account.apple.com > Anmeldung und Sicherheit).",
                           "gmx": "GMX erkannt, die Server sind schon eingetragen. Schalte in den Einstellungen des Postfachs den Zugriff über POP3/IMAP ein.", "webde": "WEB.DE erkannt, die Server sind schon eingetragen. Schalte in den Einstellungen des Postfachs den Zugriff über POP3/IMAP ein."}.get(p, ""))

    def fill(self, r, k):
        """Server eintragen, ohne Eingaben von Hand zu überschreiben."""
        now = tuple(x for p in ("imap", "smtp") for x in (self.srv[p][0].text(), self.srv[p][1].value(), self.srv[p][2].currentData()))
        if self.srv["imap"][0].text() and now != self.auto:
            return False
        if self.pop() and r[0] in net.PRE_IMAP:
            r = (net.POP.get(r[0], ""), 995, "ssl") + tuple(r[3:])
        for i, p in ((0, "imap"), (3, "smtp")):
            self.srv[p][0].setText(r[i]); self.srv[p][1].setValue(r[i + 1]); pick(self.srv[p][2], r[i + 2])
        self.auto = tuple(r); ms = k == "microsoft" or "office365" in r[0] or "outlook" in r[0]; pick(self.auth, "password" if self.pop() else "microsoft" if ms else "google" if k == "google" and gcal.client(self.s) else "password"); self.sent.setChecked(not (ms or "gmail" in r[0])); return True

    def known(self, *_):
        """Bekannte Anbieter sofort beim Tippen erkennen, ohne Netz."""
        e = self.w["email"].text().strip(); k = self.provider()
        if not self.acc:
            for n in ("username", "name"):
                if self.w[n].text() == getattr(self, "last", ""):
                    self.w[n].setText(e)
            self.last = e
        if k in PROVIDERS and self.fill(net.PRESETS[PROVIDERS[k][1][0]], k):
            self.more.setChecked(False); self.msg.setText("")
        elif k not in PROVIDERS and self.auto and not self.acc:
            [self.srv[p][0].clear() for p in ("imap", "smtp")]; self.auto = None; pick(self.auth, "password"); self.sent.setChecked(True); self.more.setChecked(True)
        self.show_auth()

    def guess(self):
        e = self.w["email"].text().strip()
        if not mu.valid_address(e) or self.provider() in PROVIDERS or self.srv["imap"][0].text():
            return
        self.msg.setText("Servereinstellungen werden gesucht …")

        def done(r):
            if self.w["email"].text().strip() == e and self.fill(r, ""):
                self.msg.setText("Servereinstellungen vorausgefüllt. Bitte kurz prüfen."); self.show_auth()
        background(self.s, lambda _, k=self.proto.currentData(): net.discover(e, k), done, lambda x: self.msg.setText("Nichts gefunden. Bitte die Server von Hand eintragen."))

    def accept(self):
        g = lambda k: self.w[k].text().strip(); d = dict(self.acc, kind="imap", email=g("email"), realname=g("realname"), username=g("username") or g("email"), name=g("name") or g("email"), auth="password" if self.pop() else self.auth.currentData(), proto=self.proto.currentData(), pop_keep=self.keepon.currentData(), oauth_client=self.client.text().strip(), sync_days=self.days.currentData(), save_sent=int(self.sent.isChecked() or self.pop()), signature=self.sig.toPlainText().strip())
        for p in ("imap", "smtp"):
            d[p + "_host"], d[p + "_port"], d[p + "_sec"] = self.srv[p][0].text().strip(), self.srv[p][1].value(), self.srv[p][2].currentData()
        if not mu.valid_address(d["email"]) or not d["imap_host"] or not d["smtp_host"]:
            self.msg.setText("Bitte E-Mail-Adresse und beide Server ausfüllen."); return
        if self.pop() and d["pop_keep"] >= 0 and d["pop_keep"] != self.acc.get("pop_keep", -1) and not ask(self, "Auf dem Server löschen?", "Zugpost löscht abgeholte Nachrichten dann beim Anbieter. Sie liegen danach nur noch auf diesem Rechner, andere Geräte sehen sie nicht mehr. Eine automatische Sicherung ist dafür dringend zu empfehlen (Einstellungen > Daten).", "Löschen lassen", danger=True):
            return
        tid = d.get("id") or "neu"; d["id"] = tid; self.pend = d
        if d["auth"] == "microsoft":
            if not d["oauth_client"]:
                self.msg.setText("Bitte die Client-ID eintragen."); return
            if not net.secret_get(f"oauth-{tid}") or d["oauth_client"] != self.acc.get("oauth_client") or self.relog.isChecked() or self.acc.get("auth") == "google":
                self.ms_login(); return
        elif d["auth"] == "google":
            if not gcal.client(self.s):
                self.msg.setText("Bitte zuerst die Zugangsdatei von Google wählen."); return
            if tid == "neu" or self.acc.get("auth") != "google" or self.relog.isChecked() or d["username"] != self.acc.get("username") or not net.secret_get(f"oauth-{tid}"):
                self.google_login(); return
        elif self.pw.text():
            if "gmail" in d["imap_host"] and not re.fullmatch(r"[a-z]{16}", self.pw.text().replace(" ", "").replace("\xa0", "").lower()) and not self.warned:
                self.warned = True; self.msg.setText("Das sieht nicht nach einem App-Passwort aus. Es besteht aus 16 Buchstaben und kommt von der Google-Seite, die der Knopf oben öffnet. Dein normales Google-Passwort lehnt Google hier ab. Zum Weitermachen trotzdem noch einmal auf „Prüfen und speichern“ klicken."); return
            self.old = net.secret_get(f"pw-{tid}"); net._memory[f"pw-{tid}"] = self.pw.text().replace(" ", "").replace("\xa0", "") if "gmail" in d["imap_host"] else self.pw.text()
        elif not self.acc:
            self.msg.setText("Bitte das Passwort eintragen."); return
        self.check()

    def pick_client(self):
        f, _ = QFileDialog.getOpenFileName(self, "Zugangsdatei von Google", self.s.get("save_dir", os.path.expanduser("~")), "Zugangsdatei (*.json)")
        if f:
            try:
                gcal.save_client(*gcal.read_client(f)); self.show_auth(); self.msg.setText("Die Zugangsdatei ist hinterlegt.")
            except gcal.GAuthError as e:
                self.msg.setText(str(e))

    def google_login(self):
        c = gcal.client(self.s); lo = self.glogin = gcal.Login(*c, self.pend["username"], True); self.bb.setEnabled(False); self.msg.setText(f"Melde dich im Browser mit {self.pend['username']} an. Zugpost wartet auf die Bestätigung …"); webbrowser.open(lo.url)

        def done(t):
            if self.closed:
                return
            self.fresh = t; self.old_oauth = net.secret_get(f"oauth-{self.pend['id']}"); net._memory[f"oauth-{self.pend['id']}"] = json.dumps(dict(client_id=c[0], client_secret=c[1], refresh_token=t["refresh_token"])); self.check()
        background(self.s, lambda _: lo.wait(), done, self.failed)

    def link_calendar(self):
        """Dieselbe Anmeldung für den Kalender benutzen"""
        t, main, s = self.fresh, self.main, self.s
        if not t or not self.gcal.isChecked():
            return
        if not t["calendar"]:
            tell(main, "Google-Kalender", "Die E-Mail ist eingerichtet. Für den Kalender fehlt noch die Berechtigung: Melde dich noch einmal an und setze bei Google auch die Häkchen für den Kalender."); return
        c = gcal.client(s); background(s, lambda _: gcal.connect(s, *c, t), lambda r: (s.set("google_error", ""), main.engine.google()), lambda e: tell(main, "Google-Kalender", "Die E-Mail ist eingerichtet, der Kalender noch nicht. Ist bei Google die „Google Calendar API“ eingeschaltet?\n\n" + str(e)))

    def ms_login(self):
        self.msg.setText("Anmeldung wird vorbereitet …")

        def started(r):
            self.msg.setText(f"Öffne {r['verification_uri']} und gib dort den Code {r['user_code']} ein. Melde dich dabei mit {self.pend['email']} an. Ist im Browser schon ein anderes Microsoft-Konto angemeldet, nimm ein privates Fenster. Zugpost wartet auf die Bestätigung."); self.msg.setTextInteractionFlags(Qt.TextSelectableByMouse); QApplication.clipboard().setText(r["user_code"]); webbrowser.open(r["verification_uri"]); end = time.time() + int(r.get("expires_in", 900)); cl, who = self.pend["oauth_client"], self.pend["username"]

            def wait(_):
                while time.time() < end and not self.closed:
                    time.sleep(int(r.get("interval", 5)) + 1); t = net.ms_poll(cl, r["device_code"], who)
                    if t:
                        return t
                raise net.AuthError("Die Anmeldung wurde nicht rechtzeitig bestätigt.")
            background(self.s, wait, lambda t: (net._memory.__setitem__(f"oauth-{self.pend['id']}", t), self.check()), self.failed)
        background(self.s, lambda _: net.ms_start(self.pend["oauth_client"], self.pend["username"]), started, self.failed)
    closed = False

    def done(self, r):
        self.closed = True
        if self.glogin:
            self.glogin.cancelled = True
        super().done(r)
        if not r:
            net._memory.pop("pw-neu", None); net._memory.pop("oauth-neu", None)
            if self.acc and self.pw.text() and getattr(self, "old", None):
                net._memory[f"pw-{self.acc['id']}"] = self.old
            if self.acc and self.fresh:
                net._memory[f"oauth-{self.acc['id']}"] = self.old_oauth or ""; net._tokens.pop(self.acc["id"], None)

    def failed(self, e):
        self.bb.setEnabled(True); self.msg.setText(str(e) if isinstance(e, (gcal.GAuthError, gcal.GError)) else net.friendly(e))

    def check(self):
        self.bb.setEnabled(False); self.msg.setText("Verbindung wird geprüft …"); d = self.pend; net._tokens.pop(d["id"], None)

        def t(_):
            c = net.pop_connect(d) if net.is_pop(d) else net.imap_connect(d); c.quit() if net.is_pop(d) else c.logout(); net.smtp_connect(d).quit()

        def good(_):
            i = d.pop("id"); new = i == "neu"
            if new:
                i = self.s.insert("accounts", **d); net.is_pop(d) and net.pop_folders(self.s, i)
            else:
                self.s.update("accounts", i, **d); self.s.run("UPDATE accounts SET imap_host=?,imap_port=?,imap_sec=?,smtp_host=?,smtp_port=?,smtp_sec=?,auth=?,oauth_client=?,smtp_user=? WHERE owner=?", *[d[k] for k in ("imap_host", "imap_port", "imap_sec", "smtp_host", "smtp_port", "smtp_sec", "auth", "oauth_client", "username")], i); self.s.run("UPDATE accounts SET username=? WHERE owner=? AND root!=''", d["username"], i)
            stored = True
            for k in ("pw", "oauth"):
                v = net._memory.pop(f"{k}-neu", None) if new else net._memory.get(f"{k}-{i}")
                if v:
                    stored = net.secret_set(f"{k}-{i}", v) and stored
            if not stored:
                tell(self, "Schlüsselbund", "Das Passwort konnte nicht im System-Schlüsselbund gespeichert werden und gilt nur bis zum Beenden. Richte KWallet oder GNOME-Schlüsselbund ein, damit Zugpost es sich merkt.", True)
            QDialog.accept(self); d["auth"] == "google" and self.link_calendar()
        background(self.s, t, good, self.failed)


class RuleDialog(QDialog):
    def __init__(self, main, r=None, conds=None):
        super().__init__(main); self.main, self.s, self.r = main, main.store, r; self.setWindowTitle("Regel"); self.resize(640, 420); v = QVBoxLayout(self); self.name = QLineEdit(r["name"] if r else "", placeholderText="Name der Regel"); v.addWidget(self.name); h = QHBoxLayout(); h.addWidget(label("Wenn")); self.every = combo([(1, "alle Bedingungen zutreffen"), (0, "mindestens eine Bedingung zutrifft")], r["match_all"] if r else 1); h.addWidget(self.every); h.addStretch(); v.addLayout(h); self.cl = QVBoxLayout(); v.addLayout(self.cl); v.addWidget(button("plus", "Bedingung hinzufügen", self.cond, "Bedingung")); v.addWidget(label("Dann")); self.al = QVBoxLayout(); v.addLayout(self.al); v.addWidget(button("plus", "Aktion hinzufügen", self.act, "Aktion")); v.addStretch(); self.err = label("", wrap=True); v.addWidget(self.err); v.addWidget(boxes(self)); self.cs, self.as_ = [], []
        for c in (json.loads(r["conditions"]) if r else conds or [{}]):
            self.cond(c)
        for a in (json.loads(r["actions"]) if r else [{}]):
            self.act(a)

    def row(self, lay, ws, store):
        w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0); [h.addWidget(x, 1 if isinstance(x, QLineEdit) else 0) for x in ws]; h.addStretch(); x = button("delete", "Entfernen"); h.addWidget(x); store.append(ws); lay.addWidget(w); x.clicked.connect(lambda: (store.remove(ws), w.deleteLater()))

    def cond(self, c=None):
        c = c or {}; f = combo(list(rules.FIELDS.items()), c.get("field", "from")); o = combo(list(rules.OPS.items()), c.get("op", "contains")); t = QLineEdit(str(c.get("value", ""))); f.currentIndexChanged.connect(lambda: (o.setVisible(f.currentData() not in ("att", "size", "important")), t.setVisible(f.currentData() not in ("att", "important")))); self.row(self.cl, [f, o, t], self.cs); f.currentIndexChanged.emit(0)

    def act(self, a=None):
        a = a or {}; d = combo(list(rules.ACTIONS.items()), a.get("do", "move")); fo = combo([(str(f["id"]), f"{f['an']}: {f['name']}") for f in self.s.all("SELECT f.id,f.name,a.name an FROM folders f JOIN accounts a ON a.id=f.account_id WHERE f.selectable=1 AND f.role!='all' ORDER BY a.position,a.id,f.name")], str(a.get("value"))); ca = combo([(n, n) for n in self.main.mail.cats], a.get("value")); d.currentIndexChanged.connect(lambda: (fo.setVisible(d.currentData() in ("move", "copy")), ca.setVisible(d.currentData() == "category"))); self.row(self.al, [d, fo, ca], self.as_); d.currentIndexChanged.emit(0)

    def accept(self):
        cs = [{"field": f.currentData(), "op": "gt" if f.currentData() == "size" else o.currentData(), "value": t.text().strip()} for f, o, t in self.cs]; ac = [{"do": d.currentData(), **({"value": fo.currentData()} if d.currentData() in ("move", "copy") else {"value": ca.currentData()} if d.currentData() == "category" else {})} for d, fo, ca in self.as_]
        if not cs or not ac or any(c["field"] not in ("att", "important") and not c["value"] for c in cs):
            self.err.setText("Bitte mindestens eine Bedingung und eine Aktion vollständig ausfüllen."); return
        for c in cs:
            if c["op"] == "regex":
                import re
                try:
                    re.compile(c["value"])
                except re.error:
                    self.err.setText("Das Suchmuster ist ungültig."); return
        kw = dict(name=self.name.text().strip() or f"{rules.FIELDS[cs[0]['field']]}: {cs[0]['value']}", match_all=self.every.currentData(), conditions=json.dumps(cs), actions=json.dumps(ac)); self.s.update("rules", self.r["id"], **kw) if self.r else self.s.insert("rules", **kw); super().accept()


class Settings(QDialog):
    def __init__(self, main, page="Allgemein"):
        super().__init__(main); self.main, self.s = main, main.store; self.setWindowTitle("Einstellungen"); self.resize(900, 640); h = QHBoxLayout(); v = QVBoxLayout(self); v.addLayout(h, 1); self.nav = QListWidget(); self.nav.setFixedWidth(170); self.nav.setSpacing(4); h.addWidget(self.nav); self.st = QStackedWidget(); h.addWidget(self.st, 1)
        self.build()
        self.nav.currentRowChanged.connect(self.st.setCurrentIndex); self.nav.setCurrentRow(next(i for i in range(self.nav.count()) if self.nav.item(i).text() == page)); c = QPushButton("Schließen"); c.clicked.connect(self.accept); r = QHBoxLayout(); r.addStretch(); r.addWidget(c); v.addLayout(r)

    def build(self, page=None):
        """Seiten anlegen; nach dem Umschalten eines Moduls noch einmal"""
        self.nav.blockSignals(True); self.nav.clear()
        while self.st.count():
            w = self.st.widget(0); self.st.removeWidget(w); w.deleteLater()
        for n, f in (("Allgemein", self.general), ("Ansicht", self.view), ("Menüband", self.ribbon), ("Symbolleiste", self.toolbar), ("Schreiben", self.writing), ("Rechtschreibung", self.spelling), ("Signaturen", self.signatures), ("Kalender", self.calendar), ("Kontakte und Aufgaben", self.people), ("Erinnerungen", self.reminding), ("Suchen", self.searching), ("Konten", self.accounts), *self.main.engine.mods.join("pages", self), ("Abwesenheit", self.away), ("Regeln", self.rules), ("Verschlüsselung", lambda l: ui_smime.page(self, l)), ("QuickSteps", self.steps), ("Aufräumen", self.cleaning), ("Kategorien", self.cats), ("Vorlagen", self.templates), ("Blockiert", self.blocked), ("Module", self.modules), ("Daten", self.data), ("Hilfe", self.help)):
            w = QWidget(); l = QVBoxLayout(w); l.setContentsMargins(18, 10, 18, 10); l.addWidget(label(n, "h1")); f(l); sc = QScrollArea(); sc.setWidgetResizable(True); sc.setFrameShape(QScrollArea.NoFrame); sc.setWidget(w); self.st.addWidget(sc); self.nav.addItem(n)
        self.nav.blockSignals(False)
        if page:
            n = next(i for i in range(self.nav.count()) if self.nav.item(i).text() == page); self.nav.setCurrentRow(n); self.st.setCurrentIndex(n)

    def modules(self, l):
        h = self.main.engine.mods; l.addWidget(label("Schalte ab, was du nicht brauchst. Abgeschaltete Module verschwinden aus Menüs und Einstellungen, ihre Daten bleiben erhalten. Der belegte Arbeitsspeicher wird beim nächsten Start frei.", "dim", True))
        for i in modules.ALL:
            c = QCheckBox(i.name); c.setChecked(i.key in h.live); f = c.font(); f.setBold(True); c.setFont(f); l.addSpacing(8); l.addWidget(c); l.addWidget(label(i.text, "dim", True)); c.toggled.connect(lambda on, k=i.key: QTimer.singleShot(0, lambda: (h.set(k, on), self.build("Module"))))
            if i.key in h.errors:
                l.addWidget(label("Dieses Modul ließ sich nicht starten: " + h.errors[i.key], "dim", True))
        l.addStretch()

    def ch(self, f, key, text, default):
        c = QCheckBox(text); c.setChecked(bool(self.s.get(key, default))); c.toggled.connect(lambda x: (self.s.set(key, x), self.live())); f.addRow("", c)

    def co(self, f, key, text, pairs, default):
        c = combo(pairs, self.s.get(key, default)); c.currentIndexChanged.connect(lambda: (self.s.set(key, c.currentData()), self.live())); f.addRow(text, c)

    def tx(self, f, key, text, default="", ph=""):
        e = QLineEdit(self.s.get(key, default), placeholderText=ph); e.editingFinished.connect(lambda: (self.s.set(key, e.text().strip()), self.live())); f.addRow(text, e); return e

    def farbe(self, f, key, text, default):
        b = QPushButton()

        def show():
            px = QPixmap(14, 14); px.fill(QColor(self.s.get(key) or default)); b.setIcon(QIcon(px)); b.setText("Ändern …" if self.s.get(key) else "Standard")

        def go():
            c = QColorDialog.getColor(QColor(self.s.get(key) or default), self)
            if c.isValid():
                self.s.set(key, c.name()); show(); self.live()
        b.clicked.connect(go); b.setMaximumWidth(140); show(); f.addRow(text, b)

    def part(self, f, text):
        l = label(text); q = l.font(); q.setBold(True); l.setFont(q); l.setContentsMargins(0, 10, 0, 2); f.addRow(l)

    def live(self):
        self.main.apply_settings()

    def form(self, l):
        f = QFormLayout(); l.addLayout(f); l.addStretch(); return f

    def general(self, l):
        f = self.form(l); self.ch(f, "update_start", "Beim Start nach Updates suchen", True); self.co(f, "interval", "Neue Nachrichten abrufen", [(1, "jede Minute"), (5, "alle 5 Minuten"), (15, "alle 15 Minuten"), (60, "stündlich"), (0, "nur von Hand")], 5); self.ch(f, "idle", "Neue Nachrichten sofort empfangen, wenn der Server das anbietet", True); self.co(f, "mark_read", "Als gelesen markieren", [(0, "sofort"), (2, "nach 2 Sekunden"), (5, "nach 5 Sekunden"), (-1, "nur von Hand")], 2); self.co(f, "start_folder", "Beim Start öffnen", [("last", "Zuletzt geöffneter Ordner"), ("inbox", "Alle Posteingänge")], "last"); self.co(f, "after_move", "Nach Löschen oder Verschieben", [("next", "nächste Nachricht öffnen"), ("list", "zurück zur Liste")], "next"); self.ch(f, "notify", "Bei neuen Nachrichten benachrichtigen", True); self.ch(f, "sound", "Bei neuen Nachrichten einen Ton abspielen", False); self.ch(f, "confirm_delete", "Vor dem endgültigen Löschen nachfragen", True); self.ch(f, "read_on_delete", "Gelöschte Nachrichten als gelesen markieren", False); self.ch(f, "empty_on_quit", "Papierkörbe beim Beenden leeren (auf dem Server beim nächsten Abgleich)", False); self.co(f, "receipt_policy", "Lesebestätigungen an andere", [("ask", "jedes Mal fragen"), ("never", "nie senden"), ("always", "immer senden")], "ask"); self.co(f, "voice_lang", "Sprache beim Vorlesen", [("de", "Deutsch"), ("en", "Englisch"), ("fr", "Französisch"), ("es", "Spanisch"), ("it", "Italienisch"), ("tr", "Türkisch"), ("pl", "Polnisch")], "de"); self.ch(f, "tray", "Beim Schließen im Infobereich weiterlaufen", False); self.ch(f, "remote_images", "Externe Bilder immer laden (Absender können das Öffnen erkennen)", False)

    def view(self, l):
        f = self.form(l); self.co(f, "theme", "Design", [("system", "Wie das System"), ("light", "Hell"), ("dark", "Dunkel")], "system"); self.co(f, "ribbon", "Bedienung", [(True, "Menüband"), (False, "Schmale Symbolleiste")], True); self.co(f, "pane", "Lesebereich", [("right", "Rechts"), ("bottom", "Unten"), ("off", "Aus")], "right"); self.co(f, "density", "Zeilenabstand", [("tight", "Eng"), ("normal", "Normal"), ("roomy", "Weit")], "normal"); self.co(f, "columns", "Nachrichtenliste", [(False, "Mehrzeilig"), (True, "Tabelle mit Spalten")], False); self.co(f, "preview", "Vorschautext", [(0, "Aus"), (1, "1 Zeile"), (2, "2 Zeilen"), (3, "3 Zeilen")], 1); self.co(f, "font_size", "Schriftgröße der Oberfläche", [(0, "Standard"), (9, "9 pt"), (10, "10 pt"), (11, "11 pt"), (12, "12 pt"), (14, "14 pt")], 0); self.ch(f, "threads", "Nach Unterhaltung gruppieren", True); self.ch(f, "groups", "Nachrichten in Gruppen anzeigen, zum Beispiel nach Tagen", True); self.ch(f, "avatars", "Kürzel der Absender anzeigen", True); self.ch(f, "hover_actions", "Schnellaktionen beim Überfahren einer Mail mit der Maus", True); self.ch(f, "tint_flagged", "Gekennzeichnete Nachrichten farbig hinterlegen", False); self.ch(f, "folder_pane", "Ordnerbereich anzeigen", True); self.ch(f, "taskbar", "Aufgabenleiste mit Kalender, Terminen und Aufgaben anzeigen", False); b = QPushButton("Ansicht zurücksetzen"); b.setMaximumWidth(200); b.clicked.connect(lambda: (self.main.mail.reset_view(), self.accept())); f.addRow("", b)

    def writing(self, l):
        f = self.form(l); self.co(f, "undo_seconds", "Senden rückgängig machen", [(0, "Aus"), (5, "5 Sekunden"), (10, "10 Sekunden"), (30, "30 Sekunden"), (60, "1 Minute")], 10); c = QFontComboBox(); c.setCurrentFont(self.s.get("compose_font") or c.currentFont()); c.activated.connect(lambda: self.s.set("compose_font", c.currentFont().family())); f.addRow("Schriftart", c); self.co(f, "compose_size", "Schriftgröße", [(x, f"{x} pt") for x in (9, 10, 11, 12, 14)], 11); Q = [("indent", "Text eingerückt einfügen"), ("include", "Text einfügen"), ("prefix", "Mit > vor jeder Zeile"), ("attach", "Als Anlage anfügen"), ("none", "Nicht einfügen")]
        self.co(f, "quote_reply", "Beim Antworten", Q, "indent"); self.co(f, "quote_forward", "Beim Weiterleiten", [Q[1], Q[2], Q[3]], "include"); self.co(f, "autosave", "Entwürfe automatisch speichern", [(0, "Aus"), (10, "alle 10 Sekunden"), (30, "alle 30 Sekunden"), (180, "alle 3 Minuten")], 30); self.co(f, "default_acc", "Standardkonto", [(0, "Erstes Konto")] + [(a["id"], a["email"]) for a in self.s.all("SELECT * FROM accounts WHERE kind='imap' ORDER BY position,id")], 0); self.ch(f, "always_default_acc", "Neue Nachrichten immer mit dem Standardkonto schreiben", False)
        self.part(f, "Vorgaben für neue Nachrichten"); self.ch(f, "compose_plain", "Nur Text statt HTML senden", False); self.co(f, "def_importance", "Wichtigkeit", [(0, "Normal"), (1, "Hoch"), (-1, "Niedrig")], 0); self.co(f, "def_sensitivity", "Vertraulichkeit", X.MessageOptions.SENS, ""); self.ch(f, "def_receipt", "Lesebestätigung anfordern", False); self.ch(f, "def_dsn", "Übermittlungsbestätigung anfordern", False)
        self.part(f, "Senden und Eingeben"); self.ch(f, "send_now", "Sofort senden, sonst erst beim nächsten Abruf", True); self.ch(f, "ctrl_enter", keys("Mit Strg+Eingabe senden"), True); self.ch(f, "check_att", "Warnen, wenn ein erwähnter Anhang fehlt", True); self.ch(f, "paste_plain", "Immer nur Text einfügen, ohne Formatierung", False); self.ch(f, "resolve_names", "Namen beim Senden durch die Adresse aus den Kontakten ersetzen", True); self.ch(f, "autocomplete", "Adressen beim Eintippen vorschlagen", True); b = QPushButton("Gemerkte Adressen vergessen"); b.setToolTip("Vorgeschlagen werden danach nur noch Kontakte und neue Absender"); b.setMaximumWidth(260); b.clicked.connect(lambda: (self.s.set("ac_since", int(time.time())), b.setText("Erledigt"))); f.addRow("", b)

    def spelling(self, l):
        have = extras.dictionaries(); f = self.form(l)
        if not have:
            f.addRow(label("Es ist kein Wörterbuch vorhanden.\n" + plat.hint("spell"), "dim", True))
        self.ch(f, "spell", "Rechtschreibung beim Schreiben prüfen", True); self.ch(f, "spell_before", "Vor jedem Senden prüfen", False); w = QListWidget(); w.setMaximumHeight(130); on = self.s.get("spell_langs") or extras.usual(have)
        for x in have:
            i = QListWidgetItem(x); i.setCheckState(Qt.Checked if x in on else Qt.Unchecked); w.addItem(i)
        w.itemChanged.connect(lambda _: self.s.set("spell_langs", [w.item(k).text() for k in range(w.count()) if w.item(k).checkState() == Qt.Checked])); f.addRow("Wörterbücher", w); u = QPlainTextEdit("\n".join(self.s.get("user_words", []))); u.setPlaceholderText("Ein Wort je Zeile"); f.addRow("Eigene Wörter", u)

        def save():
            ws = sorted({x.strip() for x in u.toPlainText().splitlines() if x.strip()}); self.s.set("user_words", ws); sp = self.main.speller(); sp and setattr(sp, "extra", {x.lower() for x in ws})
        u.textChanged.connect(save); f.addRow(label("Zitierter Text, Adressen und Links werden nicht geprüft.", "dim", True))

    def signatures(self, l):
        g = lambda: dict(self.s.get("signatures", {})); l.addWidget(label("Jedes Konto hat eine eigene Signatur (Einstellungen > Konten). Hier legst du weitere an, auf Wunsch gestaltet mit Logo oder Foto, und bestimmst, welche wann erscheint.", "dim", True)); w = self.listpage(l, [("Gestalten …", lambda: design(True)), ("Neu, nur Text …", lambda: new()), ("Bearbeiten …", lambda: design(False)), ("Duplizieren", lambda: double()), ("Löschen", lambda: dele())]); w.itemDoubleClicked.connect(lambda _: design(False)); e = QPlainTextEdit(); e.setMaximumHeight(110); l.addWidget(e); f = QFormLayout(); l.addLayout(f)

        def fill(sel=None):
            self.fill(w, [(n, n, None) for n in sorted(g())]); [w.setCurrentRow(k) for k in range(w.count()) if w.item(k).text() == sel]; pickd()
            while f.rowCount():
                f.removeRow(0)
            for a in self.s.all("SELECT * FROM accounts WHERE kind='imap' ORDER BY position,id"):
                r = QHBoxLayout()
                for k, t in enumerate(("Neue Nachricht:", "Antwort und Weiterleitung:")):
                    c = combo([("acc", "Signatur des Kontos"), ("none", "Keine")] + [("n:" + n, n) for n in sorted(g())], (self.s.get("sig_use", {}).get(str(a["id"])) or ["acc", "acc"])[k]); c.currentIndexChanged.connect(lambda _, a=a["id"], k=k, c=c: use(a, k, c.currentData())); r.addWidget(label(t)); r.addWidget(c, 1)
                f.addRow(a["name"], r)

        def use(a, k, v):
            x = self.s.get("sig_use", {}); y = x.get(str(a)) or ["acc", "acc"]; y[k] = v; x[str(a)] = y; self.s.set("sig_use", x)

        cards = lambda: self.s.get("signature_cards", {})

        def design(fresh):
            from .ui_signature import Designer
            n = "" if fresh else self.cur(w)
            if n and n not in cards():
                e.setFocus(); return
            if fresh or n:
                d = Designer(self.main, n or "", self)
                if d.exec():
                    fill(d.name)

        def double():
            n = self.cur(w); x = g()
            if n:
                k = next(f"{n} {i}" for i in range(2, 999) if f"{n} {i}" not in x); x[k] = x[n]; self.s.set("signatures", x); c = cards()
                if n in c:
                    c[k] = c[n]; self.s.set("signature_cards", c)
                fill(k)

        def new():
            n, ok = QInputDialog.getText(self, "Signatur", "Name:"); n = n.strip()
            if ok and n:
                x = g(); x.setdefault(n, ""); self.s.set("signatures", x); fill(n); e.setFocus()

        def dele():
            n = self.cur(w); x = g()
            if n:
                x.pop(n, None); self.s.set("signatures", x); c = cards(); c.pop(n, None); self.s.set("signature_cards", c); u = self.s.get("sig_use", {}); [u.update({k: ["acc" if z == "n:" + n else z for z in v]}) for k, v in u.items()]; self.s.set("sig_use", u); fill()

        def pickd(*_):
            e.blockSignals(True); e.setPlainText(g().get(self.cur(w), "")); e.blockSignals(False); e.setEnabled(bool(self.cur(w)) and self.cur(w) not in cards())

        def edit():
            n = self.cur(w)
            if n and n not in cards():
                x = g(); x[n] = e.toPlainText(); self.s.set("signatures", x)
        w.currentItemChanged.connect(pickd); e.textChanged.connect(edit); fill()

    def ribbon(self, l):
        from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem
        from . import ui_ribbon as R
        l.addWidget(label("Haken entfernen, um einzelne Schaltflächen oder ganze Gruppen auszublenden. Die Bezeichnungen sind nach Bereich und Reiter sortiert.", "dim", True)); t = QTreeWidget(); t.setHeaderHidden(True); l.addWidget(t, 1); r = QHBoxLayout(); l.addLayout(r); fold = QCheckBox("Menüband eingeklappt"); fold.setChecked(self.s.get("ribbon_folded", False)); fold.toggled.connect(lambda on: (self.s.set("ribbon_folded", on), self.main.ribbon_changed())); r.addWidget(fold); r.addStretch(); b = QPushButton("Zurücksetzen"); r.addWidget(b)

        def fill():
            t.blockSignals(True); t.clear(); hid = set(self.s.get("ribbon_hidden", []))
            for k, name, tabs in R.MODULES:
                top = QTreeWidgetItem(t, [name])
                for tab, gs in tabs(self.main):
                    x = QTreeWidgetItem(top, [tab])
                    for g, cs in gs:
                        y = QTreeWidgetItem(x, [g]); key = f"{k}/{tab}/{g}"; y.setData(0, Qt.UserRole, key); y.setCheckState(0, Qt.Unchecked if key in hid else Qt.Checked)
                        for c in cs:
                            z = QTreeWidgetItem(y, [c.name]); z.setIcon(0, R.ribbon_icon(c.icon)); z.setData(0, Qt.UserRole, f"{key}/{c.name}"); z.setCheckState(0, Qt.Unchecked if f"{key}/{c.name}" in hid else Qt.Checked)
            t.topLevelItem(0).setExpanded(True); t.topLevelItem(0).child(0).setExpanded(True); t.blockSignals(False)

        def save(i, _):
            k = i.data(0, Qt.UserRole); h = set(self.s.get("ribbon_hidden", []))
            if k:
                h = h - {k} if i.checkState(0) == Qt.Checked else h | {k}; self.s.set("ribbon_hidden", sorted(h)); self.main.build_ribbon()
        t.itemChanged.connect(save); b.clicked.connect(lambda: (self.s.set("ribbon_hidden", []), fill(), self.main.build_ribbon())); fill()

    def toolbar(self, l):
        from .ui_mail import TOOLBAR
        m = self.main.mail; names = {k: a.text() for k, a in m.tools.items() if k[0] != "_"}; l.addWidget(label("Haken setzen, um eine Schaltfläche zu zeigen; mit der Maus ziehen, um die Reihenfolge zu ändern. Gilt für die schmale Symbolleiste, die du unter „Ansicht“ statt des Menübands wählen kannst.", "dim", True)); w = QListWidget(); w.setDragDropMode(QListWidget.InternalMove); l.addWidget(w, 1); r = QHBoxLayout(); l.addLayout(r); c = QCheckBox("Beschriftungen anzeigen"); c.setChecked(self.s.get("toolbar_labels", False)); r.addWidget(c); r.addStretch(); b = QPushButton("Zurücksetzen"); r.addWidget(b)

        def fill():
            on = [k for k in self.s.get("toolbar", TOOLBAR) if k in names]; w.blockSignals(True); w.clear()
            for k in on + [k for k in names if k not in on]:
                i = QListWidgetItem(names[k]); i.setData(Qt.UserRole, k); i.setCheckState(Qt.Checked if k in on else Qt.Unchecked); w.addItem(i)
            w.blockSignals(False)
        save = lambda *_: (self.s.set("toolbar", [w.item(k).data(Qt.UserRole) for k in range(w.count()) if w.item(k).checkState() == Qt.Checked]), m.fill_toolbar())
        w.itemChanged.connect(save); w.model().rowsMoved.connect(lambda *_: QTimer.singleShot(0, save)); c.toggled.connect(lambda x: (self.s.set("toolbar_labels", x), m.fill_toolbar())); b.clicked.connect(lambda: (self.s.set("toolbar", TOOLBAR), fill(), m.fill_toolbar())); fill()

    def people(self, l):
        f = self.form(l); self.part(f, "Kontakte"); self.co(f, "name_order", "Namen anzeigen als", [("first", "Vorname Nachname"), ("last", "Nachname, Vorname")], "first"); self.co(f, "contact_sort", "Sortieren nach", [("name", "Anzeigename"), ("last", "Nachname"), ("org", "Firma")], "name"); self.ch(f, "contact_dupes", "Beim Anlegen auf doppelte Kontakte prüfen", True)
        self.part(f, "Aufgaben"); self.ch(f, "task_remind", "An fällige Aufgaben erinnern", False); self.co(f, "task_hour", "Uhrzeit der Erinnerung", [(i, f"{i:02d}:00") for i in range(24)], 9); self.farbe(f, "color_over", "Farbe überfälliger Aufgaben", "#b8412f"); self.farbe(f, "color_done", "Farbe erledigter Aufgaben", "#78848a")

    def reminding(self, l):
        f = self.form(l); self.ch(f, "remind", "Erinnerungen anzeigen", True); self.ch(f, "remind_top", "Erinnerungsfenster vor allen anderen Fenstern", True); self.ch(f, "remind_sound", "Ton abspielen", False); self.ch(f, "remind_past", "Erinnerungen für vergangene Termine von selbst schließen", False)

    def searching(self, l):
        f = self.form(l); self.co(f, "search_scope", "Suchen in", [("all", "Alle Konten"), ("account", "Aktuelles Konto"), ("folder", "Aktueller Ordner"), ("tree", "Ordner mit Unterordnern")], "all"); self.ch(f, "search_trash", "Papierkorb und Junk einbeziehen", False); self.ch(f, "highlight", "Gefundene Wörter in der Nachricht hervorheben", True); f.addRow(label("Die Suche läuft auf diesem Rechner über alle geladenen Nachrichten. Wie weit zurück geladen wird, steht beim Konto unter „Nachrichten laden“.", "dim", True))

    def away(self, l):
        from PySide6.QtCore import QDateTime
        from PySide6.QtWidgets import QDateTimeEdit
        a = self.s.get("autoreply") or {}; f = self.form(l); f.addRow(label("Zugpost beantwortet Nachrichten nur, solange das Programm läuft. Für lange Abwesenheiten ist die Abwesenheitsnotiz auf der Webseite deines Anbieters sicherer; schalte nicht beide ein.", "dim", True)); on = QCheckBox("Automatische Antworten senden"); on.setChecked(bool(a.get("on"))); f.addRow("", on); T = lambda t: QDateTime.fromSecsSinceEpoch(t); ds = []
        for k, t, d in (("from", "Von", QDateTime.currentDateTime()), ("to", "Bis", QDateTime.currentDateTime().addDays(7))):
            c = QCheckBox(); c.setChecked(bool(a.get(k))); e = QDateTimeEdit(T(a[k]) if a.get(k) else d); e.setCalendarPopup(True); e.setDisplayFormat("dd.MM.yyyy HH:mm"); e.setEnabled(c.isChecked()); c.toggled.connect(e.setEnabled); r = QHBoxLayout(); r.addWidget(c); r.addWidget(e, 1); f.addRow(t, r); ds.append((k, c, e))
        ct = QCheckBox("Nur Personen aus meinen Kontakten antworten"); ct.setChecked(bool(a.get("contacts"))); f.addRow("", ct); su = QLineEdit(a.get("subject", "Automatische Antwort")); f.addRow("Betreff", su); tx = QPlainTextEdit(a.get("text", "")); tx.setPlaceholderText("Vielen Dank für deine Nachricht. Ich bin bis … nicht erreichbar."); f.addRow("Text", tx); st = label("", "dim", True); f.addRow(st)

        def save(*_):
            o = self.s.get("autoreply") or {}; n = dict(o, on=on.isChecked(), contacts=ct.isChecked(), subject=su.text().strip(), text=tx.toPlainText()); [n.update({k: e.dateTime().toSecsSinceEpoch() if c.isChecked() else 0}) for k, c, e in ds]
            if n["on"] and not o.get("on"):
                n.update(since=int(time.time()), log={})
            self.s.set("autoreply", n); st.setText("Bitte noch einen Text eintragen, vorher wird nichts gesendet." if n["on"] and not n["text"].strip() else "Eingeschaltet. Jede Person bekommt eine Antwort je Abwesenheit. Listen, Newsletter und automatische Nachrichten bekommen keine." if n["on"] else "Ausgeschaltet.")
        [s.connect(save) for s in [on.toggled, ct.toggled, su.editingFinished, tx.textChanged] + [x for _, c, e in ds for x in (c.toggled, e.dateTimeChanged)]]; save()

    def steps(self, l):
        g = lambda: self.s.get("quicksteps", X.STEPS)

        def put(x):
            self.s.set("quicksteps", x); self.main.mail.bind_steps(); self.main.build_ribbon(); self.fill(w, [(k, q["name"] + (f"   ({keys(q['key'].replace('Ctrl', 'Strg').replace('Shift', 'Umschalt'))})" if q.get("key") else ""), None) for k, q in enumerate(x)])

        def edit(new=False):
            k = self.cur(w); x = g()
            if new or k is not None:
                d = X.StepDialog(self.main, None if new else x[k])
                if d.exec():
                    [q.update(key="") for i, q in enumerate(x) if d.r["key"] and q.get("key") == d.r["key"] and (new or i != k)]; x[k if not new else len(x):None if new else k + 1] = [d.r]; put(x)

        def up():
            k = self.cur(w); x = g()
            if k:
                x[k - 1], x[k] = x[k], x[k - 1]; put(x); w.setCurrentRow(k - 1)
        l.addWidget(label("Ein QuickStep führt mehrere Aktionen mit einem Klick oder Tastenkürzel aus.", "dim", True)); w = self.listpage(l, [("Neu …", lambda: edit(True)), ("Bearbeiten …", edit), ("Nach oben", up), ("Löschen", lambda: self.cur(w) is not None and put([q for i, q in enumerate(g()) if i != self.cur(w)])), ("Zurücksetzen", lambda: put(X.STEPS))]); w.itemDoubleClicked.connect(lambda _: edit()); put(g())

    def cleaning(self, l):
        f = self.form(l); f.addRow(label("„Aufräumen“ verschiebt Nachrichten in den Papierkorb, deren Text vollständig in einer späteren Antwort steht. Nachrichten mit Anhang, Signatur oder Verschlüsselung bleiben immer.", "dim", True)); self.ch(f, "clean_keep_unread", "Ungelesene Nachrichten behalten", True); self.ch(f, "clean_keep_cat", "Kategorisierte Nachrichten behalten", True); self.ch(f, "clean_keep_flag", "Gekennzeichnete Nachrichten behalten", True)
        self.part(f, "Archivieren"); self.co(f, "autoarchive", "Alte gelesene Nachrichten archivieren", [(0, "Aus"), (3, "nach 3 Monaten"), (6, "nach 6 Monaten"), (12, "nach 1 Jahr"), (24, "nach 2 Jahren")], 0); f.addRow(label("Gilt für die Posteingänge, einmal am Tag. Ziel ist der Archivordner desselben Kontos; auf dem Server wird nichts gelöscht.", "dim", True)); h = QHBoxLayout(); [h.addWidget(X.push(t, fn)) for t, fn in (("Von Hand archivieren …", lambda: (X.ArchiveDialog(self.main).exec(), self.main.mail.changed())), ("Postfachgröße …", lambda: X.SizeDialog(self.main).exec()))]; h.addStretch(); f.addRow(h)

    def help(self, l):
        t = X.table(["Taste", "Wirkung"], 1); t.setColumnWidth(0, 210); t.setRowCount(len(X.SHORTCUTS)); [t.setItem(r, c, X.QTableWidgetItem(keys(x[c]) if c == 0 else x[c])) for r, x in enumerate(X.SHORTCUTS) for c in (0, 1)]; l.addWidget(t, 1); l.addWidget(label(f"{APP} {VERSION}. Die ausführliche Anleitung steht in der Datei LIESMICH" + (", nach der Installation unter /usr/share/doc/zugpost." if not (plat.WIN or plat.MAC) else " auf der Projektseite."), "dim", True))

    def calendar(self, l):
        f = self.form(l); H = [(i, f"{i:02d}:00") for i in range(24)]; self.co(f, "first_day", "Woche beginnt am", [(0, "Montag"), (5, "Samstag"), (6, "Sonntag")], 0); self.co(f, "work_start", "Arbeitsbeginn", H, 8); self.co(f, "work_end", "Arbeitsende", H, 17); r = QHBoxLayout()
        for i in range(7):
            c = QCheckBox(DAYS[i][:2]); c.setChecked(i in self.s.get("work_days", [0, 1, 2, 3, 4])); c.toggled.connect(lambda on, i=i: (self.s.set("work_days", sorted(set(self.s.get("work_days", [0, 1, 2, 3, 4])) | {i} if on else set(self.s.get("work_days", [0, 1, 2, 3, 4])) - {i})), self.live())); r.addWidget(c)
        f.addRow("Arbeitstage", r); self.co(f, "default_duration", "Standarddauer", [(x, f"{x} Minuten") for x in (15, 30, 45, 60, 90)], 30); from .ui_cal import REMIND; self.co(f, "default_reminder", "Standarderinnerung", REMIND, 15); from zoneinfo import available_timezones; Z = [("", "Keine")] + [(z, z) for z in sorted(available_timezones()) if "/" in z and not z.startswith(("Etc", "posix", "right"))]; self.co(f, "second_tz", "Zweite Zeitzone", Z, ""); self.tx(f, "second_tz_label", "Kürzel dazu", ph="bis 4 Zeichen, z. B. NY"); self.co(f, "third_tz", "Dritte Zeitzone", Z, ""); self.tx(f, "third_tz_label", "Kürzel dazu", ph="bis 4 Zeichen"); self.co(f, "holidays", "Feiertage", extras.STATES, ""); self.farbe(f, "color_holiday", "Farbe der Feiertage", "#7a6a9c"); self.ch(f, "week_numbers", "Kalenderwochen anzeigen", True); self.ch(f, "show_bell", "Glocke bei Terminen mit Erinnerung", True); self.part(f, "Besprechungen"); E = [(0, "Aus"), (5, "5 Minuten"), (10, "10 Minuten"), (15, "15 Minuten")]; self.co(f, "end_early_short", "Unter 1 Stunde früher beenden", E[:3], 0); self.co(f, "end_early_long", "Ab 1 Stunde früher beenden", E, 0); self.co(f, "auto_invites", "Einladungen aus meinen Kontakten", [("", "immer selbst beantworten"), ("accept", "annehmen, wenn Zeit frei ist"), ("decline", "annehmen, bei Überschneidung ablehnen")], ""); self.ch(f, "invite_delete", "Einladung nach dem Beantworten in den Papierkorb", False); self.ch(f, "keep_declined", "Abgelehnte Besprechungen im Kalender behalten", False); self.tx(f, "meet_base", "Adresse für Online-Besprechungen", "https://meet.jit.si/")

    def listpage(self, l, buttons):
        w = QListWidget(); l.addWidget(w, 1); r = QHBoxLayout(); l.addLayout(r)
        for t, fn in buttons:
            b = QPushButton(t); b.clicked.connect(lambda _=0, fn=fn: fn()); r.addWidget(b)
        r.addStretch(); return w

    def cur(self, w):
        return w.currentItem().data(Qt.UserRole) if w.currentItem() else None

    def fill(self, w, rows):
        w.clear()
        for k, t, c in rows:
            i = QListWidgetItem(t); i.setData(Qt.UserRole, k); w.addItem(i)
            if c:
                px = QPixmap(14, 14); px.fill(QColor(c)); i.setIcon(QIcon(px))

    def accounts(self, l):
        from .ui_shared import SharedDialog
        def fill():
            self.fill(w, [(a["id"], f"{a['name']}  ·  " + (f"freigegeben, über {self.s.one('SELECT name FROM accounts WHERE id=?', a['owner'])[0]}" if a["owner"] else a["imap_host"] or ""), None) for a in self.s.all("SELECT * FROM accounts WHERE kind='imap' ORDER BY position,id")])

        def edit(new=False):
            a = None if new else self.s.one("SELECT * FROM accounts WHERE id=?", self.cur(w) or 0)
            if new:
                from .ui_setup import add
                n = self.s.one("SELECT COUNT(*) FROM accounts")[0]; add(self.main); fill()
                if self.s.one("SELECT COUNT(*) FROM accounts")[0] != n:
                    self.main.mail.refresh(); self.main.engine.sync()
            elif a and (SharedDialog if a and a["owner"] else AccountDialog)(self.main, a).exec():
                fill(); self.main.mail.refresh(); self.main.engine.sync()

        def shared():
            self.main.add_shared(); fill()

        def up():
            i = self.cur(w); ids = [w.item(k).data(Qt.UserRole) for k in range(w.count())]
            if i and ids.index(i):
                k = ids.index(i); ids[k - 1], ids[k] = ids[k], ids[k - 1]; [self.s.update("accounts", x, position=n) for n, x in enumerate(ids)]; fill(); w.setCurrentRow(k - 1); self.main.mail.build_tree()

        def rem():
            i = self.cur(w)
            n = i and self.s.one("SELECT COUNT(*) FROM accounts WHERE owner=?", i)[0]
            p = i and net.is_pop(self.s.one("SELECT * FROM accounts WHERE id=?", i))
            if p and not ask(self, "POP3-Konto entfernen", "Achtung: Die Nachrichten dieses Kontos liegen auf diesem Rechner, manche vielleicht nur noch hier. Mit dem Konto werden sie alle gelöscht. Leg vorher eine Sicherung an oder verschiebe sie in die lokalen Ordner.", "Trotzdem weiter", danger=True):
                return
            if i and ask(self, "Konto entfernen", (f"Damit verschwinden auch {n} freigegebene(s) Postfach/Postfächer, die über dieses Konto geöffnet sind. " if n else "") + "Das Konto und die hier gespeicherten Kopien der Nachrichten entfernen? " + ("" if p else "Auf dem Server bleibt alles erhalten. ") + "Noch nicht übertragene Änderungen und geplante Nachrichten gehen verloren.", "Entfernen", danger=True):
                self.main.engine.remove_account(i); fill(); self.main.mail.select_key(["unified"]); self.main.mail.refresh()
        w = self.listpage(l, [("Hinzufügen …", lambda: edit(True)), ("Freigegebenes Postfach …", shared), ("Bearbeiten …", edit), ("Nach oben", up), ("Entfernen …", rem)]); w.itemDoubleClicked.connect(lambda _: edit()); fill()

    def rules(self, l):
        def fill():
            w.blockSignals(True); self.fill(w, [(r["id"], r["name"], None) for r in self.s.all("SELECT * FROM rules ORDER BY position,id")])
            for k in range(w.count()):
                w.item(k).setCheckState(Qt.Checked if self.s.one("SELECT enabled FROM rules WHERE id=?", w.item(k).data(Qt.UserRole))[0] else Qt.Unchecked)
            w.blockSignals(False)

        def edit(new=False):
            r = None if new else self.s.one("SELECT * FROM rules WHERE id=?", self.cur(w) or 0)
            if (new or r) and RuleDialog(self.main, r).exec():
                fill()

        def up():
            ids = [w.item(k).data(Qt.UserRole) for k in range(w.count())]; i = self.cur(w)
            if i and ids.index(i):
                k = ids.index(i); ids[k - 1], ids[k] = ids[k], ids[k - 1]; [self.s.update("rules", x, position=n) for n, x in enumerate(ids)]; fill(); w.setCurrentRow(k - 1)

        def exp():
            f, _ = QFileDialog.getSaveFileName(self, "Regeln exportieren", os.path.expanduser("~/Zugpost-Regeln.json"))
            if f:
                fn = {str(x["id"]): x["name"] for x in self.s.all("SELECT * FROM folders")}; out = []
                for r in self.s.all("SELECT * FROM rules ORDER BY position,id"):
                    a = json.loads(r["actions"]); [x.update(folder=fn.get(str(x["value"]), "")) for x in a if x["do"] in ("move", "copy")]; out.append(dict(name=r["name"], match_all=r["match_all"], enabled=r["enabled"], conditions=json.loads(r["conditions"]), actions=a))
                json.dump(out, open(f, "w"), ensure_ascii=False, indent=1)

        def imp():
            f, _ = QFileDialog.getOpenFileName(self, "Regeln importieren", os.path.expanduser("~"), "Regeln (*.json)")
            try:
                for r in json.load(open(f)) if f else ():
                    for x in r["actions"]:
                        if x["do"] in ("move", "copy"):
                            z = self.s.one("SELECT id FROM folders WHERE name=? ORDER BY account_id", x.pop("folder", "")); x["value"] = str(z[0]) if z else None
                    self.s.insert("rules", name=str(r["name"]), match_all=int(r["match_all"]), enabled=int(r["enabled"]), conditions=json.dumps(r["conditions"]), actions=json.dumps(r["actions"]))
            except (ValueError, KeyError, TypeError):
                tell(self, "Importieren", "Die Datei enthält keine Zugpost-Regeln.", True)
            fill()
        l.addWidget(label("Regeln laufen von oben nach unten auf neue Nachrichten im Posteingang.", "dim", True)); w = self.listpage(l, [("Hinzufügen …", lambda: edit(True)), ("Bearbeiten …", edit), ("Nach oben", up), ("Löschen", lambda: (self.s.run("DELETE FROM rules WHERE id=?", self.cur(w) or 0), fill())), ("Importieren …", imp), ("Exportieren …", exp)]); w.itemDoubleClicked.connect(lambda _: edit()); w.itemChanged.connect(lambda i: self.s.update("rules", i.data(Qt.UserRole), enabled=int(i.checkState() == Qt.Checked))); fill()

    def cats(self, l):
        fill = lambda: (self.fill(w, [(r["name"], r["name"], r["color"]) for r in self.s.all("SELECT * FROM categories")]), self.main.mail.refresh())

        def add():
            n, ok = QInputDialog.getText(self, "Kategorie", "Name:"); n = n.strip().replace(",", " ")
            if ok and n:
                c = QColorDialog.getColor(QColor("#2f7f77"), self); self.s.run("INSERT OR REPLACE INTO categories VALUES(?,?)", n, c.name() if c.isValid() else "#2f7f77"); fill()

        def col():
            n = self.cur(w); c = QColorDialog.getColor(parent=self) if n else None
            if c and c.isValid():
                self.s.run("UPDATE categories SET color=? WHERE name=?", c.name(), n); fill(); self.main.cal.refresh()
        w = self.listpage(l, [("Hinzufügen …", add), ("Farbe …", col), ("Löschen", lambda: (self.s.run("DELETE FROM categories WHERE name=?", self.cur(w) or ""), fill()))]); self.fill(w, [(r["name"], r["name"], r["color"]) for r in self.s.all("SELECT * FROM categories")])

    def templates(self, l):
        fill = lambda: self.fill(w, [(r["id"], r["name"], None) for r in self.s.all("SELECT * FROM templates ORDER BY name")]); l.addWidget(label("Neue Vorlagen legst du im Schreibfenster an: Weitere Optionen > Als Vorlage speichern.", "dim", True)); w = self.listpage(l, [("Löschen", lambda: (self.s.run("DELETE FROM templates WHERE id=?", self.cur(w) or 0), fill()))]); fill()

    def blocked(self, l):
        fill = lambda: self.fill(w, [(a, a, None) for a in self.s.get("blocked", [])])

        def add():
            a, ok = QInputDialog.getText(self, "Blockieren", "Adresse oder @domain.de:"); a = a.strip().lower()
            if ok and "@" in a:
                self.s.set("blocked", sorted(set(self.s.get("blocked", []) + [a]))); fill()
        w = self.listpage(l, [("Hinzufügen …", add), ("Freigeben", lambda: (self.s.set("blocked", [x for x in self.s.get("blocked", []) if x != self.cur(w)]), fill()))]); fill()

    def data(self, l):
        from . import crypt, ui_backup as B
        f = QFormLayout(); l.addLayout(f); self.part(f, "Sicherungen mit Passwort"); cs = label("", "dim", True); f.addRow(cs); cr = QHBoxLayout(); b_on, b_off = X.push("", lambda: (B.CryptDialog(self.main).exec(), state())), X.push("Ausschalten …", lambda: (B.turn_off(self, self.s), state())); [cr.addWidget(x) for x in (b_on, b_off)]; cr.addStretch(); f.addRow(cr); self.b_crypt = b_on

        def state():
            on = self.s.get("backup_crypt", False); b_on.setText("Passwort ändern …" if on else "Verschlüsselung einrichten …"); b_off.setVisible(on); t = "Aus. Sicherungen enthalten alle Nachrichten lesbar für jeden, der die Datei bekommt. Mit einem Passwort sind sie auch auf einem USB-Stick oder in der Cloud geschützt."
            if on:
                try:
                    crypt.key(self.s); t = "An. Neue Sicherungen lassen sich nur mit deinem Passwort öffnen."
                except OSError as e:
                    t = str(e)
            cs.setText(t)
        state(); l.addSpacing(10)
        for t, d, fn in (("Sicherung erstellen …", "Nachrichten, Kalender, Kontakte und Einstellungen in eine Datei schreiben", self.main.backup), ("Sicherung zurückspielen …", "Ersetzt den aktuellen Stand; der alte bleibt als Ordner erhalten", self.main.restore), ("Nachrichten importieren …", "Aus .eml- oder .mbox-Dateien in die lokalen Ordner", self.main.import_mail), ("Outlook-Datei importieren …", "Nachrichten aus einer .pst-Datei, braucht das Paket libpst", self.main.import_pst), ("RSS-Feeds …", "Nachrichtenseiten abonnieren und wie E-Mails lesen", lambda: X.FeedDialog(self.main).exec()), ("Maildir-Ordner importieren …", "Evolution legt lokale Mails unter ~/.local/share/evolution/mail/local ab", self.main.import_maildir)):
            b = QPushButton(t); b.clicked.connect(lambda _=0, fn=fn: fn()); b.setMaximumWidth(280); l.addWidget(b); l.addWidget(label(d, "dim", True)); l.addSpacing(8)
        f = QFormLayout(); l.addLayout(f); self.part(f, "Automatische Sicherung"); self.co(f, "auto_backup", "Sichern", [(0, "Aus"), (1, "täglich"), (7, "wöchentlich"), (30, "monatlich")], 7); self.co(f, "auto_backup_keep", "Aufheben", [(1, "nur die neueste"), (3, "die letzten 3"), (5, "die letzten 5"), (10, "die letzten 10")], 3); r = QHBoxLayout(); w = label(extras.backup_dir(self.s), wrap=True); w.setTextInteractionFlags(Qt.TextSelectableByMouse); r.addWidget(w, 1); f.addRow("Ordner", r); st = label("", "dim", True)

        def info():
            t, e = self.s.get("auto_backup_last", 0), self.s.get("auto_backup_info", ""); w.setText(extras.backup_dir(self.s)); st.setText((f"Letzte Sicherung: {long_date(t)}" if t else "Noch keine automatische Sicherung") + (f"\nLetzter Versuch fehlgeschlagen: {e}" if e else ""))

        def folder():
            d = QFileDialog.getExistingDirectory(self, "Ordner für Sicherungen", extras.backup_dir(self.s))
            if d:
                self.s.set("auto_backup_dir", d); info()

        def now():
            self.main.engine.auto_backup(True); st.setText("Sicherung läuft …"); t = QTimer(self, interval=500); t.timeout.connect(lambda: self.main.engine.saving or (t.stop(), info())); t.start()
        r.addWidget(X.push("Ändern …", folder)); f.addRow("", st); f.addRow("", X.push("Jetzt sichern", now)); f.addRow(label("Gegen einen Ausfall der Festplatte hilft nur ein Ordner auf einem anderen Laufwerk. Lädt OneDrive oder ein ähnlicher Dienst den Ordner hoch, schütze die Sicherungen oben mit einem Passwort.", "dim", True)); info()
        l.addStretch(); l.addWidget(label(f"Speicherort: {self.s.dir}", "dim", True))
