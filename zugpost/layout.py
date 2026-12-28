"""Erkannte Zeilen eines Briefs in Lesereihenfolge bringen: Spalten nacheinander, Tabellen zeilenweise."""
import re

VALUE = re.compile(r"[-+*(]?\s*(?:EUR|€)?\s*\d[\d.,:/ -]*\s*(?:€|EUR|%|Uhr|kWh|m³|Stk\.?|St\.?)?\)?")


FIX = [(re.compile(p), r) for p, r in ((r"^Herm$", "Herrn"), (r"^Herm(?= [A-ZÄÖÜ])", "Herrn"), (r"\bSle\b", "Sie"), (r"\bIntemet\b", "Internet"))]  # „rn“ und „m“, „i“ und „l“ sehen im Kleingedruckten gleich aus


def tidy(t):
    t = re.sub(r"\s+", " ", t).strip()
    for p, r in FIX:
        t = p.sub(r, t)
    return t


def arrange(lines):
    """lines: [(Text, links, oben, rechts, unten)] einer Seite. Leerzeilen trennen Abschnitte."""
    ls = [(tidy(t), float(a), float(b), float(c), float(d)) for t, a, b, c, d in lines if re.search(r"\w", t or "")]
    if not ls:
        return ""
    hs = sorted(x[4] - x[2] for x in ls); h = max(1.0, hs[len(hs) // 2])
    out = "\n\n".join(b for b in block(ls, h) if b); return re.sub(r"\n{3,}", "\n\n", out).strip()


def mid(x):
    return (x[2] + x[4]) / 2


def bands(ls, gap):
    """Waagerecht an Lücken teilen, die höher als gap sind"""
    out, end = [], None
    for x in sorted(ls, key=lambda x: x[2]):
        if end is None or x[2] - end > gap:
            out.append([])
        out[-1].append(x); end = max(x[4], end or 0)
    return out


def gutter(ls, h):
    """Breiteste senkrechte Lücke, die durch den ganzen Abschnitt geht: (Breite, Stelle)"""
    best, end = (0, 0), None
    for x in sorted(ls, key=lambda x: x[1]):
        if end is not None and x[1] - end > best[0]:
            best = (x[1] - end, (x[1] + end) / 2)
        end = max(x[3], end or 0)
    return best if best[0] > .6 * h else (0, 0)


def rows(ls, h):
    """Zeilen von oben nach unten; was auf gleicher Höhe steht, gehört zusammen"""
    out = []
    for x in sorted(ls, key=mid):
        if out and abs(mid(x) - sum(map(mid, out[-1])) / len(out[-1])) < .55 * h:
            out[-1].append(x)
        else:
            out.append([x])
    return [sorted(r, key=lambda x: x[1]) for r in out]


def table(l, r, h):
    """Gehören linke und rechte Seite zeilenweise zusammen? Ja bei Bezeichnung und Wert, nein bei zwei Textblöcken."""
    pair = [(a, b) for a in l for b in r if abs(mid(a) - mid(b)) < .6 * h]
    if not pair:
        return False
    if len(l) == 1 or len(r) == 1:
        return True
    if sum(bool(VALUE.fullmatch(x[0])) for x in r) >= .5 * len(r):  # rechts stehen Beträge
        return True
    label = sum(len(a[0]) <= 18 and (a[0].endswith(":") or not re.search(r"\d{3}", a[0])) for a in l) >= .8 * len(l)
    return label and len({id(a) for a, _ in pair}) >= .7 * len(l) and len({id(b) for _, b in pair}) >= .6 * len(r)


def split(ls, h):
    """Senkrecht teilen, wenn links und rechts eigene Textblöcke stehen"""
    w, at = gutter(ls, h)
    if not w:
        return None
    l, r = [x for x in ls if x[3] <= at], [x for x in ls if x[1] >= at]
    return None if table(l, r, h) else (l, r)


def runs(ls, h):
    """Aufeinanderfolgende Reihen zusammenfassen, durch die dieselbe senkrechte Lücke geht"""
    out = []
    for r in rows(ls, h):
        if out and (len(r) > 1 or len(out[-1]) > 1):
            both = out[-1] + r; w, at = gutter(both, h)
            if w > 1.2 * h or len(r) == 1 and len(rows(out[-1], h)) == 1 and w:
                out[-1] = both; continue
        elif out and len(r) == 1 and not gutter(out[-1] + r, h)[0]:
            out[-1] = out[-1] + r; continue
        out.append(list(r))
    return out


def block(ls, h):
    out = []
    for b in bands(ls, 1.1 * h):
        s = split(b, h)
        if s:
            out += [y for side in s for y in block(side, h)]; continue
        parts = runs(b, h)
        if len(parts) > 1 and any(split(p, h) for p in parts):
            for p in parts:
                s = split(p, h); out += [y for side in s for y in block(side, h)] if s else [text(p, h)]
        else:
            out.append(text(b, h))
    return out


def text(ls, h):
    return "\n".join("  ".join(x[0] for x in r) for r in rows(ls, h))


# --- Titel: Absender und Betreff --------------------------------------------
HELLO = re.compile(r"(?i)(sehr geehrte|guten (tag|morgen|abend)\b|hallo\b|liebe[rs]?\b|werte[rs]?\b)")
PLACE = re.compile(r"(?<!\d)\d{5}\s+[A-ZÄÖÜ]")
STREET = re.compile(r"(?i)(str\.|straße|weg|platz|allee|ring|damm)\s*\d")
SKIP = re.compile(r"(?i)(herrn?\b|frau\b|familie\b|an\b|ihre? (antwort|ansprech|zeichen|nachricht)|datum|telefon|tel\b|telefax|fax\b|seite\b|www\.|e-?mail|deutsche post|postfach|es (berät|betreut))")
TOPIC = re.compile(r"(?i)(betreff\b|betr\.|.*(rechnung|mahnung|bescheid|kündigung|einladung|erinnerung|vertrag|bestätigung|angebot|abrechnung|beitragsanpassung|vollmacht)\w*\b)")


def words(t):
    return len(re.findall(r"[^\W\d_]", t))


def sender_of(t):
    """Name aus einer Absenderzeile: ohne Straße, Postfach, Postleitzahl und Ort"""
    t = re.split(r"\s*(?:[,;|·•*]|\s[-–]\s)\s*|\s*\b(?:Postfach|PF)\b|\s*(?:\bD-)?(?<!\d)\d{5}\b", t)[0]; t = re.sub(r"\s+\S*(?:str\.|straße|weg|platz|allee|ring|damm)\s*\d.*$", "", t, flags=re.I); return t.strip(" -–.,:")


def title(pages):
    """Vorschlag für den Titel aus den Zeilen aller Seiten: „Absender, Betreff“, oder leer"""
    from difflib import SequenceMatcher
    ps = [[(tidy(t), float(a), float(b), float(c), float(d)) for t, a, b, c, d in p if re.search(r"\w", t or "")] for p in pages or []]
    if not ps or not ps[0]:
        return ""
    one = sorted(ps[0], key=lambda x: x[2]); end = max(max(x[4] for x in one), 1.35 * max(x[3] for x in one)); high = lambda x: x[4] - x[2]; hello = next((x for x in one if HELLO.match(x[0])), None); above = [x for x in one if x[4] < (hello[2] if hello else .4 * end)]; head = [x for x in above if x[2] < .45 * end]
    # Absender: die kleine Zeile über der Anschrift, sonst die größte Schrift im Briefkopf
    small = [n for x in head if PLACE.search(x[0]) and words(n := sender_of(x[0])) >= 3 and n[0].isupper() and not SKIP.match(n) and not STREET.search(n) and len(n) < .75 * len(x[0])]
    big = sorted((x for x in head if words(x[0]) >= 3 and not SKIP.match(x[0]) and not PLACE.search(x[0]) and not STREET.search(x[0]) and x[2] < .25 * end), key=high, reverse=True); who = small[0] if small else sender_of(big[0][0]) if big else ""
    if who:  # derselbe Name in größerer Schrift ist zuverlässiger gelesen
        like = [(high(x), n) for p in ps for x in p if abs(len(n := sender_of(x[0])) - len(who)) <= max(2, len(who) // 5) and SequenceMatcher(None, n.lower(), who.lower()).ratio() > .8]; who = max(like)[1] if like else who
    # Betreff: was unmittelbar vor der Anrede steht
    about = ""
    if hello:
        h = high(hello); up = [x for x in above if abs(x[1] - hello[1]) < 3 * h and 3 <= words(x[0]) and not PLACE.search(x[0]) and not SKIP.match(x[0]) and hello[2] - x[4] < 6 * h]
        if up:
            x = up[-1]; about = x[0]
            if len(up) > 1 and x[2] - up[-2][4] < .7 * h and len(up[-2][0] + about) < 90:
                about = up[-2][0] + " " + about
    if not about:
        about = next((x[0] for x in one if TOPIC.match(x[0]) and len(x[0]) < 60 and not re.search(r"[.;]$", x[0]) and (not hello or x[4] < hello[2])), "")
    about = re.sub(r"(?i)^(betreff|betr\.?)\s*:?\s*", "", about).strip(" -–,:")
    if about and who and about.lower() in who.lower():
        about = ""
    return ", ".join(t for t in (who[:60], about[:80]) if t)
