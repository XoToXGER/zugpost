"""Zwei-Wege-Abgleich der Kontakte mit Outlook (Microsoft Graph v1.0).

Für jeden verbundenen Kontakt hält clinks fest, wie er beim letzten Abgleich hier (mine) und dort (theirs) aussah. So ist klar, wer was geändert hat:
* Geänderte Felder wandern auf die andere Seite, unveränderte bleiben unberührt. Adressen und Nummern werden Eintrag für Eintrag zusammengeführt.
* Haben beide Seiten dasselbe Feld geändert, gilt Outlook; der hiesige Wert landet in den Notizen, damit nichts verloren geht.
* Outlook kennt mehr als Zugpost (Dienstlich, Privat, mehrere Anschriften). Geschrieben wird nur in die Fächer, die sich wirklich ändern.
* Viele Löschungen auf einmal werden angehalten, bis sie jemand bestätigt.
"""
import json, re, time, urllib.parse, uuid
from .gcal import GError

SCOPE = "https://graph.microsoft.com/Contacts.ReadWrite"
F = "id,changeKey,displayName,givenName,surname,emailAddresses,mobilePhone,homePhones,businessPhones,companyName,jobTitle,homeAddress,businessAddress,otherAddress,birthday,personalNotes"
KEYS = ("name", "first", "last", "org", "title", "address", "birthday", "notes", "emails", "phones")
LISTS = ("emails", "phones"); PLAIN = dict(name="displayName", first="givenName", last="surname", org="companyName", title="jobTitle", notes="personalNotes")
ADDR = ("homeAddress", "businessAddress", "otherAddress"); TEXT = dict(name="Name", first="Vorname", last="Nachname", org="Firma", title="Position", address="Adresse", birthday="Geburtstag")
MANY = 10
qt = lambda x: urllib.parse.quote(x, safe="")
num = lambda x: re.sub(r"^00", "+", re.sub(r"[^\d+]", "", x)) or x.strip().lower()


def migrate(s):
    s.db.execute("CREATE TABLE IF NOT EXISTS clinks(acc TEXT, uid TEXT, gid TEXT, etag TEXT, mine TEXT, theirs TEXT, PRIMARY KEY(acc,gid))")


def options(s, acc):
    """on: abgleichen, up: auch Kontakte dort anlegen, die es nur hier gibt"""
    return {"on": False, "up": False, **s.get("ms_contacts", {}).get(acc, {})}


def configure(s, acc, **kw):
    d = s.get("ms_contacts", {}); d[acc] = {**options(s, acc), **kw}; s.set("ms_contacts", d)


def forget(s, acc):
    """Verbindung lösen; die Kontakte bleiben auf beiden Seiten"""
    migrate(s); s.run("DELETE FROM clinks WHERE acc=?", acc); [s.set(k, {a: v for a, v in s.get(k, {}).items() if a != acc}) for k in ("ms_contacts", "ms_held")]


def held(s, acc):
    """Angehaltene Löschungen: (Anzahl, „hier“ oder „dort“ gelöscht) oder None"""
    return s.get("ms_held", {}).get(acc)


def allow(s, acc):
    h = s.get("ms_held", {}); h[acc] = "ok"; s.set("ms_held", h)


# --- Umwandlung --------------------------------------------------------------
def place(a):
    a = a or {}; c = " ".join(x for x in (a.get("postalCode"), a.get("city")) if x); return ", ".join(x.strip().replace("\r\n", ", ").replace("\n", ", ") for x in (a.get("street"), c, a.get("state"), a.get("countryOrRegion")) if x and x.strip())


def slot(e):
    return next((k for k in ADDR if place(e.get(k))), "homeAddress")


def read(e):
    """Graph-Kontakt -> Felder in Zugpost"""
    r = {k: (e.get(g) or "").replace("\r\n", "\n").strip() for k, g in PLAIN.items()}; r["emails"] = list(dict.fromkeys(a["address"].strip() for a in e.get("emailAddresses") or [] if a and (a.get("address") or "").strip())); r["phones"] = list(dict.fromkeys(p.strip() for p in [e.get("mobilePhone")] + (e.get("homePhones") or []) + (e.get("businessPhones") or []) if p and p.strip()))
    b = (e.get("birthday") or "")[:10]; r["birthday"] = b if re.fullmatch(r"\d{4}-\d\d-\d\d", b) and b > "0002" else ""; r["address"] = place(e.get(slot(e))); r["name"] = r["name"] or " ".join(x for x in (r["first"], r["last"]) if x) or r["org"] or (r["emails"] or r["phones"] or ["(ohne Namen)"])[0]; return r


def write(ch, e):
    """Geänderte Felder -> Graph. e: jetziger Stand dort, {} beim Anlegen"""
    g = {PLAIN[k]: v for k, v in ch.items() if k in PLAIN}
    if "emails" in ch:
        old = {a["address"].lower(): a for a in e.get("emailAddresses") or [] if a and a.get("address")}; g["emailAddresses"] = [old.get(m.lower()) or {"address": m, "name": ch.get("name") or e.get("displayName") or m} for m in ch["emails"][:3]]  # mehr als drei kennt Outlook nicht
    if "phones" in ch:
        want = {num(p): p for p in ch["phones"]}; keep = lambda L: [p for p in L or [] if p and want.pop(num(p), None)]; mob = (keep([e.get("mobilePhone")]) or [""])[0]; home, work = keep(e.get("homePhones")), keep(e.get("businessPhones"))
        for p in want.values():
            if not mob and (re.match(r"(\+49|0)1[5-7]", num(p)) or not e):
                mob = p
            elif len(home) < 2:
                home.append(p)
            elif len(work) < 2:
                work.append(p)
            elif not mob:
                mob = p
        g.update(mobilePhone=mob or None, homePhones=home, businessPhones=work)
    if "address" in ch:
        m = re.fullmatch(r"(.*?)[,\s]+(\d{4,5})\s+([^,]+)(?:,\s*(.+))?", ch["address"].strip()); g[slot(e)] = dict(street=m[1].strip(" ,"), postalCode=m[2], city=m[3].strip(), state="", countryOrRegion=(m[4] or "").strip()) if m else dict(street=ch["address"].strip(), postalCode="", city="", state="", countryOrRegion="")
    if "birthday" in ch:
        g["birthday"] = ch["birthday"] + "T11:59:00Z" if ch["birthday"] else None
    return g


def local(c):
    return {k: json.loads(c[k] or "[]") if k in LISTS else (c[k] or "").strip() for k in KEYS}


def store(f):
    return {k: json.dumps(f[k]) if k in LISTS else f[k] for k in KEYS}


def merge(L, M, R, T):
    """Dreiwegevergleich: (neuer Stand hier, was dorthin muss)"""
    out, lost = dict(R), []
    for k in KEYS:
        mine, theirs = L[k] != M[k], R[k] != T[k]
        if not theirs:
            out[k] = L[k]
        elif mine and k in LISTS:
            f = num if k == "phones" else str.lower; have = {f(x) for x in L[k]}; gone = {f(x) for x in M[k]} - have; there = {f(x) for x in R[k]}; out[k] = [x for x in R[k] if f(x) not in gone] + [x for x in L[k] if f(x) not in there and f(x) not in {f(y) for y in M[k]}]
        elif mine and L[k] and L[k] != R[k]:
            lost.append((k, L[k]))
    if lost:
        out["notes"] = "\n".join([out["notes"]] * bool(out["notes"]) + [v if k == "notes" else f"{TEXT[k]} bis zum Abgleich am {time.strftime('%d.%m.%Y')}: {v}" for k, v in lost])
    return out, {k: out[k] for k in KEYS if out[k] != R[k] and (L[k] != M[k] or R[k] != T[k] or k == "notes" and lost)}


def twin(a, r):
    """Beschreiben beide dieselbe Person, ohne sich zu widersprechen?"""
    if a == r:
        return True
    low = lambda x: " ".join(x.lower().split()); same = {x.lower() for x in a["emails"]} & {x.lower() for x in r["emails"]} or {num(x) for x in a["phones"]} & {num(x) for x in r["phones"]}
    return bool(same) and low(a["name"]) == low(r["name"]) and all(not a[k] or not r[k] or low(a[k]) == low(r[k]) for k in ("org", "title", "address", "birthday", "notes"))


# --- Abgleich ----------------------------------------------------------------
class People:
    def __init__(self, sync):
        self.y, self.s, self.acc, self.changed, self.errors = sync, sync.s, sync.acc, False, []; migrate(self.s)

    def listing(self, fields):
        fs = ["/me/contacts"] + [f"/me/contactFolders/{qt(f['id'])}/contacts" for f in self.y.every("/me/contactFolders?$select=id&$top=100")]; return {e["id"]: e for f in fs for e in self.y.every(f"{f}?$select={fields}&$top=200")}

    def get(self, gid):
        return self.y.http("GET", f"/me/contacts/{qt(gid)}?$select={F}")

    def row(self, uid):
        return self.s.one("SELECT * FROM contacts WHERE uid=?", uid)

    def keep(self, uid, e, mine):
        self.s.run("INSERT OR REPLACE INTO clinks VALUES(?,?,?,?,?,?)", self.acc, uid, e["id"], e["changeKey"], json.dumps(mine), json.dumps(read(e)))

    def put(self, uid, seen, new):
        """Hier speichern. Felder, die währenddessen bearbeitet wurden, bleiben und gehen beim nächsten Mal hinaus."""
        c = self.row(uid)
        if c:
            now = local(c); want = {k: new[k] if now[k] == seen[k] else now[k] for k in KEYS}; ch = {k: v for k, v in store(want).items() if want[k] != now[k]}
            if ch:
                self.s.update("contacts", c["id"], **ch); self.changed = True

    @staticmethod
    def ours(t, r):
        """Ist r der gerade angelegte Kontakt t, vielleicht dort schon weiter bearbeitet?"""
        a, b = {x.lower() for x in t["emails"]}, {x.lower() for x in r["emails"]}; return bool(a & b) and (a == b or t["name"] == r["name"]) or t["name"] == r["name"] and not (a and b)

    def add(self, e):
        r = read(e); u = str(uuid.uuid4()); self.s.insert("contacts", uid=u, **store(r)); self.keep(u, e, r); self.changed = True

    def update(self, uid, L, M, T, e):
        """Beide Seiten zusammenführen und den neuen gemeinsamen Stand merken"""
        new, ch = merge(L, M, read(e), T)
        if ch:
            g = write(ch, e); g.setdefault("displayName", new["name"]); self.y.http("PATCH", f"/me/contacts/{qt(e['id'])}", g); e = self.get(e["id"])
        self.put(uid, L, new); self.keep(uid, e, new)

    def run(self):
        s = self.s; all_ = s.all("SELECT * FROM clinks WHERE acc=?", self.acc); links = {r["gid"]: r for r in all_ if not r["gid"].startswith("neu-")}; sent = {r["uid"]: r for r in all_ if r["gid"].startswith("neu-")}; first = not links; there = self.listing(F if first else "id,changeKey")
        for c in s.all("SELECT id FROM contacts WHERE uid IS NULL OR uid=''"):
            s.update("contacts", c["id"], uid=str(uuid.uuid4()))
        here = {c["uid"]: local(c) for c in s.all("SELECT * FROM contacts")}; news = [i for i in there if i not in links]; edited = [i for i, r in links.items() if i in there and there[i]["changeKey"] != r["etag"]]
        if not first and len(news) + len(edited) > 20:
            there = self.listing(F)
        full = lambda i: there[i] if "displayName" in there.get(i, {}) else self.get(i)
        gone_here = [i for i, r in links.items() if r["uid"] not in here and i in there]; gone_there = [i for i, r in links.items() if i not in there and r["uid"] in here]; ok = held(s, self.acc) == "ok"; h = s.get("ms_held", {}); hold = None
        for L, side in ((gone_here, "hier"), (gone_there, "dort")):
            if len(L) > MANY and len(L) * 2 > len(links) and not ok:
                hold = [len(L), side]; self.errors.append(f"{len(L)} Kontakte wurden {'in Outlook' if side == 'dort' else 'hier'} gelöscht. Zur Sicherheit wartet Zugpost, bis du das unter Kalender > „Outlook verbinden“ bestätigst."); L.clear()
        h.pop(self.acc, None); hold and h.update({self.acc: hold}); s.set("ms_held", h)
        for i, r in links.items():
            if self.y.stop.is_set():
                return self
            M, T = json.loads(r["mine"]), json.loads(r["theirs"]); L = here.get(r["uid"])
            try:
                if i not in there and L is None:
                    s.run("DELETE FROM clinks WHERE acc=? AND gid=?", self.acc, i)
                elif i in gone_there:
                    s.run("DELETE FROM clinks WHERE acc=? AND gid=?", self.acc, i)
                    if L == M:
                        s.run("DELETE FROM contacts WHERE uid=?", r["uid"]); self.changed = True; here.pop(r["uid"])
                    else:
                        self.errors.append(f"„{L['name']}“ wurde in Outlook gelöscht, hier aber geändert. Der Kontakt bleibt hier.")
                elif i in gone_here:
                    e = self.get(i); s.run("DELETE FROM clinks WHERE acc=? AND gid=?", self.acc, i)
                    if read(e) == T:
                        self.y.http("DELETE", f"/me/contacts/{qt(i)}")
                    else:  # dort inzwischen geändert: nicht löschen, sondern zurückholen
                        self.add(e)
                elif L is not None and i in there and (L != M or there[i]["changeKey"] != r["etag"]):
                    self.update(r["uid"], L, M, T, full(i))
            except GError as x:
                if x.temporary:
                    raise
                if x.status != 404:
                    self.errors.append(f"Kontakt „{(L or M)['name']}“: {x.message or x.reason or x.status}")
        used = {r[0] for r in s.all("SELECT uid FROM clinks WHERE gid NOT LIKE 'neu-%'")}; free = {u: L for u, L in here.items() if u not in used}
        for i in news:
            if self.y.stop.is_set():
                return self
            try:
                e = full(i)
            except GError as x:
                if x.temporary or x.status != 404:
                    raise
                continue
            r = read(e); u = next((u for u, p in sent.items() if self.ours(json.loads(p["theirs"]), r)), None)
            if u:  # selbst angelegt, nur die Antwort kam nie an
                p = sent.pop(u); L = free.pop(u, None); M, T = json.loads(p["mine"]), json.loads(p["theirs"]); self.keep(u, e, M) if L is None else self.update(u, L, M, T, e); s.run("DELETE FROM clinks WHERE acc=? AND gid=?", self.acc, p["gid"]); continue
            u = next((u for u, L in free.items() if twin(L, r)), None)
            if not u:
                self.add(e); continue
            L = free.pop(u); f = {k: list(L[k]) for k in LISTS}; [f[k].extend(x for x in r[k] if (num(x) if k == "phones" else x.lower()) not in {num(y) if k == "phones" else y.lower() for y in L[k]}) for k in LISTS]; new = {**{k: L[k] or r[k] for k in KEYS}, **f}; ch = {k: new[k] for k in KEYS if new[k] != r[k] and not (k not in LISTS and r[k]) and not (k in LISTS and len(new[k]) == len(r[k]))}
            if ch:
                g = write(ch, e); g.setdefault("displayName", r["name"]); self.y.http("PATCH", f"/me/contacts/{qt(i)}", g); e = self.get(i)
            self.put(u, L, new); self.keep(u, e, new)
        for p in sent.values():  # kam dort nie an
            s.run("DELETE FROM clinks WHERE acc=? AND gid=?", self.acc, p["gid"])
        if options(s, self.acc)["up"]:
            for u, L in free.items():
                if self.y.stop.is_set():
                    return self
                try:
                    g = write({k: v for k, v in L.items() if v}, {}); s.run("INSERT OR REPLACE INTO clinks VALUES(?,?,?,'',?,?)", self.acc, u, "neu-" + u, json.dumps(L), json.dumps(read(g))); e = self.y.http("POST", "/me/contacts", g); self.keep(u, self.get(e["id"]), L); s.run("DELETE FROM clinks WHERE acc=? AND gid=?", self.acc, "neu-" + u)
                except GError as x:
                    if x.temporary:
                        raise
                    s.run("DELETE FROM clinks WHERE acc=? AND gid=?", self.acc, "neu-" + u); self.errors.append(f"Kontakt „{L['name']}“ ließ sich in Outlook nicht anlegen: {x.message or x.reason or x.status}")
        return self
