import json, os, time, uuid
from datetime import date, datetime
from PySide6.QtCore import QDate, Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDateEdit, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLineEdit, QListWidget, QListWidgetItem, QMenu, QPlainTextEdit,
                               QSplitter, QTableWidget, QTableWidgetItem, QToolBar, QToolButton, QVBoxLayout, QWidget)
from . import bezug, extras, ical, mailutil as mu, ui_extra as X
from .ui_common import *


def primary(text, slot, ic="plus"):
    n = QToolButton(); n.setObjectName("primary"); n.setText(text); n.setIcon(icon(ic, "#ffffff")); n.setToolButtonStyle(Qt.ToolButtonTextBesideIcon); n.clicked.connect(lambda: slot()); return n


def boxes(d, ok="Speichern"):
    bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel); bb.button(QDialogButtonBox.Save).setText(ok); bb.button(QDialogButtonBox.Cancel).setText("Abbrechen"); bb.accepted.connect(d.accept); bb.rejected.connect(d.reject); return bb


def spacer():
    w = QWidget(); w.setSizePolicy(w.sizePolicy().Policy.Expanding, w.sizePolicy().Policy.Preferred); return w


class ContactDialog(QDialog):
    def __init__(self, parent, c=None):
        super().__init__(parent); self.setWindowTitle("Kontakt"); self.resize(480, 520); c = dict(c) if c else {}; v = QVBoxLayout(self); f = QFormLayout(); v.addLayout(f); self.w = {}
        for k, t in (("first", "Vorname"), ("last", "Nachname"), ("name", "Anzeigename"), ("org", "Firma"), ("title", "Position"), ("address", "Adresse")):
            self.w[k] = QLineEdit(c.get(k, "")); f.addRow(t, self.w[k])
        self.mail, self.tel = QPlainTextEdit("\n".join(json.loads(c.get("emails") or "[]"))), QPlainTextEdit("\n".join(json.loads(c.get("phones") or "[]")))
        for t, e in (("E-Mail\n(eine je Zeile)", self.mail), ("Telefon\n(eine je Zeile)", self.tel)):
            e.setMaximumHeight(62); e.setTabChangesFocus(True); f.addRow(t, e)
        self.bd = QLineEdit(datetime.strptime(c["birthday"], "%Y-%m-%d").strftime("%d.%m.%Y") if c.get("birthday") else "", placeholderText="TT.MM.JJJJ"); f.addRow("Geburtstag", self.bd); self.notes = QPlainTextEdit(c.get("notes", "")); f.addRow("Notizen", self.notes); v.addWidget(boxes(self))

    def accept(self):
        self.r = {k: w.text().strip() for k, w in self.w.items()}; m = [x.strip() for x in self.mail.toPlainText().splitlines() if x.strip()]; bad = [x for x in m if not mu.valid_address(x)]
        if bad:
            tell(self, "Kontakt", "Keine gültige Adresse: " + ", ".join(bad)); return
        try:
            b = datetime.strptime(self.bd.text().strip(), "%d.%m.%Y").strftime("%Y-%m-%d") if self.bd.text().strip() else ""
        except ValueError:
            tell(self, "Kontakt", "Bitte den Geburtstag als TT.MM.JJJJ eingeben."); return
        self.r.update(emails=json.dumps(m), phones=json.dumps([x.strip() for x in self.tel.toPlainText().splitlines() if x.strip()]), birthday=b, notes=self.notes.toPlainText()); self.r["name"] = self.r["name"] or " ".join(x for x in (self.r["first"], self.r["last"]) if x) or self.r["org"] or (m or [""])[0]
        if not self.r["name"]:
            tell(self, "Kontakt", "Bitte einen Namen oder eine E-Mail-Adresse eintragen."); return
        super().accept()


class PeoplePage(QWidget):
    def __init__(self, main):
        super().__init__(); self.main, self.s = main, main.store; v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(0); self.tb = tb = QToolBar(); v.addWidget(tb); tb.addWidget(primary("Neuer Kontakt", self.new)); tb.addSeparator(); tb.addWidget(button("people", "Neue Kontaktliste", self.new_list, "Neue Liste"))
        tb.addWidget(button("folder", "Aus vCard- oder CSV-Datei importieren", self.import_file, "Importieren")); tb.addWidget(button("archive", "Als vCard exportieren", self.export, "Exportieren")); tb.addWidget(spacer()); self.q = QLineEdit(placeholderText="Kontakte suchen"); self.q.setMaximumWidth(260); self.q.setClearButtonEnabled(True); self.q.textChanged.connect(self.refresh); tb.addWidget(self.q)
        sp = QSplitter(); v.addWidget(sp, 1); self.l = QListWidget(); self.l.currentItemChanged.connect(self.show_one); self.l.itemDoubleClicked.connect(lambda _: self.edit()); sp.addWidget(self.l); d = QWidget(); dv = QVBoxLayout(d); dv.setContentsMargins(28, 24, 28, 20); self.name, self.info = label("", "h1"), label("", wrap=True); self.info.setTextInteractionFlags(Qt.TextSelectableByMouse); dv.addWidget(self.name); dv.addWidget(self.info)
        self.btns = QWidget(); r = QHBoxLayout(self.btns); r.setContentsMargins(0, 12, 0, 0); r.setAlignment(Qt.AlignLeft); [r.addWidget(x) for x in (button("mail", "E-Mail schreiben", self.write, "E-Mail schreiben"), button("new", "Bearbeiten", self.edit, "Bearbeiten"), button("star", "Favorit umschalten", self.fav, "Favorit"), button("delete", "Löschen", self.delete, "Löschen"))]; dv.addWidget(self.btns); dv.addStretch(); sp.addWidget(d); sp.setSizes([320, 700]); self.refresh()

    def refresh(self, *_):
        cur = self.l.currentItem().data(Qt.UserRole) if self.l.currentItem() else None; q = self.q.text().lower(); self.l.clear()
        for r in self.s.all("SELECT * FROM lists ORDER BY name COLLATE NOCASE"):
            if q in r["name"].lower():
                i = QListWidgetItem(icon("people"), f"{r['name']}  (Liste, {len(json.loads(r['members']))})"); i.setData(Qt.UserRole, ("list", r["id"])); self.l.addItem(i)
        for r in self.s.all("SELECT * FROM contacts ORDER BY favorite DESC," + {"last": "CASE WHEN last='' THEN name ELSE last END COLLATE NOCASE,first COLLATE NOCASE", "org": "org='',org COLLATE NOCASE,name COLLATE NOCASE"}.get(self.s.get("contact_sort", "name"), "name COLLATE NOCASE")):
            if q in f"{r['name']} {r['emails']} {r['org']} {r['phones']}".lower():
                i = QListWidgetItem(icon("star", "#a8761a") if r["favorite"] else icon("mail"), self.shown(r)); i.setData(Qt.UserRole, ("c", r["id"])); self.l.addItem(i)
        for k in range(self.l.count()):
            if self.l.item(k).data(Qt.UserRole) == cur:
                self.l.setCurrentRow(k)
        if not self.l.currentItem():
            self.l.setCurrentRow(0) if self.l.count() else self.show_one(None)

    def shown(self, r):
        return f"{r['last']}, {r['first']}" if self.s.get("name_order", "first") == "last" and r["last"] and r["first"] else r["name"]

    def twin(self, r, own=0):
        """Schon vorhandener Kontakt mit derselben Adresse oder demselben Namen"""
        es = {e.lower() for e in json.loads(r["emails"])}
        return next((c for c in self.s.all("SELECT * FROM contacts WHERE id!=?", own) if es & {e.lower() for e in json.loads(c["emails"])} or (not es and c["name"].lower() == r["name"].lower())), None) if self.s.get("contact_dupes", True) else None

    def merge(self, c, r):
        """Leere Felder füllen, Adressen und Nummern ergänzen; Vorhandenes bleibt."""
        kw = {k: r[k] for k in ("first", "last", "org", "title", "address", "birthday", "notes") if r.get(k) and not c[k]}; [kw.update({k: json.dumps(list(dict.fromkeys(json.loads(c[k]) + json.loads(r[k]))))}) for k in ("emails", "phones")]; self.s.update("contacts", c["id"], **kw)

    def cur(self):
        i = self.l.currentItem()
        if i:
            k, n = i.data(Qt.UserRole); return k, self.s.one(f"SELECT * FROM {'lists' if k == 'list' else 'contacts'} WHERE id=?", n)
        return None, None

    def show_one(self, *_):
        k, r = self.cur(); self.btns.setVisible(bool(r)); self.main.sync_ribbon()
        if not r:
            self.name.setText("Noch keine Kontakte" if not self.q.text() else "Nichts gefunden"); self.info.setText("Lege einen Kontakt an oder importiere eine vCard-Datei (.vcf)." if not self.q.text() else ""); return
        self.name.setText(r["name"])
        if k == "list":
            self.info.setText("\n".join(json.loads(r["members"]))); return
        L = [" · ".join(x for x in (r["title"], r["org"]) if x)] + [f"E-Mail:  {x}" for x in json.loads(r["emails"])] + [f"Telefon:  {x}" for x in json.loads(r["phones"])] + ([f"Adresse:  {r['address']}"] if r["address"] else []) + ([f"Geburtstag:  {datetime.strptime(r['birthday'], '%Y-%m-%d'):%d.%m.%Y}"] if r["birthday"] else []) + (["", r["notes"]] if r["notes"] else []); self.info.setText("\n".join(L).strip())

    def new(self, **kw):
        d = ContactDialog(self, kw)
        if d.exec():
            c = self.twin(d.r)
            if c and ask(self, "Schon vorhanden", f"„{c['name']}“ gibt es bereits. Angaben dort ergänzen, statt einen zweiten Kontakt anzulegen?", "Ergänzen", "Neu anlegen"):
                self.merge(c, d.r)
            else:
                self.s.insert("contacts", uid=str(uuid.uuid4()), **d.r)
            self.done()

    def done(self):
        self.refresh(); self.main.cal.refresh(); self.main.engine.mods.each("people_changed")

    def edit(self):
        k, r = self.cur()
        if k == "c":
            d = ContactDialog(self, r)
            if d.exec():
                self.s.update("contacts", r["id"], **d.r); self.done()
        elif k == "list":
            self.new_list(r)

    def new_list(self, r=None):
        d = QDialog(self); d.setWindowTitle("Kontaktliste"); d.resize(420, 380); v = QVBoxLayout(d); n = QLineEdit(r["name"] if r else "", placeholderText="Name der Liste"); m = QPlainTextEdit("\n".join(json.loads(r["members"])) if r else ""); m.setPlaceholderText("Eine Adresse je Zeile, z. B.\nAna Beispiel <ana@example.org>"); v.addWidget(n); v.addWidget(m); v.addWidget(boxes(d))
        if d.exec() and n.text().strip():
            mem = [mu.formataddr_u(x) for l in m.toPlainText().splitlines() for x in mu.split_addresses(l) if mu.valid_address(x[1])]; self.s.update("lists", r["id"], name=n.text().strip(), members=json.dumps(mem)) if r else self.s.insert("lists", name=n.text().strip(), members=json.dumps(mem)); self.refresh()

    def write(self):
        k, r = self.cur(); e = json.loads(r["emails"]) if k == "c" else []
        self.main.compose(to=r["name"] if k == "list" else mu.formataddr_u((r["name"], e[0])) if e else "")

    def meet(self):
        k, r = self.cur(); e = json.loads(r["emails"]) if k == "c" else []; who = [(r["name"], e[0])] if e else [x for t in json.loads(r["members"]) for x in mu.split_addresses(t)] if k == "list" else []
        self.main.go(1); self.main.cal.new_event(attendees=[dict(email=a, name=n, partstat="NEEDS-ACTION") for n, a in who])

    def fav(self):
        k, r = self.cur()
        if k == "c":
            self.s.update("contacts", r["id"], favorite=1 - r["favorite"]); self.refresh()

    def delete(self):
        k, r = self.cur()
        if r and ask(self, "Löschen", f"„{r['name']}“ löschen?", "Löschen", danger=True):
            self.s.run(f"DELETE FROM {'lists' if k == 'list' else 'contacts'} WHERE id=?", r["id"]); self.done()

    def import_text(self, t):
        n = 0
        for c in ical.parse_vcf(t):
            c = {**c, "emails": json.dumps(c["emails"]), "phones": json.dumps(c["phones"])}; old = self.s.one("SELECT id FROM contacts WHERE uid=?", c["uid"]); self.s.update("contacts", old[0], **c) if old else self.s.insert("contacts", **c); n += 1
        self.done(); self.main.say(f"{n} Kontakt(e) übernommen")

    def import_file(self):
        f, _ = QFileDialog.getOpenFileName(self, "Kontakte importieren", os.path.expanduser("~"), "Kontakte (*.vcf *.csv)")
        if f and f.lower().endswith(".csv"):
            self.import_csv(open(f, "rb").read())
        elif f:
            self.import_text(open(f, encoding="utf-8", errors="replace").read())

    def import_csv(self, data):
        n = k = 0
        for r in extras.parse_contacts_csv(data):
            r = {**r, "emails": json.dumps(r["emails"]), "phones": json.dumps(r["phones"])}; c = self.twin(r)
            if c:
                self.merge(c, r); k += 1
            else:
                self.s.insert("contacts", uid=str(uuid.uuid4()), **r); n += 1
        self.done(); tell(self, "Kontakte", f"{n} Kontakt(e) neu, {k} ergänzt." if n + k else "In der Datei wurden keine Kontakte gefunden.")

    def export(self):
        f, _ = QFileDialog.getSaveFileName(self, "Kontakte exportieren", os.path.expanduser("~/Kontakte.vcf"), "Kontakte (*.vcf)")
        if f:
            open(f, "w", encoding="utf-8", newline="").write(ical.write_vcf(self.s.all("SELECT * FROM contacts")))


class TasksPage(QWidget):
    PR = [(1, "Hoch"), (0, "Normal"), (-1, "Niedrig")]

    def __init__(self, main):
        super().__init__(); self.main, self.s = main, main.store; v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(0); self.tb = tb = QToolBar(); v.addWidget(tb); tb.addWidget(primary("Neue Aufgabe", self.edit)); tb.addSeparator(); self.dn = QCheckBox("Erledigte anzeigen"); self.dn.toggled.connect(self.refresh); tb.addWidget(self.dn); tb.addWidget(spacer()); self.quick = QLineEdit(placeholderText="Schnell hinzufügen und Eingabe drücken"); self.quick.setMaximumWidth(340); self.quick.returnPressed.connect(self.add); tb.addWidget(self.quick)
        self.t = QTableWidget(0, 4); self.t.setHorizontalHeaderLabels(["", "Aufgabe", "Fällig", "Priorität"]); self.t.verticalHeader().hide(); self.t.setShowGrid(False); self.t.setSelectionBehavior(QAbstractItemView.SelectRows); self.t.setEditTriggers(QAbstractItemView.NoEditTriggers); self.t.setColumnWidth(0, 34); self.t.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch); self.t.setColumnWidth(2, 130); self.t.itemChanged.connect(self.tick); self.t.doubleClicked.connect(lambda i: i.column() and self.edit(self.rows[i.row()])); self.t.setContextMenuPolicy(Qt.CustomContextMenu); self.t.customContextMenuRequested.connect(self.menu); self.heads = QVBoxLayout(); v.addLayout(self.heads); v.addWidget(self.t, 1); self.fill_modules(); self.t.itemSelectionChanged.connect(main.sync_ribbon); self.refresh()

    def fill_modules(self):
        while self.heads.count():
            w = self.heads.takeAt(0).widget(); w.hide(); w.deleteLater()
        [self.heads.addWidget(w) for w in self.main.engine.mods.each("tasks_head", self.main)]

    def refresh(self, *_):
        self.main.engine.mods.each("tasks_shown"); self.rows = self.s.all("SELECT * FROM tasks" + ("" if self.dn.isChecked() else " WHERE done=0") + " ORDER BY done,due='',due,priority DESC,id"); self.t.blockSignals(True); self.t.setRowCount(len(self.rows)); td = date.today().isoformat()
        for i, r in enumerate(self.rows):
            c = QTableWidgetItem(); c.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable); c.setCheckState(Qt.Checked if r["done"] else Qt.Unchecked); self.t.setItem(i, 0, c)
            for k, t in ((1, r["title"]), (2, date.fromisoformat(r["due"]).strftime("%d.%m.%Y") if r["due"] else ""), (3, dict(self.PR)[r["priority"]] if r["priority"] else "")):
                x = QTableWidgetItem(t); f = x.font(); f.setStrikeOut(bool(r["done"])); x.setFont(f); (x.setToolTip(plain_tip(r["notes"] + ("\n\n" if r["notes"] and r["mail"] else "") + ("Mail: " + r["mail"] if r["mail"] else ""))), r["mail"] and x.setIcon(icon("mail"))) if k == 1 else None
                if r["done"] and self.s.get("color_done"):
                    x.setForeground(QColor(self.s.get("color_done")))
                if k == 2 and r["due"] and r["due"] < td and not r["done"]:
                    x.setForeground(QColor(self.s.get("color_over") or ("#e07a5f" if is_dark() else "#b8412f")))
                self.t.setItem(i, k, x)
        self.t.blockSignals(False)

    def tick(self, i):
        if i.column() == 0:
            self.s.update("tasks", self.rows[i.row()]["id"], done=int(i.checkState() == Qt.Checked)); QTimer.singleShot(0, self.refresh)

    def add(self):
        t = self.quick.text().strip()
        if t:
            self.s.insert("tasks", title=t); self.quick.clear(); self.refresh()

    def edit(self, r=None, title="", notes="", msg=None, due="", prio=0):
        d = QDialog(self); d.setWindowTitle("Aufgabe"); d.resize(440, 360); v = QVBoxLayout(d); f = QFormLayout(); v.addLayout(f); t = QLineEdit(r["title"] if r else title); f.addRow("Aufgabe", t); h = QHBoxLayout(); has = QCheckBox("Fällig am"); due = r["due"] if r else due; has.setChecked(bool(due)); du = QDateEdit(QDate.fromString(due, "yyyy-MM-dd") if due else QDate.currentDate()); du.setCalendarPopup(True); du.setDisplayFormat("dd.MM.yyyy"); du.dateChanged.connect(lambda: has.setChecked(True)); h.addWidget(has); h.addWidget(du); h.addStretch(); f.addRow("", h); p = combo(self.PR, r["priority"] if r else prio); f.addRow("Priorität", p); ml = X.mail_line(d, self.main, r or bezug.link(self.s, msg)); ml and f.addRow("Mail", ml); n = QPlainTextEdit(r["notes"] if r else notes); n.setPlaceholderText("Notizen"); v.addWidget(n); v.addWidget(boxes(d))
        if d.exec() and t.text().strip():
            kw = dict(title=t.text().strip(), due=du.date().toString("yyyy-MM-dd") if has.isChecked() else "", priority=p.currentData(), notes=n.toPlainText()); r and r["due"] != kw["due"] and kw.update(reminded=0); i = (self.s.update("tasks", r["id"], **kw) or r["id"]) if r else self.s.insert("tasks", **bezug.link(self.s, msg), **kw); self.refresh(); return i

    def row(self):
        i = sorted({x.row() for x in self.t.selectedIndexes()}); return self.rows[i[0]] if i and i[0] < len(self.rows) else None

    def toggle_done(self):
        r = self.row(); r and (self.s.update("tasks", r["id"], done=1 - r["done"]), self.refresh())

    def mail(self, r):
        self.main.compose(subject="Aufgabe: " + r["title"], body_text=f"{r['title']}\n" + (f"Fällig: {date.fromisoformat(r['due']):%d.%m.%Y}\n" if r["due"] else "") + (f"\n{r['notes']}" if r["notes"] else ""))

    def remove(self, r):
        if ask(self, "Aufgabe löschen", f"„{r['title']}“ löschen?", "Löschen", danger=True):
            self.s.run("DELETE FROM tasks WHERE id=?", r["id"]); self.refresh()

    def menu(self, p):
        i = self.t.itemAt(p)
        if i:
            r = self.rows[i.row()]; m = QMenu(self); m.addAction("Bearbeiten", lambda: self.edit(r)); m.addAction("Per E-Mail senden", lambda: self.mail(r))
            if n := bezug.find(self.s, r):
                m.addAction(icon("mail"), "Mail dazu öffnen", lambda: self.main.show_message(n["id"]))
            m.addAction("Löschen", lambda: self.remove(r)); m.exec(self.t.viewport().mapToGlobal(p))


class NotesPage(QWidget):
    def __init__(self, main):
        super().__init__(); self.main, self.s, self.id = main, main.store, None; v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(0); self.tb = tb = QToolBar(); v.addWidget(tb); tb.addWidget(primary("Neue Notiz", self.new)); tb.addWidget(button("delete", "Notiz löschen", self.delete)); tb.addWidget(spacer()); self.q = QLineEdit(placeholderText="Notizen suchen"); self.q.setMaximumWidth(260); self.q.textChanged.connect(self.refresh); tb.addWidget(self.q)
        sp = QSplitter(); v.addWidget(sp, 1); self.l = QListWidget(); self.l.currentItemChanged.connect(self.show_one); sp.addWidget(self.l); self.e = QPlainTextEdit(); self.e.setFrameShape(QPlainTextEdit.NoFrame); self.e.setPlaceholderText("Notiz schreiben. Die erste Zeile wird der Titel."); self.e.document().setDocumentMargin(20); self.e.textChanged.connect(lambda: self.tm.start()); sp.addWidget(self.e); sp.setSizes([280, 740]); self.tm = QTimer(self, singleShot=True, interval=500); self.tm.timeout.connect(self.save); self.refresh()

    def refresh(self, *_):
        q = self.q.text(); self.l.blockSignals(True); self.l.clear(); row = -1
        for r in self.s.all("SELECT * FROM notes WHERE title||body LIKE ? ORDER BY modified DESC", f"%{q}%"):
            i = QListWidgetItem(icon("note"), r["title"] or "Leere Notiz"); i.setData(Qt.UserRole, r["id"]); i.setToolTip(long_date(r["modified"])); self.l.addItem(i); row = self.l.count() - 1 if r["id"] == self.id else row
        self.l.setCurrentRow(row); self.l.blockSignals(False); self.e.setEnabled(row >= 0); self.main.sync_ribbon()
        if row < 0:
            self.id = None; self.e.blockSignals(True); self.e.clear(); self.e.blockSignals(False); self.l.setCurrentRow(0) if self.l.count() else None

    def show_one(self, i, _=None):
        self.save()
        if i:
            self.id = i.data(Qt.UserRole); self.e.blockSignals(True); self.e.setPlainText(self.s.one("SELECT body FROM notes WHERE id=?", self.id)[0]); self.e.blockSignals(False); self.e.setEnabled(True)

    def save(self):
        self.tm.stop()
        if self.id:
            b = self.e.toPlainText(); r = self.s.one("SELECT body FROM notes WHERE id=?", self.id)
            if r and r[0] != b:
                t = (b.strip().splitlines() or [""])[0][:80]; self.s.update("notes", self.id, body=b, title=t, modified=int(time.time()))
                for k in range(self.l.count()):
                    if self.l.item(k).data(Qt.UserRole) == self.id:
                        self.l.item(k).setText(t or "Leere Notiz")

    def new(self):
        self.save(); self.q.clear(); self.id = self.s.insert("notes", title="", modified=int(time.time())); self.e.blockSignals(True); self.e.clear(); self.e.blockSignals(False); self.refresh(); self.e.setFocus()

    def delete(self):
        if self.id and ask(self, "Notiz löschen", "Diese Notiz löschen?", "Löschen", danger=True):
            self.s.run("DELETE FROM notes WHERE id=?", self.id); self.id = None; self.refresh()
