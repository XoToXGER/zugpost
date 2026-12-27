"""Oberfläche des KI-Assistenten: Leiste über der Mail, Liste der Vorschläge, Einstellungen."""
import json, threading, time
from datetime import date
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QCheckBox, QDoubleSpinBox, QFormLayout, QFrame, QHBoxLayout, QInputDialog, QLineEdit, QListWidget, QListWidgetItem, QMenu, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget
from . import ki, mailutil as mu, net, ollama
from .ui_common import *

COLOR = {1: ("#b8412f", "#f08a72"), 0: ("#9a6a12", "#e0b050"), -1: ("#66747b", "#9aa6ac")}
color = lambda p: COLOR.get(p, COLOR[0])[is_dark()]
when = lambda d: ("heute" if d == date.today().isoformat() else f"{DAYS[date.fromisoformat(d).weekday()][:2]}, {date.fromisoformat(d):%d.%m.}") if d else ""


def pill(p):
    l = label(ki.NAME.get(p, "Mittel")); c = QColor(color(p)); l.setStyleSheet(f"color:{c.name()};background:rgba({c.red()},{c.green()},{c.blue()},38);border-radius:4px;padding:1px 7px;font-weight:600"); l.setAccessibleName("Wichtigkeit " + ki.NAME.get(p, "Mittel")); return l


def actions(main, h, parent):
    """Schaltflächen zu einem Vorschlag"""
    def b(t, f, tip=""):
        x = QToolButton(parent); x.setText(t); x.setToolTip(tip); x.clicked.connect(lambda *_: f()); return x
    i, ev = h["id"], h["kind"] == "event"
    if h["status"] == "done" and ev:
        return [b("Im Kalender zeigen", lambda: main.ai_show(i))]
    if h["status"] == "done":
        return [b("Aufgabe öffnen", lambda: main.ai_open(i)), b("Rückgängig", lambda: main.ai_undo(i), "Die angelegte Aufgabe wieder löschen")]
    a = b("Termin eintragen …", lambda: main.ai_event(i), "Öffnet den Termin zum Prüfen, bevor er im Kalender steht") if ev else b("Aufgabe anlegen", lambda: main.ai_accept(i)); a.setObjectName("primary"); d = b("Verwerfen", lambda: main.ai_drop(i)); d.setPopupMode(QToolButton.MenuButtonPopup); m = QMenu(d); m.addAction("Von diesem Absender nie vorschlagen", lambda: main.ai_drop(i, True)); d.setMenu(m)
    return [a, b("Als Aufgabe …", lambda: main.ai_edit(i), "Stattdessen eine Aufgabe anlegen") if ev else b("Bearbeiten …", lambda: main.ai_edit(i)), *([] if ev else [b("Als Termin …", lambda: main.ai_event(i), "Stattdessen einen Termin eintragen")]), d]


def term(h):
    """Zeitangabe zu einem Vorschlag"""
    return "Termin " + ki.when(h) + (f", {h['place']}" if h["place"] else "") if h["kind"] == "event" else f"Fällig {when(h['due'])}" if h["due"] else "Ohne Frist"


def reader_bar(main, h):
    w = QFrame(); w.setObjectName("aibar"); v = QVBoxLayout(w); v.setContentsMargins(16, 7, 12, 8); v.setSpacing(3); top = QHBoxLayout(); v.addLayout(top); ic = QLabel(); ic.setPixmap(icon("calendar" if h["kind"] == "event" else "ai", color(h["prio"])).pixmap(18, 18)); top.addWidget(ic)
    t = label((("Termin eingetragen: " if h["kind"] == "event" else "Aufgabe angelegt: ") if h["status"] == "done" else "") + h["title"], wrap=True); f = t.font(); f.setBold(True); t.setFont(f); top.addWidget(t, 1); top.addWidget(pill(h["prio"]), 0, Qt.AlignTop)
    s = " · ".join(x for x in (term(h), h["why"]) if x); v.addWidget(label(s, "dim", True)); r = QHBoxLayout(); v.addLayout(r); [r.addWidget(b) for b in actions(main, h, w)]; r.addStretch(); return w


class Panel(QFrame):
    """Offene Vorschläge oberhalb der Aufgabenliste"""
    def __init__(self, main):
        super().__init__(); self.main, self.s, self.sig = main, main.store, None; self.setObjectName("aibar"); v = QVBoxLayout(self); v.setContentsMargins(14, 8, 14, 8); v.setSpacing(6); h = QHBoxLayout(); v.addLayout(h); self.ic = QLabel(); h.addWidget(self.ic); self.head = label("", "h1"); h.addWidget(self.head); h.addStretch()
        self.all = QToolButton(); self.all.setText("Alle verwerfen"); self.all.clicked.connect(self.clear_all); h.addWidget(self.all); self.sc = QScrollArea(); self.sc.setWidgetResizable(True); self.sc.setFrameShape(QScrollArea.NoFrame); v.addWidget(self.sc); self.hide()

    def refresh(self):
        rs = ki.pending(self.s); sig = ([tuple(r) for r in rs], is_dark())
        if sig == self.sig:
            return
        self.sig = sig; self.setVisible(bool(rs)); self.head.setText(f"Vorschläge der KI ({len(rs)})"); self.ic.setPixmap(icon("ai").pixmap(20, 20)); w = QWidget(); w.setObjectName("ailist"); l = QVBoxLayout(w); l.setContentsMargins(0, 0, 6, 0); l.setSpacing(0)
        for r in rs[:60]:
            q = QFrame(); q.setObjectName("airow"); h = QHBoxLayout(q); h.setContentsMargins(0, 7, 0, 7); p = pill(r["prio"]); p.setAlignment(Qt.AlignCenter); p.setFixedWidth(p.fontMetrics().horizontalAdvance("Niedrig") + 26); h.addWidget(p, 0, Qt.AlignTop); c = QVBoxLayout(); c.setSpacing(1); h.addLayout(c, 1); t = label(r["title"], wrap=True); f = t.font(); f.setBold(True); t.setFont(f); c.addWidget(t)
            c.addWidget(label(" · ".join(x for x in (r["sender_name"] or r["sender"], term(r), r["why"]) if x), "dim", True)); o = button("mail", "Mail dazu öffnen", lambda i=r["msg_id"]: self.main.show_message(i)); h.addWidget(o, 0, Qt.AlignTop); [h.addWidget(b, 0, Qt.AlignTop) for b in actions(self.main, r, q)]; l.addWidget(q)
        l.addStretch(); self.sc.setWidget(w); self.fit()

    def fit(self):
        """So hoch wie der Inhalt, höchstens etwa sechs Einträge"""
        w = self.sc.widget()
        if w:
            self.sc.setFixedHeight(min(320, w.layout().totalHeightForWidth(max(300, self.width() - 34)) + 4))

    def resizeEvent(self, e):
        super().resizeEvent(e); self.fit()

    def clear_all(self):
        if ask(self, "Vorschläge", "Alle offenen Vorschläge verwerfen? Die Mails bleiben unverändert.", "Verwerfen", danger=True):
            [ki.drop(self.s, r["id"]) for r in ki.pending(self.s)]; self.main.hints_changed()


class ScanBar(QFrame):
    """Kopf der Ansicht „KI-Vorschläge“: vorhandene Mails auf Knopfdruck prüfen"""
    def __init__(self, main):
        super().__init__(); self.main, self.s, self.stop, self.last = main, main.store, None, ""; self.setObjectName("aibar"); v = QVBoxLayout(self); v.setContentsMargins(14, 8, 14, 8); v.setSpacing(6); self.t = hint(); self.t.setObjectName(""); v.addWidget(self.t); self.bar = QProgressBar(); self.bar.setAccessibleName("Fortschritt der Prüfung"); self.bar.setMaximumHeight(16); self.bar.hide(); v.addWidget(self.bar); h = QHBoxLayout(); v.addLayout(h)
        self.b = QPushButton("Mails jetzt prüfen"); self.b.setObjectName("primary"); self.b.clicked.connect(self.click); h.addWidget(self.b); self.days = combo([(3, "der letzten 3 Tage"), (7, "der letzten 7 Tage"), (30, "der letzten 30 Tage"), (90, "der letzten 90 Tage")], self.s.get("ai_days", 7)); self.days.setAccessibleName("Zeitraum"); self.days.currentIndexChanged.connect(lambda: self.s.set("ai_days", self.days.currentData())); h.addWidget(self.days); h.addStretch(); self.hide()

    def ready(self):
        return self.s.get("ai_on", False) and bool(self.s.get("ai_accounts", []))

    def sync(self):
        if self.stop:
            return
        n = len(ki.pending(self.s)); ok = self.ready(); self.b.setText("Mails jetzt prüfen" if ok else "KI-Assistent einrichten …"); self.days.setVisible(ok)
        self.t.setText(self.last or ("Der KI-Assistent ist ausgeschaltet." if not self.s.get("ai_on", False) else "Für den KI-Assistenten ist noch kein Konto angehakt.") if not ok else self.last or ((f"{n} Vorschläge" if n != 1 else "1 Vorschlag") + ". Wähle eine Mail aus, dann steht der Vorschlag darüber." if n else "Keine offenen Vorschläge. Neue Mails prüft Zugpost von selbst, ältere mit dem Knopf. Gesucht werden Aufgaben und Termine für dich."))

    def click(self):
        if self.stop:
            self.stop.set(); self.b.setEnabled(False); return
        if not self.ready():
            self.main.settings("KI-Assistent"); self.last = ""; self.sync(); return
        if self.main.engine.offline:
            self.last = "Offline: Die KI ist nicht erreichbar."; self.sync(); return
        self.stop = threading.Event(); stop, days = self.stop, self.days.currentData(); self.b.setText("Abbrechen"); self.days.setEnabled(False); self.bar.setRange(0, 0); self.bar.show(); self.t.setText("Mails werden durchgesehen …"); halt = lambda: stop.is_set() or self.main.engine.stop.is_set()
        background(self.s, lambda note: ki.scan(self.s, days, halt, note), self.done, self.fail, self.step)

    def step(self, p):
        n, m, k = p
        if self.stop and m:
            self.bar.setRange(0, m); self.bar.setValue(n); self.t.setText(f"Die KI prüft Mail {min(n + 1, m)} von {m}. Bisher {k} Vorschläge." if k != 1 else f"Die KI prüft Mail {min(n + 1, m)} von {m}. Bisher 1 Vorschlag.")

    def end(self, t):
        self.stop = None; self.last = t; self.bar.hide(); self.b.setEnabled(True); self.days.setEnabled(True); self.sync(); self.main.hints_changed()

    def done(self, r):
        m = lambda n: f"{n} Mail" + "s" * (n != 1); why = "; ".join(f"{n}× {k.rstrip('.')}" for k, n in sorted(r["why"].items(), key=lambda x: -x[1])[:3]); t = "In diesem Zeitraum gibt es keine ungeprüften Mails." if not r["seen"] else (f"{r['found']} Vorschläge" if r["found"] != 1 else "1 Vorschlag") + f" gefunden. {m(r['seen'])} durchgesehen, {r['asked']} davon von der KI."
        self.end(("Abgebrochen. " if self.stop and self.stop.is_set() else "") + t + (f" Nicht an die KI gegeben: {why}." if why else "") + (f" Noch {m(r['left'])} übrig, klicke dafür noch einmal." if r["left"] else "")); r["found"] and self.main.mail.first()

    def fail(self, e):
        self.end(str(e) if isinstance(e, (ki.Pause, ki.Later)) else f"Fehlgeschlagen: {e}")


CLAUDE = "Übertragen werden an Anthropic: Absendername, Betreff, Datum, der Text der Mail, ein kurzes Stück der zitierten Nachricht, die Namen der Anhänge, dein Name und die Titel offener Aufgaben aus derselben Unterhaltung. Nie übertragen werden die Anhänge selbst und verschlüsselte Mails."
LOCAL = "Deine Mails verlassen dein eigenes Netz nicht. Zugpost richtet die KI auf Wunsch auf diesem PC ein, oder du trägst ein vorhandenes Ollama ein. Am besten geht es mit einer guten Grafikkarte. Kleine Modelle liegen öfter daneben."


def hint(t=""):
    l = label(t, "dim", True); p = l.sizePolicy(); p.setHorizontalPolicy(QSizePolicy.Expanding); l.setSizePolicy(p); return l


def page(dlg, l):
    s, main = dlg.s, dlg.main; e = main.engine; l.addWidget(label("Der KI-Assistent prüft neue Mails, in denen du persönlich angesprochen bist, schätzt die Wichtigkeit ein und schlägt Aufgaben und Termine vor. Ältere Mails prüfst du in der Ansicht „KI-Vorschläge“ auf Knopfdruck. Newsletter und Werbung sortiert Zugpost vorher ohne KI aus.", "dim", True)); f = dlg.form(l); f.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
    on = QCheckBox("KI-Assistent einschalten"); on.setChecked(s.get("ai_on", False)); f.addRow("", on)
    acc = QListWidget(); acc.setAccessibleName("Konten für den KI-Assistenten"); have = s.get("ai_accounts", []); rs = s.all("SELECT * FROM accounts WHERE kind='imap' ORDER BY position,id")
    for a in rs:
        i = QListWidgetItem(a["name"] + (f"  ({a['email']})" if a["email"] != a["name"] else "")); i.setData(Qt.UserRole, a["id"]); i.setCheckState(Qt.Checked if a["id"] in have else Qt.Unchecked); acc.addItem(i)
    acc.setMaximumHeight(28 * max(1, min(5, len(rs))) + 10); f.addRow("Diese Konten prüfen", acc); f.addRow("", hint("Nur angehakte Konten werden geprüft. Bei Firmenmails muss deine Firma zugestimmt haben."))
    mode = combo([(False, "Nur vorschlagen, ich bestätige"), (True, "Aufgaben automatisch anlegen")], s.get("ai_auto", False)); mode.currentIndexChanged.connect(lambda: s.set("ai_auto", mode.currentData())); f.addRow("Arbeitsweise", mode); f.addRow("", hint("Termine und Mails, bei denen du nur in Kopie stehst, bleiben immer Vorschläge."))
    dlg.part(f, "Welche KI?"); kind = combo([("claude", "Claude (über das Internet)"), ("local", "Lokale KI (auf deinem Rechner oder im eigenen Netz)")], s.get("ai_kind", "claude")); f.addRow("KI", kind); info = hint(); f.addRow("", info); st = hint(); st.setObjectName("")

    def say(t, good=None):
        st.setText(t); st.setStyleSheet("" if good is None else f"color:{('#8fd19e' if is_dark() else '#2f6b3a') if good else color(1)}")
    # Claude
    cw = QWidget(); cf = QFormLayout(cw); cf.setContentsMargins(0, 0, 0, 0); cf.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow); key = QLineEdit(); key.setEchoMode(QLineEdit.Password); key.setAccessibleName("API-Schlüssel"); kr = QHBoxLayout(); kr.addWidget(key, 1); rm = QPushButton("Entfernen"); kr.addWidget(rm); cf.addRow("API-Schlüssel", kr)
    ln = QPushButton("Schlüssel anlegen (platform.claude.com)"); ln.setMaximumWidth(320); ln.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://platform.claude.com/settings/keys"))); cf.addRow("", ln); cf.addRow("", hint("Der Zugang wird getrennt vom Claude-Abo abgerechnet und braucht eigenes Guthaben. Der Schlüssel liegt im Schlüsselspeicher deines Systems, nicht in der Sicherung."))
    mo = combo(ki.MODELS, s.get("ai_model", ki.MODELS[0][0])); mo.currentIndexChanged.connect(lambda: s.set("ai_model", mo.currentData())); cf.addRow("Modell", mo); lim = QDoubleSpinBox(); lim.setRange(0, 500); lim.setDecimals(2); lim.setSuffix(" USD"); lim.setSpecialValueText("Keine Grenze"); lim.setValue(s.get("ai_limit", 2)); lim.valueChanged.connect(lambda v: s.set("ai_limit", round(v, 2))); cf.addRow("Höchstens im Monat", lim); us = label("", "dim"); cf.addRow("Dieser Monat", us)
    ws = QLineEdit(s.get("ai_workspace", ""), placeholderText="nur, wenn Claude danach fragt"); ws.editingFinished.connect(lambda: s.set("ai_workspace", ws.text().strip())); cf.addRow("Workspace-ID", ws)
    # Lokal
    lw = QWidget(); lf = QFormLayout(lw); lf.setContentsMargins(0, 0, 0, 0); lf.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow); url = QLineEdit(s.get("ai_url", ""), placeholderText="http://127.0.0.1:11434"); url.editingFinished.connect(lambda: other()); own = label(""); lf.addRow("Auf diesem PC", own); tempo = label("", "dim"); lf.addRow("", tempo); oh_ = QHBoxLayout(); mk = QPushButton("KI auf diesem PC einrichten …"); mk.setObjectName("primary"); oh_.addWidget(mk); upd = QPushButton("Aktualisieren"); oh_.addWidget(upd); dl = QPushButton("Entfernen …"); oh_.addWidget(dl); oh_.addStretch(); lf.addRow("", oh_); lf.addRow("Andere Adresse", url); lm = QComboBox(); s.get("ai_local") and lm.addItem(s.get("ai_local"), s.get("ai_local")); lm.currentIndexChanged.connect(lambda: lm.currentData() and s.set("ai_local", lm.currentData())); lr = QHBoxLayout(); lr.addWidget(lm, 1); find = QPushButton("Modelle suchen"); lr.addWidget(find); lf.addRow("Modell", lr)
    f.addRow(cw); f.addRow(lw); test = QPushButton("Speichern und testen"); test.setMaximumWidth(220); f.addRow("", test); f.addRow("", st)

    def state():
        k = bool(net.secret_get("ai-key")); key.setPlaceholderText("Gespeichert, hier nur zum Ändern eintragen" if k else "sk-ant-…"); rm.setEnabled(k); u = ki.usage(s); us.setText(f"{u['n']} Anfragen, etwa {u['usd']:.2f} USD (geschätzt)".replace(".", ",", 1) if u["n"] else "Noch nichts geprüft")

    def local():
        o = s.get("ai_own", False); sp = s.get("ai_speed", {}); fast = f" Zuletzt etwa {sp['tempo']:.0f} Wortteile je Sekunde" + ({True: ", auf der Grafikkarte", False: ", auf dem Prozessor"}.get(sp["gpu"] > .5 if sp.get("gpu") is not None else None, "")) + "." if sp.get("tempo") and sp.get("modell") == s.get("ai_local") else ""; tempo.setText(fast.strip()); tempo.setVisible(bool(fast)); own.setText(f"Eingerichtet mit {s.get('ai_local', '') or 'keinem Modell'}. " + ("Eine neuere Fassung von Ollama steht bereit." if ollama.fresh(s) else "Startet bei Bedarf.") if o else "Noch nicht eingerichtet."); upd.setVisible(bool(o and s.get("ai_local"))); mk.setText("Anderes Modell laden …" if o else "KI auf diesem PC einrichten …"); mk.setObjectName("" if o else "primary"); mk.style().unpolish(mk); mk.style().polish(mk); dl.setVisible(o or ollama.home(s).exists()); url.setText(s.get("ai_url", "")); m = s.get("ai_local", "")
        if m and lm.findData(m) < 0:
            lm.addItem(m, m)
        m and pick(lm, m)

    def setup(model=None):
        from .ui_local import SetupDialog
        SetupDialog(dlg, s, model=model, done=lambda: (pick(kind, "local"), local(), e.ai_reset(), say("Die KI auf diesem PC ist bereit." + ("" if on.isChecked() else " Schalte oben noch den KI-Assistenten ein und hake deine Konten an."), True)))

    def drop():
        if ask(dlg, "KI entfernen", "Das Programm und die geladenen Modelle werden von diesem PC gelöscht. Deine Mails, Aufgaben und Einstellungen bleiben.", "Entfernen", danger=True):
            dl.setEnabled(False); say("Wird entfernt …"); guarded(dlg, lambda _: ollama.remove(s), lambda _: (dl.setEnabled(True), lm.clear(), local(), e.ai_reset(), say("Die KI ist entfernt.")), lambda x: (dl.setEnabled(True), say(f"Fehlgeschlagen: {x}", False)))

    def other():
        t = url.text().strip(); s.set("ai_url", t)
        if t and s.get("ai_own", False):
            s.set("ai_own", False); local()

    def show():
        c = kind.currentData() == "claude"; cw.setVisible(c); lw.setVisible(not c); info.setText(CLAUDE if c else LOCAL)

    def save_key():
        t = key.text().strip()
        if t:
            ok = net.secret_set("ai-key", t); key.clear(); state(); ok or tell(dlg, "API-Schlüssel", "Der Schlüssel konnte nicht dauerhaft gespeichert werden und gilt nur, bis du Zugpost beendest.")

    def check():
        save_key(); other(); say("Wird getestet …"); test.setEnabled(False)

        def good(r):
            e.ai_reset(); state(); local(); test.setEnabled(True); say(f"Funktioniert. Die Testmail ergab: „{r['title']}“, Wichtigkeit {ki.NAME[r['prio']].lower()}." if r["task"] else "Die Verbindung steht, aber das Modell hat die Bitte in der Testmail nicht erkannt. Nimm besser ein größeres Modell.", r["task"])

        def bad(x):
            test.setEnabled(True); say(str(x) if isinstance(x, (ki.Pause, ki.Later)) else "Die KI hat keine brauchbare Antwort geliefert.", False)
        
        def probe(_):
            r = ki.probe(s)
            if s.get("ai_kind") == "local" and s.get("ai_speed"):
                s.set("ai_speed", {**s.get("ai_speed"), "gpu": ollama.share(ki.base(s), s.get("ai_local", ""))})
            return r
        guarded(dlg, probe, good, bad)

    def search():
        other(); say("Suche …")

        def good(ms):
            cur = s.get("ai_local", ""); lm.clear(); [lm.addItem(m, m) for m in ms]; pick(lm, cur); say(f"{len(ms)} Modell(e) gefunden." if ms else "Ollama läuft, hat aber noch kein Modell. Installiere eines, zum Beispiel über ollama.com/library.", bool(ms))
        guarded(dlg, lambda _: ki.models(s), good, lambda x: say(str(x), False))

    def switch(v):
        if v and not (acc.count() and any(acc.item(k).checkState() == Qt.Checked for k in range(acc.count()))):
            say("Hake noch mindestens ein Konto an, sonst wird nichts geprüft.", False)
        s.set("ai_since", int(time.time())) if v else None; s.set("ai_on", v); e.ai_reset(); dlg.live(); main.hints_changed()

    def picked(_):
        s.set("ai_accounts", [acc.item(k).data(Qt.UserRole) for k in range(acc.count()) if acc.item(k).checkState() == Qt.Checked]); st.text().startswith("Hake") and say("")
    on.toggled.connect(switch); acc.itemChanged.connect(picked); kind.currentIndexChanged.connect(lambda: (s.set("ai_kind", kind.currentData()), am.setChecked(ki.auto_mails(s)), show(), say(""), e.ai_reset())); test.clicked.connect(check); find.clicked.connect(search); key.editingFinished.connect(lambda: None); rm.clicked.connect(lambda: (net.secret_del("ai-key"), state(), say("Der Schlüssel ist entfernt.")))
    dlg.part(f, "Feinheiten"); dlg.tx(f, "ai_names", "Weitere Namen", ph="Spitznamen, mit Komma getrennt"); f.addRow("", hint("Vor- und Nachname aus deinen Konten kennt Zugpost schon.")); dlg.ch(f, "ai_skip_private", "Als privat oder vertraulich gekennzeichnete Mails nie prüfen", True); am = QCheckBox("Auch automatische Mails prüfen, die nach Termin, Buchung oder Rechnung klingen"); am.setChecked(ki.auto_mails(s)); am.clicked.connect(lambda on: s.set("ai_auto_mails", on)); f.addRow("", am); f.addRow("", hint("Newsletter und Werbung bleiben außen vor. Mit der lokalen KI ist das von Anfang an eingeschaltet. Mit Claude kostet jede geprüfte Mail etwas Guthaben.")); dlg.ch(f, "ai_known", "Nur Absender prüfen, denen du schon geschrieben hast", False); f.addRow("", hint("So hat jeder den Hinweis in deiner Signatur gesehen, bevor die KI eine Mail von ihm prüft. Gilt für Aufgabenvorschläge, nicht fürs Sortieren.")); dlg.ch(f, "ai_notify", "Bei neuen Vorschlägen benachrichtigen", False)
    nev = QListWidget(); nev.setMaximumHeight(80); nev.addItems(s.get("ai_never", [])); f.addRow("Nie vorschlagen von", nev); nr = QPushButton("Markierten Absender entfernen"); nr.setMaximumWidth(260); nr.clicked.connect(lambda: nev.currentRow() >= 0 and (nev.takeItem(nev.currentRow()), s.set("ai_never", [nev.item(k).text() for k in range(nev.count())]))); f.addRow("", nr); dlg.ch(f, "ai_sign", "Hinweis auf die KI automatisch unter meine Mails setzen", True); nt = QPlainTextEdit(s.get("ai_notice", "") or ki.NOTICE); nt.setMaximumHeight(84); nt.setTabChangesFocus(True); nt.setAccessibleName("Hinweis auf die KI"); f.addRow("Text", nt); nh = hint(""); f.addRow("", nh)

    def text():
        t = nt.toPlainText().strip(); good = not t or bool(ki.WISH.search(t)); nh.setText("Gilt für die oben angehakten Konten. Steht so ein Satz schon in der Signatur, kommt er nicht doppelt." if good else "Der Text muss „keine KI gewünscht“ enthalten, sonst wissen Empfänger nicht, was sie schreiben sollen. Bis dahin gilt der letzte Text.")
        if good:
            s.set("ai_notice", "" if t == ki.NOTICE else t)
    nt.textChanged.connect(text); text(); out = QListWidget(); out.setMaximumHeight(80); out.setAccessibleName("Absender, die keine KI wünschen"); out.addItems(s.get("ai_optout", [])); f.addRow("Wünschen keine KI", out); f.addRow("", hint("Schreibt jemand „keine KI gewünscht“, landet er von selbst hier. Seine Mails gehen dann nie an die KI, auch nicht beim Sortieren.")); oa = QPushButton("Absender eintragen …"); od = QPushButton("Markierten Absender freigeben"); oh = QHBoxLayout(); oh.addWidget(oa); oh.addWidget(od); oh.addStretch(); f.addRow("", oh); keep = lambda: s.set("ai_optout", sorted({out.item(k).text() for k in range(out.count())}))

    def add():
        t, ok = QInputDialog.getText(dlg, "Keine KI", "E-Mail-Adresse:"); t = t.strip().lower()
        if ok and mu.valid_address(t) and t not in s.get("ai_optout", []):
            out.addItem(t); keep()
    oa.clicked.connect(add); od.clicked.connect(lambda: out.currentRow() >= 0 and (out.takeItem(out.currentRow()), keep())); mk.clicked.connect(lambda: setup()); upd.clicked.connect(lambda: setup(s.get("ai_local"))); dl.clicked.connect(drop); local(); show(); state(); e.ai_state and say(e.ai_state, False)


def guarded(w, fn, ok, bad):
    """background(), dessen Antwort verfällt, wenn das Fenster inzwischen geschlossen ist"""
    from shiboken6 import isValid
    background(w.s, fn, lambda r: isValid(w) and w.isVisible() and ok(r), lambda x: isValid(w) and w.isVisible() and bad(x))
