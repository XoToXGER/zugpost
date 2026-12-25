"""Signaturen: Vorlagen, HTML und Text ohne Oberfläche. PC und Handy teilen sich diesen Teil."""
import base64, html as H, re, struct
from . import mailutil as mu

STYLES = [("classic", "Klassisch: Logo, Angaben, Trennlinie, Kontakt"), ("bar", "Farbbalken links"), ("photo", "Foto oder Logo mit Kontakt darunter"), ("compact", "Kompakt in zwei Zeilen"), ("plain", "Schlicht, nur Text")]
FONTS = ["Arial", "Calibri", "Segoe UI", "Verdana", "Trebuchet MS", "Georgia", "Times New Roman"]
LABELS = {"short": dict(mail="E:", phone="T:", mobile="M:", web="W:", address="A:"), "long": dict(mail="E-Mail:", phone="Telefon:", mobile="Mobil:", web="Web:", address="Adresse:"), "none": dict(mail="", phone="", mobile="", web="", address="")}
FIELDS = [("greeting", "Grußformel", "Viele Grüße"), ("name", "Name", "Vor- und Nachname"), ("role", "Position", "z. B. Projektleitung, frei lassen für privat"), ("company", "Firma oder Zusatz", ""), ("mail", "E-Mail", ""), ("phone", "Telefon", "+49 …"), ("mobile", "Mobil", "+49 …"), ("web", "Webseite", "www.beispiel.de"), ("address", "Adresse", "Straße 1, 12345 Ort")]
DEFAULT = dict(style="classic", color="#1f5f80", font="Arial", size=0, labels="short", round=False, logo="", logo_size=110, small="", links=[], badges=[], badge_size=22, **{k: "" for k, _, _ in FIELDS})
MARK = "zpsig"


e = lambda s: H.escape(str(s).strip()).replace("\n", "<br>")


def color(c, d="#1f5f80"):
    return c if re.fullmatch(r"#[0-9a-fA-F]{6}", str(c)) else d


def web(u):
    """Vollständige Adresse oder '' – nur http(s) und mailto"""
    u = u.strip()
    if not u or re.match(r"(?i)(https?://|mailto:)", u):
        return u
    return "" if re.match(r"(?i)[a-z][a-z0-9+.-]*:", u) and not re.match(r"[\w.-]+:\d", u) else "https://" + u


def data_uri(data, mime):
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"


def from_uri(u):
    m = re.fullmatch(r"data:(image/[\w.+-]+);base64,(.+)", u or "", re.S); return base64.b64decode(m[2]) if m else b""


def measure(data):
    """Breite und Höhe von PNG, JPEG und GIF, sonst None. Der PC ersetzt das durch Qt."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 24:
        return struct.unpack(">II", data[16:24])
    if data[:4] == b"GIF8" and len(data) > 10:
        return struct.unpack("<HH", data[6:10])
    i = 2
    while data[:2] == b"\xff\xd8" and i + 9 < len(data) and data[i] == 0xff:
        if 0xc0 <= data[i + 1] <= 0xcf and data[i + 1] not in (0xc4, 0xc8, 0xcc):
            h, w = struct.unpack(">HH", data[i + 5:i + 9]); return w, h
        i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    return None


def shrink(data, edge, circle=False):
    """Bild samt Maßen als data:-Adresse. Verkleinert wird auf dem PC mit Qt, auf dem Handy schon beim Auswählen."""
    s = measure(data)
    return (data_uri(data, "image/png" if data[:1] == b"\x89" else "image/gif" if data[:1] == b"G" else "image/jpeg"), *s) if s else None


def picture(src, box, circle=False, height=False, link="", alt=""):
    """<img> mit festen Maßen; box = größte Breite, bei height die Höhe"""
    p = shrink(from_uri(src), box * (3 if height else 1), circle) if src else None
    if not p:
        return ""
    w, h = (max(1, round(p[1] * box / p[2])), box) if height else (box, max(1, round(p[2] * box / p[1]))) if p[1] >= p[2] else (max(1, round(p[1] * box / p[2])), box)
    t = f'<img src="{p[0]}" width="{w}" height="{h}" alt="{e(alt)}">'; return f'<a href="{e(link)}" style="text-decoration:none">{t}</a>' if link else t


def contact(f, sep="<br>", only=None):
    out = []; L = LABELS.get(f["labels"], LABELS["short"]); c = color(f["color"])
    for k in ("mail", "phone", "mobile", "web", "address"):
        v = f[k].strip()
        if not v or (only and k not in only):
            continue
        u = {"mail": "mailto:" + v, "phone": "tel:" + re.sub(r"[^\d+]", "", v), "mobile": "tel:" + re.sub(r"[^\d+]", "", v), "web": web(v)}.get(k, ""); t = f'<a href="{e(u)}" style="color:#1c2225;text-decoration:none"><span style="color:#1c2225;text-decoration:none">{e(v)}</span></a>' if u else e(v)
        out.append((f'<b style="color:{c}">{L[k]}</b> ' if L[k] else "") + t)
    return sep.join(out)


def links(f, sep=" &nbsp;|&nbsp; "):
    c = color(f["color"]); return sep.join(f'<a href="{e(web(u))}" style="color:{c};text-decoration:none"><span style="color:{c};text-decoration:none">{e(t or u)}</span></a>' for t, u in f["links"] if web(u))


def badges(f):
    return " &nbsp;".join(x for x in (picture(b["src"], f["badge_size"], height=True, link=web(b.get("link", "")), alt=b.get("alt", "")) for b in f["badges"]) if x)


def render(f):
    """HTML aus einfachen Tabellen: so stellen es auch Outlook und Handys richtig dar."""
    f = {**DEFAULT, **f}; c = color(f["color"]); b = 13 + int(f["size"]); font = f["font"] if f["font"] in FONTS else "Arial"; S = lambda n, x="": f'style="font-family:{font},sans-serif;font-size:{n}px;color:#1c2225;{x}"'
    P = lambda t, n=b, x="", top=0: f'<p style="margin-top:{top}px;margin-bottom:0px;"><span {S(n, x)}>{t}</span></p>' if t else ""
    name = P(f"<b>{e(f['name'])}</b>" if f["name"].strip() else "", b + 4, f"color:{'#1c2225' if f['style'] == 'classic' else c};"); role = P(e(f["role"]), b, "color:#66727a;"); firm = P(e(f["company"]), b, "", 6); small = P(e(f["small"]), max(9, b - 4), "color:#66727a;", 8); con = P(contact(f)); li = P(links(f), b - 1, "", 6); bad = badges(f); bad = f'<p style="margin-top:8px;margin-bottom:0px;">{bad}</p>' if bad else ""
    anchor = f'<a name="{MARK}"></a>'; logo = picture(f["logo"], int(f["logo_size"]), f["round"], alt=f["company"] or f["name"]); td = lambda t, pad="", x="": f'<td valign="top" bgcolor="#ffffff" {x} style="{pad}">{t or "&nbsp;"}</td>'; line = lambda w: f'<td width="{w}" bgcolor="{c}" style="font-size:1px;"></td>'; st = f["style"]
    if st == "classic":
        cells = (td(logo, "padding-right:14px;") if logo else "") + td(name + role + firm + small, "padding-right:16px;") + (line(2) + td(con + li + bad, "padding-left:14px;") if con + li + bad else "")
    elif st == "bar":
        cells = line(4) + td(name + role + firm + P(contact(f), top=6) + li + bad + small, "padding-left:12px;padding-right:12px;") + (td(logo, "padding-left:8px;") if logo else "")
    elif st == "photo":
        cells = (td(logo, "padding-right:16px;") if logo else "") + td(name + P(" &nbsp;·&nbsp; ".join(x for x in (e(f["role"]), e(f["company"])) if x), b, "color:#66727a;") + P(contact(f, " &nbsp;|&nbsp; ", ("mail", "phone", "mobile")), top=8) + P(contact(f, " &nbsp;|&nbsp; ", ("web", "address"))) + li + bad + small)
    elif st == "compact":
        head = " &nbsp;·&nbsp; ".join(x for x in (f'<b style="color:{c}">{e(f["name"])}</b>' if f["name"].strip() else "", e(f["role"]), e(f["company"])) if x); cells = (td(logo, "padding-right:12px;") if logo else "") + td(P(head, b + 1) + P(contact(f, " &nbsp;|&nbsp; "), b - 1, "", 3) + li + bad + small)
    else:
        cells = td(name + role + firm + con + li + bad + small)
    hello = f'<tr><td bgcolor="#ffffff" colspan="{len(re.findall("<td", cells))}" style="padding-bottom:12px;">{anchor}{P(e(f["greeting"]))}</td></tr>' if f["greeting"].strip() else ""
    if not hello:
        cells = re.sub(r"(<td[^>]*>)", lambda m: m[1] + anchor, cells, count=1)
    return f'<table border="0" cellspacing="0" cellpadding="0" bgcolor="#ffffff">{hello}<tr>{cells}</tr></table>'


def text(f):
    f = {**DEFAULT, **f}; L = LABELS["long"]; rows = [f["name"], f["role"], f["company"], ""] + [f"{L[k]} {f[k].strip()}" for k in ("mail", "phone", "mobile", "web", "address") if f[k].strip()] + [f"{t}: {u}" if t else u for t, u in f["links"]] + ([""] + [f["small"]] if f["small"].strip() else [])
    return re.sub(r"\n{3,}", "\n\n", "\n".join(([f["greeting"], ""] if f["greeting"].strip() else []) + rows)).strip()


# --- Fremde Signaturen übernehmen ----------------------------------------
def adopt(h, fetch=None):
    """Kopiertes HTML säubern und in eine eigene Tabelle setzen. fetch lädt Bildadressen aus dem Netz."""
    m = re.search(r"(?is)<!--StartFragment-->(.*?)<!--EndFragment-->", h) or re.search(r"(?is)<body[^>]*>(.*)</body>", h); h = m[1] if m else h
    h = re.sub(r"(?is)<!--.*?-->|<(script|style|iframe|object|embed|svg|form|title|head)\b.*?</\1\s*>|</?(script|iframe|object|embed|meta|link|base|form|input|button|html|body)\b[^>]*>", "", h); h = re.sub(r"(?is)\s(on\w+|srcset|class|id|data-[\w-]+)\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", h); h = re.sub(r"(?i)href\s*=\s*([\"'])\s*(?!https?:|mailto:|tel:)[^\"']*\1", "", h)

    def img(m):
        t = m[0]; s = re.search(r"(?is)src\s*=\s*([\"'])(.*?)\1", t); u = H.unescape(s[2]).strip() if s else ""; d = from_uri(u) if u.startswith("data:") else b""
        if not d and fetch and re.match(r"(?i)https?://", u):
            try:
                d = fetch(u)
            except Exception:
                d = b""
        size = {k: next((int(float(x)) for x in re.findall(rf"(?i)(?<![\w-]){k}\s*[:=]\s*[\"']?\s*(\d+(?:\.\d+)?)(?!\s*%|[\d.])", t)), 0) for k in ("width", "height")}; i = measure(d) if d else None
        if i is None:
            return ""
        w, y = size["width"], size["height"]
        if not w and not y:
            w = min(i[0], 300)
        w = w or round(y * i[0] / max(1, i[1])); y = y or round(w * i[1] / max(1, i[0])); p = shrink(d, max(w, y)); alt = re.search(r"(?is)alt\s*=\s*([\"'])(.*?)\1", t); return f'<img src="{p[0]}" width="{w}" height="{y}" alt="{alt[2] if alt else ""}">'
    h = re.sub(r"(?is)<img\b[^>]*>", img, h); return f'<table border="0" cellspacing="0" cellpadding="0" bgcolor="#ffffff"><tr><td bgcolor="#ffffff"><a name="{MARK}"></a>{h}</td></tr></table>'


def remote_images(h):
    return re.findall(r"(?is)<img\b[^>]*src\s*=\s*[\"'](https?://[^\"']+)", h)


def text_of(h):
    return re.sub(r"\n{3,}", "\n\n", mu.html_to_text(h)).strip()


# --- Speicherung ----------------------------------------------------------
def save(s, name, fields=None, html=None):
    c = s.get("signature_cards", {}); h = html or render(fields); c[name] = dict(html=h, fields=fields or {}); s.set("signature_cards", c); t = s.get("signatures", {}); t[name] = text(fields) if fields else text_of(h); s.set("signatures", t)


def forget(s, name):
    c = s.get("signature_cards", {}); c.pop(name, None); s.set("signature_cards", c)
