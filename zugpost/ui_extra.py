"""Zusatzfunktionen der Oberfläche: QuickSteps, Nachverfolgung, Aufräumen, Rechtschreibung, Aufgabenleiste, Planung, Dialoge."""
import json, os, re
from datetime import date, datetime, timedelta
from PySide6.QtCore import QDate, QDateTime, QMarginsF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPageLayout, QPageSize, QPainter, QPdfWriter, QPen, QSyntaxHighlighter, QTextBlockFormat, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (QAbstractItemView, QCalendarWidget, QCheckBox, QDateEdit, QDateTimeEdit, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QInputDialog, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout, QWidget)
from . import bezug, extras, mailutil as mu, net
from .ui_common import *

ROLE = {"inbox": "Posteingang", "sent": "Gesendet", "drafts": "Entwürfe", "trash": "Papierkorb", "junk": "Junk", "archive": "Archiv"}
fname = lambda f: ROLE.get(f["role"]) or f["name"]


def ok_cancel(d, ok="OK"):
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.button(QDialogButtonBox.Ok).setText(ok); bb.button(QDialogButtonBox.Cancel).setText("Abbrechen"); bb.accepted.connect(d.accept); bb.rejected.connect(d.reject); return bb


def push(text, fn):
    b = QPushButton(text); b.clicked.connect(lambda *_: fn()); return b


def folder_pairs(s, accounts="1"):
    return [(f["id"], f"{f['an']}: {fname(f)}") for f in s.all(f"SELECT f.*,a.name an FROM folders f JOIN accounts a ON a.id=f.account_id WHERE f.selectable=1 AND f.role!='all' AND a.enabled=1 AND {accounts} ORDER BY a.position,a.id,f.role='',f.name")]


def table(heads, stretch=0):
    t = QTableWidget(0, len(heads)); t.setHorizontalHeaderLabels(heads); t.verticalHeader().hide(); t.setShowGrid(False); t.setSelectionBehavior(QAbstractItemView.SelectRows); t.setEditTriggers(QAbstractItemView.NoEditTriggers); t.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.Stretch); return t


# --- QuickSteps -----------------------------------------------------------
STEP = {"read": "Als gelesen markieren", "unread": "Als ungelesen markieren", "flag": "Kennzeichnen", "done": "Kennzeichnung erledigen", "category": "Kategorie zuweisen", "reply": "Antworten", "all": "Allen antworten", "forward": "Weiterleiten an", "mail": "Neue E-Mail an", "event": "Termin erstellen", "task": "Aufgabe erstellen",
        "copy": "Kopieren nach", "archive": "Archivieren", "move": "Verschieben nach", "junk": "Als Junk verschieben", "delete": "Löschen"}
STEPS = [dict(name="Erledigt", key="Ctrl+Shift+1", acts=[dict(do="read"), dict(do="done"), dict(do="archive")]), dict(name="Antworten und löschen", key="Ctrl+Shift+2", acts=[dict(do="reply"), dict(do="delete")]), dict(name="Team-E-Mail", key="", acts=[dict(do="mail", value="")]), dict(name="An Vorgesetzte", key="", acts=[dict(do="forward", value="")])]


def run_step(mail, st):
    s, ids, main = mail.s, mail.all_ids(), mail.main; needs = any(a["do"] != "mail" for a in st["acts"])
    if needs and not ids:
        main.say("Wähle zuerst eine Nachricht aus."); return
    if any(a["do"] in ("mail", "forward") and not a.get("value") for a in st["acts"]):
        x, ok = QInputDialog.getText(mail, st["name"], "An wen soll dieser QuickStep gehen? Die Adressen werden gespeichert:"); x = x.strip()
        if not ok or not x:
            return
        st = json.loads(json.dumps(st)); [a.update(value=x) for a in st["acts"] if a["do"] in ("mail", "forward") and not a.get("value")]; s.set("quicksteps", [st if q["name"] == st["name"] else q for q in s.get("quicksteps", STEPS)])
    one = mail.current_id()
    for a in sorted(st["acts"], key=lambda a: list(STEP).index(a["do"])):  # Verschieben und Löschen immer zuletzt
        d, v = a["do"], a.get("value")
        if d in ("read", "unread"):
            [s.set_flag(i, "seen", d == "read") for i in ids]
        elif d == "flag":
            [s.set_flag(i, "flagged", True) for i in ids]
        elif d == "done":
            set_due(s, ids, None)
        elif d == "category" and v:
            for i in ids:
                c = [x for x in s.one("SELECT categories FROM messages WHERE id=?", i)[0].split(",") if x]; v in c or s.update("messages", i, categories=",".join(c + [v]))
        elif d in ("reply", "all"):
            mail.reply(d)
        elif d == "forward":
            mail.reply("forward"); main.last_window and main.last_window.to.setText(v)
        elif d == "mail":
            main.compose(to=v)
        elif d == "event":
            main.event_from_mail(one); main.go(0)
        elif d == "task":
            main.task_from_mail(one)
        elif d in ("copy", "move") and v and s.one("SELECT 1 FROM folders WHERE id=?", int(v)):
            [s.copy(i, int(v)) for i in ids] if d == "copy" else mail.move(ids, int(v))
        elif d in ("archive", "junk"):
            mail.to_role(d)
        elif d == "delete":
            mail.delete()
    mail.changed(); main.say(f"QuickStep „{st['name']}“ ausgeführt")


class StepDialog(QDialog):
    def __init__(self, main, st=None):
        super().__init__(main); self.main, self.s = main, main.store; st = st or dict(name="", key="", acts=[{}]); self.setWindowTitle("QuickStep"); self.resize(600, 380); v = QVBoxLayout(self); f = QFormLayout(); v.addLayout(f); self.name = QLineEdit(st["name"]); f.addRow("Name", self.name)
        self.key = combo([("", "Keine")] + [(f"Ctrl+Shift+{i}", keys(f"Strg+Umschalt+{i}")) for i in range(1, 10)], st.get("key", "")); f.addRow("Tastenkürzel", self.key); v.addWidget(label("Aktionen, in dieser Reihenfolge; Verschieben und Löschen kommen immer zuletzt:", "dim", True)); self.al = QVBoxLayout(); v.addLayout(self.al); v.addWidget(button("plus", "Aktion hinzufügen", self.act, "Aktion")); v.addStretch(); self.rows = []; [self.act(a) for a in st["acts"]]; self.err = label("", wrap=True); v.addWidget(self.err); v.addWidget(ok_cancel(self, "Speichern"))

    def act(self, a=None):
        a = a or {}; d = combo(list(STEP.items()), a.get("do", "read")); fo = combo(folder_pairs(self.s), int(a["value"]) if a.get("do") in ("move", "copy") and str(a.get("value")).isdigit() else None); ca = combo([(n, n) for n in self.main.mail.cats], a.get("value")); to = QLineEdit(str(a.get("value") or "") if a.get("do") in ("mail", "forward") else "", placeholderText="Adressen; leer = beim ersten Mal fragen")
        w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0); [h.addWidget(x) for x in (d, fo, ca)]; h.addWidget(to, 1); h.addStretch(); r = (d, fo, ca, to); x = button("delete", "Entfernen", lambda: (self.rows.remove(r), w.deleteLater())); h.addWidget(x); self.rows.append(r); self.al.addWidget(w)
        show = lambda *_: (fo.setVisible(d.currentData() in ("move", "copy")), ca.setVisible(d.currentData() == "category"), to.setVisible(d.currentData() in ("mail", "forward"))); d.currentIndexChanged.connect(show); show()

    def accept(self):
        if not self.name.text().strip() or not self.rows:
            self.err.setText("Bitte einen Namen und mindestens eine Aktion angeben."); return
        val = lambda d, fo, ca, to: {"move": fo.currentData(), "copy": fo.currentData(), "category": ca.currentData(), "mail": to.text().strip(), "forward": to.text().strip()}.get(d.currentData()); self.r = dict(name=self.name.text().strip(), key=self.key.currentData(), acts=[dict(do=r[0].currentData(), value=val(*r)) for r in self.rows]); super().accept()


# --- Nachverfolgung -------------------------------------------------------
def set_due(s, ids, due, remind=0):
    """due: '' ohne Datum, ISO-Datum, oder None für erledigt"""
    for i in ids:
        s.set_flag(i, "flagged", due is not None); s.update("messages", i, due=due or "", remind=remind if due is not None else 0)


class DueDialog(QDialog):
    def __init__(self, parent, due="", remind=0):
        super().__init__(parent); self.setWindowTitle("Nachverfolgung"); f = QFormLayout(self); self.d = QDateEdit(QDate.fromString(due, "yyyy-MM-dd") if due else QDate.currentDate().addDays(1)); self.d.setCalendarPopup(True); self.d.setDisplayFormat("ddd dd.MM.yyyy"); f.addRow("Fällig am", self.d); self.on = QCheckBox("Erinnern am"); self.on.setChecked(bool(remind)); t = QDateTime.fromSecsSinceEpoch(remind) if remind else QDateTime(datetime.combine(date.today() + timedelta(days=1), datetime.min.time().replace(hour=9)))
        self.r = QDateTimeEdit(t); self.r.setCalendarPopup(True); self.r.setDisplayFormat("dd.MM.yyyy HH:mm"); self.r.setEnabled(bool(remind)); self.on.toggled.connect(self.r.setEnabled); f.addRow(self.on, self.r); f.addRow(ok_cancel(self, "Übernehmen"))

    def values(self):
        return self.d.date().toString("yyyy-MM-dd"), self.r.dateTime().toSecsSinceEpoch() if self.on.isChecked() else 0


def fill_due(mail, m):
    ids = mail.ids(); t = date.today(); fr = t + timedelta(days=max(0, 4 - t.weekday())); mo = t + timedelta(days=7 - t.weekday())
    go = lambda d, r=0: (set_due(mail.s, ids, d, r), mail.changed())

    def own():
        x = mail.s.one("SELECT due,remind FROM messages WHERE id=?", ids[0]); d = DueDialog(mail, *x)
        if d.exec():
            go(*d.values())
    for n, d in (("Heute", t), ("Morgen", t + timedelta(days=1)), ("Diese Woche", fr), ("Nächste Woche", mo)):
        m.addAction(f"{n} ({d:%d.%m.})", lambda d=d: go(d.isoformat()))
    m.addAction("Ohne Datum", lambda: go("")); m.addAction("Datum und Erinnerung …", own); m.addSeparator(); m.addAction("Erledigt, Kennzeichnung entfernen", lambda: go(None)); [a.setEnabled(bool(ids)) for a in m.actions()]


# --- Aufräumen ------------------------------------------------------------
def clean_up(mail, what, fid=None):
    s = mail.s; cur = mail.current_id()
    if what == "thread":
        if not cur:
            mail.main.say("Wähle zuerst eine Unterhaltung aus."); return
        ids = [r[0] for r in s.all("SELECT m.id FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.thread=(SELECT thread FROM messages WHERE id=?) AND m.deleted=0 AND f.role NOT IN ('trash','junk','drafts')", cur)]
    else:
        f = s.one("SELECT * FROM folders WHERE id=?", fid) if fid else None
        if not f:
            mail.main.say("Wähle zuerst links einen Ordner aus."); return
        fs = [f["id"]] + ([r[0] for r in s.all("SELECT id FROM folders WHERE account_id=? AND substr(name,1,?)=?", f["account_id"], len(f["name"]) + 1, f["name"] + "/")] if what == "tree" else []); ids = [r[0] for r in s.all(f"SELECT id FROM messages WHERE folder_id IN ({','.join('?' * len(fs))}) AND deleted=0 AND thread IN (SELECT thread FROM messages WHERE deleted=0 GROUP BY thread HAVING COUNT(*)>1)", *fs)]
    mail.main.say("Unterhaltungen werden verglichen …")

    def done(x):
        if not x:
            tell(mail, "Aufräumen", "Nichts aufzuräumen: Keine Nachricht steckt vollständig in einer späteren Antwort."); return
        if ask(mail, "Aufräumen", f"{len(x)} Nachricht(en) stehen vollständig in einer späteren Antwort. In den Papierkorb verschieben?\n\nNachrichten mit Anhang, ungelesene, gekennzeichnete und kategorisierte bleiben je nach Einstellung liegen.", "Verschieben"):
            for f, i in mail.by_account(x, "trash").items():
                f and mail.move(i, f)
    background(s, lambda _: extras.redundant(s, ids), done, lambda e: tell(mail, "Aufräumen", f"Fehlgeschlagen: {e}", True))


# --- Ordner ---------------------------------------------------------------
def folder_props(mail, f):
    s = mail.s; a = s.one("SELECT * FROM accounts WHERE id=?", f["account_id"]); n, u, z, lo, hi = s.one("SELECT COUNT(*),SUM(seen=0),SUM(size),MIN(date),MAX(date) FROM messages WHERE folder_id=? AND deleted=0", f["id"]); sub = s.one("SELECT COUNT(*) FROM folders WHERE account_id=? AND substr(name,1,?)=?", f["account_id"], len(f["name"]) + 1, f["name"] + "/")[0]
    tell(mail, f"Eigenschaften: {fname(f)}", f"Konto: {a['name']}\nPfad: {f['name']}\nNachrichten: {n}, davon {u or 0} ungelesen\nUnterordner: {sub}\nGröße hier geladen: {size_text(z or 0)}" + (f"\nÄlteste: {long_date(lo)}\nNeueste: {long_date(hi)}" if n else "") + ("" if a["kind"] == "local" or not a["sync_days"] else f"\n\nGeladen werden Nachrichten der letzten {a['sync_days']} Tage; auf dem Server können mehr liegen."))


class SizeDialog(QDialog):
    def __init__(self, main):
        super().__init__(main); self.main, self.s = main, main.store; self.setWindowTitle("Postfach aufräumen"); self.resize(620, 480); v = QVBoxLayout(self); self.sum = label("", "dim", True); v.addWidget(self.sum); self.t = table(["Ordner", "Nachrichten", "Größe"]); v.addWidget(self.t, 1); h = QHBoxLayout(); v.addLayout(h)
        h.addWidget(push("Alte Nachrichten archivieren …", lambda: (ArchiveDialog(main).exec(), self.fill()))); h.addWidget(push("Papierkörbe leeren …", lambda: (empty_trash(main), self.fill()))); h.addWidget(push("Große Nachrichten suchen", self.big)); h.addStretch(); h.addWidget(push("Schließen", self.accept)); self.fill()

    def fill(self):
        rs = self.s.all("SELECT a.name an,f.name,f.role,COUNT(m.id) n,COALESCE(SUM(m.size),0) z FROM folders f JOIN accounts a ON a.id=f.account_id LEFT JOIN messages m ON m.folder_id=f.id AND m.deleted=0 GROUP BY f.id HAVING n>0 ORDER BY z DESC"); self.t.setRowCount(len(rs)); self.sum.setText(f"Auf diesem Rechner: {sum(r['n'] for r in rs)} Nachrichten, {size_text(sum(r['z'] for r in rs))}")
        for i, r in enumerate(rs):
            for c, t in enumerate((f"{r['an']}: {fname(r)}", str(r["n"]), size_text(r["z"]))):
                self.t.setItem(i, c, QTableWidgetItem(t))

    def big(self):
        self.accept(); self.main.go(0); self.main.mail.search_all("größer:5M"); self.main.mail.set_sort(3, True)


def empty_trash(main, quiet=False):
    s = main.store; ids = [r[0] for r in s.all("SELECT m.id FROM messages m JOIN folders f ON f.id=m.folder_id WHERE f.role='trash' AND m.deleted=0")]
    if ids and (quiet or ask(main, "Papierkörbe leeren", f"{len(ids)} Nachricht(en) in allen Papierkörben endgültig löschen? Das lässt sich nicht rückgängig machen." + main.mail.linked(ids), "Endgültig löschen", danger=True)):
        [s.expunge(i) for i in ids]; quiet or main.mail.changed()


class ArchiveDialog(QDialog):
    def __init__(self, main, fid=None):
        super().__init__(main); self.main, self.s = main, main.store; self.setWindowTitle("Alte Nachrichten archivieren"); f = QFormLayout(self); self.f = combo(folder_pairs(self.s), fid or (self.s.one("SELECT id FROM folders WHERE role='inbox' ORDER BY account_id DESC") or [None])[0]); f.addRow("Aus Ordner", self.f); self.sub = QCheckBox("Unterordner einschließen"); f.addRow("", self.sub); self.d = QDateEdit(QDate.currentDate().addMonths(-6)); self.d.setCalendarPopup(True); self.d.setDisplayFormat("dd.MM.yyyy"); f.addRow("Älter als", self.d)
        self.t = combo([(0, "Archivordner des Kontos")] + folder_pairs(self.s, "a.kind='local'")); f.addRow("Ablegen in", self.t); self.info = label("", "dim", True); f.addRow(self.info); f.addRow(ok_cancel(self, "Archivieren")); [w.connect(self.count) for w in (self.f.currentIndexChanged, self.sub.toggled, self.d.dateChanged, self.t.currentIndexChanged)]; self.count()

    def ids(self):
        r = self.s.one("SELECT * FROM folders WHERE id=?", self.f.currentData())
        if not r:
            return []
        fs = [r["id"]] + ([x[0] for x in self.s.all("SELECT id FROM folders WHERE account_id=? AND substr(name,1,?)=?", r["account_id"], len(r["name"]) + 1, r["name"] + "/")] if self.sub.isChecked() else []); return extras.old_messages(self.s, fs, int(datetime.combine(self.d.date().toPython(), datetime.min.time()).timestamp()))

    def count(self, *_):
        self.info.setText(f"{len(self.ids())} Nachricht(en). Gekennzeichnete, angeheftete und zurückgestellte bleiben liegen." + (" In lokale Ordner verschobene Nachrichten werden vom Server gelöscht und liegen dann nur noch auf diesem Rechner." if self.t.currentData() else ""))

    def accept(self):
        ids, t, m = self.ids(), self.t.currentData(), self.main.mail
        for f, x in ({t: ids} if t else m.by_account(ids, "archive")).items():
            if f and x:
                m.move(x, f)
            elif x:
                tell(self, "Archiv", "Dieses Konto hat keinen Archivordner. Wähle einen lokalen Ordner als Ziel."); return
        super().accept()


# --- Speichern als --------------------------------------------------------
def message_html(r):
    import html
    h, _ = mu.render_html(r.c); h = re.sub(r"<meta[^>]*>", "", h); return f"<h3>{html.escape(r.subj.text())}</h3><p>{html.escape(r.frm.text())}<br>{html.escape(r.to.text())}</p><hr>" + h


def save_pdf(r, path):
    p = QPdfWriter(path); p.setPageSize(QPageSize(QPageSize.A4)); p.setPageMargins(QMarginsF(15, 15, 15, 15), QPageLayout.Millimeter); p.setTitle(r.subj.text()); p.setCreator("Zugpost"); from .ui_mail import SafeDocument; d = SafeDocument(); d.setHtml(message_html(r)); d.print_(p)


# --- Lesemodus ------------------------------------------------------------
class Immersive(QDialog):
    PAPER = [("", "Wie das Design", None), ("sepia", "Sepia", ("#f6ecd8", "#3a2f1f")), ("white", "Weiß", ("#ffffff", "#111111")), ("black", "Schwarz", ("#000000", "#e8e8e8"))]

    def __init__(self, main, title, text):
        super().__init__(main); self.main, self.s, self.text = main, main.store, text; self.setAttribute(Qt.WA_DeleteOnClose); self.setWindowFlag(Qt.Window); self.setWindowTitle(title); self.resize(900, 760); v = QVBoxLayout(self); h = QHBoxLayout(); v.addLayout(h); g = self.s.get; self.b = QTextBrowser(); self.b.setFrameShape(self.b.Shape.NoFrame); v.addWidget(self.b, 1)
        self.fs, self.lh, self.w, self.pp = combo([(x, f"{x} pt") for x in (12, 14, 16, 20, 24, 30)], g("im_size", 16)), combo([(120, "Zeilen eng"), (160, "Zeilen normal"), (200, "Zeilen weit")], g("im_line", 160)), combo([(140, "Breite Spalte"), (70, "Mittlere Spalte"), (40, "Schmale Spalte")], g("im_width", 70)), combo([(a, b) for a, b, _ in self.PAPER], g("im_paper", "")); self.v = button("sound", "Vorlesen oder anhalten", lambda: main.read_aloud(text), "Vorlesen")
        for x in (self.fs, self.lh, self.w, self.pp):
            h.addWidget(x); x.currentIndexChanged.connect(self.draw)
        h.addWidget(self.v); h.addStretch(); self.b.setPlainText(f"{title}\n\n{text}"); self.draw()

    def draw(self, *_):
        for k, w in (("im_size", self.fs), ("im_line", self.lh), ("im_width", self.w), ("im_paper", self.pp)):
            self.s.set(k, w.currentData())
        f = QFont(self.font()); f.setPointSize(self.fs.currentData()); self.b.setFont(f); c = next(x[2] for x in self.PAPER if x[0] == self.pp.currentData()); self.b.setStyleSheet(f"QTextBrowser{{background:{c[0]};color:{c[1]}}}" if c else ""); t = QTextCursor(self.b.document()); t.select(QTextCursor.Document); bf = QTextBlockFormat(); bf.setLineHeight(self.lh.currentData(), QTextBlockFormat.ProportionalHeight.value); t.mergeBlockFormat(bf); t.movePosition(QTextCursor.Start); t.select(QTextCursor.BlockUnderCursor); cf = QTextCharFormat(); cf.setFontWeight(QFont.Bold); t.mergeCharFormat(cf); self.pad()

    def pad(self):
        w = self.fontMetrics().averageCharWidth() * self.fs.currentData() / max(1, self.font().pointSizeF()) * self.w.currentData(); m = max(20, int((self.b.width() - w) / 2)); self.b.setViewportMargins(m, 10, m, 10)

    def resizeEvent(self, e):
        super().resizeEvent(e); self.pad()

    def closeEvent(self, e):
        self.main.voice.stop(); super().closeEvent(e)


# --- Rechtschreibung ------------------------------------------------------
QUOTE = re.compile(r"^(Am .{6,60} schrieb .*:|-{8,}.*|On .{6,80} wrote:|--)$")
stop = lambda t: bool(QUOTE.match(t.strip())) or t.startswith("-- \u2028")


def signed(block):
    from .ui_signature import has_mark
    return has_mark(block)


class Highlighter(QSyntaxHighlighter):
    def __init__(self, doc, main):
        super().__init__(doc); self.main = main

    def highlightBlock(self, text):
        q = self.previousBlockState() == 1 or stop(text) or signed(self.currentBlock()); self.setCurrentBlockState(1 if q else 0)
        if q or text.startswith(">"):
            return
        sp = self.main.speller()
        if sp:
            f = QTextCharFormat(); f.setUnderlineStyle(QTextCharFormat.SpellCheckUnderline); f.setUnderlineColor(QColor("#d0342c")); f.setFontUnderline(False); f.setUnderlineStyle(QTextCharFormat.SpellCheckUnderline)
            for a, n in sp.wrong(re.sub(r"\S+@\S+|https?://\S+|www\.\S+", lambda m: " " * len(m[0]), text)):
                self.setFormat(a, n, f)


def mistakes(body, main):
    """Falsch geschriebene Wörter oberhalb des Zitats als (Position, Länge)."""
    out, b = [], body.document().begin(); sp = main.speller()
    while sp and b.isValid():
        t = b.text()
        if stop(t) or signed(b):
            break
        if not t.startswith(">"):
            out += [(b.position() + a, n) for a, n in sp.wrong(re.sub(r"\S+@\S+|https?://\S+|www\.\S+", lambda m: " " * len(m[0]), t))]
        b = b.next()
    return out


class SpellDialog(QDialog):
    def __init__(self, win):
        super().__init__(win); self.win, self.body, self.main, self.skip = win, win.body, win.main, set(); self.setWindowTitle("Rechtschreibung"); self.resize(380, 330); v = QVBoxLayout(self); self.l = label("", wrap=True); v.addWidget(self.l); self.e = QLineEdit(); v.addWidget(self.e); self.s = QListWidget(); self.s.currentTextChanged.connect(lambda t: t and self.e.setText(t)); self.s.itemDoubleClicked.connect(lambda _: self.change()); v.addWidget(self.s, 1); h = QHBoxLayout(); v.addLayout(h)
        for t, f in (("Ändern", self.change), ("Ignorieren", self.ignore), ("Hinzufügen", self.add), ("Fertig", self.accept)):
            h.addWidget(push(t, f))

    def next(self):
        d = self.body.document(); t = d.toPlainText()
        for a, n in mistakes(self.body, self.main):
            w = t[a:a + n]
            if w not in self.skip:
                self.word = w; c = self.body.textCursor(); c.setPosition(a); c.setPosition(a + n, QTextCursor.KeepAnchor); self.body.setTextCursor(c); self.l.setText(f"Nicht im Wörterbuch: {w}"); self.e.setText(w); self.s.clear(); self.s.addItems(self.main.speller().ask(w) or []); return True
        return False

    def step(self):
        if not self.next():
            self.accept()

    def change(self):
        self.body.textCursor().insertText(self.e.text()); self.skip.add(self.e.text()); self.step()

    def ignore(self):
        self.skip.add(self.word); self.step()

    def add(self):
        self.main.learn(self.word); self.step()

    def run(self):
        """True, wenn nichts zu tun war oder alles durchgesehen wurde."""
        return self.exec() == QDialog.Accepted if self.next() else True


# --- Adressbuch im Schreibfenster ----------------------------------------
class AddressPicker(QDialog):
    def __init__(self, win):
        super().__init__(win); self.win = win; self.setWindowTitle("Adressbuch"); self.resize(560, 480); v = QVBoxLayout(self); self.q = QLineEdit(placeholderText="Name oder Adresse suchen"); v.addWidget(self.q); self.l = QListWidget(); self.l.setSelectionMode(QAbstractItemView.ExtendedSelection); v.addWidget(self.l, 1); s = win.s; self.rows = [r["name"] for r in s.all("SELECT name FROM lists ORDER BY name")] + [mu.formataddr_u((r["name"], e)) for r in s.all("SELECT name,emails FROM contacts ORDER BY favorite DESC,name COLLATE NOCASE") for e in json.loads(r["emails"])]; self.q.textChanged.connect(self.fill); self.l.itemDoubleClicked.connect(lambda _: self.put(win.to)); h = QHBoxLayout(); v.addLayout(h)
        for t, f in (("An", win.to), ("Cc", win.cc), ("Bcc", win.bcc)):
            h.addWidget(push(t + " hinzufügen", lambda f=f: self.put(f)))
        h.addStretch(); h.addWidget(push("Fertig", self.accept)); self.fill()

    def fill(self, *_):
        q = self.q.text().lower(); self.l.clear(); self.l.addItems([r for r in self.rows if q in r.lower()]); self.rows or self.l.addItem("Noch keine Kontakte")

    def put(self, f):
        x = [i.text() for i in self.l.selectedItems() if i.text() in self.rows]
        if x:
            t = f.text().rstrip(", "); f.setText(", ".join(([t] if t else []) + x) + ", "); f is self.win.bcc and self.win.show_bcc()


class MessageOptions(QDialog):
    SENS = [("", "Normal"), ("Personal", "Persönlich"), ("Private", "Privat"), ("Company-Confidential", "Vertraulich")]

    def __init__(self, win):
        super().__init__(win); self.o = o = win.opts; self.setWindowTitle("Nachrichtenoptionen"); f = QFormLayout(self); self.sens = combo(self.SENS, o.get("Sensitivity", "")); f.addRow("Vertraulichkeit", self.sens); self.rt = QLineEdit(o.get("Reply-To", ""), placeholderText="leer = an deine Adresse"); f.addRow("Antworten senden an", self.rt); self.ex = QCheckBox("Läuft ab am"); self.ex.setChecked(bool(o.get("expires"))); self.ed = QDateTimeEdit(QDateTime.fromSecsSinceEpoch(o["expires"]) if o.get("expires") else QDateTime.currentDateTime().addDays(7)); self.ed.setCalendarPopup(True); self.ed.setDisplayFormat("dd.MM.yyyy HH:mm"); f.addRow(self.ex, self.ed)
        self.dsn = QCheckBox("Übermittlungsbestätigung des Servers anfordern"); self.dsn.setChecked(bool(o.get("dsn"))); f.addRow("", self.dsn); f.addRow(label("Vertraulichkeit und Ablaufdatum sind Hinweise. Sie verhindern nicht, dass jemand die Nachricht weitergibt.", "dim", True)); self.err = label("", wrap=True); f.addRow(self.err); f.addRow(ok_cancel(self, "Übernehmen"))

    def accept(self):
        r = self.rt.text().strip()
        if r and not all(mu.valid_address(a) for _, a in mu.split_addresses(r) or [("", "")]):
            self.err.setText("Die Antwortadresse ist nicht gültig."); return
        self.o.clear(); self.o.update({k: v for k, v in {"Sensitivity": self.sens.currentData(), "Reply-To": r, "expires": self.ed.dateTime().toSecsSinceEpoch() if self.ex.isChecked() else 0, "dsn": self.dsn.isChecked()}.items() if v}); super().accept()


# --- Erinnerungen ---------------------------------------------------------
class RemindWindow(QDialog):
    def __init__(self, main):
        super().__init__(main); self.main, self.s, self.rows = main, main.store, []; self.setWindowTitle("Erinnerungen"); self.resize(500, 300); v = QVBoxLayout(self); self.l = QListWidget(); self.l.setSelectionMode(QAbstractItemView.ExtendedSelection); self.l.setWordWrap(True); v.addWidget(self.l, 1); h = QHBoxLayout(); v.addLayout(h); self.again = combo([(5, "in 5 Minuten"), (10, "in 10 Minuten"), (30, "in 30 Minuten"), (60, "in 1 Stunde"), (240, "in 4 Stunden"), (1440, "morgen")], 5); h.addWidget(label("Erneut erinnern")); h.addWidget(self.again); h.addWidget(push("Zurückstellen", self.snooze)); self.b_join = push("Beitreten", self.join); self.b_join.setObjectName("primary"); h.addWidget(self.b_join); self.l.currentRowChanged.connect(lambda *_: self.b_join.setVisible(bool(self.link()))); h.addStretch(); h.addWidget(push("Schließen", self.dismiss)); h.addWidget(push("Alle schließen", lambda: (self.rows.clear(), self.fill())))

    def add(self, due):
        for d in due:
            d = tuple(d) + (d[1] + timedelta(hours=1),) if len(d) < 5 else tuple(d)
            if d not in self.rows:
                self.rows.append(d)
        self.fill(); self.setWindowFlag(Qt.WindowStaysOnTopHint, self.s.get("remind_top", True)); self.show(); self.raise_()

    def fill(self):
        self.l.clear(); self.rows.sort(key=lambda r: r[1])
        for r in self.rows:
            n = datetime.now(); m = int((r[1] - n).total_seconds() // 60); w = f"{r[1]:%d.%m.%Y}" if r[2] else f"{r[1]:%H:%M} Uhr" if r[1].date() == n.date() else f"{r[1]:%d.%m.%Y, %H:%M} Uhr"; self.l.addItem(QListWidgetItem(icon("bell"), f"{r[0]}\n{w}" + ("" if r[2] else f", in {m + 1} Min." if 0 <= m < 600 else ", überfällig" if m < 0 else "") + (f" · {r[3]}" if r[3] else "")))
        self.l.setCurrentRow(0); self.b_join.setVisible(bool(self.link())); self.rows or self.hide()

    def link(self):
        """Besprechungslink der markierten Erinnerung"""
        i = self.l.currentRow(); r = self.rows[i] if 0 <= i < len(self.rows) else (); return r[5] if len(r) > 5 else None

    def join(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        u = self.link(); u and QDesktopServices.openUrl(QUrl(u[1]))

    def picked(self):
        return [self.rows[i.row()] for i in self.l.selectedIndexes()] or self.rows[:1]

    def dismiss(self):
        self.rows = [r for r in self.rows if r not in self.picked()]; self.fill()

    def snooze(self):
        x = self.picked(); QTimer.singleShot(self.again.currentData() * 60000, lambda: self.main.remind(x)); self.dismiss()

    def tick(self):
        if self.s.get("remind_past", False):
            self.rows = [r for r in self.rows if r[4] > datetime.now()]
        self.isVisible() and self.fill()


# --- Senden/Empfangen-Status ---------------------------------------------
class SyncStatus(QDialog):
    def __init__(self, main):
        super().__init__(main); self.main, self.s, self.e = main, main.store, main.engine; self.setAttribute(Qt.WA_DeleteOnClose); self.setWindowTitle("Senden und Empfangen"); self.resize(560, 320); v = QVBoxLayout(self); self.t = table(["Konto", "Status"], 1); self.t.setColumnWidth(0, 200); self.t.setWordWrap(True); v.addWidget(self.t); h = QHBoxLayout(); v.addLayout(h); h.addWidget(push("Jetzt abrufen", main.sync_now)); h.addWidget(push("Alle abbrechen", self.e.cancel)); h.addStretch(); h.addWidget(push("Schließen", self.close)); self.tm = QTimer(self, interval=700); self.tm.timeout.connect(self.fill); self.tm.start(); self.fill()

    def fill(self):
        rs = [(a["name"], "Wird abgeglichen …" if a["id"] in self.e.run else self.e.state.get(a["name"], "Noch nicht abgerufen") + (f"\nSofort-Empfang: {self.e.idlers[a['id']].state}" if a["id"] in self.e.idlers else "")) for a in self.s.all("SELECT * FROM accounts WHERE kind='imap' AND enabled=1 ORDER BY position,id")] + [(f"Google-Kalender ({g})", "Wird abgeglichen …" if g in self.e.grun else self.s.get("google_error", "") or "Abgeglichen") for g in self.s.get("google_accounts", [])]
        n, x = self.s.one("SELECT COUNT(*),SUM(status='Fehler') FROM outbox"); rs.append(("Postausgang", ("Wird gesendet …" if self.e.sending else f"{n} wartend" + (f", davon {x} mit Fehler" if x else "")) if n else "Leer")); self.t.setRowCount(len(rs))
        for i, r in enumerate(rs):
            for c in (0, 1):
                self.t.setItem(i, c, QTableWidgetItem(r[c]))
        self.t.resizeRowsToContents()


# --- RSS ------------------------------------------------------------------
class FeedDialog(QDialog):
    def __init__(self, main):
        super().__init__(main); self.main, self.s = main, main.store; self.setWindowTitle("RSS-Feeds"); self.resize(640, 380); v = QVBoxLayout(self); v.addWidget(label("Beiträge landen als Nachrichten im lokalen Ordner „RSS-Feeds“ und werden stündlich abgerufen.", "dim", True)); self.t = table(["Name", "Adresse", "Status"], 1); self.t.setColumnWidth(0, 170); v.addWidget(self.t, 1); h = QHBoxLayout(); v.addLayout(h); self.fill()
        for t, f in (("Hinzufügen …", self.add), ("OPML importieren …", self.opml), ("Jetzt abrufen", lambda: main.engine.feeds(self.fill)), ("Entfernen", self.rem)):
            h.addWidget(push(t, f))
        h.addStretch(); h.addWidget(push("Schließen", self.accept))

    def fill(self, *_):
        try:
            self.rows = self.s.all("SELECT * FROM feeds ORDER BY name"); self.t.setRowCount(len(self.rows))
        except RuntimeError:  # Fenster ist schon zu
            return
        for i, r in enumerate(self.rows):
            for c, t in enumerate((r["name"], r["url"], r["error"] or "In Ordnung")):
                self.t.setItem(i, c, QTableWidgetItem(t))

    def put(self, name, url):
        if self.s.one("SELECT 1 FROM feeds WHERE url=?", url):
            return
        fid = extras.local_folder(self.s, "RSS-Feeds"); fid = extras.local_folder(self.s, "RSS-Feeds/" + (name.replace("/", "-")[:60] or "Feed")); self.s.insert("feeds", name=name, url=url, folder_id=fid); self.main.mail.build_tree()

    def add(self):
        u, ok = QInputDialog.getText(self, "RSS-Feed", "Adresse des Feeds:"); u = u.strip(); u = u if "://" in u or not u else "https://" + u
        if ok and re.match(r"https?://", u):
            background(self.s, lambda _: extras.parse_feed(net.http(u))[0], lambda t: (self.put(t or u.split("/")[2], u), self.fill(), self.main.engine.feeds(self.fill)), lambda e: tell(self, "RSS-Feed", net.friendly(e), True))

    def opml(self):
        f, _ = QFileDialog.getOpenFileName(self, "OPML-Datei", os.path.expanduser("~"), "Feed-Listen (*.opml *.xml)")
        if f:
            try:
                d = open(f, "rb").read(); import xml.etree.ElementTree as ET; assert b"<!ENTITY" not in d; xs = [(o.get("title") or o.get("text") or "", o.get("xmlUrl")) for o in ET.fromstring(d).iter("outline") if re.match("https?://", o.get("xmlUrl") or "")]
            except (OSError, AssertionError, SyntaxError):
                tell(self, "OPML", "Die Datei lässt sich nicht lesen.", True); return
            [self.put(n or u.split("/")[2], u) for n, u in xs]; self.fill(); self.main.engine.feeds(self.fill)

    def rem(self):
        i = self.t.currentRow()
        if 0 <= i < len(self.rows) and ask(self, "Feed entfernen", f"„{self.rows[i]['name']}“ nicht mehr abrufen? Schon geladene Beiträge bleiben im Ordner.", "Entfernen"):
            self.s.run("DELETE FROM feeds WHERE id=?", self.rows[i]["id"]); self.fill()


# --- Aufgabenleiste -------------------------------------------------------
class TaskBar(QWidget):
    def __init__(self, main):
        super().__init__(); self.main, self.s = main, main.store; self.setFixedWidth(270); v = QVBoxLayout(self); v.setContentsMargins(8, 8, 8, 8); self.mini = QCalendarWidget(); self.mini.setMaximumHeight(200); f = self.mini.font(); f.setPointSizeF(f.pointSizeF() * .82); self.mini.setFont(f); self.mini.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader); self.mini.clicked.connect(lambda d: (main.go(1), main.cal.goto(d.toPython()))); v.addWidget(self.mini); self.l = QListWidget(); self.l.setSpacing(2); self.l.setWordWrap(True); self.l.setFrameShape(self.l.Shape.NoFrame); self.l.itemDoubleClicked.connect(self.open); self.l.itemChanged.connect(self.tick); v.addWidget(self.l, 1); self.q = QLineEdit(placeholderText="Neue Aufgabe eingeben"); self.q.returnPressed.connect(self.add); v.addWidget(self.q)

    def refresh(self):
        if not self.s.get("taskbar", False):
            return
        self.mini.setFirstDayOfWeek(Qt.DayOfWeek(self.s.get("first_day", 0) + 1)); self.l.blockSignals(True); self.l.clear(); n = datetime.now(); td = date.today().isoformat()

        def head(t):
            i = QListWidgetItem(t); i.setFlags(Qt.ItemIsEnabled); f = i.font(); f.setBold(True); i.setFont(f); self.l.addItem(i)
        head("Nächste Termine"); ev = sorted((o for o in self.main.cal.occurrences(datetime.combine(n.date(), datetime.min.time()), n + timedelta(days=14)) if o.b > n), key=lambda o: o.a)[:6]
        for o in ev:
            d = "Heute" if o.a.date() <= n.date() else "Morgen" if o.a.date() == n.date() + timedelta(days=1) else f"{DAYS[o.a.weekday()][:2]} {o.a:%d.%m.}"; i = QListWidgetItem(f"{d}{'' if o.allday else f', {o.a:%H:%M}'}  {o.e['summary']}"); i.setData(Qt.UserRole, ("e", o.a.date())); self.l.addItem(i)
        ev or self.l.addItem(QListWidgetItem("Keine in den nächsten 14 Tagen")); head("Aufgaben")
        rows = [("t", r["id"], r["title"], r["due"]) for r in self.s.all("SELECT * FROM tasks WHERE done=0")] + [("m", r["id"], r["subject"] or "(kein Betreff)", r["due"]) for r in self.s.all("SELECT m.id,m.subject,m.due FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.flagged=1 AND m.deleted=0 AND f.role NOT IN ('trash','junk') ORDER BY m.date DESC LIMIT 100")]
        for k, i_, t, due in sorted(rows, key=lambda r: (r[3] == "", r[3]))[:60]:
            i = QListWidgetItem(icon("mail") if k == "m" else icon("task"), t + (f"\nFällig {date.fromisoformat(due):%d.%m.%Y}" if due else "")); i.setData(Qt.UserRole, (k, i_)); i.setFlags(i.flags() | Qt.ItemIsUserCheckable); i.setCheckState(Qt.Unchecked); due and due < td and i.setForeground(QColor(self.s.get("color_over") or ("#e07a5f" if is_dark() else "#b8412f"))); self.l.addItem(i)
        rows or self.l.addItem(QListWidgetItem("Nichts offen")); self.l.blockSignals(False)

    def open(self, i):
        k, v = i.data(Qt.UserRole) or (None, None)
        if k == "e":
            self.main.go(1); self.main.cal.goto(v)
        elif k == "t":
            self.main.tasks.edit(self.s.one("SELECT * FROM tasks WHERE id=?", v)); self.refresh()
        elif k == "m":
            self.main.show_message(v)

    def tick(self, i):
        k, v = i.data(Qt.UserRole) or (None, None)
        if i.checkState() == Qt.Checked:
            if k == "t":
                self.s.update("tasks", v, done=1); QTimer.singleShot(0, lambda: (self.main.tasks.refresh(), self.refresh()))
            elif k == "m":
                set_due(self.s, [v], None); QTimer.singleShot(0, lambda: (self.main.mail.changed(), self.refresh()))

    def add(self):
        t = self.q.text().strip()
        if t:
            self.s.insert("tasks", title=t); self.q.clear(); self.main.tasks.refresh(); self.refresh()


# --- Planungsansicht ------------------------------------------------------
class Planner(QWidget):
    """Ein Tag waagerecht, eine Zeile je Kalender."""
    L = 150

    def __init__(self, p):
        super().__init__(); self.p, self.hit = p, []; self.setMouseTracking(True)

    def rows(self):
        cs = [(c["id"], c["name"], c["color"]) for c in self.p.s.all("SELECT * FROM calendars WHERE visible=1 ORDER BY id")]; ex = {o.e["calendar_id"] for o in self.p.occ} - {c[0] for c in cs}; return cs + ([(0, "Geburtstage und Feiertage", "#a8761a")] if ex else [])

    def hours(self):
        lo, hi = self.p.s.get("work_start", 8) - 1, self.p.s.get("work_end", 17) + 1; d = datetime.combine(self.p.days[0], datetime.min.time())
        for o in self.p.occ:
            if not o.allday:
                lo = min(lo, int(max(0, (o.a - d).total_seconds()) // 3600)); hi = max(hi, -int(-min(86400, (o.b - d).total_seconds()) // 3600))
        return max(0, lo), min(24, max(hi, lo + 4))

    def paintEvent(self, _):
        from .ui_cal import block
        q = QPainter(self); q.setRenderHint(QPainter.Antialiasing); pal = self.palette(); q.fillRect(self.rect(), pal.base()); lo, hi = self.hours(); w = (self.width() - self.L) / (hi - lo); d = datetime.combine(self.p.days[0], datetime.min.time()); self.hit = []; T = 34; fm = self.fontMetrics(); ws, we = self.p.s.get("work_start", 8), self.p.s.get("work_end", 17); y = T; work = self.p.days[0].weekday() in self.p.s.get("work_days", [0, 1, 2, 3, 4])
        hs = []
        for cid, name, col in self.rows():
            oc = sorted((o for o in self.p.occ if o.e["calendar_id"] == cid), key=lambda o: (not o.allday, o.a)); lanes, put = [], []
            for o in oc:
                a = lo if o.allday else max(lo, (o.a - d).total_seconds() / 3600); b = hi if o.allday else max(a + .34, min(hi, (o.b - d).total_seconds() / 3600)); k = next((i for i, e in enumerate(lanes) if e <= a), len(lanes)); lanes[k:k + 1] = [b]; put.append((o, a, b, k))
            hs.append((cid, name, col, put, max(1, len(lanes)) * 30 + 14))
        for cid, name, col, put, h in hs:
            for i in range(lo, hi):
                if not work or i < ws or i >= we:
                    q.fillRect(QRectF(self.L + (i - lo) * w, y, w, h), pal.alternateBase())
            q.fillRect(QRectF(0, y + 6, 4, h - 12), QColor(col)); q.setPen(pal.text().color()); q.drawText(QRect(14, y, self.L - 20, h), Qt.AlignVCenter, fm.elidedText(name, Qt.ElideRight, self.L - 22))
            for i in range(lo, hi):
                q.setPen(pal.mid().color()); q.drawLine(int(self.L + (i - lo) * w), y, int(self.L + (i - lo) * w), y + h)
            for o, a, b, k in put:
                r = QRect(int(self.L + (a - lo) * w) + 2, y + 7 + k * 30, max(8, int((b - a) * w) - 4), 27); block(q, r, o, self.font(), True); self.hit.append((r, o))
            y += h; q.setPen(pal.mid().color()); q.drawLine(0, y, self.width(), y)
        q.setPen(pal.placeholderText().color())
        for i in range(lo, hi):
            q.drawText(QRectF(self.L + (i - lo) * w + 4, 0, w, T), Qt.AlignVCenter, f"{i:02d}:00" if w > 40 else str(i))
        if self.p.days[0] == date.today():
            n = datetime.now(); x = self.L + (n.hour + n.minute / 60 - lo) * w
            if x > self.L:
                q.setPen(QPen(QColor("#c9502e"), 2)); q.drawLine(int(x), T, int(x), y)
        self.lo, self.w, self.hs = lo, w, [(c[0], c[4]) for c in hs]
        if self.minimumHeight() != y + 10:
            QTimer.singleShot(0, lambda: self.setMinimumHeight(y + 10))

    def find(self, pt):
        return next((o for r, o in self.hit if r.contains(pt)), None)

    def mouseMoveEvent(self, e):
        o = self.find(e.position().toPoint()); self.setToolTip(plain_tip(self.p.tip(o)) if o else "")

    def mouseDoubleClickEvent(self, e):
        o = self.find(e.position().toPoint())
        if o:
            self.p.edit(o); return
        m = int(((e.position().x() - self.L) / self.w + self.lo) * 2) * 30; y = 34; cid = None
        for c, h in self.hs:
            if y <= e.position().y() < y + h:
                cid = c
            y += h
        if m >= 0 and e.position().x() > self.L:
            a = datetime.combine(self.p.days[0], datetime.min.time()) + timedelta(minutes=min(m, 1410)); kw = dict(calendar_id=cid) if cid in [c["id"] for c in self.p.writable()] else {}; self.p.new_event(a, **kw)

    def contextMenuEvent(self, e):
        o = self.find(e.pos()); o and self.p.menu(o, e.globalPos())


class ProposeDialog(QDialog):
    def __init__(self, parent, a, b):
        super().__init__(parent); self.setWindowTitle("Andere Zeit vorschlagen"); f = QFormLayout(self); self.a, self.b = QDateTimeEdit(QDateTime(a)), QDateTimeEdit(QDateTime(b)); n = b - a
        for t, e in (("Beginn", self.a), ("Ende", self.b)):
            e.setCalendarPopup(True); e.setDisplayFormat("ddd dd.MM.yyyy HH:mm"); f.addRow(t, e)
        self.a.dateTimeChanged.connect(lambda x: self.b.setDateTime(x.addSecs(int(n.total_seconds())))); self.t = QPlainTextEdit(); self.t.setPlaceholderText("Nachricht (freiwillig)"); self.t.setMaximumHeight(90); f.addRow(self.t); f.addRow(ok_cancel(self, "Vorschlag senden"))

    def values(self):
        g = lambda e: e.dateTime().toPython().replace(second=0, microsecond=0); return g(self.a), g(self.b), self.t.toPlainText().strip()

    def accept(self):
        a, b, _ = self.values()
        super().accept() if b > a else tell(self, "Zeitraum", "Das Ende muss nach dem Beginn liegen.")


SHORTCUTS = [("Strg+N", "Neu, je nach Bereich"), ("Strg+1 … 5", "E-Mail, Kalender, Kontakte, Aufgaben, Notizen"), ("F9", "Senden und empfangen"), ("Strg+R / Strg+Umschalt+R", "Antworten / allen antworten"), ("Strg+Umschalt+F", "Weiterleiten"), ("Strg+Alt+F", "Als Anlage weiterleiten"), ("Strg+Alt+R", "Mit Besprechung antworten"), ("Rücktaste / Entf", "Archivieren / löschen"), ("Strg+Q", "Gelesen oder ungelesen"), ("Strg+G", "Kennzeichnen"), ("Strg+Umschalt+1 … 9", "QuickSteps"), ("Strg+E", "Suchen"), ("Strg+Z", "Rückgängig"), ("F7", "Rechtschreibung prüfen (Schreibfenster)"), ("Strg+Eingabe", "Senden"), ("Strg+Umschalt+V", "Nur Text einfügen"), ("Strg++ / Strg+- / Strg+0", "Nachricht vergrößern, verkleinern, zurücksetzen"), ("Strg+,", "Einstellungen"), ("Strg+Umschalt+Q", "Beenden")]


def mail_line(parent, main, r):
    """Zeile „Absender · Betreff“ in Termin und Aufgabe; ein Klick zeigt die Mail in einem eigenen Fenster daneben"""
    x = bezug.show(main.store, r)
    if not x:
        return None
    b = QToolButton(parent); b.setIcon(icon("mail")); b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon); b.setCursor(Qt.PointingHandCursor); b.setObjectName("maillink"); b.setText(b.fontMetrics().elidedText(x["text"], Qt.ElideRight, 380).replace("&", "&&"))
    b.setToolTip(plain_tip(x["text"] + ("\nDiese Mail gibt es nicht mehr." if x["gone"] else "\nLiegt im Papierkorb. Klicken zum Öffnen." if x["trash"] else "\nKlicken zum Öffnen"))); b.setEnabled(not x["gone"]); b.clicked.connect(lambda: main.mail.window(x["id"], parent)); return b
