"""iCalendar und vCard: lesen, schreiben, Serien auflösen."""
import json, re, uuid
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from dateutil.rrule import rrulestr
from .plat import timezone_name

WIN = {"W. Europe Standard Time": "Europe/Berlin", "Central European Standard Time": "Europe/Warsaw", "Central Europe Standard Time": "Europe/Budapest",
       "Romance Standard Time": "Europe/Paris", "GMT Standard Time": "Europe/London", "Greenwich Standard Time": "Atlantic/Reykjavik", "UTC": "UTC",
       "E. Europe Standard Time": "Europe/Chisinau", "FLE Standard Time": "Europe/Kiev", "GTB Standard Time": "Europe/Bucharest", "Turkey Standard Time": "Europe/Istanbul",
       "Russian Standard Time": "Europe/Moscow", "Eastern Standard Time": "America/New_York", "Central Standard Time": "America/Chicago",
       "Mountain Standard Time": "America/Denver", "Pacific Standard Time": "America/Los_Angeles", "India Standard Time": "Asia/Kolkata",
       "China Standard Time": "Asia/Shanghai", "Tokyo Standard Time": "Asia/Tokyo", "AUS Eastern Standard Time": "Australia/Sydney"}


def local_tz_name():
    import os
    for get in (lambda: os.environ["TZ"].lstrip(":"), lambda: os.path.realpath("/etc/localtime").split("zoneinfo/")[1], timezone_name):
        try:
            n = get(); ZoneInfo(n); return n
        except Exception:
            pass
    return "UTC"


def zone(n):
    n = WIN.get(n, n)
    try:
        return ZoneInfo(n) if n else ZoneInfo(local_tz_name())
    except Exception:
        m = re.search(r"([A-Z]\w+/[A-Z]\w+)$", n or "")
        try:
            return ZoneInfo(m[1]) if m else ZoneInfo(local_tz_name())
        except Exception:
            return ZoneInfo(local_tz_name())


def unfold(t):
    return re.sub(r"\r?\n[ \t]", "", t).replace("\r\n", "\n").split("\n")


def unesc(s):
    return re.sub(r"\\(.)", lambda m: "\n" if m[1] in "nN" else m[1], s)


def esc(s):
    return (s or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")


def fold(line):
    out, b = [], line.encode()
    while len(b) > 73:
        i = 73
        while b[i] & 0xC0 == 0x80:
            i -= 1
        out.append(b[:i].decode()); b = b" " + b[i:]
    return "\r\n".join(out + [b.decode()])


def prop(line):
    """NAME;P=V:Wert -> (name, {p: v}, wert)"""
    q, i = False, -1
    for i, ch in enumerate(line):
        if ch == '"':
            q = not q
        elif ch == ":" and not q:
            break
    else:
        return None
    parts = re.findall(r'(?:[^;"]|"[^"]*")+', line[:i])
    if not parts:
        return None
    ps = {}
    for p in parts[1:]:
        k, _, v = p.partition("=")
        ps[k.upper()] = v.strip('"')
    return parts[0].upper().split(".")[-1], ps, line[i + 1:]


def _dt(v, ps):
    v = v.strip()
    if ps.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", v):
        return date(int(v[:4]), int(v[4:6]), int(v[6:8])).isoformat(), "", True
    d = datetime.strptime(v[:15], "%Y%m%dT%H%M%S")
    tz = "UTC" if v.endswith("Z") else (str(zone(ps["TZID"])) if ps.get("TZID") else local_tz_name())
    return d.isoformat(), tz, False


def _dur(v):
    m = re.fullmatch(r"([+-]?)P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", v.strip())
    if not m:
        return timedelta()
    w, d, h, mi, s = (int(x or 0) for x in m.groups()[1:])
    t = timedelta(weeks=w, days=d, hours=h, minutes=mi, seconds=s)
    return -t if m[1] == "-" else t


def parse_ics(text):
    """-> (methode, [event-dict])"""
    method, evs, cur, alarm, stack = "", [], None, None, []
    for line in unfold(text):
        p = prop(line)
        if not p:
            continue
        n, ps, v = p
        if n == "BEGIN":
            stack.append(v.upper())
            if v.upper() == "VEVENT":
                cur = dict(uid="", summary="", location="", description="", start=None, end=None, allday=0, tz="", rrule="", exdates=[], recurrence_id="",
                           reminder=-1, status="busy", private=0, category="", organizer="", attendees=[], sequence=0)
                dur = None
            continue
        if n == "END":
            if stack:
                stack.pop()
            if v.upper() == "VEVENT" and cur:
                if cur["start"]:
                    if not cur["end"]:
                        s = datetime.fromisoformat(cur["start"])
                        e = s + (dur if dur is not None else timedelta(days=1) if cur["allday"] else timedelta(0))
                        cur["end"] = e.date().isoformat() if cur["allday"] else e.isoformat()
                    cur["uid"] = cur["uid"] or str(uuid.uuid4())
                    evs.append(cur)
                cur = None
            continue
        if cur is None:
            if n == "METHOD":
                method = v.strip().upper()
            continue
        if stack and stack[-1] == "VALARM":
            if n == "TRIGGER" and ps.get("VALUE") != "DATE-TIME" and ps.get("RELATED") != "END":
                cur["reminder"] = max(0, int(-_dur(v).total_seconds() // 60))
            continue
        try:
            if n in ("SUMMARY", "LOCATION", "DESCRIPTION"):
                cur[n.lower()] = unesc(v)
            elif n == "UID":
                cur["uid"] = v.strip()
            elif n == "DTSTART":
                cur["start"], cur["tz"], ad = _dt(v, ps); cur["allday"] = int(ad)
            elif n == "DTEND":
                e, tz, ad = _dt(v, ps)
                if not ad and tz != cur["tz"] and cur["tz"]:
                    e = datetime.fromisoformat(e).replace(tzinfo=zone(tz)).astimezone(zone(cur["tz"])).replace(tzinfo=None).isoformat()
                cur["end"] = e
            elif n == "DURATION":
                dur = _dur(v)
            elif n == "RRULE":
                cur["rrule"] = v.strip()
            elif n == "EXDATE":
                for x in v.split(","):
                    e, tz, ad = _dt(x, ps)
                    if not ad and cur["tz"]:
                        e = datetime.fromisoformat(e).replace(tzinfo=zone(tz)).astimezone(zone(cur["tz"])).replace(tzinfo=None).isoformat()
                    cur["exdates"].append(e)
            elif n == "RECURRENCE-ID":
                e, tz, ad = _dt(v, ps)
                cur["recurrence_id"] = e if ad else datetime.fromisoformat(e).replace(tzinfo=zone(tz)).astimezone(timezone.utc).isoformat()
            elif n == "SEQUENCE":
                cur["sequence"] = int(v)
            elif n == "CLASS":
                cur["private"] = int(v.strip().upper() in ("PRIVATE", "CONFIDENTIAL"))
            elif n == "TRANSP" and v.strip().upper() == "TRANSPARENT":
                cur["status"] = "free"
            elif n == "X-MICROSOFT-CDO-BUSYSTATUS":
                cur["status"] = {"FREE": "free", "TENTATIVE": "tentative", "OOF": "away", "WORKINGELSEWHERE": "elsewhere"}.get(v.strip().upper(), "busy")
            elif n == "STATUS" and v.strip().upper() == "CANCELLED":
                cur["cancelled"] = True
            elif n == "CATEGORIES":
                cur["category"] = unesc(v.split(",")[0])
            elif n == "ORGANIZER":
                cur["organizer"] = re.sub("(?i)^mailto:", "", v.strip())
            elif n == "ATTENDEE":
                cur["attendees"].append({"email": re.sub("(?i)^mailto:", "", v.strip()), "name": ps.get("CN", ""),
                                         "partstat": ps.get("PARTSTAT", "NEEDS-ACTION").upper(), "opt": ps.get("ROLE") == "OPT-PARTICIPANT"})
        except (ValueError, IndexError):
            continue
    return method, evs


def _f(e, key):
    v = e[key]
    if e["allday"]:
        return ";VALUE=DATE:" + v[:10].replace("-", "")
    d = datetime.fromisoformat(v)
    if e["tz"] in ("", "UTC") or not e["rrule"]:
        return ":" + d.replace(tzinfo=zone(e["tz"])).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f";TZID={e['tz']}:" + d.strftime("%Y%m%dT%H%M%S")


def vtimezone(name, year):
    """Einfache VTIMEZONE mit den Umstellungen der Jahre year..year+4."""
    z, out, t = zone(name), [f"BEGIN:VTIMEZONE", f"TZID:{name}"], datetime(year, 1, 1, tzinfo=timezone.utc)
    fmt = lambda o: ("-" if o.total_seconds() < 0 else "+") + "%02d%02d" % divmod(abs(int(o.total_seconds())) // 60, 60)
    prev = t.astimezone(z)
    out += ["BEGIN:STANDARD", f"DTSTART:{year}0101T000000", f"TZOFFSETFROM:{fmt(prev.utcoffset())}", f"TZOFFSETTO:{fmt(prev.utcoffset())}", f"TZNAME:{prev.tzname()}", "END:STANDARD"]
    for _ in range(24 * 366 * 5):
        t += timedelta(hours=1)
        cur = t.astimezone(z)
        if cur.utcoffset() != prev.utcoffset():
            k = "DAYLIGHT" if cur.dst() else "STANDARD"
            wall = (t + prev.utcoffset()).replace(tzinfo=None)
            out += [f"BEGIN:{k}", f"DTSTART:{wall:%Y%m%dT%H%M%S}", f"TZOFFSETFROM:{fmt(prev.utcoffset())}", f"TZOFFSETTO:{fmt(cur.utcoffset())}", f"TZNAME:{cur.tzname()}", f"END:{k}"]
        prev = cur
    return out + ["END:VTIMEZONE"]


def write_ics(events, method=""):
    L = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Zugpost//DE"]
    if method:
        L.append(f"METHOD:{method}")
    zs = {}
    for e in events:
        if e["rrule"] and not e["allday"] and e["tz"] not in ("", "UTC"):
            zs[e["tz"]] = min(zs.get(e["tz"], 9999), int(e["start"][:4]))
    for n, y in zs.items():
        L += vtimezone(n, y)
    for e in events:
        e = dict(e)
        ex = e["exdates"] if isinstance(e["exdates"], list) else json.loads(e["exdates"] or "[]")
        at = e["attendees"] if isinstance(e["attendees"], list) else json.loads(e["attendees"] or "[]")
        L += ["BEGIN:VEVENT", f"UID:{e['uid']}", f"DTSTAMP:{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}", "DTSTART" + _f(e, "start"), "DTEND" + _f(e, "end"),
              f"SUMMARY:{esc(e['summary'])}", f"SEQUENCE:{e['sequence'] or 0}"]
        for k in ("location", "description"):
            if e[k]:
                L.append(f"{k.upper()}:{esc(e[k])}")
        if e["rrule"]:
            L.append("RRULE:" + e["rrule"])
        for x in ex:
            L.append("EXDATE" + _f({**e, "x": x}, "x"))
        if e.get("recurrence_id"):
            r = e["recurrence_id"]
            L.append("RECURRENCE-ID" + (";VALUE=DATE:" + r.replace("-", "") if len(r) == 10 else ":" + datetime.fromisoformat(r).strftime("%Y%m%dT%H%M%SZ")))
        if e["private"]:
            L.append("CLASS:PRIVATE")
        if e["category"]:
            L.append("CATEGORIES:" + esc(e["category"]))
        L.append("TRANSP:" + ("TRANSPARENT" if e["status"] == "free" else "OPAQUE"))
        L.append("X-MICROSOFT-CDO-BUSYSTATUS:" + {"free": "FREE", "tentative": "TENTATIVE", "away": "OOF", "elsewhere": "WORKINGELSEWHERE"}.get(e["status"], "BUSY"))
        if method == "CANCEL":
            L.append("STATUS:CANCELLED")
        if e["organizer"]:
            L.append("ORGANIZER:mailto:" + e["organizer"])
        for a in at:
            cn = (a.get("name") or a["email"]).replace('"', "'")
            L.append(f'ATTENDEE;CN="{cn}";ROLE={"OPT" if a.get("opt") else "REQ"}-PARTICIPANT;PARTSTAT={a.get("partstat", "NEEDS-ACTION")};RSVP=TRUE:mailto:{a["email"]}')
        if e["reminder"] is not None and e["reminder"] >= 0 and not method:
            L += ["BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:Erinnerung", f"TRIGGER:-PT{e['reminder']}M", "END:VALARM"]
        L.append("END:VEVENT")
    L.append("END:VCALENDAR")
    return "\r\n".join(fold(x) for x in L) + "\r\n"


def expand(e, lo, hi):
    """Alle Vorkommen eines Termins, die [lo, hi) berühren, als (start, ende, schlüssel) in Ortszeit (naiv)."""
    tzl = ZoneInfo(local_tz_name())
    s, en = datetime.fromisoformat(e["start"]), datetime.fromisoformat(e["end"])
    dur = max(en - s, timedelta(0))
    if e["allday"] and dur < timedelta(days=1):
        dur = timedelta(days=1)
    z = None if e["allday"] else zone(e["tz"])

    def conv(d):
        if e["allday"]:
            return d, d + dur
        a = d.replace(tzinfo=z)
        b = a.astimezone(tzl)
        return b.replace(tzinfo=None), (a.astimezone(timezone.utc) + dur).astimezone(tzl).replace(tzinfo=None)
    if not e["rrule"]:
        a, b = conv(s)
        return [(a, b, e["start"])] if a < hi and (b > lo or a >= lo) else []
    ex = {x[:19] for x in (json.loads(e["exdates"] or "[]") if isinstance(e["exdates"], str) else e["exdates"])}
    rule = e["rrule"]
    m = re.search(r"UNTIL=(\d{8})(T\d{6})?(Z?)", rule)
    if m:  # dateutil verlangt bei naivem Start ein naives UNTIL
        if m[2]:
            u = datetime.strptime(m[1] + m[2], "%Y%m%dT%H%M%S")
            if m[3] and z:
                u = u.replace(tzinfo=timezone.utc).astimezone(z).replace(tzinfo=None)
        else:
            u = datetime.strptime(m[1], "%Y%m%d") + timedelta(hours=23, minutes=59, seconds=59)
        rule = rule.replace(m[0], "UNTIL=" + u.strftime("%Y%m%dT%H%M%S"))
    out = []
    try:
        r = rrulestr(rule, dtstart=s)
        for d in r.xafter(lo - dur - timedelta(days=2), inc=True):
            if d > hi + timedelta(days=2) or len(out) > 3000:
                break
            key = d.date().isoformat() if e["allday"] else d.isoformat()
            if key in ex:
                continue
            a, b = conv(d)
            if a < hi and (b > lo or a >= lo):
                out.append((a, b, key))
    except (ValueError, TypeError):
        a, b = conv(s)
        if a < hi and b > lo:
            out.append((a, b, e["start"]))
    return out


# --- vCard ---------------------------------------------------------------
def parse_vcf(text):
    out, c = [], None
    text = re.sub(r"=\r?\n", "", text) if "QUOTED-PRINTABLE" in text.upper() else text
    for line in unfold(text):
        p = prop(line)
        if not p:
            continue
        n, ps, v = p
        if "QUOTED-PRINTABLE" in (str(ps) + line[:line.find(":")]).upper():
            import quopri
            v = quopri.decodestring(v.encode()).decode(ps.get("CHARSET", "utf-8"), "replace")
        if n == "BEGIN":
            c = dict(uid="", name="", first="", last="", emails=[], phones=[], org="", title="", address="", birthday="", notes="", category="")
        elif c is None:
            continue
        elif n == "END":
            c["name"] = c["name"] or " ".join(x for x in (c["first"], c["last"]) if x) or c["org"] or (c["emails"] or ["Unbenannt"])[0]
            c["uid"] = c["uid"] or str(uuid.uuid4())
            out.append(c); c = None
        elif n == "FN":
            c["name"] = unesc(v)
        elif n == "N":
            x = [unesc(i) for i in re.split(r"(?<!\\);", v)] + [""] * 2
            c["last"], c["first"] = x[0], x[1]
        elif n == "EMAIL" and v.strip():
            c["emails"].append(re.sub("(?i)^mailto:", "", v.strip()))
        elif n == "TEL" and v.strip():
            c["phones"].append(re.sub("(?i)^tel:", "", v.strip()))
        elif n == "ORG":
            c["org"] = " ".join(unesc(i) for i in re.split(r"(?<!\\);", v) if i)
        elif n == "TITLE":
            c["title"] = unesc(v)
        elif n == "ADR":
            c["address"] = ", ".join(unesc(i) for i in re.split(r"(?<!\\);", v) if i.strip())
        elif n == "BDAY":
            m = re.search(r"(\d{4}|--)-?(\d\d)-?(\d\d)", v)
            c["birthday"] = f"{m[1] if m[1] != '--' else '1604'}-{m[2]}-{m[3]}" if m else ""
        elif n == "NOTE":
            c["notes"] = unesc(v)
        elif n == "CATEGORIES":
            c["category"] = unesc(v.split(",")[0])
        elif n == "UID":
            c["uid"] = v.strip()
    return out


def write_vcf(contacts):
    L = []
    for c in contacts:
        L += ["BEGIN:VCARD", "VERSION:3.0", f"UID:{c['uid']}", f"FN:{esc(c['name'])}", f"N:{esc(c['last'])};{esc(c['first'])};;;"]
        L += [f"EMAIL;TYPE=INTERNET:{x}" for x in json.loads(c["emails"])] + [f"TEL:{x}" for x in json.loads(c["phones"])]
        for k, n in (("org", "ORG"), ("title", "TITLE"), ("notes", "NOTE"), ("category", "CATEGORIES")):
            if c[k]:
                L.append(f"{n}:{esc(c[k])}")
        if c["address"]:
            L.append(f"ADR:;;{esc(c['address'])};;;;")
        if c["birthday"]:
            L.append("BDAY:" + c["birthday"])
        L.append("END:VCARD")
    return "\r\n".join(fold(x) for x in L) + "\r\n"


MEET = re.compile(r"""https://(?:teams\.microsoft\.com/(?:l/meetup-join|meet)/|teams\.live\.com/meet/|(?:[a-z0-9-]+\.)?zoom\.us/(?:j|my|w|s)/|meet\.google\.com/[a-z]{3}-|(?:[a-z0-9-]+\.)?webex\.com/(?:meet|[a-z0-9.-]+/j\.php|wbxmjs|join))[^\s"'<>\\)\]]*""", re.I)


def meeting(e):
    """(Beschriftung, Adresse) des Links zur Online-Besprechung oder None. Nur die Adressen bekannter Dienste zählen."""
    m = MEET.search(e["location"] or "") or MEET.search((e["description"] or "").replace("&amp;", "&"))
    if m:
        u = m[0].rstrip(".,;"); h = u.split("/")[2].lower(); return ("Teams" if "teams." in h else "Zoom" if h.endswith("zoom.us") else "Google-Meet" if h.endswith("google.com") else "Webex") + "-Besprechung beitreten", u
