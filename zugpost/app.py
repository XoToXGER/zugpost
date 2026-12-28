import argparse, json, os, re, shutil, signal, sys, threading, time, traceback
from datetime import datetime, timedelta
from PySide6.QtCore import QEvent, QLockFile, QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QListWidget, QListWidgetItem, QMainWindow, QMenu, QPushButton, QStackedWidget, QSizePolicy, QSystemTrayIcon, QToolButton, QVBoxLayout, QWidget
from . import APP, VERSION, extras, gcal, ical, ki, mailutil as mu, net, ollama, plat, rules, sorter, ui_extra as X, ui_ribbon as R, update
from .store import Store, restore_backup
from .ui_cal import CalendarPage
from .ui_common import *
from .ui_compose import Compose, reply_window, split_images
from .ui_mail import MailPage
from .ui_misc import NotesPage, PeoplePage, TasksPage
from .ui_settings import RuleDialog, Settings


class Engine(QObject):
    """Abgleich, Postausgang, Erinnerungen und Internetkalender."""
    changed = Signal(); progress = Signal(str); arrived = Signal(list); failed = Signal(str, str); reminder = Signal(list); calendars = Signal(bool); woke = Signal(int); hinted = Signal(list); open_mails = staticmethod(lambda: ())

    def __init__(self, store):
        super().__init__(); self.s, self.run, self.again, self.stop, self.threads, self.sending = store, {}, set(), threading.Event(), [], False; self.offline = store.get("offline", False); self.ai_run, self.ai_after, self.ai_state = False, 0, ""
        self.t_sync = QTimer(self); self.t_sync.timeout.connect(self.sync); self.t_out = QTimer(self, interval=1000); self.t_out.timeout.connect(self.outbox); self.t_min = QTimer(self, interval=20000); self.t_min.timeout.connect(self.minute); self.t_push = QTimer(self, singleShot=True, interval=4000); self.t_push.timeout.connect(lambda: self.sync(False)); self.next_ics = 0; self.t_goog = QTimer(self, interval=120000); self.t_goog.timeout.connect(self.google); self.t_gsoon = QTimer(self, singleShot=True, interval=1500); self.t_gsoon.timeout.connect(self.google); self.grun, self.gagain, self.gstop = set(), False, threading.Event(); self.state, self.force, self.next_feeds = {}, False, 0; self.idlers, self.quick, self.saving = {}, set(), False; self.t_wake = QTimer(self, singleShot=True, interval=700); self.t_wake.timeout.connect(self.sync_quick); self.woke.connect(self.wake)
        for r in store.all("SELECT id FROM outbox WHERE status='sendet'"):
            store.update("outbox", r[0], status="Fehler", error="Zugpost wurde beim Senden beendet. Bitte im Ordner „Gesendet“ prüfen, ob die Nachricht schon angekommen ist.")

    def start(self):
        self.interval(); self.t_out.start(); self.t_min.start(); QTimer.singleShot(400, self.sync); QTimer.singleShot(1500, self.minute); self.t_goog.start(); QTimer.singleShot(300, self.google)

    def interval(self):
        n = self.s.get("interval", 5); self.t_sync.start(n * 60000) if n else self.t_sync.stop()

    def bg(self, *a):
        self.threads = [t for t in self.threads if t.is_alive()] + [background(self.s, *a)]

    def push_soon(self):
        if not self.offline and self.s.one("SELECT 1 FROM ops"):
            self.t_push.start()

    # Neue Mails sofort
    def idle(self):
        """Dauerverbindungen passend zu Konten und Einstellungen starten oder beenden."""
        on = self.s.get("idle", True) and not self.offline and not self.stop.is_set(); want = {a["id"]: dict(a, inbox=f["path"]) for a in self.s.all("SELECT * FROM accounts WHERE kind='imap' AND proto!='pop3' AND enabled=1") if (f := self.s.folder_by_role(a["id"], "inbox"))} if on else {}
        for i, d in list(self.idlers.items()):
            if want.get(i) != d.acc:
                d.end(); del self.idlers[i]
        for i, a in want.items():
            if i not in self.idlers:
                d = self.idlers[i] = net.Idler(a, lambda i=i: self.woke.emit(i)); d.start()

    def wake(self, i):
        self.quick.add(i); self.t_wake.isActive() or self.t_wake.start()

    def sync_quick(self):
        q, self.quick = self.quick, set(); q and self.sync(False, q)

    def cancel(self):
        """Laufende Abgleiche abbrechen; schon Übertragenes bleibt."""
        [e.set() for e in self.run.values()]; self.again.clear(); self.gagain = False; self.t_push.stop(); self.gstop.set(); self.gstop = threading.Event(); self.progress.emit("Senden und Empfangen abgebrochen")

    def sync(self, send=True, quick=None):
        """quick: nur die Posteingänge dieser Konten"""
        if self.offline or self.stop.is_set():
            return
        self.force = self.force or send is not False
        for a in self.s.all("SELECT * FROM accounts WHERE kind='imap' AND enabled=1"):
            i = a["id"]
            if quick is not None and i not in quick:
                continue
            if i in self.run:
                self.quick.add(i) if quick is not None else self.again.add(i); continue
            ev = self.run[i] = threading.Event()

            def work(note, a=a, ev=ev):
                new = net.Syncer(self.s, a, note, lambda f: note(None), ev).run(quick is not None)
                keep = rules.apply(self.s, new); extras.autoreply(self.s, keep)
                try:
                    ki.queue(self.s, keep + ki.scans(self.s, a["id"])); sorter.incoming(self.s, keep)
                except Exception:  # die KI darf den Abgleich nie stören
                    traceback.print_exc()
                return keep

            def note(x):
                self.progress.emit(x) if x else self.changed.emit()

            def done(new, i=i, a=a):
                self.finish(i); self.state[a["name"]] = f"Zuletzt abgeglichen um {datetime.now():%H:%M}" + (f", {len(new)} neu" if new else ""); self.changed.emit(); self.progress.emit(f"Aktualisiert um {datetime.now():%H:%M}"); self.idle()
                if new:
                    self.arrived.emit(new); self.ai(); self.sort_ready()
                self.push_soon()

            def fail(e, i=i, a=a):
                self.finish(i); self.state[a["name"]] = net.friendly(e); self.changed.emit(); self.failed.emit(a["name"], net.friendly(e))
            self.bg(work, done, fail, note)

    def google_soon(self):
        if not self.offline and self.s.get("google_accounts") and gcal.pending(self.s):
            self.t_gsoon.start()

    def google_stop(self):
        self.gstop.set(); [t.join(45) for t in self.threads if getattr(t, "google", False)]; self.gstop = threading.Event(); self.grun.clear()

    def google(self):
        if self.offline or self.stop.is_set():
            return
        for a in self.s.get("google_accounts", []):
            if a in self.grun:
                self.gagain = True; continue
            self.grun.add(a); ev = self.gstop

            def done(y, a=a):
                self.grun.discard(a); self.s.set("google_error", "; ".join(y.errors)[:500]); self.calendars.emit(y.changed)
                if self.gagain:
                    self.gagain = False; self.t_gsoon.start()

            def fail(e, a=a):
                self.grun.discard(a); auth = isinstance(e, gcal.GAuthError); new = self.s.get("google_error", "") != "auth"; self.s.set("google_error", "auth" if auth else net.friendly(e)); self.calendars.emit(True)
                if auth and new:
                    self.failed.emit("Google-Kalender", str(e))
            self.bg(lambda _, a=a: gcal.Sync(self.s, a, ev).run(), done, fail); self.threads[-1].google = True

    def finish(self, i):
        self.run.pop(i, None)
        if i in self.again:
            self.again.discard(i); self.t_push.start()
        elif i in self.quick:
            self.t_wake.start()

    def remove_account(self, i):
        [self.remove_account(r[0]) for r in self.s.all("SELECT id FROM accounts WHERE owner=?", i)]  # darüber geöffnete Postfächer
        if i in self.idlers:
            self.idlers.pop(i).end()
        if i in self.run:
            self.run[i].set()
            for t in self.threads:
                t.join(45)
        self.s.run("DELETE FROM outbox WHERE account_id=?", i); self.s.run("DELETE FROM ops WHERE account_id=?", i)
        for r in self.s.all("SELECT m.id FROM messages m JOIN folders f ON f.id=m.folder_id WHERE f.account_id=?", i):
            self.s.drop_message(r[0])
        self.s.run("DELETE FROM folders WHERE account_id=?", i); self.s.run("DELETE FROM accounts WHERE id=?", i); self.s.run("DELETE FROM pop WHERE account_id=?", i); self.s.run("DELETE FROM settings WHERE key=?", f"pop-{i}"); net.secret_del(f"pw-{i}"); net.secret_del(f"oauth-{i}")

    def outbox(self):
        if self.offline or self.sending or self.stop.is_set() or not (self.force or self.s.get("send_now", True)):
            return
        o = self.s.one("SELECT * FROM outbox WHERE status='wartet' AND send_at<=? ORDER BY send_at,id", int(time.time()))
        if not o:
            self.force = False; return
        a = self.s.one("SELECT * FROM accounts WHERE id=?", o["account_id"])
        if not a:
            self.s.update("outbox", o["id"], status="Fehler", error="Das Konto gibt es nicht mehr."); return
        self.sending = True; self.s.update("outbox", o["id"], status="sendet")

        def done(ref):
            self.sending = False
            if a["save_sent"]:
                f = self.s.role_folder(a["id"], "sent"); m, _ = self.s.add_message(f["id"], bytes(o["raw"]), seen=1); self.s.op(m, "append")
            if o["reply_to"] and self.s.one("SELECT 1 FROM messages WHERE id=?", o["reply_to"]):
                self.s.set_flag(o["reply_to"], "answered", True)
            if o["draft_id"] and self.s.one("SELECT 1 FROM messages WHERE id=?", o["draft_id"]):
                self.s.expunge(o["draft_id"])
            self.s.run("DELETE FROM outbox WHERE id=?", o["id"]); self.changed.emit(); self.push_soon(); self.progress.emit(f"Gesendet: {o['subject']}")
            if ref:
                self.failed.emit(a["name"], "Nicht zugestellt an: " + ", ".join(ref))

        def fail(e):
            self.sending = False; self.s.update("outbox", o["id"], status="Fehler", error=net.friendly(e)); self.changed.emit(); self.failed.emit(a["name"], f"„{o['subject']}“ wurde nicht gesendet und liegt im Postausgang.\n{net.friendly(e)}")
        raw, who = bytes(o["raw"]), o["sender"]; me = a["behalf"] and self.s.one("SELECT * FROM accounts WHERE id=?", a["owner"])
        if me:  # im Auftrag: Absender bleibt das Postfach, „Sender“ nennt die Person
            raw = b"Sender: " + mu.header_address((me["realname"], me["email"])) + b"\r\n" + raw; who = me["email"]
        self.bg(lambda _: net.send_raw(a, who, json.loads(o["rcpts"]), raw, bool(o["dsn"])), done, fail)

    def minute(self):
        w = rules.wake_snoozed(self.s)
        if w:
            self.changed.emit(); self.arrived.emit(w)
        now = datetime.now(); due = []
        for e in self.s.all("SELECT * FROM events WHERE reminder>=0 AND calendar_id IN (SELECT id FROM calendars WHERE visible=1)"):
            for a, b, _ in ical.expand(e, now - timedelta(minutes=5), now + timedelta(minutes=e["reminder"] + 1)):
                t = int(a.timestamp())
                if a - timedelta(minutes=e["reminder"]) <= now and t > (e["reminded"] or 0) and a > now - timedelta(minutes=5):
                    self.s.update("events", e["id"], reminded=t); due.append((e["summary"], a, bool(e["allday"]), e["location"], b, ical.meeting(e)))
        for m in self.s.all("SELECT id,subject,due,remind FROM messages WHERE remind>0 AND remind<=? AND flagged=1 AND deleted=0", int(time.time())):
            self.s.update("messages", m["id"], remind=0); d = datetime.fromisoformat(m["due"]) if m["due"] else datetime.fromtimestamp(m["remind"]); due.append(("Nachverfolgung: " + (m["subject"] or "(kein Betreff)"), d, bool(m["due"]), "", d + timedelta(days=1)))
        if self.s.get("task_remind", False) and now.hour >= self.s.get("task_hour", 9):
            for t in self.s.all("SELECT * FROM tasks WHERE done=0 AND due!='' AND due<=? AND reminded=0", now.date().isoformat()):
                self.s.update("tasks", t["id"], reminded=1); d = datetime.fromisoformat(t["due"]); due.append(("Aufgabe: " + t["title"], d, True, "", d + timedelta(days=1)))
        if due and self.s.get("remind", True):
            self.reminder.emit(due)
        moved = extras.auto_archive(self.s)
        if moved:
            self.changed.emit(); self.progress.emit(f"{len(moved)} alte Nachricht(en) archiviert"); self.push_soon()
        self.auto_backup(); self.ai(); self.sort_ready()
        if time.time() > self.next_feeds:
            self.next_feeds = time.time() + 3600; self.feeds()
        if time.time() > self.next_ics:
            self.next_ics = time.time() + 3600; self.fetch_calendars()

    # KI-Assistent
    def ai_reset(self):
        """Nach geänderten Einstellungen sofort neu versuchen"""
        self.ai_after, self.ai_state = 0, ""; self.ai()

    def ai(self):
        if self.ai_run or self.offline or self.stop.is_set() or time.time() < self.ai_after or not self.s.get("ai_on", False) or not self.s.one("SELECT 1 FROM hints WHERE status='wait' UNION SELECT 1 FROM sorts WHERE status='wait' AND ?", int(self.s.get("sort_on", False))):
            return
        self.ai_run = True

        def done(new):
            self.ai_run = False; self.ai_state = ""; self.hinted.emit(new); self.sort_ready()

        def fail(e):
            self.ai_run = False; first = not self.ai_state; self.ai_state = str(e); self.ai_after = time.time() + (3600 if isinstance(e, ki.Pause) else 300); self.hinted.emit([])
            if first:
                self.failed.emit("KI-Assistent", str(e)) if isinstance(e, ki.Pause) else self.progress.emit(f"KI-Assistent: {e}")
        halt = lambda: self.stop.is_set() or self.offline

        def work(_):
            new = ki.work(self.s, halt); sorter.judge(self.s, halt); return new
        self.bg(work, done, fail)

    def sort_ready(self):
        """Mails für freigeschaltete Ordner verschieben; geöffnete Mails bleiben liegen"""
        n = sorter.run_ready(self.s, self.open_mails())
        if n:
            self.changed.emit(); self.progress.emit(f"{n} Mail{'s' * (n != 1)} einsortiert"); self.push_soon()


    def auto_backup(self, force=False):
        """Sicherung nach Zeitplan; die ältesten Stände fallen weg."""
        d = self.s.get("auto_backup", 7)
        if self.saving or self.stop.is_set() or not (force or (d and time.time() - self.s.get("auto_backup_last", 0) > d * 86400 - 3600 and time.time() - self.s.get("auto_backup_try", 0) > 21600 and self.s.one("SELECT 1 FROM messages UNION SELECT 1 FROM events UNION SELECT 1 FROM contacts"))):
            return
        self.saving = True; self.s.set("auto_backup_try", int(time.time())); self.progress.emit("Sicherung läuft …")

        def done(f):
            self.saving = False; self.s.set("auto_backup_last", int(time.time())); self.s.set("auto_backup_info", ""); self.progress.emit("Sicherung fertig")

        def fail(e):
            self.saving = False; t = str(e) or type(e).__name__; self.s.set("auto_backup_info", t); self.failed.emit("Automatische Sicherung", f"Fehlgeschlagen: {t}")
        self.bg(lambda _: extras.scheduled_backup(self.s), done, fail)

    def feeds(self, then=None):
        rs = self.s.all("SELECT * FROM feeds") if not self.offline else []

        def work(_):
            new = []
            for r in rs:
                if self.stop.is_set():
                    break
                try:
                    new += extras.store_feed(self.s, r["id"], extras.parse_feed(net.http(r["url"]))[1])
                except Exception as e:
                    self.s.update("feeds", r["id"], error=net.friendly(e)[:300])
            return new
        if rs:
            self.bg(work, lambda n: (n and self.changed.emit(), then and then()))

    def fetch_calendars(self, only=None):
        for c in self.s.all("SELECT * FROM calendars WHERE kind='ics'") if not self.offline else ():
            if only and c["id"] != only:
                continue

            def work(_, c=c):
                t = net.http(c["url"]).decode("utf-8", "replace")
                if "BEGIN:VCALENDAR" not in t:
                    raise ValueError("Unter dieser Adresse liegt kein Kalender.")
                evs = [e for e in ical.parse_ics(t)[1] if not e.get("cancelled")]; from .ui_cal import FIELDS; self.s.db.execute("BEGIN IMMEDIATE")
                try:
                    self.s.run("DELETE FROM events WHERE calendar_id=?", c["id"])
                    for e in evs:
                        d = {k: e[k] for k in FIELDS if k in e}; d.update(calendar_id=c["id"], exdates=json.dumps(e["exdates"]), attendees=json.dumps(e["attendees"]), reminder=-1); self.s.insert("events", **d)
                    self.s.update("calendars", c["id"], error=""); self.s.db.execute("COMMIT")
                except BaseException:
                    self.s.db.execute("ROLLBACK"); raise
            self.bg(work, lambda _: self.calendars.emit(True), lambda e, c=c: (self.s.update("calendars", c["id"], error=net.friendly(e)), self.calendars.emit(True)))

    def shutdown(self):
        self.stop.set(); self.idle(); self.t_wake.stop(); self.gstop.set(); [e.set() for e in self.run.values()]; [t.stop() for t in (self.t_sync, self.t_out, self.t_min, self.t_push, self.t_goog, self.t_gsoon)]; end = time.time() + 5
        for t in self.threads:
            t.join(max(0, end - time.time()))


class Main(QMainWindow):
    lock, silent = None, False

    def __init__(self, store):
        super().__init__(); self.store, self.composers, self.tempdirs, self.quitting = store, set(), [], False; self.last_window, self.voice, self._sp, self.reminders = None, extras.Voice(), (None, None), None; self.setWindowTitle(APP); self.setWindowIcon(app_icon()); self.resize(1240, 780); self.engine = Engine(store); w = QWidget(); ov = QVBoxLayout(w); ov.setContentsMargins(0, 0, 0, 0); ov.setSpacing(0); self.rib = QStackedWidget(); self.rib.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed); ov.addWidget(self.rib); h = QHBoxLayout(); h.setSpacing(0); ov.addLayout(h, 1); self.ribbons, self.rib_sig = [], None; self.setCentralWidget(w)
        rail = QWidget(); rail.setObjectName("rail"); rv = QVBoxLayout(rail); rv.setContentsMargins(0, 8, 0, 8); rv.setSpacing(0); h.addWidget(rail); self.stack = QStackedWidget(); h.addWidget(self.stack, 1); self.side = X.TaskBar(self); self.side.setVisible(store.get("taskbar", False)); h.addWidget(self.side); self.sb_btn = QToolButton(); self.sb_btn.hide(); self.statusBar().addPermanentWidget(self.sb_btn)
        self.mail, self.cal, self.people, self.tasks, self.notes = MailPage(self), CalendarPage(self), PeoplePage(self), TasksPage(self), NotesPage(self); self.nav = []
        for i, (ic, t, p) in enumerate((("mail", "E-Mail", self.mail), ("calendar", "Kalender", self.cal), ("people", "Kontakte", self.people), ("task", "Aufgaben", self.tasks), ("note", "Notizen", self.notes))):
            self.stack.addWidget(p); b = button(ic, keys(f"{t} (Strg+{i + 1})"), lambda i=i: self.go(i)); b.setCheckable(True); b.setIconSize(QSize(22, 22)); b.setShortcut(f"Ctrl+{i + 1}"); rv.addWidget(b); self.nav.append(b); b._ic = ic
        rv.addStretch(); self.b_sync = button("sync", "Senden und empfangen (F9)", self.sync_now); self.b_sync.setShortcut("F9"); self.b_set = button("settings", keys("Einstellungen (Strg+,)"), self.settings); self.b_set.setShortcut("Ctrl+,")
        for b in (self.b_sync, self.b_set):
            b.setIconSize(QSize(22, 22)); rv.addWidget(b)
        m = QMenu(self.b_sync); m.addAction("Alle Ordner senden und empfangen", self.sync_now); m.addAction("Nur senden", self.send_only); m.addAction("Alle abbrechen", lambda: self.engine.cancel()); m.addAction("Status anzeigen …", self.sync_status); m.addAction("RSS-Feeds …", lambda: X.FeedDialog(self).exec()); m.addSeparator(); self.a_off = m.addAction("Offline arbeiten"); self.a_off.setCheckable(True); self.a_off.setChecked(self.engine.offline); self.a_off.toggled.connect(lambda on: (self.set_offline(on), self.sync_ribbon())); self.b_sync.setMenu(m); self.b_sync.setPopupMode(QToolButton.DelayedPopup)
        self.addAction(action(self, "Neue Nachricht", None, self.new_thing, "Ctrl+N")); self.addAction(action(self, "Beenden", None, self.quit, "Ctrl+Shift+Q"))
        for k, f in (("Ctrl++", 1.1), ("Ctrl+=", 1.1), ("Ctrl+-", 1 / 1.1), ("Ctrl+0", 0)):
            self.addAction(action(self, "Zoom", None, lambda f=f: self.mail.reader.view.set_zoom(self.mail.reader.view.zoom * f if f else 1), k))
        e = self.engine; self.ref = QTimer(self, singleShot=True, interval=250); self.ref.timeout.connect(self.refresh); e.changed.connect(lambda: self.ref.isActive() or self.ref.start()); e.progress.connect(self.say); e.arrived.connect(self.arrived); e.failed.connect(self.failure); e.hinted.connect(self.hinted); e.open_mails = lambda: {self.mail.reader.mid}; e.reminder.connect(self.remind); e.calendars.connect(lambda ch: (ch and (self.cal.load_cals(), self.cal.refresh()), self.cal.show_state()))
        self.tray = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(app_icon(), self); tm = QMenu(self); tm.addAction("Öffnen", self.show_up); tm.addAction("Neue E-Mail", lambda: self.compose()); tm.addAction("Abrufen", self.sync_now); tm.addSeparator(); tm.addAction("Beenden", self.quit); self.tray.setContextMenu(tm); self.tray.activated.connect(lambda r: r == QSystemTrayIcon.Trigger and self.show_up()); self.tray.messageClicked.connect(self.show_up); self.tray.show()
        self.t_rib = QTimer(self, singleShot=True, interval=40); self.t_rib.timeout.connect(lambda: self.ribbons and self.ribbons[self.rib.currentIndex()].sync()); self.build_ribbon(); self.go(store.get("module", 0)); self.update_badge(); self.side.refresh(); self.t_side = QTimer(self, interval=60000); self.t_side.timeout.connect(lambda: (self.side.refresh(), self.reminders and self.reminders.tick())); self.t_side.start()
        if store.get("geometry"):
            from PySide6.QtCore import QByteArray
            self.restoreGeometry(QByteArray.fromHex(store.get("geometry").encode()))
        QApplication.instance().styleHints().colorSchemeChanged.connect(lambda *_: self.store.get("theme", "system") == "system" and self.retheme())

    def go(self, i):
        self.stack.setCurrentIndex(i); self.rib.setCurrentIndex(i); self.sync_ribbon(); self.store.set("module", i); [b.setChecked(k == i) for k, b in enumerate(self.nav)]

    # Menüband
    def build_ribbon(self):
        """Neu aufbauen, wenn sich etwas geändert hat, das die Schaltflächen betrifft."""
        g = self.store.get; on = g("ribbon", True); sig = (on, g("ribbon_hidden", []), g("quicksteps"), self.font().toString())
        if sig == self.rib_sig:
            return
        self.rib_sig = sig; old, self.ribbons = self.ribbons, []
        for r in old:
            r.detach(); self.rib.removeWidget(r); r.hide(); r.deleteLater()
        if on:
            for k, _, tabs in R.MODULES:
                r = R.Ribbon(self, k, tabs(self), R.file_menu(self), self.mail.q if k == "mail" else None); self.ribbons.append(r); self.rib.addWidget(r)
            self.rib.setCurrentIndex(self.stack.currentIndex())
        self.rib.setVisible(on); self.ribbon_height(); self.mail.tb.setVisible(not on)
        for p in (self.cal, self.people, self.tasks, self.notes):
            seen = False
            for a in p.tb.actions():
                b = p.tb.widgetForAction(a); hide = a.isSeparator() and not seen if p is self.cal else a.isSeparator(); seen = seen or a.isSeparator()
                if hide or (isinstance(b, QToolButton) and (p is not self.cal or b.objectName() == "primary" or b.accessibleName() == "Kalender-Optionen")):
                    a.setVisible(not on)

    def ribbon_height(self):
        [r.apply() for r in self.ribbons]; self.rib.setFixedHeight(max((r.sizeHint().height() for r in self.ribbons), default=0)); self.rib.updateGeometry()

    def ribbon_changed(self, _=None):
        self.ribbon_height()
        for w in self.composers:
            getattr(w, "ribbon", None) and w.ribbon.apply()

    def sync_ribbon(self):
        self.ribbons and not self.t_rib.isActive() and self.t_rib.start()

    def add_account(self):
        from .ui_setup import add
        if add(self):
            self.mail.refresh(); self.engine.sync()

    def add_shared(self):
        from .ui_shared import SharedDialog, owners
        if not owners(self.store):
            tell(self, "Freigegebenes Postfach", "Richte zuerst dein eigenes Konto ein. Ein freigegebenes Postfach hat kein eigenes Passwort, Zugpost öffnet es mit deiner Anmeldung."); return
        if SharedDialog(self).exec():
            self.mail.refresh(); self.engine.sync()

    def say(self, t):
        self.statusBar().showMessage(t, 15000)

    def refresh(self):
        self.mail.build_tree(); self.mail.reload(); self.update_badge(); self.side.refresh()

    def update_badge(self):
        n = self.mail.unread; self.setWindowTitle(f"{APP} ({n})" if n else APP)
        if self.tray:
            self.tray.setIcon(app_icon(n)); self.tray.setToolTip(f"{APP}: {n} ungelesen")

    def new_thing(self):
        [self.compose, self.cal.new_event, self.people.new, self.tasks.edit, self.notes.new][self.stack.currentIndex()]()

    def open_url(self, u):
        if u.startswith("mailto:"):
            from PySide6.QtCore import QUrl
            self.mail.reader.open_link(QUrl(u))

    def show_up(self):
        self.showNormal() if self.isMinimized() else self.show(); self.raise_(); self.activateWindow()

    def sync_now(self):
        if self.engine.offline:
            self.say("Offline-Modus ist an. Lange auf die Schaltfläche drücken, um ihn auszuschalten."); return
        if not self.store.one("SELECT 1 FROM accounts WHERE kind='imap'") and not self.store.get("google_accounts"):
            self.settings("Konten"); return
        self.say("Wird abgerufen …"); self.engine.google(); self.engine.sync(); self.engine.fetch_calendars()

    def send_only(self):
        self.engine.force = True; self.engine.outbox(); self.say("Offline: Es wird nichts gesendet." if self.engine.offline else "Postausgang wird gesendet")

    def sync_status(self):
        X.SyncStatus(self).show()

    def show_reminders(self):
        self.reminders = self.reminders or X.RemindWindow(self); self.reminders.show(); self.reminders.raise_()

    def close_windows(self):
        [w.close() for w in list(self.composers)]; [w.close() for w in self.findChildren(QDialog) if w.isVisible()]

    def speller(self):
        """Gemeinsame Prüfung für alle Schreibfenster; None, wenn aus oder nicht installiert."""
        have = extras.dictionaries() if self.store.get("spell", True) else []; want = self.store.get("spell_langs") or extras.usual(have); k = ",".join(x for x in want if x in have)
        if self._sp[0] != k:
            self._sp[1] and self._sp[1].close(); self._sp = (k, extras.speller(k, self.store.get("user_words", [])) if k else None)
        return self._sp[1] if self._sp[1] and self._sp[1].p else None

    def learn(self, w):
        self.store.set("user_words", sorted(set(self.store.get("user_words", [])) | {w})); self._sp[1] and self._sp[1].extra.add(w.lower())

    def read_aloud(self, text):
        if self.voice.stop():
            return
        if not self.voice.say(text[:100000], self.store.get("voice_lang", "de")):
            tell(self, "Vorlesen", plat.hint("voice"))

    def set_offline(self, on):
        self.engine.offline = on; self.store.set("offline", on); self.engine.idle(); self.say("Offline. Änderungen werden später übertragen." if on else "Wieder online"); on or (self.engine.sync(), self.engine.google())

    def settings(self, page="Allgemein"):
        Settings(self, page).exec(); self.mail.refresh()

    def apply_settings(self):
        QTimer.singleShot(0, self.build_ribbon); self.sync_ribbon(); self.retheme(); self.mail.apply_prefs(); self.mail.reload(); self.engine.interval(); self.engine.t_out.isActive() and self.engine.idle(); self.cal.load_cals(); self.cal.refresh(); self.tasks.refresh(); self.people.refresh(); self.side.setVisible(self.store.get("taskbar", False)); self.side.refresh()

    def retheme(self):
        f = QApplication.instance().property("base_font"); n = self.store.get("font_size", 0)
        if f:
            f = type(f)(f); f.setPointSize(n) if n else None; QApplication.instance().setFont(f)
        apply_theme(self.store.get("theme", "system"))
        for w in self.findChildren(QToolButton):
            if getattr(w, "_ic", None):
                w.setIcon(icon(w._ic))
        for r in self.ribbons + [w.ribbon for w in self.composers if getattr(w, "ribbon", None)]:
            r.retheme()
        for a in self.findChildren(QAction):
            if getattr(a, "_ic", None):
                a.setIcon(icon(a._ic))
        self.mail.build_tree(); self.mail.reader.mid and self.mail.reader.show_message(self.mail.reader.mid, self.mail.reader.c)

    # Schreiben
    def compose(self, **kw):
        k = self.mail.current; a = self.store.get("default_acc") or None
        if k and k[0] == "folder" and not (a and self.store.get("always_default_acc", False)):
            r = self.store.one("SELECT a.id FROM accounts a JOIN folders f ON f.account_id=a.id WHERE f.id=? AND a.kind='imap'", k[1]); a = r[0] if r else a
        self.opened(Compose(self, a, **kw))

    def opened(self, w):
        self.composers.add(w); self.last_window = w; w.show(); w.raise_(); w.activateWindow()

    def open_reply(self, mid, mode, c=None):
        w = reply_window(self, mid, mode, c); self.opened(w)
        if getattr(c, "secret", False) and w.has_pgp:  # vertraulicher Text soll nicht aus Versehen offen zurückgehen
            w.a_enc.setChecked(True); self.say("Die Antwort wird verschlüsselt, weil die Nachricht es auch war.")

    def address_book(self):
        if not self.store.get("autocomplete", True):
            return []
        out = [r["name"] for r in self.store.all("SELECT name FROM lists")]
        for r in self.store.all("SELECT name,emails FROM contacts ORDER BY favorite DESC,name"):
            out += [mu.formataddr_u((r["name"], e)) for e in json.loads(r["emails"])]
        seen = {a.lower() for x in out for _, a in mu.split_addresses(x)}
        for r in self.store.all("SELECT sender_name,sender,MAX(date) d FROM messages WHERE sender!='' AND date>? AND sender NOT LIKE 'feed@%' GROUP BY sender ORDER BY d DESC LIMIT 800", self.store.get("ac_since", 0)):
            if r["sender"] not in seen and "noreply" not in r["sender"] and "no-reply" not in r["sender"]:
                out.append(mu.formataddr_u((r["sender_name"], r["sender"])))
        return out

    def expand_lists(self, e):
        ls = {r["name"].lower(): json.loads(r["members"]) for r in self.store.all("SELECT * FROM lists")}
        ps = [p.strip() for p in re.split(r'[,;](?=(?:[^"]*"[^"]*")*[^"]*$)', e.text()) if p.strip()]
        if any(p.lower() in ls for p in ps):
            e.setText(", ".join(x for p in ps for x in ls.get(p.lower(), [p])))
        if self.store.get("resolve_names", True) and any("@" not in p for p in ps):
            cs = [(c["name"].lower(), c["first"].lower(), c["last"].lower(), mu.formataddr_u((c["name"], json.loads(c["emails"])[0]))) for c in self.store.all("SELECT * FROM contacts") if json.loads(c["emails"])]; out = []
            for p in (p.strip() for p in re.split(r'[,;](?=(?:[^"]*"[^"]*")*[^"]*$)', e.text()) if p.strip()):
                hit = list(dict.fromkeys(c[3] for c in cs if p.lower() in c[:3])) if "@" not in p else []; out.append(hit[0] if len(hit) == 1 else p)
            e.setText(", ".join(out))

    def enqueue(self, acc, msg, rcpts):
        self.store.insert("outbox", account_id=acc["id"], raw=msg.as_bytes(), sender=acc["email"], rcpts=json.dumps(rcpts), subject=mu.hdr(msg, "Subject"), send_at=int(time.time())); self.mail.build_tree(); self.say("Wird gesendet …")

    def queued(self, at):
        self.mail.build_tree(); o = self.store.one("SELECT * FROM outbox ORDER BY id DESC"); n = self.store.get("undo_seconds", 10)
        if at:
            self.say(f"Geplant für {datetime.fromtimestamp(at):%d.%m.%Y, %H:%M} Uhr"); return
        self.say("Wird gesendet …" if not self.engine.offline else "Offline: Die Nachricht wartet im Postausgang.")
        if n and not self.engine.offline:
            b = self.sb_btn; b.setText("Senden rückgängig machen"); b.show()
            try:
                b.clicked.disconnect()
            except (RuntimeError, TypeError):
                pass
            b.clicked.connect(lambda: (b.hide(), self.unsend(o["id"]))); QTimer.singleShot(n * 1000, b.hide)

    def unsend(self, i):
        self.store.db.execute("BEGIN IMMEDIATE"); o = self.store.one("SELECT * FROM outbox WHERE id=? AND status!='sendet'", i); self.store.run("DELETE FROM outbox WHERE id=? AND status!='sendet'", i); self.store.db.execute("COMMIT")
        if not o:
            self.say("Zu spät: Die Nachricht ist schon unterwegs."); return
        raw = bytes(o["raw"]); m = mu.parse(raw); c = mu.Content(m)
        from . import smime
        sm = smime.available() and smime.kind(m) == "encrypted"
        if c.encrypted or c.signed or sm:
            tell(self, "Nachricht zurückgeholt", "Die Nachricht wurde nicht gesendet. Signierte oder verschlüsselte Nachrichten öffnen sich ohne diese Optionen; bitte vor dem Senden neu wählen.")
        if (c.encrypted or sm) and o["draft_id"] and self.store.one("SELECT 1 FROM messages WHERE id=?", o["draft_id"]):
            return self.open_reply(o["draft_id"], "draft")
        if c.encrypted or sm:
            from . import pgp
            try:
                out = smime.open_mail(self.store, raw, "")["raw"] if sm else pgp.decrypt(raw, "")[0]; c = mu.Content(mu.parse(out))
            except pgp.PGPError as e:
                tell(self, "Nachricht zurückgeholt", f"Der Text lässt sich nicht wieder öffnen: {e}", True); return
        self.opened(Compose(self, o["account_id"], mu.hdr(m, "To"), mu.hdr(m, "Cc"), mu.hdr(m, "Bcc"), mu.hdr(m, "Subject"), **split_images(c), body_html=c.html, body_text=c.text, draft_id=o["draft_id"], reply_to=o["reply_to"], headers=(mu.hdr(m, "In-Reply-To"), mu.hdr(m, "References"))))
        self.mail.build_tree(); self.composers and [setattr(w, "dirty", True) for w in self.composers]

    def show_outbox(self):
        d = QDialog(self); d.setWindowTitle("Postausgang"); d.resize(640, 380); v = QVBoxLayout(d); l = QListWidget(); l.setWordWrap(True); v.addWidget(l); r = QHBoxLayout(); v.addLayout(r)

        def fill():
            l.clear()
            for o in self.store.all("SELECT * FROM outbox ORDER BY send_at"):
                t = f"{o['subject']}  →  {', '.join(json.loads(o['rcpts']))}\n" + (o["error"] if o["status"] == "Fehler" else f"{'Wird gesendet' if o['status'] == 'sendet' else 'Senden am'} {datetime.fromtimestamp(o['send_at']):%d.%m.%Y, %H:%M}"); i = QListWidgetItem(t); i.setData(Qt.UserRole, o["id"]); l.addItem(i)
        cur = lambda: l.currentItem().data(Qt.UserRole) if l.currentItem() else 0

        def dele():
            if cur() and ask(d, "Löschen", "Diese Nachricht verwerfen, ohne sie zu senden?", "Verwerfen", danger=True):
                self.store.run("DELETE FROM outbox WHERE id=? AND status!='sendet'", cur()); fill()
        for t, f in (("Jetzt senden", lambda: (self.store.run("UPDATE outbox SET status='wartet',error='',send_at=? WHERE id=? AND status!='sendet'", int(time.time()), cur()), fill())), ("Bearbeiten", lambda: cur() and (d.accept(), self.unsend(l.currentItem().data(Qt.UserRole)))), ("Verwerfen …", dele)):
            b = QPushButton(t); b.clicked.connect(lambda _=0, f=f: f()); r.addWidget(b)
        r.addStretch(); fill(); l.setCurrentRow(0); d.exec(); self.mail.current and self.mail.select_key(self.mail.current, True); self.mail.build_tree()

    # Querverbindungen
    def show_message(self, mid):
        f = self.store.one("SELECT folder_id FROM messages WHERE id=?", mid); self.go(0); self.mail.select_key(["folder", f[0]]); t = self.store.one("SELECT thread FROM messages WHERE id=?", mid)[0]; self.mail.model.open.add(t); self.mail.reload(); self.mail.go(mid)

    def text_of(self, mid):
        r = self.store.one("SELECT * FROM messages WHERE id=?", mid); return r, mu.Content(mu.parse(self.store.raw(mid))).body_text()[:8000]

    def event_from_mail(self, mid, **kw):
        r, t = self.text_of(mid); self.go(1); self.cal.new_event(summary=r["subject"], description=t, **kw)

    def task_from_mail(self, mid):
        r, t = self.text_of(mid); self.tasks.edit(None, r["subject"], f"Von {r['sender_name'] or r['sender']}\n\n{t[:2000]}", mid)

    def start_check(self):
        """Nach dem Start still im Hintergrund nach einer neuen Version sehen"""
        if not self.store.get("update_start", True) or self.engine.offline or not update.packaged():
            return

        def look(_):
            try:
                return update.check()
            except update.Problem:  # ohne Internet nicht stören
                return None
        background(self.store, look, self.update_found)

    def update_found(self, u):
        from .ui_update import UpdateDialog
        if not u or self.quitting or not self.store.get("update_start", True) or self.findChild(UpdateDialog):
            return
        if not self.isVisible() or QApplication.activeModalWidget():  # erst fertig antworten lassen
            QTimer.singleShot(3000, lambda: self.update_found(u)); return
        UpdateDialog(self, u)

    def check_updates(self):
        from .ui_update import UpdateDialog
        UpdateDialog(self)

    # KI-Vorschläge
    def hints_changed(self):
        self.tasks.refresh(); self.mail.build_tree(); self.mail.reload(); self.mail.reader.ai_bar(); self.side.refresh(); self.sync_ribbon()

    def hinted(self, ids):
        self.hints_changed(); hs = [h for h in (self.store.one("SELECT * FROM hints WHERE id=?", i) for i in ids) if h and h["status"] in ("open", "done")]
        if hs:
            t = hs[0]["title"] if len(hs) == 1 else f"{len(hs)} Mails"; a = "Terminvorschlag" if len(hs) == 1 and hs[0]["kind"] == "event" and hs[0]["status"] == "open" else "Aufgabe angelegt" if all(h["status"] == "done" for h in hs) else "KI-Vorschlag"; self.say(f"{a}: {t}"); self.store.get("ai_notify", False) and self.notify(a, t)

    def ai_accept(self, i):
        ki.accept(self.store, i); self.say("Aufgabe angelegt"); self.hints_changed()

    def ai_edit(self, i):
        h = self.store.one("SELECT * FROM hints WHERE id=?", i); m = self.store.one("SELECT * FROM messages WHERE id=?", h["msg_id"]); t = self.tasks.edit(None, h["title"], ki.note(m, h["why"]) if m else h["why"], h["msg_id"], h["due"] or h["a"][:10], h["prio"])
        if t:
            self.store.update("hints", i, status="done", task_id=t, kind="task"); self.hints_changed()

    def ai_event(self, i):
        """Vorschlag im Terminfenster zeigen; eingetragen wird erst mit dem Speichern dort"""
        h = self.store.one("SELECT * FROM hints WHERE id=?", i); m = self.store.one("SELECT * FROM messages WHERE id=?", h["msg_id"]); a = b = None; full = False
        if h["a"]:
            a, b, full = datetime.fromisoformat(h["a"]), datetime.fromisoformat(h["b"]), len(h["a"]) <= 10
        elif h["due"]:
            a = datetime.fromisoformat(h["due"]); full = True
        e = self.cal.new_event(a, b, full, summary=h["title"], location=h["place"], description=ki.note(m, h["why"]) if m else h["why"])
        if e:
            t = self.store.one("SELECT start,end FROM events WHERE id=?", e); self.store.update("hints", i, kind="event", a=h["a"] or t["start"][:16], b=h["b"] or t["end"][:16]); ki.booked(self.store, i, e); self.say("Termin eingetragen"); self.hints_changed()

    def ai_show(self, i):
        e = self.store.one("SELECT e.* FROM events e JOIN hints h ON h.event_id=e.id WHERE h.id=?", i)
        if e:
            self.go(1); self.cal.goto(datetime.fromisoformat(e["start"][:10]).date())
        else:
            self.say("Diesen Termin gibt es nicht mehr.")

    def ai_drop(self, i, never=False):
        ki.drop(self.store, i, never); self.say("Vorschlag verworfen. Von diesem Absender kommt keiner mehr." if never else "Vorschlag verworfen"); self.hints_changed()

    def ai_undo(self, i):
        ki.undo(self.store, i); self.say("Aufgabe wieder gelöscht"); self.hints_changed()

    def ai_open(self, i):
        h = self.store.one("SELECT t.* FROM tasks t JOIN hints h ON h.task_id=t.id WHERE h.id=?", i); self.tasks.edit(h) if h else self.say("Diese Aufgabe gibt es nicht mehr.")

    def ai_check(self):
        """Markierte Mails sofort von der KI prüfen lassen"""
        ids = self.mail.all_ids()
        if not self.store.get("ai_on", False):
            self.settings("KI-Assistent"); return
        if not ids or self.engine.offline:
            self.say("Wähle zuerst eine Mail aus." if not ids else "Offline: Die KI ist nicht erreichbar."); return
        if len(ids) > 25 and not ask(self, "Mit KI prüfen", f"{len(ids)} Mails prüfen? Geprüft werden höchstens 100 auf einmal.", "Prüfen"):
            return
        self.say("Die KI prüft …" if len(ids) == 1 else f"Die KI prüft {min(100, len(ids))} Mails …")

        def work(_):
            out = []
            for i in ids[:100]:
                if self.engine.stop.is_set():
                    break
                out.append(ki.check_now(self.store, i))
            return out

        def done(rs):
            n = sum(bool(i) for i, _ in rs); self.hints_changed(); self.say((rs[0][1] or "Vorschlag gefunden") if len(rs) == 1 else f"{n} Vorschlag gefunden" if n == 1 else f"{n} Vorschläge gefunden")
            if len(rs) == 1 and not n:
                tell(self, "Mit KI prüfen", rs[0][1])
        background(self.store, work, done, lambda e: (self.hints_changed(), tell(self, "KI-Assistent", str(e) if isinstance(e, (ki.Pause, ki.Later)) else f"Fehlgeschlagen: {e}", True)))

    def contact_from_mail(self, mid):
        r = self.store.one("SELECT * FROM messages WHERE id=?", mid); n = (r["sender_name"] or "").split(); self.people.new(name=r["sender_name"], first=" ".join(n[:-1]), last=n[-1] if n else "", emails=json.dumps([r["sender"]]))

    def rule_from_mail(self, mid):
        r = self.store.one("SELECT * FROM messages WHERE id=?", mid)
        if RuleDialog(self, None, [{"field": "from", "op": "contains", "value": r["sender"]}]).exec() and ask(self, "Regel anwenden", "Die Regeln auch auf vorhandene Nachrichten im Posteingang anwenden?", "Anwenden", "Nur auf neue"):
            rules.apply(self.store, [x[0] for x in self.store.all("SELECT m.id FROM messages m JOIN folders f ON f.id=m.folder_id WHERE f.role='inbox' AND m.deleted=0")]); self.mail.changed()

    # Hinweise
    def notify(self, title, text):
        if self.tray:
            self.tray.showMessage(title, text, app_icon(), 10000)
        elif shutil.which("notify-send"):
            import subprocess
            subprocess.Popen(["notify-send", "-a", APP, "-i", "zugpost", "--", title, text], stderr=subprocess.DEVNULL)

    def arrived(self, ids):
        self.cal.auto_answer(ids); al = self.store.get("alerts", [])
        if al:
            self.store.set("alerts", []); ms = [m for m in (self.store.one("SELECT * FROM messages WHERE id=?", i) for i in al) if m]; self.remind([(f"{m['sender_name'] or m['sender']}: {m['subject']}", datetime.fromtimestamp(m["date"]), False, "Hinweis einer Regel") for m in ms]) if ms else None
        if self.store.get("sound", False) and any(self.store.one("SELECT 1 FROM messages WHERE id=? AND seen=0 AND deleted=0", i) for i in ids):
            extras.play("message-new-instant")
        if self.store.get("notify", True):
            ms = [m for m in (self.store.one("SELECT * FROM messages WHERE id=? AND seen=0 AND deleted=0", i) for i in ids) if m]
            if len(ms) == 1:
                self.notify(ms[0]["sender_name"] or ms[0]["sender"], ms[0]["subject"])
            elif ms:
                self.notify(f"{len(ms)} neue Nachrichten", ", ".join(dict.fromkeys(m["sender_name"] or m["sender"] for m in ms[:5])))

    last_fail = {}

    def failure(self, name, text):
        self.say(f"{name}: {text.splitlines()[0]}")
        if "nicht gesendet" in text or "Nicht zugestellt" in text or (("nmeld" in text or "Passwort" in text) and self.last_fail.get(name) != text):
            tell(self, name, text, True)
        self.last_fail[name] = text

    def remind(self, due):
        t = "\n".join(f"{s}: " + (f"{a:%d.%m.}" if ad else f"{a:%H:%M} Uhr") + (f", {l}" if l else "") for s, a, ad, l, *_ in due); self.notify("Erinnerung", t); self.reminders = self.reminders or X.RemindWindow(self); self.reminders.add(due); self.store.get("remind_sound", False) and extras.play("alarm-clock-elapsed")

    # Daten
    def busy(self, text, fn, ok):
        self.say(text); background(self.store, fn, lambda r: (self.refresh(), tell(self, APP, ok(r))), lambda e: tell(self, APP, f"Fehlgeschlagen: {e}", True))

    def backup(self):
        from . import crypt
        from .store import check_backup
        try:
            key = crypt.key(self.store)
        except OSError as e:
            tell(self, "Sicherung", str(e), True); return
        x = crypt.SUFFIX if key else ".tar.gz"; f, _ = QFileDialog.getSaveFileName(self, "Sicherung", os.path.expanduser(f"~/Zugpost-{datetime.now():%Y-%m-%d}{x}"), f"Sicherung (*{x})")
        if f:
            if key and not f.endswith(x):
                f += x
                if os.path.exists(f) and not ask(self, "Sicherung", f"„{os.path.basename(f)}“ gibt es schon. Ersetzen?", "Ersetzen", danger=True):
                    return
            self.busy("Sicherung läuft …", lambda _: (self.store.backup(f, key), key and check_backup(f, key)), lambda _: "Die verschlüsselte Sicherung ist fertig und geprüft." if key else "Die Sicherung ist fertig. Sie ist nicht verschlüsselt.")

    def restore(self):
        from . import crypt
        from .ui_backup import unlock
        f, _ = QFileDialog.getOpenFileName(self, "Sicherung wählen", extras.backup_dir(self.store) if os.path.isdir(extras.backup_dir(self.store)) else os.path.expanduser("~"), "Sicherung (*.zugpost *.tar.gz)")
        key = f and unlock(self, self.store, f)
        if f and key is not False and ask(self, "Sicherung zurückspielen", "Der aktuelle Stand wird ersetzt und Zugpost danach beendet. Der bisherige Ordner bleibt als Kopie erhalten.", "Zurückspielen", danger=True):
            self.engine.shutdown(); self.store.close(); self.lock and self.lock.unlock()  # Windows verschiebt keinen Ordner mit offenen Dateien
            try:
                restore_backup(f, self.store.dir, key)
                if key and self.store.get("backup_crypt"):  # neuer Rechner: gleiches Passwort gleich weiter nutzen
                    try:
                        crypt.key(self.store)
                    except OSError:
                        crypt.enable(self.store, key)
                self.store.close(); tell(self, APP, "Fertig. Bitte Zugpost neu starten.")
            except Exception as e:
                tell(self, APP, f"Fehlgeschlagen: {e}", True)
            self.quitting = True; os._exit(0)

    def import_into(self, name, gen):
        def work(_):
            aid = self.store.one("SELECT id FROM accounts WHERE kind='local'")[0]; self.store.run("INSERT OR IGNORE INTO folders(account_id,path,name) VALUES(?,?,?)", aid, name, name); fid = self.store.one("SELECT id FROM folders WHERE account_id=? AND path=?", aid, name)[0]; n = 0
            for raw, seen, fl in gen():
                self.store.add_message(fid, raw, None, seen, fl); n += 1
            return n
        self.busy("Import läuft …", work, lambda n: f"{n} Nachricht(en) in „{name}“ importiert.")

    def import_mail(self):
        fs, _ = QFileDialog.getOpenFileNames(self, "Nachrichten", os.path.expanduser("~"), "Nachrichten (*.eml *.mbox *.mbx);;Alle Dateien (*)")

        def gen():
            import mailbox
            for f in fs:
                if f.lower().endswith(".eml"):
                    yield open(f, "rb").read(), 1, 0
                else:
                    for m in mailbox.mbox(f, create=False):
                        yield m.as_bytes(), int("R" in m.get_flags()), int("F" in m.get_flags())
        if fs:
            self.import_into("Import", gen)

    def import_maildir(self):
        d = QFileDialog.getExistingDirectory(self, "Maildir-Ordner", os.path.expanduser("~/.local/share/evolution/mail/local") if os.path.isdir(os.path.expanduser("~/.local/share/evolution/mail/local")) else os.path.expanduser("~"))

        def gen():
            for root, ds, fs in os.walk(d):
                if os.path.basename(root) in ("cur", "new"):
                    for f in sorted(fs):
                        fl = f.partition(":2,")[2] or f.partition("!2,")[2]; yield open(os.path.join(root, f), "rb").read(), int("S" in fl), int("F" in fl)
        if d:
            self.import_into("Import " + (os.path.basename(d).lstrip(".") or "Maildir").replace("/", "-"), gen)

    def import_pst(self):
        f, _ = QFileDialog.getOpenFileName(self, "Outlook-Datendatei", os.path.expanduser("~"), "Outlook-Daten (*.pst)")

        def work(_):
            import tempfile
            n, base = 0, "Outlook " + os.path.splitext(os.path.basename(f))[0]
            with tempfile.TemporaryDirectory(prefix="zugpost-pst-") as t:
                for name, raw in extras.pst_messages(f, t):
                    fid = extras.local_folder(self.store, base if name == "." else f"{base}/{name}"); self.store.add_message(fid, raw, None, 1, 0); n += 1
            return n
        f and self.busy("Outlook-Datei wird gelesen …", work, lambda n: f"{n} Nachricht(en) importiert. Kalender und Kontakte bitte in Outlook als .ics und .csv speichern und getrennt importieren.")

    def leave(self):
        """Für die Aktualisierung ohne Rückfragen beenden; offene Texte werden vorher als Entwurf gespeichert."""
        for w in list(self.composers):
            try:
                w.dirty and not w.empty() and w.save_draft(); w.dirty = False; w.close()
            except Exception:
                traceback.print_exc()
        self.silent = self.quitting = True; [d.close() for d in self.findChildren(QDialog) if d.isVisible()]; self.close()

    def quit(self):
        self.quitting = True; self.close()

    def closeEvent(self, e):
        if self.tray and self.store.get("tray", False) and not self.quitting:
            self.hide(); QTimer.singleShot(60000, lambda: self.isVisible() or self.mail.reader.view.release()); e.ignore(); return
        for w in list(self.composers):
            if not w.close():
                self.quitting = False; e.ignore(); return
        n = self.store.one("SELECT COUNT(*) FROM outbox WHERE status='wartet'")[0]
        if n and not self.silent and not ask(self, "Beenden", f"{n} Nachricht(en) warten noch auf den Versand und werden erst beim nächsten Start gesendet. Trotzdem beenden?", "Beenden"):
            self.quitting = False; e.ignore(); return
        ollama.halt(); self.voice.stop(); self._sp[1] and self._sp[1].close(); self._sp = (None, None); self.store.get("empty_on_quit", False) and X.empty_trash(self, True)
        self.notes.save(); self.mail.save_state(); self.store.set("geometry", bytes(self.saveGeometry().toHex()).decode()); self.engine.shutdown(); [shutil.rmtree(d, ignore_errors=True) for d in self.tempdirs]; e.accept(); QApplication.instance().quit()


class App(QApplication):
    """macOS meldet mailto-Links und das Beenden über das Menü als Ereignis."""
    window, waiting = None, ""

    def event(self, e):  # nur Ereignisse des Programms selbst, nicht die aller Fenster
        if e.type() == QEvent.FileOpen:
            u = e.url().toString()
            if self.window:
                self.window.show_up(); self.window.open_url(u)
            else:
                self.waiting = u
            return True
        if e.type() == QEvent.Quit and self.window:
            self.window.quitting = True
        return super().event(e)


def channel(folder):
    import hashlib
    return "zugpost-" + hashlib.sha1(str(folder).encode()).hexdigest()[:16]


def call_running(folder, text):
    """Dem schon laufenden Zugpost Bescheid geben."""
    s = QLocalSocket(); s.connectToServer(channel(folder))
    if not s.waitForConnected(1500):
        return False
    s.write(text.encode()); s.flush(); s.waitForBytesWritten(1500); s.disconnectFromServer(); return True


def listen(window, folder):
    v = QLocalServer(window); v.setSocketOptions(QLocalServer.UserAccessOption); QLocalServer.removeServer(channel(folder))

    def new():
        c = v.nextPendingConnection()

        def read():
            t = bytes(c.readAll()).decode("utf-8", "replace")[:20000]; window.leave() if t == "beenden" else (window.show_up(), window.open_url(t))
        c.readyRead.connect(read); c.disconnected.connect(c.deleteLater); c.bytesAvailable() and read()
    v.newConnection.connect(new); v.listen(channel(folder)); return v


def probe_crypt(s):
    """Selbsttest: verschlüsselte Sicherung anlegen, prüfen, falsches Passwort ablehnen"""
    import tempfile
    from . import crypt
    from .store import check_backup
    with tempfile.TemporaryDirectory() as t:
        f = os.path.join(t, "x" + crypt.SUFFIX); k = crypt.derive("Selbsttest 1234"); s.backup(f, k); return check_backup(f, k) > 0 and not crypt.fits(f, crypt.derive("falsch", k[:16]))


def probe_smime():
    """Selbsttest: Sind alle Teile für S/MIME und signierte Updates mitgeliefert, und wie vielen Ausstellern vertraut das System?"""
    from . import smime
    return [smime.verdict(None, b"0", "a@b", b"")[0], len(smime.roots())]


def probe(w, path):
    """Selbsttest des gebauten Programms: Fenster zeichnen, wichtige Teile ansprechen, Ergebnis schreiben."""
    import zoneinfo
    from .ui_mail import WEB, HtmlView
    out = dict(version=VERSION, system=sys.platform, web=WEB, zone=ical.local_tz_name(), berlin=str(zoneinfo.ZoneInfo("Europe/Berlin")), languages=extras.dictionaries(), voice=(plat.voice_command("de") or [""])[0], frozen=bool(getattr(sys, "frozen", False)))
    try:
        import keyring
        out["crypt"] = probe_crypt(w.store); out["smime"] = probe_smime(); out["keyring"] = type(keyring.get_keyring()).__module__; k = "x" * 3000; out["secret"] = net.secret_set("probe", k); net._memory.clear(); out["secret_long"] = net.secret_get("probe") == k; net.secret_del("probe"); out["secret_gone"] = net.secret_get("probe") is None
    except Exception as e:
        out["keyring"] = repr(e)
    sp = w.speller(); out["spell"] = {x: sp.ask(x) for x in ("Haus", "Hauss", "house", "hoouse")} if sp else None; QTimer.singleShot(4000, lambda: (w.mail.list.setCurrentIndex(w.mail.model.index(1, 0))))

    out["html"] = ""

    def got(t):
        out["html"] = t
    v = HtmlView(); v.resize(300, 200); v.show(); v.show_html("<h1 style='color:#246'>Grüße aus HTML</h1>"); v.web and QTimer.singleShot(5000, lambda: v.page.toPlainText(got))

    def end():
        out["messages"] = w.mail.model.total; pic = lambda n: w.grab().toImage().scaledToWidth(1100, Qt.SmoothTransformation).save(f"{path}-{n}.jpg", "JPG", 72); pic("mail"); w.go(1); QApplication.processEvents(); pic("kalender"); open(path, "w", encoding="utf-8").write(json.dumps(out, ensure_ascii=False, indent=1)); w.store.run("DELETE FROM outbox"); w.quit()
    QTimer.singleShot(8000, end); QApplication.instance().exec(); return 0


def main():
    p = argparse.ArgumentParser(prog="zugpost", description="E-Mail, Kalender, Kontakte, Aufgaben und Notizen"); p.add_argument("--demo", action="store_true", help="mit Beispieldaten starten, ohne eigene Daten anzufassen"); p.add_argument("--version", action="version", version=f"{APP} {VERSION}"); p.add_argument("--quit", action="store_true", help="ein laufendes Zugpost beenden und warten, bis es zu ist"); p.add_argument("--probe", metavar="DATEI", help=argparse.SUPPRESS); p.add_argument("mailto", nargs="?", help="mailto:-Adresse"); a = p.parse_args()
    signal.signal(signal.SIGINT, signal.SIG_DFL); plat.startup(); QApplication.setDesktopFileName("zugpost"); app = ev = App(sys.argv[:1]); app.setWindowIcon(app_icon()); app.setApplicationName(APP); app.setQuitOnLastWindowClosed(False)
    from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
    tr = QTranslator(app); QLocale.setDefault(QLocale(QLocale.German, QLocale.Germany)); tr.load("qtbase_de", QLibraryInfo.path(QLibraryInfo.TranslationsPath)) and app.installTranslator(tr); app.setProperty("base_font", app.font())
    if a.quit:
        from .store import data_dir as where
        d = where(); lock = QLockFile(str(d / "lock")); lock.setStaleLockTime(0)
        if not lock.tryLock(100):
            call_running(d, "beenden"); lock.tryLock(25000)
        return 0
    if a.demo:
        import tempfile
        from .demo import fill
        d = tempfile.mkdtemp(prefix="zugpost-demo-"); s = Store(d); fill(s)
    else:
        s = Store(); lock = QLockFile(str(s.dir / "lock")); lock.setStaleLockTime(0)
        if not lock.tryLock(200):
            if call_running(s.dir, a.mailto or "zeigen"):
                return 0
            tell(None, APP, "Zugpost läuft bereits."); return 1
    n = s.get("font_size", 0)
    if n:
        f = app.font(); f.setPointSize(n); app.setFont(f)
    apply_theme(s.get("theme", "system")); w = Main(s); ev.window = w; w.show()
    if not a.demo:
        w.lock = lock; listen(w, s.dir)
        w.engine.start(); update.tidy(s)

        def welcome():
            from .ui_backup import first_question
            a.mailto or first_question(w)
            if not s.one("SELECT 1 FROM accounts WHERE kind='imap'"):
                w.add_account()
        a.probe or QTimer.singleShot(300, welcome)
        a.probe or QTimer.singleShot(4000, w.start_check)
    else:
        w.engine.offline = True
    if a.probe:
        return probe(w, a.probe)
    if a.mailto or ev.waiting:
        QTimer.singleShot(500, lambda: w.open_url(a.mailto or ev.waiting))
    r = app.exec(); s.close()
    if a.demo:
        shutil.rmtree(d, ignore_errors=True)
    return r
