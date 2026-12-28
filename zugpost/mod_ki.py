"""Modul „KI und Sortieren“: verbindet KI-Assistent, Sortier-Assistent und lokale KI mit dem Programm."""
import time
from datetime import date, datetime
from . import bezug, ki, ollama, sorter, ui_ki, ui_sort
from .ui_common import *


class KI:
    ENGINE = ("ai", "ai_reset", "sort_ready")
    MAIN = ("ai_accept", "ai_edit", "ai_event", "ai_show", "ai_drop", "ai_undo", "ai_open", "ai_check")

    def __init__(self, host):
        self.s, self.e, self.main, self.scan, self.panel, self.closed = host.s, host.engine, None, None, None, False; self.e.ai_run, self.e.ai_after, self.e.ai_state = False, 0, ""; [setattr(self.e, n, getattr(self, n)) for n in self.ENGINE]

    def window(self, main):
        self.main = main; [setattr(main, n, getattr(self, n)) for n in self.MAIN]; self.e.hinted.connect(self.hinted)

    def close(self):
        ollama.halt(); self.closed = True; self.e.ai_after = float("inf"); [delattr(self.e, n) for n in self.ENGINE]
        if self.main:
            self.e.hinted.disconnect(self.hinted); [delattr(self.main, n) for n in self.MAIN]

    def halt(self):
        ollama.halt()

    # Anschlussstellen, siehe modules.py
    def fetched(self, acc, new):
        ki.queue(self.s, new + ki.scans(self.s, acc["id"])); sorter.incoming(self.s, new)

    def due(self):
        self.ai(); self.sort_ready()

    def pages(self, dlg):
        return [("KI-Assistent", lambda l: ui_ki.page(dlg, l)), ("Sortieren", lambda l: ui_sort.page(dlg, l))]

    def list_head(self, main):
        self.scan = ui_ki.ScanBar(main); return self.scan

    def list_shown(self, key, search):
        self.scan.setVisible(key[0] == "hints" and not search); self.scan.sync()

    def tasks_head(self, main):
        self.panel = ui_ki.Panel(main); return self.panel

    def tasks_shown(self):
        self.panel.refresh()

    def reader(self, main, mid):
        out = []; r = sorter.of(self.s, mid); h = self.s.one("SELECT * FROM hints WHERE msg_id=?", mid)
        if r:
            out.append(("sow", ui_sort.reader_bar(main, r)))
        if h and (h["status"] == "open" or h["status"] == "done" and (self.s.one("SELECT 1 FROM events WHERE id=? AND end>?", h["event_id"], date.today().isoformat()) if h["kind"] == "event" else self.s.one("SELECT 1 FROM tasks WHERE id=? AND done=0", h["task_id"]))):
            out.append(("aiw", ui_ki.reader_bar(main, h)))
        return out

    def covers(self, mid):
        """Steht schon in der eigenen Leiste über der Mail"""
        h = self.s.one("SELECT * FROM hints WHERE msg_id=? AND status='done'", mid); return [("event", h["event_id"]), ("task", h["task_id"])] if h else []

    def favorites(self):
        n = len(ki.pending(self.s)); return [("KI-Vorschläge", ["hints"], "ai", n)] if n or self.s.get("ai_on", False) else []

    def filters(self):
        return [("m.id IN (SELECT msg_id FROM hints WHERE status='open')", "Mit KI-Vorschlag"), ("m.id IN (SELECT msg_id FROM hints WHERE prio=1 AND status IN ('open','done','none'))", "Von der KI: wichtig")]

    def color(self, prio):
        return ui_ki.color(prio)

    def moved(self, mid, old, new):
        sorter.learn(self.s, mid, old, new)

    def notice(self, acc, sig):
        return ki.with_notice(self.s, acc, sig)

    def commands(self, place, main, sel):
        from .ui_ribbon import Cmd
        return {"mail/move": [Cmd("Sortieren", "r_sorter", menu=lambda x: ui_sort.fill_menu(main, x))], "mail/mark": [Cmd("Mit KI prüfen", "r_ai", lambda: main.ai_check(), when=sel)]}.get(place, [])

    def mail_menu(self, main):
        return [("ai", "Mit KI prüfen", main.ai_check)]

    # Im Hintergrund
    def ai_reset(self):
        """Nach geänderten Einstellungen sofort neu versuchen"""
        self.e.ai_after, self.e.ai_state = 0, ""; self.ai()

    def ai(self):
        if self.e.ai_run or self.e.offline or self.e.stop.is_set() or time.time() < self.e.ai_after or not self.s.get("ai_on", False) or not self.s.one("SELECT 1 FROM hints WHERE status='wait' UNION SELECT 1 FROM sorts WHERE status='wait' AND ?", int(self.s.get("sort_on", False))):
            return
        self.e.ai_run = True

        def done(new):
            self.e.ai_run = False; self.e.ai_state = ""; self.e.hinted.emit(new); self.sort_ready()

        def fail(e):
            self.e.ai_run = False; first = not self.e.ai_state; self.e.ai_state = str(e); self.e.ai_after = time.time() + (3600 if isinstance(e, ki.Pause) else 300); self.e.hinted.emit([])
            if first:
                self.e.failed.emit("KI-Assistent", str(e)) if isinstance(e, ki.Pause) else self.e.progress.emit(f"KI-Assistent: {e}")
        halt = lambda: self.e.stop.is_set() or self.e.offline

        def work(_):
            new = ki.work(self.s, halt); sorter.judge(self.s, halt); return new
        self.e.bg(work, done, fail)

    def sort_ready(self):
        """Mails für freigeschaltete Ordner verschieben; geöffnete Mails bleiben liegen"""
        n = 0 if self.closed else sorter.run_ready(self.s, self.e.open_mails())
        if n:
            self.e.changed.emit(); self.e.progress.emit(f"{n} Mail{'s' * (n != 1)} einsortiert"); self.e.push_soon()

    # Vorschläge im Fenster
    def hinted(self, ids):
        self.main.hints_changed(); hs = [h for h in (self.main.store.one("SELECT * FROM hints WHERE id=?", i) for i in ids) if h and h["status"] in ("open", "done")]
        if hs:
            t = hs[0]["title"] if len(hs) == 1 else f"{len(hs)} Mails"; a = "Terminvorschlag" if len(hs) == 1 and hs[0]["kind"] == "event" and hs[0]["status"] == "open" else "Aufgabe angelegt" if all(h["status"] == "done" for h in hs) else "KI-Vorschlag"; self.main.say(f"{a}: {t}"); self.main.store.get("ai_notify", False) and self.main.notify(a, t)

    def ai_accept(self, i):
        ki.accept(self.main.store, i); self.main.say("Aufgabe angelegt"); self.main.hints_changed()

    def ai_edit(self, i):
        h = self.main.store.one("SELECT * FROM hints WHERE id=?", i); m = self.main.store.one("SELECT * FROM messages WHERE id=?", h["msg_id"]); t = self.main.tasks.edit(None, h["title"], ki.note(m, h["why"]) if m else h["why"], h["msg_id"], h["due"] or h["a"][:10], h["prio"])
        if t:
            self.main.store.update("hints", i, status="done", task_id=t, kind="task"); self.main.hints_changed()

    def ai_event(self, i):
        """Vorschlag im Terminfenster zeigen; eingetragen wird erst mit dem Speichern dort"""
        h = self.main.store.one("SELECT * FROM hints WHERE id=?", i); m = self.main.store.one("SELECT * FROM messages WHERE id=?", h["msg_id"]); a = b = None; full = False
        if h["a"]:
            a, b, full = datetime.fromisoformat(h["a"]), datetime.fromisoformat(h["b"]), len(h["a"]) <= 10
        elif h["due"]:
            a = datetime.fromisoformat(h["due"]); full = True
        e = self.main.cal.new_event(a, b, full, summary=h["title"], location=h["place"], description=ki.note(m, h["why"]) if m else h["why"], **bezug.link(self.main.store, h["msg_id"]))
        if e:
            t = self.main.store.one("SELECT start,end FROM events WHERE id=?", e); self.main.store.update("hints", i, kind="event", a=h["a"] or t["start"][:16], b=h["b"] or t["end"][:16]); ki.booked(self.main.store, i, e); self.main.say("Termin eingetragen"); self.main.hints_changed()

    def ai_show(self, i):
        e = self.main.store.one("SELECT e.* FROM events e JOIN hints h ON h.event_id=e.id WHERE h.id=?", i)
        if e:
            self.main.go(1); self.main.cal.goto(datetime.fromisoformat(e["start"][:10]).date())
        else:
            self.main.say("Diesen Termin gibt es nicht mehr.")

    def ai_drop(self, i, never=False):
        ki.drop(self.main.store, i, never); self.main.say("Vorschlag verworfen. Von diesem Absender kommt keiner mehr." if never else "Vorschlag verworfen"); self.main.hints_changed()

    def ai_undo(self, i):
        ki.undo(self.main.store, i); self.main.say("Aufgabe wieder gelöscht"); self.main.hints_changed()

    def ai_open(self, i):
        h = self.main.store.one("SELECT t.* FROM tasks t JOIN hints h ON h.task_id=t.id WHERE h.id=?", i); self.main.tasks.edit(h) if h else self.main.say("Diese Aufgabe gibt es nicht mehr.")

    def ai_check(self):
        """Markierte Mails sofort von der KI prüfen lassen"""
        ids = self.main.mail.all_ids()
        if not self.main.store.get("ai_on", False):
            self.main.settings("KI-Assistent"); return
        if not ids or self.main.engine.offline:
            self.main.say("Wähle zuerst eine Mail aus." if not ids else "Offline: Die KI ist nicht erreichbar."); return
        if len(ids) > 25 and not ask(self.main, "Mit KI prüfen", f"{len(ids)} Mails prüfen? Geprüft werden höchstens 100 auf einmal.", "Prüfen"):
            return
        self.main.say("Die KI prüft …" if len(ids) == 1 else f"Die KI prüft {min(100, len(ids))} Mails …")

        def work(_):
            out = []
            for i in ids[:100]:
                if self.main.engine.stop.is_set():
                    break
                out.append(ki.check_now(self.main.store, i))
            return out

        def done(rs):
            n = sum(bool(i) for i, _ in rs); self.main.hints_changed(); self.main.say((rs[0][1] or "Vorschlag gefunden") if len(rs) == 1 else f"{n} Vorschlag gefunden" if n == 1 else f"{n} Vorschläge gefunden")
            if len(rs) == 1 and not n:
                tell(self.main, "Mit KI prüfen", rs[0][1])
        background(self.main.store, work, done, lambda e: (self.main.hints_changed(), tell(self.main, "KI-Assistent", str(e) if isinstance(e, (ki.Pause, ki.Later)) else f"Fehlgeschlagen: {e}", True)))
