"""Updates, Google-Anmeldung, KI-Vorschläge und Sortieren für die App"""
import json, os, re, threading, time
from types import SimpleNamespace
from urllib.parse import urlsplit
from zugpost import VERSION, gcal, ki, mailutil as mu, net, sorter, update as U
from .api import A, api
from .events import Ask

J = lambda rows: [dict(r) for r in rows]


# --- Updates -------------------------------------------------------------------
@api
def update_check(start=False):
    """start: beim Öffnen der App, höchstens alle sechs Stunden und ohne Fehlermeldung"""
    if start and (not A.s.get("update_start", True) or A.m.offline or time.time() - A.s.get("update_seen", 0) < 6 * 3600):
        return None
    try:
        u = U.check()
    except U.Problem as e:
        if start:
            return None
        raise Ask(str(e))
    A.s.set("update_seen", int(time.time())); A.update = u
    return dict(version=u["version"], notes=U.news(u["notes"]), size=u.get("size", 0), can=bool(u["name"]), page=U.PAGE, now=VERSION) if u else dict(version="", now=VERSION)


@api
def update_load():
    u = getattr(A, "update", None)
    if not u or not u["name"]:
        raise Ask("Bitte zuerst nach Updates suchen.")
    A.halt = threading.Event(); last = [-1]

    def note(p):
        p = int(p)
        if p != last[0]:
            last[0] = p; A.m.emit("update", p)
    try:
        p = U.download(SimpleNamespace(dir=_dir()), u, note, A.halt.is_set)
    except U.Problem as e:
        raise Ask(str(e))
    return dict(path=str(p)) if p else None


@api
def update_stop():
    h = getattr(A, "halt", None); h and h.set()


def _dir():
    from pathlib import Path
    d = Path(A.cache); d.mkdir(parents=True, exist_ok=True); return d


# --- Google --------------------------------------------------------------------
@api
def google_state():
    return dict(client=bool(gcal.client(A.s)), state=A.g["state"] if A.g else "", error=A.g["error"] if A.g else "")


@api
def google_client(path):
    from .api import own_file
    gcal.save_client(*gcal.read_client(own_file(path))); os.remove(path); return google_state()


@api
def google_begin(email):
    if not mu.valid_address(email.strip()):
        raise Ask("Bitte zuerst die E-Mail-Adresse eintragen.")
    c = gcal.client(A.s)
    if not c:
        raise Ask("Es fehlt die Zugangsdatei von Google.")
    google_cancel(); lo = gcal.Login(*c, email.strip(), True, False); me = A.g = dict(state="wait", error="", email=email.strip().lower(), login=lo, client=c, token="")

    def wait():
        try:
            me.update(token=lo.wait()["refresh_token"], state="ok")
        except (gcal.GAuthError, gcal.GError) as e:
            me.update(state="error", error=str(e))
        except Exception as e:
            me.update(state="error", error=net.friendly(e))
        A.g is me and A.m.emit("google", google_state())
    threading.Thread(target=wait, daemon=True).start(); return dict(url=lo.url)


@api
def google_cancel():
    g, A.g = A.g, None
    if g and g["state"] == "wait":
        g["login"].cancelled = True


def google_save(d, i):
    """Konto mit Google-Anmeldung prüfen und speichern"""
    s = A.s; d["username"] = d.get("username", "").strip() or d["email"]; d["name"] = d.get("name", "").strip() or d["email"]; d["auth"] = "google"; t = A.g if A.g and A.g["state"] == "ok" and A.g["email"] == d["email"].lower() else None
    if not t and not (i and s.one("SELECT 1 FROM accounts WHERE id=? AND auth='google'", i) and net.secret_get(f"oauth-{i}")):
        raise Ask("Bitte zuerst bei Google anmelden.")
    k = "neu" if t else i; ref = json.dumps(dict(client_id=t["client"][0], client_secret=t["client"][1], refresh_token=t["token"])) if t else ""; clear = lambda: (net._memory.pop("oauth-neu", None), net._tokens.pop("neu", None))
    if t:
        net._tokens.pop("neu", None); net._memory["oauth-neu"] = ref
    try:
        x = dict(d, id=k, owner=0, smtp_user="", oauth_client=""); net.imap_connect(x).logout(); net.smtp_connect(x).quit()
    except Exception:
        clear(); raise
    clear()
    if i:
        s.update("accounts", i, **d)
    else:
        d.setdefault("color", ["#2f6f8f", "#b8412f", "#4f7f3a", "#76508f", "#a8761a"][s.one("SELECT COUNT(*) FROM accounts WHERE kind='imap'")[0] % 5]); i = s.insert("accounts", kind="imap", **d)
    kept = True
    if t:
        kept = net.secret_set(f"oauth-{i}", ref); net._tokens.pop(i, None); net.secret_del(f"pw-{i}"); A.g = None
    A.m.sync([i]); return dict(id=i, kept=kept)


# --- KI-Assistent ----------------------------------------------------------------
AI = {"ai_on": bool, "ai_accounts": list, "ai_auto": bool, "ai_model": str, "ai_limit": float, "ai_workspace": str, "ai_names": str, "ai_skip_private": bool, "ai_notify": bool, "ai_never": list, "ai_known": bool, "ai_auto_mails": bool, "ai_optout": list, "ai_sign": bool, "ai_notice": str}


@api
def ai_get():
    s = A.s; g = s.get; return dict(on=g("ai_on", False), accounts=g("ai_accounts", []), auto=g("ai_auto", False), key=bool(net.secret_get("ai-key")), model=g("ai_model", ki.MODELS[0][0]), models=ki.MODELS, limit=g("ai_limit", 2), workspace=g("ai_workspace", ""), usage=ki.usage(s), names=g("ai_names", ""), skip_private=g("ai_skip_private", True), notify=g("ai_notify", False), never=g("ai_never", []), known=g("ai_known", False), auto_mails=ki.auto_mails(s), optout=g("ai_optout", []), sign=g("ai_sign", True), notice=g("ai_notice", "") or ki.NOTICE, state=A.m.ai_state)


@api
def ai_set(key, value):
    if key not in AI:
        raise Ask("Diese Einstellung gibt es nicht.")
    v = AI[key](value)
    if key == "ai_notice":
        v = v.strip()
        if v and not ki.WISH.search(v):
            raise Ask("Der Text muss „keine KI gewünscht“ enthalten, sonst wissen Empfänger nicht, was sie schreiben sollen.")
        v = "" if v == ki.NOTICE else v
    if key == "ai_on" and v:
        A.s.set("ai_since", int(time.time()))
    A.s.set(key, v.strip() if isinstance(v, str) else v); A.m.ai_reset(); key == "ai_on" and A.m.emit("changed")


@api
def ai_key(value=""):
    """Schlüssel in den Schlüsselspeicher legen oder entfernen; gelesen wird er nie zurückgegeben"""
    v = value.strip()
    if not v:
        net.secret_del("ai-key"); return dict(kept=True)
    kept = net.secret_set("ai-key", v); A.m.ai_reset(); return dict(kept=kept)


def _ai(fn, *a):
    try:
        return fn(*a)
    except (ki.Pause, ki.Later) as e:
        raise Ask(str(e))
    except (ValueError, TypeError, KeyError, AttributeError):
        raise Ask("Die KI hat keine brauchbare Antwort geliefert. Ein größeres Modell hilft meistens.")


@api
def ai_test():
    r = _ai(ki.probe, A.s); A.m.ai_reset(); return dict(r, level=ki.NAME[r["prio"]])


def _hint(h):
    return dict(h, level=ki.NAME.get(h["prio"], "Mittel"), when=ki.when(h) if h["kind"] == "event" else "")


@api
def hints():
    return [_hint(h) for h in ki.pending(A.s)[:100]]


@api
def hint_do(what, id=0):
    s = A.s; r = None
    if what == "accept":
        r = ki.accept(s, id)
    elif what == "done":  # nach dem Bearbeiten von Hand: Aufgabe gibt es schon
        s.update("hints", id[0], status="done", task_id=id[1], kind="task")
    elif what == "event":  # der Termin ist gespeichert, eventuell im Kalender des Handys
        ki.booked(s, id)
    elif what in ("drop", "never"):
        ki.drop(s, id, what == "never")
    elif what == "undo":
        ki.undo(s, id)
    elif what == "clear":
        [ki.drop(s, h["id"]) for h in ki.pending(s)]
    A.m.emit("changed"); return r


@api
def ai_check(ids):
    if not A.s.get("ai_on", False):
        raise Ask("Der KI-Assistent ist ausgeschaltet.")
    if A.m.offline:
        raise Ask("Offline: Die KI ist nicht erreichbar.")
    n, why = 0, ""
    for i in ids[:25]:
        h, t = _ai(ki.check_now, A.s, i); n += bool(h); why = t or why
    A.m.emit("changed"); return dict(n=n, text=why)


@api
def ai_scan(days=7):
    """Vorhandene Mails auf Wunsch prüfen, höchstens 40 auf einmal"""
    if not A.s.get("ai_on", False) or not A.s.get("ai_accounts", []):
        raise Ask("Schalte zuerst unter Einstellungen > KI-Assistent die KI ein und hake ein Konto an.")
    if A.m.offline:
        raise Ask("Offline: Die KI ist nicht erreichbar.")
    r = _ai(ki.scan, A.s, int(days), A.m.stop.is_set, lambda p: None, 40); A.m.emit("changed"); return r


@api
def scan_info(text="", lines=None):
    """lines: je Seite die erkannten Zeilen mit ihrer Lage, daraus entsteht der Text in Lesereihenfolge"""
    name = ""
    if lines:
        from zugpost.layout import arrange, title
        name = title(lines)
        text = "\n\n".join(t for t in map(arrange, lines) if t)
    return dict(text=text, title=name or ki.guess(text), accounts=[dict(id=a["id"], name=a["name"]) for a in A.s.all("SELECT * FROM accounts WHERE kind='imap' AND owner=0 AND enabled=1 ORDER BY position,id")], account=A.s.get("scan_account", 0))


@api
def scan_save(path, text, title, account):
    """Eingescannten Brief als Nachricht im Ordner „Post“ ablegen; der PC holt ihn mit dem nächsten Abgleich"""
    from .api import own_file
    s = A.s; a = s.one("SELECT * FROM accounts WHERE id=? AND kind='imap' AND owner=0", int(account))
    if not a:
        raise Ask("Wähle ein E-Mail-Konto aus.")
    with open(own_file(path), "rb") as f:
        pdf = f.read(25_000_001)
    if len(pdf) > 15_000_000:
        raise Ask("Der Scan ist größer als 15 MB, das nehmen viele Anbieter nicht an. Scanne den Brief in mehreren Teilen.")
    try:
        fid = sorter.ensure(s, a["id"], ki.POST)[0]
    except Exception:  # offline oder der Server erlaubt keine neuen Ordner
        fid = (s.folder_by_role(a["id"], "inbox") or {"id": 0})["id"]
        if not fid:
            raise Ask("Der Ordner „Post“ lässt sich gerade nicht anlegen. Versuch es mit Internetverbindung noch einmal.")
    i, _ = s.add_message(fid, ki.letter(s, a, title, text, pdf), None, 1); s.op(i, "append"); s.set("scan_account", a["id"]); ki.queue(s, [i]); A.m.push_soon(); A.m.ai(); A.m.emit("changed")
    return dict(id=i, folder=s.one("SELECT name FROM folders WHERE id=?", fid)[0])


def bars(mid):
    """Vorschläge von KI und Sortier-Assistent über einer Mail"""
    s = A.s; out = []; h = s.one("SELECT * FROM hints WHERE msg_id=?", mid)
    if h and (h["status"] == "open" or h["status"] == "done" and s.one("SELECT 1 FROM tasks WHERE id=? AND done=0", h["task_id"])):
        ev = h["kind"] == "event"; due = "Termin " + ki.when(h) + (f", {h['place']}" if h["place"] else "") if ev else ("Fällig " + "{2}.{1}.".format(*h["due"].split("-"))) if h["due"] else "Ohne Frist"; done = h["status"] == "done"
        out.append(dict(text=("Aufgabe angelegt: " if done else "") + f"{h['title']}\n{ki.NAME.get(h['prio'], 'Mittel')} · {due}" + (f" · {h['why']}" if h["why"] else ""), kind="ai", hint=_hint(h), buttons=[["Rückgängig", "h:undo"]] if done else [["Termin eintragen …", "h:cal"], ["Als Aufgabe …", "h:edit"], ["Verwerfen", "h:drop"]] if ev else [["Aufgabe anlegen", "h:accept"], ["Bearbeiten …", "h:edit"], ["Als Termin …", "h:cal"], ["Verwerfen", "h:drop"]]))
    r = sorter.of(s, mid)
    if r:
        n = r["fname"][len(sorter.prefix(s, r["aid"])):]; out.append(dict(text=f"In „{n}“ einsortieren?", kind="ai", buttons=[["Verschieben", "s:yes"], [f"Immer „{n}“", "s:auto"], ["Nein", "s:no"]]))
    return out


# --- Sortier-Assistent --------------------------------------------------------------
@api
def sort_get():
    s = A.s; fs = []
    for a in s.all("SELECT * FROM accounts WHERE kind='imap' ORDER BY position,id"):
        fs += [dict(id=i, name=k, account=a["name"], mode=sorter.mode(s, i)) for k, i in sorter.folders(s, a["id"]).items() if str(i) in s.get("sort_modes", {}) or s.one("SELECT 1 FROM sortmap WHERE folder_id=?", i)]
    return dict(folders=fs[:120], learned=J(s.all("SELECT s.account_id account,s.sender,f.name FROM sortmap s JOIN folders f ON f.id=s.folder_id ORDER BY s.sender LIMIT 500")), undo=len(s.get("sort_last", {}).get("moves", [])), open=len(sorter.pending(s)))


@api
def sort_plan(account, pending=False):
    A.halt_sort = halt = threading.Event()
    if pending:
        return dict(groups=[dict(g, mode=sorter.mode(A.s, g["fid"])) for g in sorter.open_plan(A.s, account)], rest=0, ai=False)
    A.m.offline or A.m.sync([account], True, 20)
    ps, rest = _ai(sorter.plan, A.s, account, lambda t: A.m.emit("sort", t), lambda: halt.is_set() or A.m.stop.is_set())
    return dict(groups=[dict(p, mode=sorter.mode(A.s, p["fid"]) if p["fid"] else "ask") for p in ps], rest=rest, ai=sorter.ai_ready(A.s, account), stopped=halt.is_set())


@api
def sort_stop():
    h = getattr(A, "halt_sort", None); h and h.set()


@api
def sort_apply(account, groups):
    if A.m.offline:
        raise Ask("Dafür muss Zugpost online sein, weil Ordner auf dem Server angelegt werden.")
    try:
        n, made = sorter.apply(A.s, account, groups, lambda t: A.m.emit("sort", t))
    except ValueError as e:
        raise Ask(str(e))
    A.m.push_soon(); A.m.emit("changed"); return dict(n=n, made=made)


@api
def sort_undo():
    n = sorter.undo(A.s); A.m.push_soon(); A.m.emit("changed"); return n


@api
def sort_do(id, what):
    """Vorschlag über einer geöffneten Mail beantworten"""
    from .api import shift
    s = A.s; r = sorter.of(s, id)
    if not r:
        return 0
    if what == "no":
        sorter.drop(s, id); A.m.emit("changed"); return 0
    if what == "auto":
        sorter.set_mode(s, r["folder_id"], "auto"); sorter.remember(s, r["aid"], r["sender"], r["folder_id"])
    n = shift([id], r["folder_id"], True); A.m.push_soon(); A.m.emit("changed"); return n


@api
def sort_mode(id, mode):
    if mode in ("auto", "ask", "off"):
        sorter.set_mode(A.s, id, mode)


@api
def sort_forget(account, sender):
    A.s.run("DELETE FROM sortmap WHERE account_id=? AND sender=?", account, sender)


# --- Verknüpfungen ---------------------------------------------------------------
@api
def link_check(id, url):
    from .api import content
    return dict(why=mu.link_warning(content(id)[2].html, url) if re.match("(?i)https?:", url) else "", host=urlsplit(url).hostname or "")
