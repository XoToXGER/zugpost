import json, mimetypes, os, re, time
from datetime import datetime, timedelta
from PySide6.QtCore import QDateTime, QStringListModel, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QImage, QFont, QTextCharFormat, QTextCursor, QTextListFormat
from PySide6.QtWidgets import (QColorDialog, QComboBox, QCompleter, QDateTimeEdit, QDialog, QDialogButtonBox, QFileDialog, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMainWindow, QMenu, QTextEdit, QToolBar, QToolButton, QVBoxLayout, QWidget)
from . import mailutil as mu, pgp, plat, smime, ui_extra as X, ui_insert as I, ui_ribbon as R, ui_signature as G
from .ui_common import *


class AddressEdit(QLineEdit):
    """Mehrere Adressen mit Vorschlägen aus den Kontakten für den jeweils letzten Eintrag."""
    def __init__(self, book):
        super().__init__()
        self.comp = QCompleter(book, self); self.comp.setWidget(self); self.comp.setCaseSensitivity(Qt.CaseInsensitive); self.comp.setFilterMode(Qt.MatchContains)
        self.comp.activated.connect(self.put); self.textEdited.connect(self.suggest)

    def last(self):
        return re.split(r"[,;]\s*(?=(?:[^\"]*\"[^\"]*\")*[^\"]*$)", self.text()[:self.cursorPosition()])[-1].strip()

    def suggest(self):
        t = self.last()
        if len(t) < 2:
            self.comp.popup().hide(); return
        self.comp.setCompletionPrefix(t)
        self.comp.complete()

    def put(self, v):
        c = self.cursorPosition(); head = self.text()[:c]; head = head[:len(head) - len(self.last())] if self.last() else head
        self.setText(head + v + ", " + self.text()[c:].lstrip(" ,"))


class Body(I.ImageText, QTextEdit):
    def __init__(self, win):
        super().__init__(); self.win, self.images = win, {}; self.setAcceptRichText(True)

    def canInsertFromMimeData(self, m):
        return m.hasUrls() or m.hasImage() or super().canInsertFromMimeData(m)

    def insertFromMimeData(self, m):
        files = [u.toLocalFile() for u in m.urls() if u.isLocalFile()] if m.hasUrls() else []
        if files:
            self.win.attach_files(files)
        elif self.win.s.get("paste_plain", False) and m.hasText():
            self.insertPlainText(m.text())
        elif m.hasImage():
            d, t = I.encode(QImage(m.imageData())); n = f"Bild-{datetime.now():%H%M%S}" + (".png" if t == "image/png" else ".jpg"); self.win.a_plain.isChecked() and self.win.add_attachment(n, t, d) or self.insert_image(d, t, n)
        else:
            super().insertFromMimeData(m)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Tab, Qt.Key_Backtab) and self.step_cell(e.key() == Qt.Key_Backtab):
            return
        super().keyPressEvent(e)


    def contextMenuEvent(self, e):
        m = self.createStandardContextMenu(e.pos()); im = self.image_at(e.pos())
        if im or self.cursorForPosition(e.pos()).currentTable():
            first = m.actions()[0] if m.actions() else None; n = QMenu(m); im and self.image_menu(n, im)
            if not im:
                self.textCursor().hasSelection() or self.setTextCursor(self.cursorForPosition(e.pos())); x = n.addMenu("Tabelle"); self.table_menu(x); n.addSeparator()
            self._extra = n; m.insertActions(first, n.actions())
        c = self.cursorForPosition(e.pos()); c.select(QTextCursor.WordUnderCursor); w = c.selectedText(); sp = self.win.main.speller(); g = sp.ask(w) if sp and w else None
        if g is not None:
            first = m.actions()[0] if m.actions() else None; acts = []
            for t in g[:6]:
                a = QAction(t, m); f = a.font(); f.setBold(True); a.setFont(f); a.triggered.connect(lambda _=0, t=t: c.insertText(t)); acts.append(a)
            if not g:
                a = QAction("Keine Vorschläge", m); a.setEnabled(False); acts.append(a)
            a = QAction("Zum Wörterbuch hinzufügen", m); a.triggered.connect(lambda: (self.win.main.learn(w), self.win.hl.rehighlight())); acts.append(a); s = QAction(m); s.setSeparator(True); m.insertActions(first, acts + [s])
        m.exec(e.globalPos())


def g_ribbon(s):
    return s.get("ribbon", True)


class Compose(QMainWindow):
    def __init__(self, main, account=None, to="", cc="", bcc="", subject="", quote=None, attachments=(), reply_to=None, headers=("", ""), draft_id=None, body_html=None, body_text=None, reply=False, images=()):
        super().__init__()
        self.setAttribute(Qt.WA_DeleteOnClose); self.main, self.s = main, main.store
        self.reply_to, self.headers, self.draft_id, self.atts, self.sent = reply_to, headers, draft_id, [], False; g = self.s.get; self.is_reply, self.opts, self.named = reply, {k: v for k, v in {"Sensitivity": g("def_sensitivity", ""), "dsn": g("def_dsn", False)}.items() if v}, None
        self.setWindowTitle(subject or "Neue Nachricht"); self.resize(860, 680); self.setWindowIcon(app_icon())
        tb = QToolBar(); tb.setMovable(False); self.addToolBar(tb)
        s = QToolButton(); s.setObjectName("primary"); s.setText("Senden"); s.setIcon(icon("send", "#ffffff")); s.setToolButtonStyle(Qt.ToolButtonTextBesideIcon); s.setToolTip(keys("Senden (Strg+Eingabe)"))
        s.clicked.connect(lambda: self.send()); tb.addWidget(s)
        self.addAction(action(self, "Senden", None, self.send, "Ctrl+Return")) if g("ctrl_enter", True) else s.setToolTip("Senden"); self.addAction(action(self, "Nur Text einfügen", None, self.paste_plain, "Ctrl+Shift+V"))
        tb.addAction(action(self, "Später senden", "clock", self.send_later)); tb.addSeparator()
        tb.addAction(action(self, "Datei anhängen", "attach", self.pick_files, "Ctrl+Shift+A")); tb.addAction(action(self, "Adressbuch", "people", lambda: X.AddressPicker(self).exec(), "Ctrl+Shift+B")); tb.addAction(action(self, "Rechtschreibung prüfen", "spell", self.check_spelling, "F7"))
        self.a_sign = action(self, "Signieren", "sign", lambda v: None, check=True); self.a_enc = action(self, "Verschlüsseln", "lock", self.enc_toggled, check=True)
        self.has_pgp = pgp.available() or bool(self.s.one("SELECT 1 FROM certs WHERE own=1"))
        if self.has_pgp:
            tb.addAction(self.a_sign); tb.addAction(self.a_enc)
        more = button("more", "Weitere Optionen"); more.setPopupMode(QToolButton.InstantPopup); m = QMenu(more); more.setMenu(m)
        self.a_receipt = action(self, "Lesebestätigung anfordern", check=True); self.a_plain = action(self, "Nur Text senden", check=True)
        pm = m.addMenu("Wichtigkeit"); self.importance = g("def_importance", 0) if not draft_id else 0; self.a_receipt.setChecked(g("def_receipt", False) and not draft_id); self.a_plain.setChecked(g("compose_plain", False))
        from PySide6.QtGui import QActionGroup
        g = QActionGroup(self)
        for v, t in ((1, "Hoch"), (0, "Normal"), (-1, "Niedrig")):
            a = QAction(t, g, checkable=True, checked=v == self.importance); a.triggered.connect(lambda _, v=v: setattr(self, "importance", v)); pm.addAction(a)
        m.addActions([self.a_receipt, self.a_plain]); m.addAction("Nachrichtenoptionen …", lambda: X.MessageOptions(self).exec()); m.addSeparator(); self.sigs = m.addMenu("Signatur"); self.sigs.aboutToShow.connect(lambda: self.fill_signatures())
        self.tpl = m.addMenu("Vorlage einfügen"); self.tpl.aboutToShow.connect(lambda: self.fill_templates())
        m.addAction(action(self, "Als Vorlage speichern …", None, self.save_template)); m.addAction(action(self, "Entwurf speichern", None, lambda: self.save_draft(True), "Ctrl+S"))
        tb.addWidget(more); self.addActions([a for a in tb.actions() + m.actions() if not a.shortcut().isEmpty()]); self.tb = tb
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(12, 10, 12, 6); g = QGridLayout(); g.setVerticalSpacing(5); v.addLayout(g)
        self.frm = QComboBox()
        for a in self.s.all("SELECT * FROM accounts WHERE kind='imap' AND enabled=1 ORDER BY position,id"):
            self.frm.addItem(mu.formataddr_u((a["realname"], a["email"])), a["id"])
        if account:
            pick(self.frm, account)
        book = QStringListModel(main.address_book(), self)
        self.to, self.cc, self.bcc, self.subj = AddressEdit(book), AddressEdit(book), AddressEdit(book), QLineEdit(subject)
        self.to.setText(to); self.cc.setText(cc); self.bcc.setText(bcc)
        for i, (t, e) in enumerate((("Von", self.frm), ("An", self.to), ("Cc", self.cc), ("Bcc", self.bcc), ("Betreff", self.subj))):
            l = QLabel(t); l.setBuddy(e); g.addWidget(l, i, 0); g.addWidget(e, i, 1); e.setAccessibleName(t)
            if t == "Bcc":
                self.bcc_l = l
        show = QToolButton(); show.setText("Bcc"); show.setToolTip("Bcc-Feld anzeigen"); show.clicked.connect(lambda: (self.show_bcc(), self.bcc.setFocus())); self.b_bcc = show; g.addWidget(show, 2, 2)
        self.bcc.setVisible(bool(bcc)); self.bcc_l.setVisible(bool(bcc))
        fb = QHBoxLayout(); fb.setSpacing(1); v.addLayout(fb)
        self.body = Body(self); self.hl = X.Highlighter(self.body.document(), main); self.body.setTabChangesFocus(False)
        f = QFont(self.s.get("compose_font", "")) if self.s.get("compose_font") else self.body.font(); f.setPointSize(self.s.get("compose_size", 11)); self.body.document().setDefaultFont(f)
        for ic, tip, fn, key in (("bold", "Fett", self.bold, "Ctrl+B"), ("italic", "Kursiv", lambda: self.fmt(lambda c, o: c.setFontItalic(not o.fontItalic())), "Ctrl+I"),
                                 ("underline", "Unterstrichen", lambda: self.fmt(lambda c, o: c.setFontUnderline(not o.fontUnderline())), "Ctrl+U"), ("list", "Aufzählung", self.bullets, None),
                                 ("color", "Schriftfarbe", self.color, None), ("link", "Link einfügen", self.link, "Ctrl+K"), ("image", "Bild einfügen", lambda: I.pick_images(self), None)):
            b = button(ic, tip, fn); fb.addWidget(b)
            if key:
                b.setShortcut(key)
        tbt = button("table", "Tabelle"); tbt.setPopupMode(QToolButton.InstantPopup); tm = QMenu(tbt); tbt.setMenu(tm); tm.aboutToShow.connect(lambda: (tm.clear(), I.fill_table(self, tm))); fb.addWidget(tbt); self.fsize = combo([(x, f"{x} pt") for x in (9, 10, 11, 12, 14, 18, 24)], self.s.get("compose_size", 11)); self.fsize.activated.connect(lambda: self.fmt(lambda c, o: c.setFontPointSize(self.fsize.currentData())))
        fb.addWidget(self.fsize); fb.addStretch()
        v.addWidget(self.body, 1); self.attrow = QHBoxLayout(); self.attrow.setAlignment(Qt.AlignLeft); v.addLayout(self.attrow); self.setCentralWidget(w)
        self.setAcceptDrops(True)
        for cid, mime, data, name in images:
            self.body.keep(data, mime, name, cid=cid)
        if body_html is not None:
            self.body.setHtml(self.body.unembed(body_html))
        elif body_text is not None:
            self.body.setPlainText(body_text)
        else:
            sig = self.signature()
            self.body.setHtml("<p><br></p>" + (quote or "")); self.put_signature(sig)
        self.cur_sig = self.signature(); self.frm.currentIndexChanged.connect(self.swap_signature)
        for n, t, d in attachments:
            self.add_attachment(n, t, d)
        self.body.moveCursor(QTextCursor.Start); (self.body if to else self.to).setFocus()
        self.dirty = False
        for x in (self.to, self.cc, self.bcc, self.subj):
            x.textChanged.connect(self.touch)
        self.body.textChanged.connect(self.touch); self.subj.textChanged.connect(lambda t: self.setWindowTitle(t or "Neue Nachricht"))
        self.timer = QTimer(self, interval=1000 * max(5, self.s.get("autosave", 30))); self.timer.timeout.connect(lambda: self.dirty and self.save_draft()); self.s.get("autosave", 30) and self.timer.start()
        self.baseline = self.body.toPlainText(); self.ribbon = None
        if g_ribbon(self.s):
            self.ribbon = R.Ribbon(main, "compose", R.compose_tabs(self)); self.setMenuWidget(self.ribbon); tb.hide()

    def set_importance(self, v):
        self.importance = v

    def paste_plain(self):
        self.body.insertPlainText(QApplication.clipboard().text())

    def fill_signatures(self, m=None):
        m = m or self.sigs; m.clear()
        for k, t in [("acc", "Signatur des Kontos"), ("none", "Keine")] + [("n:" + n, n) for n in sorted(self.s.get("signatures", {}))]:
            m.addAction(t, lambda k=k: (setattr(self, "named", k), self.swap_signature()))
        m.addSeparator(); m.addAction("Signatur gestalten …", self.design_signature); m.addAction("Signaturen verwalten …", lambda: self.main.settings("Signaturen"))

    def touch(self):
        self.dirty = True

    def acc(self):
        return self.s.one("SELECT * FROM accounts WHERE id=?", self.frm.currentData())

    def show_bcc(self):
        self.bcc.setVisible(True); self.bcc_l.setVisible(True); self.b_bcc.hide()

    def signature(self):
        a = self.acc(); s = self.plain_signature(); return next(iter(self.main.engine.mods.each("notice", a["id"], s)), s) if a and self.named != "none" else s

    def plain_signature(self):
        a = self.acc(); k = self.named
        if not a:
            return ""
        if k is None:
            k = (self.s.get("sig_use", {}).get(str(a["id"])) or ["acc", "acc"])[int(self.is_reply)]
        if k in ("acc", "none"):
            return a["signature"] if k == "acc" else ""
        c = self.s.get("signature_cards", {}).get(k[2:]); return "\0" + c["html"] if c else self.s.get("signatures", {}).get(k[2:], "")  # \0 kennzeichnet gestaltete Signaturen

    def put_signature(self, sig):
        """Vorhandene Signatur ersetzen, sonst vor dem Zitat oder am Ende einsetzen."""
        d = self.body.document(); r = G.find(d, X.QUOTE); c = QTextCursor(d); c.beginEditBlock()
        if r:
            c.setPosition(r[0]); c.setPosition(min(r[1], d.characterCount() - 1), QTextCursor.KeepAnchor); c.removeSelectedText()
        elif sig:
            t = d.begin().next()
            while t.isValid() and not (X.QUOTE.match(t.text().strip()) and t.text().strip() != "--"):
                t = t.next()
            if t.isValid():
                c.setPosition(t.position()); c.insertBlock(); c.movePosition(QTextCursor.PreviousBlock)
            else:
                c.movePosition(QTextCursor.End); c.insertBlock()
        if sig.startswith("\0"):
            c.insertHtml(self.body.unembed(sig[1:]))
        elif sig:
            c.setCharFormat(QTextCharFormat()); c.insertText("-- \u2028" + sig.replace("\n", "\u2028"))
        c.endEditBlock()

    def check_spelling(self, quiet=False):
        if not self.main.speller():
            quiet or tell(self, "Rechtschreibung", "Die Prüfung ist ausgeschaltet." if not self.s.get("spell", True) else plat.hint("spell")); return True
        ok = X.SpellDialog(self).run(); quiet or not ok or self.main.say("Rechtschreibprüfung abgeschlossen"); return ok

    def swap_signature(self):
        new = self.signature()
        if new != self.cur_sig:
            self.cur_sig = new; self.put_signature(new)

    def design_signature(self):
        d = G.Designer(self.main, parent=self)
        if d.exec():
            self.named = "n:" + d.name; self.cur_sig = None; self.swap_signature()

    # Formatierung
    def fmt(self, fn):
        o = self.body.currentCharFormat(); c = QTextCharFormat(); fn(c, o); self.body.mergeCurrentCharFormat(c); self.body.setFocus()

    def bold(self):
        self.fmt(lambda c, o: c.setFontWeight(QFont.Normal if o.fontWeight() > QFont.Medium else QFont.Bold))

    def bullets(self):
        c = self.body.textCursor()
        if c.currentList():
            c.currentList().remove(c.block()); f = c.blockFormat(); f.setIndent(0); c.setBlockFormat(f)
        else:
            c.createList(QTextListFormat.ListDisc)
        self.body.setFocus()

    def color(self):
        c = QColorDialog.getColor(parent=self)
        if c.isValid():
            self.fmt(lambda x, o: x.setForeground(c))

    def link(self):
        c = self.body.textCursor(); u, ok = QInputDialog.getText(self, "Link einfügen", "Adresse:", text="https://")
        u = u.strip()
        if ok and re.match(r"(https?|mailto):.{3,}", u):
            f = QTextCharFormat(); f.setAnchor(True); f.setAnchorHref(u); f.setForeground(QColor("#1f5f80")); f.setFontUnderline(True)
            c.insertText(c.selectedText() or u, f); c.insertText(" ", QTextCharFormat())

    # Anhänge
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.attach_files([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    def pick_files(self):
        self.attach_files(QFileDialog.getOpenFileNames(self, "Dateien anhängen")[0])

    def attach_files(self, files):
        for f in files:
            if os.path.isdir(f):
                tell(self, "Ordner", f"„{os.path.basename(f)}“ ist ein Ordner. Bitte einzelne Dateien oder ein Archiv anhängen."); continue
            try:
                self.add_attachment(os.path.basename(f), mimetypes.guess_type(f)[0] or "application/octet-stream", open(f, "rb").read())
            except OSError as e:
                tell(self, "Anhang", f"Die Datei konnte nicht gelesen werden: {e.strerror}", True)

    def add_attachment(self, name, mime, data):
        a = (name, mime, data); self.atts.append(a); self.touch() if hasattr(self, "dirty") else None
        b = button("attach", "Klicken zum Entfernen", text=f"{name[:40]} ({size_text(len(data))})  ×"); self.attrow.addWidget(b)
        b.clicked.connect(lambda: (self.atts.remove(a), b.deleteLater(), self.touch()))

    # Vorlagen
    def fill_templates(self, m=None):
        m = m or self.tpl; m.clear()
        for t in self.s.all("SELECT * FROM templates ORDER BY name"):
            m.addAction(t["name"], lambda t=dict(t): self.use_template(t))
        if m.isEmpty():
            m.addAction("Noch keine Vorlagen").setEnabled(False)

    def use_template(self, t):
        if t["subject"] and not self.subj.text():
            self.subj.setText(t["subject"])
        self.body.textCursor().insertHtml(self.body.unembed(t["body"]))

    def save_template(self):
        n, ok = QInputDialog.getText(self, "Vorlage speichern", "Name:", text=self.subj.text())
        if ok and n.strip():
            self.s.insert("templates", name=n.strip(), subject=self.subj.text(), body=self.body.embed(self.body.toHtml()))

    def method(self, addr, to=()):
        """S/MIME, wenn ein eigenes Zertifikat da ist, sonst PGP. Mit beidem entscheidet die Einstellung; fehlt einem Empfänger das Zertifikat, geht PGP."""
        if not smime.ready(self.s, addr):
            return "pgp" if pgp.available() else "smime"
        if not pgp.available():
            return "smime"
        w = self.s.get("crypt_method", "smime"); return "pgp" if w == "smime" and to and not all(smime.theirs(self.s, x) for x in to) and pgp.has_keys(to) else w

    def enc_toggled(self, on):
        if on:
            self.a_sign.setChecked(True)

    # Erzeugen, speichern, senden
    def make(self, draft=False):
        a = self.acc()
        full = clean_html(self.body.toHtml()); html = None if self.a_plain.isChecked() else full; pics = self.body.used_images(full); atts = self.atts + ([(n, t, d) for _, t, d, n in pics] if html is None else [])
        return a, mu.build((a["realname"], a["email"]), mu.split_addresses(self.to.text()), mu.split_addresses(self.cc.text()), mu.split_addresses(self.bcc.text()), self.subj.text(),
                           I.plain(self.body.document()), html, atts, self.importance, self.a_receipt.isChecked(), *self.headers, inline=pics if html else (), extra={"Sensitivity": self.opts.get("Sensitivity"), "Reply-To": self.opts.get("Reply-To"), "Expires": self.opts.get("expires") and mu.formatdate(self.opts["expires"], localtime=True)})

    def empty(self):
        return self.body.toPlainText() == self.baseline and not (self.subj.text() or self.to.text() or self.atts)

    def save_draft(self, loud=False):
        a = self.acc()
        if not a or self.sent:
            return
        f = self.s.role_folder(a["id"], "drafts")
        old = self.draft_id
        self.draft_id, _ = self.s.add_message(f["id"], self.make(True)[1].as_bytes(), seen=1); self.s.op(self.draft_id, "append")
        if old and self.s.one("SELECT 1 FROM messages WHERE id=?", old):
            self.s.expunge(old)
        self.dirty = False; self.main.engine.changed.emit()
        if loud:
            self.main.say("Entwurf gespeichert")

    def problems(self):
        rc = [x for e in (self.to, self.cc, self.bcc) for x in mu.split_addresses(e.text())]
        raw = [p.strip() for e in (self.to, self.cc, self.bcc) for p in re.split(r'[,;](?=(?:[^"]*"[^"]*")*[^"]*$)', e.text()) if p.strip()]
        bad = [p for p in raw if not any(mu.valid_address(x[1]) for x in mu.split_addresses(p))]
        return rc, bad

    def send(self, at=None):
        a = self.acc()
        if not a:
            tell(self, "Kein Konto", "Richte zuerst unter Einstellungen > Konten ein E-Mail-Konto ein.", True); return
        for e in (self.to, self.cc, self.bcc):
            self.main.expand_lists(e)
        rc, bad = self.problems()
        if bad:
            tell(self, "Adresse prüfen", "Diese Empfänger sind keine gültigen Adressen:\n" + "\n".join(bad[:8]), True); return
        if not rc:
            tell(self, "Kein Empfänger", "Bitte mindestens eine Person eintragen."); return
        if not self.subj.text().strip() and not ask(self, "Kein Betreff", "Ohne Betreff senden?", "Senden"):
            return
        own = self.body.toPlainText().split("\n-- \n")[0].split("schrieb:")[0]
        if self.s.get("check_att", True) and not self.atts and re.search(r"(?i)\b(im|als|den|siehe) anhang|angehängt|beigefügt|\battached\b", own) and not ask(self, "Anhang vergessen?", "Du erwähnst einen Anhang, es ist aber keiner angefügt. Trotzdem senden?", "Senden"):
            return
        if self.s.get("spell_before", False) and not self.check_spelling(True) and not ask(self, "Rechtschreibung", "Die Prüfung ist noch nicht fertig. Trotzdem senden?", "Senden"):
            return
        _, msg = self.make(); raw = None
        try:
            if self.a_enc.isChecked():
                if mu.split_addresses(self.bcc.text()):
                    tell(self, "Bcc und Verschlüsselung", "Bei verschlüsselten Nachrichten wären Bcc-Empfänger über ihre Schlüssel erkennbar. Bitte Bcc leeren.", True); return
                to = [x[1] for x in rc]; sm = self.method(a["email"], to) == "smime"
                raw = smime.encrypt(self.s, msg, to, a["email"], self.a_sign.isChecked()) if sm else pgp.encrypt(msg, to, a["email"], self.a_sign.isChecked())
            elif self.a_sign.isChecked():
                raw = smime.sign(self.s, msg, a["email"]) if self.method(a["email"]) == "smime" else pgp.sign(msg, a["email"])
        except Exception as e:
            tell(self, "Signieren und Verschlüsseln", str(e), True); return
        now = int(time.time())
        self.s.insert("outbox", account_id=a["id"], raw=raw or msg.as_bytes(), sender=a["email"], rcpts=json.dumps(list(dict.fromkeys(x[1] for x in rc))), subject=self.subj.text(),
                      send_at=at or now + self.s.get("undo_seconds", 10), draft_id=self.draft_id, reply_to=self.reply_to, dsn=int(bool(self.opts.get("dsn"))))
        self.sent = True; self.main.queued(at); self.close()

    def send_later(self):
        d = QDialog(self); d.setWindowTitle("Später senden"); v = QVBoxLayout(d); v.addWidget(label("Zugpost muss zu diesem Zeitpunkt laufen, sonst wird beim nächsten Start gesendet.", "dim", True))
        e = QDateTimeEdit(QDateTime.currentDateTime().addSecs(3600)); e.setCalendarPopup(True); e.setDisplayFormat("dd.MM.yyyy HH:mm"); v.addWidget(e)
        t = (datetime.now() + timedelta(days=1)).replace(hour=8, minute=0)
        b = button("clock", "Morgen früh", lambda: e.setDateTime(QDateTime(t)), "Morgen, 8:00 Uhr"); v.addWidget(b)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.button(QDialogButtonBox.Ok).setText("Planen"); bb.button(QDialogButtonBox.Cancel).setText("Abbrechen"); bb.accepted.connect(d.accept); bb.rejected.connect(d.reject); v.addWidget(bb)
        if d.exec():
            if e.dateTime() <= QDateTime.currentDateTime():
                tell(self, "Zeitpunkt", "Der Zeitpunkt liegt in der Vergangenheit."); return
            self.send(int(e.dateTime().toSecsSinceEpoch()))

    def closeEvent(self, e):
        if not self.sent and self.dirty and not self.empty():
            from PySide6.QtWidgets import QMessageBox
            b = QMessageBox(self); b.setWindowTitle("Nachricht schließen"); b.setText("Entwurf speichern?")
            y = b.addButton("Speichern", QMessageBox.AcceptRole); n = b.addButton("Verwerfen", QMessageBox.DestructiveRole); c = b.addButton("Abbrechen", QMessageBox.RejectRole); b.exec()
            if b.clickedButton() is y:
                self.save_draft()
            elif b.clickedButton() is n:
                if self.draft_id and self.s.one("SELECT 1 FROM messages WHERE id=?", self.draft_id):
                    self.s.expunge(self.draft_id); self.main.engine.changed.emit()
            else:
                e.ignore(); return
        self.timer.stop(); self.main.composers.discard(self); super().closeEvent(e)


def clean_html(h):
    """Qt-Ballast entfernen; Farben des dunklen Designs nicht mitsenden."""
    m = re.search(r"(?is)<body[^>]*>(.*)</body>", h)
    b = m[1] if m else h
    b = re.sub(r"\s*-qt-[\w-]+:[^;\"]*;?", "", b)
    b = re.sub(r'<a (href="[^"]*")>(?=<span style="([^"]*)"|<img)', lambda m: m[0] if "underline" in (m[2] or "") else f'<a {m[1]} style="text-decoration:none">', b)  # gestaltete Signaturen: Links ohne Unterstreichung
    return f'<html><body style="font-family:sans-serif">{b}</body></html>'


def split_images(c):
    """Anhänge einer eigenen Nachricht in Bilder im Text und echte Anhänge trennen."""
    pics = [(a["cid"], a["type"], a["data"], a["name"]) for a in c.attachments if a["cid"] and a["type"].startswith("image/") and "cid:" + a["cid"] in (c.html or "")]; ids = {p[0] for p in pics}
    return dict(images=pics, attachments=[(a["name"], a["type"], a["data"]) for a in c.attachments if a["cid"] not in ids and a["name"] != "signature.asc"])


def reply_window(main, mid, mode, use=None):
    """mode: reply | all | forward | draft | again"""
    s = main.store; raw = s.raw(mid); m = mu.parse(raw); c = use or mu.Content(m); r = s.one("SELECT * FROM messages WHERE id=?", mid); acc = s.account_of(mid)
    import html as H
    subj = mu.hdr(m, "Subject")
    if mode in ("draft", "again"):
        fr = mu.split_addresses(mu.hdr(m, "From")); acc = fr and s.one("SELECT * FROM accounts WHERE kind='imap' AND enabled=1 AND email=? COLLATE NOCASE", fr[0][1]) or acc
        return Compose(main, acc["id"], mu.hdr(m, "To"), mu.hdr(m, "Cc"), mu.hdr(m, "Bcc"), subj, **split_images(c),
                       draft_id=mid if mode == "draft" else None, body_html=c.html, body_text=c.text, headers=(mu.hdr(m, "In-Reply-To"), mu.hdr(m, "References")) if mode == "draft" else ("", ""))
    mine = {a[0].lower() for a in s.all("SELECT email FROM accounts WHERE kind='imap'")}
    text = c.text if c.text is not None else mu.html_to_text(c.html or "")
    q = "<br>".join(H.escape(l) for l in text[:60000].splitlines())
    style = s.get("quote_forward" if mode == "forward" else "quote_reply", "include" if mode == "forward" else "indent"); whole = [(mu.safe_name(re.sub(r'[:*?"<>|]', "_", subj or "Nachricht"))[:80] + ".eml", "application/octet-stream", raw)]; pre = "<br>".join("&gt; " + H.escape(l) for l in text[:60000].splitlines())
    if mode == "forward":
        fs = subj if re.match(r"(?i)(fwd?|wg):", subj) else "Fwd: " + subj
        if style == "attach":
            return Compose(main, acc["id"], subject=fs, attachments=whole, reply=True)
        head = "".join(f"<b>{t}:</b> {H.escape(mu.hdr(m, k))}<br>" for t, k in (("Von", "From"), ("Datum", "Date"), ("An", "To"), ("Cc", "Cc"), ("Betreff", "Subject")) if mu.hdr(m, k))
        return Compose(main, acc["id"], subject=fs, reply=True, quote=f"<p>---------- Weitergeleitete Nachricht ----------<br>{head}</p><p>{pre if style == 'prefix' else q}</p>",
                       attachments=[(a["name"], a["type"], a["data"]) for a in c.visible_attachments()])
    src = mu.hdr(m, "Reply-To") or mu.hdr(m, "From"); to = mu.split_addresses(src)
    if to and to[0][1].lower() in mine:
        to = mu.split_addresses(mu.hdr(m, "To"))
    seen = {a.lower() for _, a in to} | mine
    cc = []
    if mode == "all":
        for n, a in mu.split_addresses(mu.hdr(m, "To")) + mu.split_addresses(mu.hdr(m, "Cc")):
            if a.lower() not in seen:
                seen.add(a.lower()); cc.append((n, a))
    j = lambda xs: ", ".join(mu.formataddr_u(x) for x in xs)
    who = r["sender_name"] or r["sender"]
    q = f"<p>{pre}</p>" if style == "prefix" else f"<p>{q}</p>" if style == "include" else f"<blockquote style='margin-left:12px;color:#5d6b73'>{q}</blockquote>"
    return Compose(main, acc["id"] if acc["kind"] == "imap" else None, j(to), j(cc), subject=subj if re.match(r"(?i)(re|aw):", subj) else "Re: " + subj, reply_to=mid, headers=(r["msgid"], mu.hdr(m, "References")), reply=True, attachments=whole if style == "attach" else (),
                   quote=None if style in ("none", "attach") else f"<p>Am {datetime.fromtimestamp(r['date']):%d.%m.%Y um %H:%M} schrieb {H.escape(who)}:</p>{q}")
