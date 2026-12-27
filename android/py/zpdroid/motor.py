"""Abruf, Postausgang und Erinnerungen fürs Handy: dieselben Regeln wie auf dem PC, aber ohne Oberfläche."""
import json, threading, time
from datetime import datetime, timedelta
from zugpost import extras, ical, ki, mailutil as mu, net, rules, sorter


class Motor:
    def __init__(self, store, bridge):
        self.s, self.b = store, bridge; self.stop = threading.Event(); self.running, self.again, self.idlers = {}, set(), {}
        self.lock = threading.RLock(); self.out = threading.Lock(); self.tick_lock = threading.Lock(); self.kick = threading.Event(); self.state, self.next_feeds, self.next_ics = {}, 0, 0; self.ai_run, self.ai_after, self.ai_state, self.reading = False, 0, "", lambda: 0
        if store.get("ai_kind") == "local":  # die lokale KI gibt es nur am PC; ohne neue Zustimmung geht nichts an einen anderen Dienst
            store.set("ai_on", False); store.set("ai_kind", "claude"); store.set("ai_own", False)
        for r in store.all("SELECT id FROM outbox WHERE status='sendet'"):
            store.update("outbox", r[0], status="Fehler", error="Zugpost wurde beim Senden beendet. Bitte im Ordner „Gesendet“ prüfen, ob die Nachricht schon angekommen ist.")
        threading.Thread(target=self.loop, daemon=True).start()

    def emit(self, what, data=None):
        self.b.emit(json.dumps({"ev": what, "data": data}))

    def bg(self, fn, *a):
        def work():
            try:
                fn(*a)
            except Exception as e:
                self.emit("error", net.friendly(e))
            finally:
                self.s.close()
        t = threading.Thread(target=work, daemon=True); t.start(); return t

    @property
    def offline(self):
        return self.s.get("offline", False)

    # --- Abruf ----------------------------------------------------------
    def accounts(self):
        return self.s.all("SELECT * FROM accounts WHERE kind='imap' AND enabled=1 ORDER BY position,id")

    def sync(self, only=None, quick=False, wait=0):
        """only: Konto-IDs; quick: nur Posteingänge; wait: höchstens so viele Sekunden auf das Ende warten"""
        if self.offline or self.stop.is_set():
            return
        ts = []
        for a in self.accounts():
            if only is not None and a["id"] not in only:
                continue
            with self.lock:
                if a["id"] in self.running:
                    self.again.add(a["id"]); ts.append(self.running[a["id"]][1]); continue
                ev = threading.Event(); t = threading.Thread(target=self.one, args=(dict(a), quick, ev), daemon=True); self.running[a["id"]] = (ev, t)
            t.start(); ts.append(t)
        end = time.time() + wait
        for t in ts if wait else ():
            t.join(max(0, end - time.time()))

    def one(self, a, quick, ev):
        i = a["id"]; self.emit("busy", True)
        try:
            new = net.Syncer(self.s, a, lambda t: self.emit("progress", t), lambda f: self.emit("changed"), ev).run(quick); keep = rules.apply(self.s, new); extras.autoreply(self.s, keep)
            try:
                ki.queue(self.s, keep + ki.scans(self.s, a["id"])); sorter.incoming(self.s, keep)
            except Exception:  # die KI darf den Abruf nie stören
                import traceback; traceback.print_exc()
            self.state[i] = dict(ok=True, text=f"Abgeglichen um {datetime.now():%H:%M}", time=int(time.time())); self.arrived(keep)
        except Exception as e:
            first = self.state.get(i, {}).get("ok", True); self.state[i] = dict(ok=False, text=net.friendly(e), time=int(time.time()))
            if first and isinstance(e, net.AuthError):
                self.b.notify(json.dumps([dict(kind="error", title=a["name"], text=net.friendly(e), id=-i)]))
        finally:
            with self.lock:
                self.running.pop(i, None); more = i in self.again; self.again.discard(i); idle = not self.running
            self.emit("busy", not idle); self.emit("changed"); self.kick.set()
        if more and not self.stop.is_set():
            self.sync([i], self.s.one("SELECT 1 FROM ops WHERE account_id=?", i) is None)
        self.state.get(i, {}).get("ok") and self.push_soon()  # was Regeln verschoben haben, gleich an den Server geben
        self.idle(); self.sort_ready(); self.ai(); self.s.close()

    # --- KI und Sortieren -----------------------------------------------
    def ai_reset(self):
        """Nach geänderten Einstellungen sofort neu versuchen"""
        self.ai_after, self.ai_state = 0, ""; self.ai()

    def ai(self):
        with self.lock:
            if self.ai_run or self.offline or self.stop.is_set() or time.time() < self.ai_after or not self.s.get("ai_on", False) or not self.s.one("SELECT 1 FROM hints WHERE status='wait' UNION SELECT 1 FROM sorts WHERE status='wait' AND ?", int(self.s.get("sort_on", False))):
                return
            self.ai_run = True
        halt = lambda: self.stop.is_set() or self.offline

        def work():
            try:
                new = ki.work(self.s, halt); sorter.judge(self.s, halt); self.ai_state = ""; self.hinted(new); self.sort_ready()
            except (ki.Pause, ki.Later) as e:  # zum Beispiel unterwegs, wenn die eigene KI nur zu Hause erreichbar ist
                first = not self.ai_state; self.ai_state = str(e); self.ai_after = time.time() + (3600 if isinstance(e, ki.Pause) else 300); first and isinstance(e, ki.Pause) and self.emit("error", "KI-Assistent: " + str(e))
            finally:
                self.ai_run = False; self.emit("changed")
        self.bg(work)

    def hinted(self, ids):
        hs = [h for h in (self.s.one("SELECT * FROM hints WHERE id=?", i) for i in ids) if h and h["status"] in ("open", "done")]
        if hs and self.s.get("ai_notify", False):
            hide = self.s.get("notify_hide", False); done = all(h["status"] == "done" for h in hs); self.b.notify(json.dumps([dict(kind="hint", id=-500000, title="Aufgabe angelegt" if done else "Terminvorschlag" if len(hs) == 1 and hs[0]["kind"] == "event" else "Vorschlag der KI", text="" if hide else hs[0]["title"] if len(hs) == 1 else f"{len(hs)} Mails")]))

    def sort_ready(self):
        """Mails für freigeschaltete Ordner verschieben; die geöffnete bleibt liegen"""
        n = sorter.run_ready(self.s, (self.reading(),))
        if n:
            self.emit("changed"); self.emit("toast", f"{n} Mail{'s' * (n != 1)} einsortiert"); self.push_soon()

    def push_soon(self):
        """Lokale Änderungen kurz sammeln und dann hochladen."""
        if self.offline or not self.s.one("SELECT 1 FROM ops"):
            return
        with self.lock:
            t = getattr(self, "timer", None); t and t.cancel(); self.timer = threading.Timer(3, lambda: self.bg(lambda: self.sync([r[0] for r in self.s.all("SELECT DISTINCT account_id FROM ops")], True))); self.timer.daemon = True; self.timer.start()

    def arrived(self, ids):
        if not ids:
            return
        self.auto_answer(ids); out = []; own = {a[0].lower() for a in self.s.all("SELECT email FROM accounts WHERE kind='imap'")}; quiet = set(self.s.get("quiet_accounts", [])); alert = set(self.s.get("alerts", []))
        for i in ids[-30:]:
            m = self.s.one("SELECT m.*,f.role,f.account_id FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.id=? AND m.deleted=0 AND m.seen=0", i)
            if m and m["sender"] not in own and m["role"] not in ("junk", "trash", "sent") and (m["account_id"] not in quiet or i in alert):
                hide = self.s.get("notify_hide", False); out.append(dict(kind="mail", id=i, title="Neue Nachricht" if hide else m["sender_name"] or m["sender"], text="" if hide else m["subject"] or "(kein Betreff)", more="" if hide else m["preview"], account=m["account_id"], when=m["date"]))
        self.s.set("alerts", []); out and self.s.get("notify", True) and self.b.notify(json.dumps(out))

    def auto_answer(self, ids):
        if self.s.get("auto_invites", ""):
            from .events import Cal
            Cal(self).auto_answer(ids)

    def idle(self):
        """Dauerverbindungen nur, wenn „Sofort“ gewählt ist und der Hintergrunddienst läuft."""
        on = self.s.get("fetch", "push") == "push" and not self.offline and not self.stop.is_set(); want = {}
        for a in self.accounts() if on else ():
            if net.is_pop(a):
                continue
            f = self.s.folder_by_role(a["id"], "inbox")
            if f:
                want[a["id"]] = dict(a, inbox=f["path"])
        with self.lock:
            for i, d in list(self.idlers.items()):
                if want.get(i) != d.acc:
                    d.end(); del self.idlers[i]
            for i, a in want.items():
                if i not in self.idlers:
                    d = self.idlers[i] = net.Idler(a, lambda i=i: self.sync([i], True)); d.start()

    # --- Senden ---------------------------------------------------------
    def loop(self):
        while not self.stop.is_set():
            try:
                self.outbox(); n = self.s.one("SELECT MIN(send_at) FROM outbox WHERE status='wartet'")[0]
            except Exception as e:
                n = time.time() + 30; self.emit("error", net.friendly(e))
            self.kick.wait(min(60, max(.3, n - time.time())) if n and not self.offline else 60); self.kick.clear()

    def outbox(self):
        while not self.offline and not self.stop.is_set():
            with self.out:
                o = self.s.one("SELECT * FROM outbox WHERE status='wartet' AND send_at<=? ORDER BY send_at,id", int(time.time()))
                if not o:
                    return
                self.s.run("UPDATE outbox SET status='sendet' WHERE id=? AND status='wartet'", o["id"]); self.emit("changed"); self.send(o)

    def send(self, o):
        a = self.s.one("SELECT * FROM accounts WHERE id=?", o["account_id"])
        try:
            if not a:
                raise net.AuthError("Das Konto gibt es nicht mehr.")
            raw, who = bytes(o["raw"]), o["sender"]; me = a["behalf"] and self.s.one("SELECT * FROM accounts WHERE id=?", a["owner"])
            if me:
                raw = b"Sender: " + mu.header_address((me["realname"], me["email"])) + b"\r\n" + raw; who = me["email"]
            ref = net.send_raw(a, who, json.loads(o["rcpts"]), raw, bool(o["dsn"]))
        except Exception as e:
            t = net.friendly(e); self.s.update("outbox", o["id"], status="Fehler", error=t); self.b.notify(json.dumps([dict(kind="error", id=-1000 - o["id"], title="Nicht gesendet: " + (o["subject"] or "(kein Betreff)"), text=t)])); self.emit("changed"); self.emit("error", f"„{o['subject']}“ wurde nicht gesendet und liegt im Postausgang.\n{t}"); return
        if a["save_sent"]:
            f = self.s.role_folder(a["id"], "sent"); m, _ = self.s.add_message(f["id"], bytes(o["raw"]), seen=1); self.s.op(m, "append")
        if o["reply_to"] and self.s.one("SELECT 1 FROM messages WHERE id=?", o["reply_to"]):
            self.s.set_flag(o["reply_to"], "answered", True)
        if o["draft_id"] and self.s.one("SELECT 1 FROM messages WHERE id=?", o["draft_id"]):
            self.s.expunge(o["draft_id"])
        self.s.run("DELETE FROM outbox WHERE id=?", o["id"]); self.emit("changed"); self.emit("toast", "Gesendet"); self.push_soon()
        if ref:
            self.emit("error", "Nicht zugestellt an: " + ", ".join(ref))

    def enqueue(self, acc, msg, rcpts, at=None):
        self.s.insert("outbox", account_id=acc["id"], raw=msg.as_bytes(), sender=acc["email"], rcpts=json.dumps(rcpts), subject=mu.hdr(msg, "Subject"), send_at=at or int(time.time())); self.kick.set(); self.emit("changed")

    # --- Zeitgesteuertes ------------------------------------------------
    def tick(self):
        """Fällige Erinnerungen, zurückgestellte Mails, Archivieren, Feeds. Liefert die Zeit des nächsten Weckers."""
        with self.tick_lock:
            w = rules.wake_snoozed(self.s)
            if w:
                self.emit("changed"); self.arrived(w)
            now = datetime.now(); due = []
            for e in self.s.all("SELECT * FROM events WHERE reminder>=0 AND calendar_id IN (SELECT id FROM calendars WHERE visible=1)"):
                for a, b, _ in ical.expand(e, now - timedelta(minutes=30), now + timedelta(minutes=e["reminder"] + 1)):
                    t = int(a.timestamp())
                    if a - timedelta(minutes=e["reminder"]) <= now and t > (e["reminded"] or 0) and a > now - timedelta(minutes=30):
                        self.s.update("events", e["id"], reminded=t); due.append(dict(kind="event", id=e["id"], title=e["summary"] or "(ohne Titel)", text=("Ganztägig " + f"{a:%d.%m.}" if e["allday"] else f"{a:%H:%M} bis {b:%H:%M} Uhr" + ("" if a.date() == now.date() else f", {a:%d.%m.}")) + (f" · {e['location']}" if e["location"] else ""), day=a.date().isoformat()))
            for m in self.s.all("SELECT id,subject FROM messages WHERE remind>0 AND remind<=? AND flagged=1 AND deleted=0", int(time.time())):
                self.s.update("messages", m["id"], remind=0); due.append(dict(kind="follow", id=m["id"], title="Nachverfolgung", text=m["subject"] or "(kein Betreff)"))
            if self.s.get("task_remind", True) and now.hour >= self.s.get("task_hour", 9):
                for t in self.s.all("SELECT * FROM tasks WHERE done=0 AND due!='' AND due<=? AND reminded=0", now.date().isoformat()):
                    self.s.update("tasks", t["id"], reminded=1); due.append(dict(kind="task", id=t["id"], title="Aufgabe fällig", text=t["title"]))
            if due and self.s.get("remind", True):
                self.b.notify(json.dumps(due))
            if extras.auto_archive(self.s):
                self.emit("changed"); self.push_soon()
            if not self.offline and time.time() > self.next_feeds:
                self.next_feeds = self.next_ics = time.time() + 3600; self.bg(self.feeds); self.bg(self.fetch_calendars)
            self.ai(); self.kick.set(); return self.next_wake()

    def next_wake(self):
        now = datetime.now(); t = int(time.time()); c = [r[0] for q in ("SELECT MIN(snooze_until) FROM messages WHERE snooze_until>0 AND deleted=0", "SELECT MIN(remind) FROM messages WHERE remind>0 AND flagged=1 AND deleted=0", "SELECT MIN(send_at) FROM outbox WHERE status='wartet'") for r in self.s.all(q) if r[0]]
        for e in self.s.all("SELECT * FROM events WHERE reminder>=0 AND calendar_id IN (SELECT id FROM calendars WHERE visible=1)"):
            for a, _, _ in ical.expand(e, now, now + timedelta(days=2, minutes=e["reminder"])):
                w = int((a - timedelta(minutes=e["reminder"])).timestamp())
                if int(a.timestamp()) > (e["reminded"] or 0):
                    c.append(w); break
        r = self.s.one("SELECT MIN(due) FROM tasks WHERE done=0 AND due!='' AND reminded=0")[0]
        if r and self.s.get("task_remind", True):
            c.append(int((datetime.fromisoformat(r) + timedelta(hours=self.s.get("task_hour", 9))).timestamp()))
        return max(t + 1, min(c)) if c else 0

    def feeds(self):
        n = 0
        for r in self.s.all("SELECT * FROM feeds"):
            try:
                n += len(extras.store_feed(self.s, r["id"], extras.parse_feed(net.http(r["url"]))[1]))
            except Exception as e:
                self.s.update("feeds", r["id"], error=net.friendly(e)[:300])
        n and self.emit("changed")

    def fetch_calendars(self, only=None):
        from .events import FIELDS
        for c in self.s.all("SELECT * FROM calendars WHERE kind='ics'"):
            if only and c["id"] != only:
                continue
            try:
                t = net.http(c["url"]).decode("utf-8", "replace")
                if "BEGIN:VCALENDAR" not in t:
                    raise ValueError("Unter dieser Adresse liegt kein Kalender.")
                evs = [e for e in ical.parse_ics(t)[1] if not e.get("cancelled")]; self.s.db.execute("BEGIN IMMEDIATE")
                try:
                    self.s.run("DELETE FROM events WHERE calendar_id=?", c["id"])
                    for e in evs:
                        d = {k: e[k] for k in FIELDS if k in e}; d.update(calendar_id=c["id"], exdates=json.dumps(e["exdates"]), attendees=json.dumps(e["attendees"]), reminder=-1); self.s.insert("events", **d)
                    self.s.update("calendars", c["id"], error=""); self.s.db.execute("COMMIT")
                except BaseException:
                    self.s.db.execute("ROLLBACK"); raise
            except Exception as e:
                self.s.update("calendars", c["id"], error=net.friendly(e))
            self.emit("calendar")

    # --- Konten und Ende ------------------------------------------------
    def remove_account(self, i):
        [self.remove_account(r[0]) for r in self.s.all("SELECT id FROM accounts WHERE owner=?", i)]
        with self.lock:
            d = self.idlers.pop(i, None); r = self.running.get(i); self.again.discard(i)
        d and d.end()
        if r:
            r[0].set(); r[1].join(45)
        self.s.run("DELETE FROM outbox WHERE account_id=?", i); self.s.run("DELETE FROM ops WHERE account_id=?", i)
        for r in self.s.all("SELECT m.id FROM messages m JOIN folders f ON f.id=m.folder_id WHERE f.account_id=?", i):
            self.s.drop_message(r[0])
        self.s.run("DELETE FROM folders WHERE account_id=?", i); self.s.run("DELETE FROM accounts WHERE id=?", i); self.s.run("DELETE FROM pop WHERE account_id=?", i); self.s.run("DELETE FROM settings WHERE key=?", f"pop-{i}"); net.secret_del(f"pw-{i}"); net.secret_del(f"oauth-{i}"); self.state.pop(i, None)

    def shutdown(self, wait=10):
        self.stop.set(); self.kick.set(); self.idle(); t = getattr(self, "timer", None); t and t.cancel(); end = time.time() + wait
        with self.lock:
            rs = list(self.running.values())
        for ev, _ in rs:
            ev.set()
        for _, t in rs:
            t.join(max(0, end - time.time()))
