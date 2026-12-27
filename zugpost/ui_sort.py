"""Oberfläche des Sortier-Assistenten: Plan prüfen, Vorschlag über der Mail, Einstellungen."""
import threading
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QFormLayout, QFrame, QHBoxLayout, QHeaderView, QInputDialog, QListWidget, QListWidgetItem, QMenu, QPushButton, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout
from . import ki, net, sorter as S
from .ui_common import *
from .ui_ki import guarded, hint

MODES = [("ask", "Nachfragen"), ("auto", "Automatisch"), ("off", "Nichts tun")]
mails = lambda n: f"{n} Mail" + "s" * (n != 1)
problem = lambda e: str(e) if isinstance(e, (ki.Pause, ki.Later, ValueError)) and not type(e).__name__.startswith("JSON") else "Die KI hat keine brauchbare Antwort geliefert." if isinstance(e, (ValueError, KeyError, TypeError)) else net.friendly(e)


class SortDialog(QDialog):
    """Plan ansehen, ändern und ausführen. pending=True zeigt die offenen Vorschläge für neue Mails."""
    def __init__(self, main, pending=False):
        super().__init__(main); self.main, self.s, self.pending = main, main.store, pending; self.stop = threading.Event(); self.finished.connect(self.stop.set); self.setAttribute(Qt.WA_DeleteOnClose); self.setWindowTitle("Vorschläge zum Einsortieren" if pending else "Postfach sortieren"); self.resize(860, 600); v = QVBoxLayout(self); v.setContentsMargins(18, 14, 18, 14)
        v.addWidget(label("Diese neuen Mails passen in vorhandene Ordner." if pending else "Zugpost schlägt für gelesene Mails im Posteingang passende Ordner vor. Nichts wird angelegt oder verschoben, bevor du unten bestätigst.", "dim", True)); h = QHBoxLayout(); v.addLayout(h); h.addWidget(label("Konto")); self.acc = combo([(a["id"], a["name"]) for a in self.s.all("SELECT * FROM accounts WHERE kind='imap' ORDER BY position,id")]); h.addWidget(self.acc, 1); self.unread = QCheckBox("Auch ungelesene"); h.addWidget(self.unread); self.b_go = QPushButton("Vorschläge machen"); self.b_go.setObjectName("primary"); self.b_go.clicked.connect(self.start); h.addWidget(self.b_go)
        self.t = QTreeWidget(); self.t.setHeaderLabels(["Ordner und Absender", "Mails", "Künftige Mails"]); self.t.setAccessibleName("Vorgeschlagene Ordner"); hd = self.t.header(); hd.setStretchLastSection(False); hd.setSectionResizeMode(0, QHeaderView.Stretch); hd.setSectionResizeMode(1, QHeaderView.ResizeToContents); hd.setSectionResizeMode(2, QHeaderView.Fixed); hd.resizeSection(2, 170); v.addWidget(self.t, 1); self.t.itemChanged.connect(self.checked); self.t.currentItemChanged.connect(lambda *_: self.sync()); self.busy = False
        r = QHBoxLayout(); v.addLayout(r); self.b_name = QPushButton("Umbenennen …"); self.b_name.clicked.connect(self.rename); r.addWidget(self.b_name); self.b_to = QPushButton("In anderen Ordner legen"); self.m_to = QMenu(self); self.b_to.setMenu(self.m_to); self.m_to.aboutToShow.connect(self.fill_to); r.addWidget(self.b_to); r.addStretch(); self.st = hint(); v.addWidget(self.st); b = QHBoxLayout(); v.addLayout(b); b.addStretch(); self.b_ok = QPushButton("Einsortieren"); self.b_ok.setObjectName("primary"); self.b_ok.clicked.connect(self.run); b.addWidget(self.b_ok); c = QPushButton("Schließen"); c.clicked.connect(self.reject); b.addWidget(c)
        cur = main.mail.current_folder(); pick(self.acc, cur["account_id"] if cur else None); self.acc.currentIndexChanged.connect(self.changed_acc); self.unread.setVisible(not pending); self.b_go.setVisible(not pending); self.sync(); self.changed_acc(); self.show()

    def changed_acc(self):
        self.stop.set(); self.stop = threading.Event(); self.finished.connect(self.stop.set); self.t.clear(); self.b_go.setEnabled(self.acc.count() > 0); aid = self.acc.currentData()
        if self.pending and aid:
            self.fill(S.open_plan(self.s, aid)); self.st.setText("" if self.t.topLevelItemCount() else "Für dieses Konto gibt es keine offenen Vorschläge.")
        elif aid:
            self.st.setText("Die KI sieht nur Absender und einige Betreffzeilen, nicht den Text deiner Mails. Markierte und angeheftete Mails sowie Mails mit offener Aufgabe bleiben im Posteingang." if S.ai_ready(self.s, aid) else "Für dieses Konto ist die KI nicht eingeschaltet. Zugpost schlägt deshalb nur Ordner vor, in denen schon Mails desselben Absenders liegen. Einschalten: Einstellungen > KI-Assistent.")
        self.sync()

    def start(self):
        aid, stop, un = self.acc.currentData(), self.stop, self.unread.isChecked(); self.t.clear(); self.b_go.setEnabled(False); self.st.setText("Der Posteingang wird geprüft …"); self.sync()
        from shiboken6 import isValid
        live = lambda f: lambda x: isValid(self) and self.isVisible() and stop is self.stop and f(x)

        def done(r):
            ps, rest = r; self.b_go.setEnabled(True); self.fill(ps); n = sum(len(g["ids"]) for p in ps for g in p["senders"]); self.st.setText(f"{mails(n)} in {len(ps)} Ordnern vorgeschlagen, {rest} bleiben im Posteingang." if ps else f"Keine Vorschläge. Alle {rest} Mails bleiben im Posteingang. Ein neuer Ordner lohnt sich erst ab {S.MIN} Mails.")
        background(self.s, lambda note: S.plan(self.s, aid, note, lambda: stop.is_set() or self.main.engine.stop.is_set(), un), live(done), live(lambda e: (self.b_go.setEnabled(True), self.st.setText(problem(e)))), live(self.st.setText))

    # Baum
    def fill(self, ps):
        self.busy = True; self.t.clear(); [self.add(p["name"], p["senders"]) for p in ps]; self.busy = False; self.count()

    def add(self, name, senders, mode=None):
        have = {k.lower(): v for k, v in S.folders(self.s, self.acc.currentData()).items()}; i = QTreeWidgetItem(self.t); i.setData(0, Qt.UserRole, name); i.setFlags(i.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsAutoTristate); i.setIcon(0, icon("folder")); f = i.font(0); f.setBold(True); i.setFont(0, f); fid = have.get(name.lower()); i.setText(0, name + ("" if fid else "   (neu)")); c = combo(MODES, mode or (S.mode(self.s, fid) if fid else "ask")); c.setAccessibleName(f"Künftige Mails für {name}"); self.t.setItemWidget(i, 2, c)
        for g in sorted(senders, key=lambda g: -len(g["ids"])):
            k = QTreeWidgetItem(i); k.setText(0, g["name"] + (f"  ({g['sender']})" if g["name"] != g["sender"] else "")); k.setText(1, str(len(g["ids"]))); k.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter); k.setFlags(k.flags() | Qt.ItemIsUserCheckable); k.setCheckState(0, Qt.Checked); k.setData(0, Qt.UserRole, g); k.setToolTip(0, "\n".join((self.s.one("SELECT subject FROM messages WHERE id=?", x) or [""])[0] or "(kein Betreff)" for x in g["ids"][:8]))
        return i

    tops = lambda self: [self.t.topLevelItem(k) for k in range(self.t.topLevelItemCount())]

    def picked(self):
        """Angehakte Teile als Plan"""
        out = []
        for i in self.tops():
            gs = [i.child(k).data(0, Qt.UserRole) for k in range(i.childCount()) if i.child(k).checkState(0) == Qt.Checked]; gs and out.append(dict(name=i.data(0, Qt.UserRole), mode=self.t.itemWidget(i, 2).currentData(), senders=gs))
        return out

    def checked(self, *_):
        self.busy or self.count()

    def count(self):
        self.busy = True
        for i in self.tops():
            i.setText(1, str(sum(len(i.child(k).data(0, Qt.UserRole)["ids"]) for k in range(i.childCount())))); i.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
        self.busy = False; self.sync()

    def sync(self):
        i = self.t.currentItem(); n = sum(len(g["ids"]) for p in self.picked() for g in p["senders"]); self.b_name.setEnabled(bool(i) and not i.parent()); self.b_to.setEnabled(bool(i)); self.b_ok.setEnabled(n > 0); self.b_ok.setText(f"{mails(n)} einsortieren" if n else "Einsortieren")

    def rename(self):
        i = self.t.currentItem()
        if i and not i.parent():
            n, ok = QInputDialog.getText(self, "Umbenennen", "Ordnername (Unterordner mit „/“):", text=i.data(0, Qt.UserRole)); ok and self.put(i, n)

    def fill_to(self):
        m, i = self.m_to, self.t.currentItem(); m.clear(); own = (i.parent() or i).data(0, Qt.UserRole)
        for n in sorted({*(x.data(0, Qt.UserRole) for x in self.tops()), *S.folders(self.s, self.acc.currentData())} - {own}, key=str.lower):
            m.addAction(n.replace("&", "&&"), lambda n=n: self.put(self.t.currentItem(), n))
        m.addSeparator(); m.addAction("Neuer Ordner …", lambda: (r := QInputDialog.getText(self, "Neuer Ordner", "Ordnername:"))[1] and self.put(self.t.currentItem(), r[0]))

    def put(self, i, name):
        """Ordner oder einzelnen Absender unter einem anderen Namen einordnen; gleiche Namen werden zusammengelegt"""
        name = S.clean(name); aid = self.acc.currentData()
        if not name or name.lower() in S.reserved(self.s, aid):
            tell(self, "Ordner", "Dieser Name ist nicht möglich."); return
        name = next((k for k in S.folders(self.s, aid) if k.lower() == name.lower()), name); top = i.parent() or i; self.busy = True; gs = [i.data(0, Qt.UserRole)] if i.parent() else [i.child(k).data(0, Qt.UserRole) for k in range(i.childCount())]; mode = self.t.itemWidget(top, 2).currentData() if not i.parent() else None
        if i.parent():
            top.removeChild(i)
        if not i.parent() and top is i or not top.childCount():
            self.t.takeTopLevelItem(self.t.indexOfTopLevelItem(top))
        old = next((x for x in self.tops() if x.data(0, Qt.UserRole).lower() == name.lower()), None)
        if old:
            gs = [old.child(k).data(0, Qt.UserRole) for k in range(old.childCount())] + gs; mode = self.t.itemWidget(old, 2).currentData(); self.t.takeTopLevelItem(self.t.indexOfTopLevelItem(old))
        x = self.add(name, gs, mode); self.t.setCurrentItem(x); self.busy = False; self.count()

    def run(self):
        ps, aid, main, s = self.picked(), self.acc.currentData(), self.main, self.s
        if main.engine.offline and any(p["name"] not in S.folders(s, aid) for p in ps):
            tell(self, "Offline", "Neue Ordner lassen sich nur anlegen, wenn Zugpost online ist."); return
        if any(p["mode"] == "auto" for p in ps):
            s.set("sort_on", True)
        self.setEnabled(False); self.st.setText("Wird einsortiert …")
        from shiboken6 import isValid

        def end(t, bad=False):
            main.mail.build_tree(); main.mail.changed(); main.hints_changed()
            if isValid(self) and self.isVisible():
                self.setEnabled(True); bad and tell(self, "Einsortieren", t, True); self.changed_acc() if bad or self.pending and S.pending(s, aid) else self.accept()
            main.say(t)
        background(s, lambda note: S.apply(s, aid, ps, note), lambda r: end(f"{mails(r[0])} einsortiert" + (f", neue Ordner: {', '.join(r[1])}" if r[1] else "")), lambda e: end("Nicht alles wurde einsortiert. " + problem(e), True))


def reader_bar(main, r):
    """„Passt in Rechnungen“ über der geöffneten Mail"""
    s = main.store; name = r["fname"][len(S.prefix(s, r["aid"])):]; w = QFrame(); w.setObjectName("aibar"); h = QHBoxLayout(w); h.setContentsMargins(16, 5, 12, 5); ic = QLabel(); ic.setPixmap(icon("folder").pixmap(18, 18)); h.addWidget(ic); h.addWidget(label(f"Passt in den Ordner „{name}“", wrap=True), 1)

    def go(auto=False):
        if auto:
            S.remember(s, r["aid"], r["sender"], r["folder_id"], 2); S.set_mode(s, r["folder_id"], "auto"); s.set("sort_on", True)
        main.mail.move([r["msg_id"]], r["folder_id"]); main.hints_changed()
    b = QToolButton(); b.setText("Verschieben"); b.setObjectName("primary"); b.clicked.connect(lambda: go()); b.setPopupMode(QToolButton.MenuButtonPopup); m = QMenu(b); m.addAction(f"Für „{name}“ künftig immer automatisch", lambda: go(True)); b.setMenu(m); h.addWidget(b); n = QToolButton(); n.setText("Hier lassen"); n.clicked.connect(lambda: (S.drop(s, r["msg_id"]), main.hints_changed())); h.addWidget(n); return w


def fill_menu(main, m):
    s = main.store; m.addAction("Postfach sortieren …", lambda: SortDialog(main)); n = len(S.pending(s)); m.addAction(f"Vorschläge für neue Mails ansehen ({n}) …", lambda: SortDialog(main, True)).setEnabled(n > 0); u = len(s.get("sort_last", {}).get("moves", [])); m.addAction(f"Letzte Sortierung rückgängig machen ({mails(u)})" if u else "Letzte Sortierung rückgängig machen", lambda: undo(main)).setEnabled(u > 0); m.addSeparator(); m.addAction("Einstellungen …", lambda: main.settings("Sortieren"))


def undo(main):
    n = S.undo(main.store); main.mail.changed(); main.hints_changed(); main.say(f"{mails(n)} zurück im Posteingang. Angelegte Ordner bleiben bestehen.")


def page(dlg, l):
    s, main = dlg.s, dlg.main; l.addWidget(label("Der Sortier-Assistent legt Mails in passende Ordner. Einmal aufräumen geht über Start > Verschieben > Sortieren. Hier bestimmst du, was mit neuen Mails geschieht.", "dim", True)); f = dlg.form(l); f.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow); dlg.ch(f, "sort_on", "Neue Mails einsortieren", False); f.addRow("", hint("Bekannte Absender ordnet Zugpost selbst zu. Bei unbekannten hilft die KI, wenn sie für das Konto eingeschaltet ist. Sie sieht nur Absender und Betreff.")); dlg.ch(f, "sort_unread", "Auch ungelesene Mails sofort verschieben", False); f.addRow("", hint("Sonst bleiben neue Mails im Posteingang, bis du sie gelesen hast.")); dlg.part(f, "Ordner"); n = 0
    for a in s.all("SELECT * FROM accounts WHERE kind='imap' ORDER BY position,id"):
        for k, i in S.folders(s, a["id"]).items():
            if n < 80 and (str(i) in s.get("sort_modes", {}) or s.one("SELECT 1 FROM sortmap WHERE folder_id=?", i)):
                c = combo(MODES, S.mode(s, i)); c.currentIndexChanged.connect(lambda _, c=c, i=i: S.set_mode(s, i, c.currentData())); f.addRow(f"{k}  ({a['name']})", c); n += 1
    n or f.addRow(hint("Noch keine Ordner. Sie erscheinen hier, sobald du sortiert oder Mails von Hand verschoben hast.")); dlg.part(f, "Gelernte Absender"); w = QListWidget(); w.setMaximumHeight(150); w.setAccessibleName("Gelernte Absender")
    for r in s.all("SELECT s.account_id,s.sender,f.name FROM sortmap s JOIN folders f ON f.id=s.folder_id ORDER BY s.sender LIMIT 2000"):
        i = QListWidgetItem(f"{r['sender']}  →  {r['name']}"); i.setData(Qt.UserRole, (r["account_id"], r["sender"])); w.addItem(i)
    f.addRow(w); b = QPushButton("Markierten Absender vergessen"); b.setMaximumWidth(260); f.addRow("", b)

    def forget():
        if w.currentRow() >= 0:
            a, x = w.takeItem(w.currentRow()).data(Qt.UserRole); s.run("DELETE FROM sortmap WHERE account_id=? AND sender=?", a, x)
    b.clicked.connect(forget)
