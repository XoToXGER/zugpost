"""Signatur-Gestalter: Vorlagen, Logo oder Foto, Farben, Verknüpfungen, Live-Vorschau."""
import base64, html as H, os, re
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPalette, QPixmap, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog, QLineEdit, QMenu, QPlainTextEdit, QPushButton, QScrollArea, QSlider, QSplitter, QTextEdit, QVBoxLayout, QWidget)
from . import mailutil as mu, net, ui_insert as I
from .ui_common import *

STYLES = [("classic", "Klassisch: Logo, Angaben, Trennlinie, Kontakt"), ("bar", "Farbbalken links"), ("photo", "Foto oder Logo mit Kontakt darunter"), ("compact", "Kompakt in zwei Zeilen"), ("plain", "Schlicht, nur Text")]
FONTS = ["Arial", "Calibri", "Segoe UI", "Verdana", "Trebuchet MS", "Georgia", "Times New Roman"]
LABELS = {"short": dict(mail="E:", phone="T:", mobile="M:", web="W:", address="A:"), "long": dict(mail="E-Mail:", phone="Telefon:", mobile="Mobil:", web="Web:", address="Adresse:"), "none": dict(mail="", phone="", mobile="", web="", address="")}
FIELDS = [("greeting", "Grußformel", "Viele Grüße"), ("name", "Name", "Vor- und Nachname"), ("role", "Position", "z. B. Projektleitung, frei lassen für privat"), ("company", "Firma oder Zusatz", ""), ("mail", "E-Mail", ""), ("phone", "Telefon", "+49 …"), ("mobile", "Mobil", "+49 …"), ("web", "Webseite", "www.beispiel.de"), ("address", "Adresse", "Straße 1, 12345 Ort")]
DEFAULT = dict(style="classic", color="#1f5f80", font="Arial", size=0, labels="short", round=False, logo="", logo_size=110, small="", links=[], badges=[], badge_size=22, **{k: "" for k, _, _ in FIELDS})
MARK = "zpsig"


def mime():
    """QMimeData, das Qt selbst angelegt hat: von Python erzeugte überleben in der Zwischenablage das Programmende und lassen es dabei abstürzen."""
    x = QStandardItemModel(); x.appendRow(QStandardItem("")); m = x.mimeData([x.index(0, 0)]); m.clear(); return m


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


def shrink(data, edge, circle=False):
    """Bild passend verkleinern (doppelte Auflösung für scharfe Anzeige); rund zuschneiden, wenn gewünscht"""
    i = I.decode(data)
    if i is None:
        return None
    if circle:
        s = min(i.width(), i.height()); i = i.copy((i.width() - s) // 2, (i.height() - s) // 2, s, s)
    if max(i.width(), i.height()) > edge * 2:
        i = i.scaled(edge * 2, edge * 2, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    if circle:
        o = QImage(i.size(), QImage.Format_ARGB32); o.fill(0); q = QPainter(o); q.setRenderHint(QPainter.Antialiasing); p = QPainterPath(); p.addEllipse(QRectF(o.rect())); q.setClipPath(p); q.drawImage(0, 0, i); q.end(); i = o
    d, m = I.encode(i); return data_uri(d, m), i.width(), i.height()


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
        size = {k: next((int(float(x)) for x in re.findall(rf"(?i)(?<![\w-]){k}\s*[:=]\s*[\"']?\s*(\d+(?:\.\d+)?)(?!\s*%|[\d.])", t)), 0) for k in ("width", "height")}; i = I.decode(d) if d else None
        if i is None:
            return ""
        w, y = size["width"], size["height"]
        if not w and not y:
            w = min(i.width(), 300)
        w = w or round(y * i.width() / max(1, i.height())); y = y or round(w * i.height() / max(1, i.width())); p = shrink(d, max(w, y)); alt = re.search(r"(?is)alt\s*=\s*([\"'])(.*?)\1", t); return f'<img src="{p[0]}" width="{w}" height="{y}" alt="{alt[2] if alt else ""}">'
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


# --- Im Schreibfenster ----------------------------------------------------
def has_mark(block):
    it = block.begin()
    while not it.atEnd():
        if MARK in it.fragment().charFormat().anchorNames():
            return True
        it += 1
    return False


def find(doc, quote):
    """Bereich der Signatur im Text als (von, bis) oder None"""
    from PySide6.QtGui import QTextCursor
    b = doc.begin()
    while b.isValid():
        t = b.text(); c = QTextCursor(b)
        if has_mark(b):
            f = c.currentTable()
            while f and f.parentFrame() and f.parentFrame() != doc.rootFrame():
                f = f.parentFrame()
            return (f.firstPosition() - 1, f.lastPosition() + 1) if f else (b.position(), b.position() + b.length() - 1)
        if not c.currentTable():
            if t.startswith("-- \u2028") or t.strip() == "--":
                return b.position(), b.position() + b.length() - 1
            if quote.match(t.strip()):
                return None
        b = b.next()


class View(I.ImageText, QTextEdit):
    """Vorschau auf Weiß, genau so wie sie im Schreibfenster eingesetzt wird"""
    def __init__(self):
        super().__init__(); self.images = {}; self.setReadOnly(True); self.setFrameShape(QTextEdit.NoFrame); p = self.palette(); p.setColor(QPalette.Base, QColor("white")); p.setColor(QPalette.Text, QColor("#1c2225")); self.setPalette(p); self.document().setDocumentMargin(22)

    def put(self, h):
        self.images = {}; self.document().clear(); self.setHtml(self.unembed(h))


class Links(QWidget):
    """Kleine Liste aus Bezeichnung und Adresse"""
    def __init__(self, items, changed):
        super().__init__(); self.changed, self.rows = changed, []; self.v = QVBoxLayout(self); self.v.setContentsMargins(0, 0, 0, 0); self.v.setSpacing(3); [self.add(*x) for x in items]; self.more = button("plus", "Verknüpfung hinzufügen", lambda: (self.add(), changed()), "Verknüpfung"); self.v.addWidget(self.more)

    def add(self, t="", u=""):
        w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0); a, b = QLineEdit(t, placeholderText="LinkedIn"), QLineEdit(u, placeholderText="linkedin.com/in/…"); a.setMaximumWidth(110); r = (a, b); h.addWidget(a); h.addWidget(b, 1); h.addWidget(button("delete", "Entfernen", lambda: (self.rows.remove(r), w.deleteLater(), self.changed()))); [x.textChanged.connect(self.changed) for x in r]; self.rows.append(r); self.v.insertWidget(len(self.rows) - 1, w)

    def values(self):
        return [[a.text().strip(), b.text().strip()] for a, b in self.rows if b.text().strip()]


class Designer(QDialog):
    def __init__(self, main, name="", parent=None):
        super().__init__(parent or main); self.main, self.s, self.old = main, main.store, name; self.setWindowTitle("Signatur gestalten"); self.resize(1220, 760); card = self.s.get("signature_cards", {}).get(name, {}); self.f = f = {**DEFAULT, **(card.get("fields") or {})}; self.foreign = card.get("html") if card and not card.get("fields") else None
        if not card:
            a = self.s.one("SELECT * FROM accounts WHERE kind='imap' ORDER BY position,id"); f.update(name=a["realname"], mail=a["email"]) if a else None
        o = QVBoxLayout(self); sp = QSplitter(); o.addWidget(sp, 1); sc = QScrollArea(); sc.setWidgetResizable(True); sc.setFrameShape(QScrollArea.NoFrame); left = QWidget(); sc.setWidget(left); sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); sp.addWidget(sc); l = self.form = QFormLayout(left); l.setContentsMargins(12, 8, 14, 8); self.title = QLineEdit(name, placeholderText="z. B. Privat oder Firma"); l.addRow("Bezeichnung", self.title); self.t = QTimer(self, singleShot=True, interval=120); self.t.timeout.connect(self.draw); self.w = {}; go = lambda *_: self.t.start(); self.go = go

        def part(t):
            x = label(t); q = x.font(); q.setBold(True); x.setFont(q); x.setContentsMargins(0, 10, 0, 2); l.addRow(x)
        part("Angaben")
        for k, t, ph in FIELDS:
            self.w[k] = QLineEdit(f[k], placeholderText=ph); self.w[k].textChanged.connect(go); l.addRow(t, self.w[k])
        self.small = QPlainTextEdit(f["small"]); self.small.setPlaceholderText("Pflichtangaben einer Firma, Hinweis oder Zitat"); self.small.setMaximumHeight(64); self.small.setTabChangesFocus(True); self.small.textChanged.connect(go); l.addRow("Kleingedrucktes", self.small); self.li = Links(f["links"], go); l.addRow("Profile", self.li)
        part("Aussehen"); self.style = combo(STYLES, f["style"]); l.addRow("Vorlage", self.style); r = QHBoxLayout(); self.cb = QPushButton("Farbe …"); self.cb.clicked.connect(self.pick_color); r.addWidget(self.cb)
        for c in ("#1f5f80", "#2f6b4f", "#9c3d2e", "#6a4c93", "#b07a1e", "#1c2225"):
            b = button("tag", c, lambda c=c: self.set_color(c)); px = QPixmap(18, 18); px.fill(QColor(c)); b.setIcon(QIcon(px)); b.setFixedWidth(28); r.addWidget(b)
        r.addStretch(); l.addRow("Farbe", r); self.font_ = combo([(x, x) for x in FONTS], f["font"]); l.addRow("Schrift", self.font_); self.size = combo([(-1, "Klein"), (0, "Normal"), (2, "Groß")], f["size"]); l.addRow("Schriftgröße", self.size); self.lab = combo([("short", "Kürzel (E: T: M:)"), ("long", "Ausgeschrieben"), ("none", "Ohne")], f["labels"]); l.addRow("Beschriftung", self.lab)
        part("Logo oder Foto"); r = QHBoxLayout(); r.addWidget(self.push("Bild wählen …", self.pick_logo)); self.lx = self.push("Entfernen", lambda: (self.f.update(logo=""), go())); r.addWidget(self.lx); r.addStretch(); l.addRow("Bild", r); self.round = QCheckBox("Rund zuschneiden"); self.round.setChecked(f["round"]); self.round.toggled.connect(go); l.addRow("", self.round); self.ls = QSlider(Qt.Horizontal, minimum=40, maximum=220, value=f["logo_size"]); self.ls.valueChanged.connect(go); l.addRow("Größe", self.ls)
        part("Weitere Bilder in einer Reihe"); l.addRow(label("Zum Beispiel Siegel, Auszeichnungen oder Symbole deiner Profile, jeweils mit Link.", "dim", True)); self.bl = QWidget(); self.blv = QVBoxLayout(self.bl); self.blv.setContentsMargins(0, 0, 0, 0); l.addRow(self.bl); l.addRow(self.push("Bild hinzufügen …", self.pick_badge)); self.bs = QSlider(Qt.Horizontal, minimum=14, maximum=48, value=f["badge_size"]); self.bs.valueChanged.connect(go); l.addRow("Höhe", self.bs)
        [x.currentIndexChanged.connect(go) for x in (self.style, self.font_, self.size, self.lab)]
        right = QWidget(); v = QVBoxLayout(right); v.setContentsMargins(14, 8, 8, 8); h = QHBoxLayout(); h.addWidget(label("Vorschau", "dim")); h.addStretch(); h.addWidget(button("archive", "Eine fertige Signatur, die du kopiert hast, hier einsetzen", self.paste, "Aus Zwischenablage")); h.addWidget(button("forward", "Für Outlook oder andere Programme kopieren", self.copy, "Signatur kopieren")); v.addLayout(h); self.view = View(); v.addWidget(self.view, 1); self.info = label("", "dim", True); v.addWidget(self.info); u = QFormLayout(); v.addLayout(u); self.accs = {}; use = self.s.get("sig_use", {})
        for a in self.s.all("SELECT * FROM accounts WHERE kind='imap' ORDER BY position,id"):
            r = QHBoxLayout(); now = use.get(str(a["id"])) or ["acc", "acc"]; cs = []
            for k, t in enumerate(("Neue Nachrichten", "Antworten")):
                c = QCheckBox(t); c.setChecked(bool(name) and now[k] == "n:" + name); r.addWidget(c); cs.append(c)
            r.addStretch(); self.accs[a["id"]] = cs; u.addRow(a["email"], r)
        sp.addWidget(right); sc.setMinimumWidth(left.sizeHint().width() + 24); sp.setSizes([500, 700]); sp.setStretchFactor(1, 1); self.err = label("", wrap=True); h = QHBoxLayout(); h.addWidget(self.err, 1); b = self.push("Speichern", self.accept); b.setDefault(True); h.addWidget(b); h.addWidget(self.push("Abbrechen", self.reject)); o.addLayout(h); self.set_color(f["color"]); self.fill_badges(); self.draw()

    def push(self, t, fn):
        b = QPushButton(t); b.setAutoDefault(False); b.clicked.connect(lambda *_: fn()); return b

    def values(self):
        f = self.f; f.update({k: w.text() for k, w in self.w.items()}); f.update(small=self.small.toPlainText(), links=self.li.values(), style=self.style.currentData(), font=self.font_.currentData(), size=self.size.currentData(), labels=self.lab.currentData(), round=self.round.isChecked(), logo_size=self.ls.value(), badge_size=self.bs.value()); return f

    def draw(self):
        f = self.values(); h = self.foreign or render(f); self.html = h; self.view.put(h); self.lx.setEnabled(bool(f["logo"])); k = len(h) * 3 // 4; self.form.parentWidget().setEnabled(True)
        for w in list(self.w.values()) + [self.small, self.li, self.style, self.font_, self.size, self.lab, self.round, self.ls, self.bs, self.cb]:
            w.setEnabled(not self.foreign)
        self.info.setText("Übernommene Signatur. Sie lässt sich nur als Ganzes ersetzen." if self.foreign else f"Größe je Nachricht: etwa {size_text(k)}" + (". Kleinere Bilder machen deine Mails leichter." if k > 150_000 else ""))

    def set_color(self, c):
        self.f["color"] = c; px = QPixmap(14, 14); px.fill(QColor(c)); self.cb.setIcon(QIcon(px)); self.go()

    def pick_color(self):
        c = QColorDialog.getColor(QColor(self.f["color"]), self)
        c.isValid() and self.set_color(c.name())

    def load(self, title, edge):
        fn, _ = QFileDialog.getOpenFileName(self, title, self.s.get("save_dir", os.path.expanduser("~")), "Bilder (*.png *.jpg *.jpeg *.gif *.webp *.bmp)")
        if not fn:
            return ""
        try:
            with open(fn, "rb") as x:
                p = shrink(x.read(30_000_000), edge)
        except OSError:
            p = None
        p or tell(self, "Bild", "Diese Datei ist kein lesbares Bild."); return p[0] if p else ""

    def pick_logo(self):
        x = self.load("Logo oder Foto", 300)
        if x:
            self.f["logo"] = x; self.go()

    def pick_badge(self):
        x = self.load("Bild hinzufügen", 200)
        if x:
            u, _ = QInputDialog.getText(self, "Verknüpfung", "Wohin soll das Bild führen? (leer = kein Link)"); self.f["badges"].append(dict(src=x, link=u.strip(), alt="")); self.fill_badges(); self.go()

    def fill_badges(self):
        while self.blv.count():
            self.blv.takeAt(0).widget().deleteLater()
        for b in self.f["badges"]:
            w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0); i = QLabel(); i.setPixmap(QPixmap.fromImage(I.decode(from_uri(b["src"])) or QImage(1, 1, QImage.Format_RGB32)).scaled(40, 24, Qt.KeepAspectRatio, Qt.SmoothTransformation)); i.setFixedWidth(44); u = QLineEdit(b.get("link", ""), placeholderText="Link"); u.textChanged.connect(lambda t, b=b: (b.update(link=t.strip()), self.go())); h.addWidget(i); h.addWidget(u, 1); h.addWidget(button("left", "Weiter nach vorn", lambda b=b: self.shift(b))); h.addWidget(button("delete", "Entfernen", lambda b=b: (self.f["badges"].remove(b), self.fill_badges(), self.go()))); self.blv.addWidget(w)

    def shift(self, b):
        x = self.f["badges"]; i = x.index(b)
        if i:
            x[i - 1], x[i] = x[i], x[i - 1]; self.fill_badges(); self.go()

    def copy(self):
        self.draw(); m = mime(); m.setHtml(self.html); m.setText(text(self.f) if not self.foreign else text_of(self.html)); QApplication.clipboard().setMimeData(m); self.info.setText("Kopiert. Manche Programme übernehmen beim Einfügen keine Bilder; füge das Logo dort bei Bedarf von Hand ein.")

    def paste(self):
        m = QApplication.clipboard().mimeData()
        if not m.hasHtml():
            tell(self, "Zwischenablage", "Dort liegt keine gestaltete Signatur. Kopiere sie zuerst im anderen Programm oder auf der Webseite."); return
        h = m.html(); r = remote_images(h); load = bool(r) and ask(self, "Bilder laden", f"Die Signatur enthält {len(r)} Bild(er) aus dem Internet ({', '.join(sorted({x.split('/')[2] for x in r})[:3])}). Einmal laden und fest einbetten?", "Laden", "Ohne Bilder"); self.info.setText("Signatur wird übernommen …")

        def done(x):
            self.foreign = x; self.draw(); miss = len(re.findall(r"(?i)<img", h)) - len(re.findall("<img", x)); miss > 0 and self.info.setText(f"Übernommen, aber {miss} Bild(er) fehlen. Kopiere sie einzeln oder gestalte die Signatur mit einer Vorlage nach.")
        background(self.s, lambda _: adopt(h, (lambda u: net.http(u, limit=3_000_000)) if load else None), done, lambda x: self.info.setText("Die Signatur ließ sich nicht übernehmen."))

    def accept(self):
        self.t.stop(); self.draw(); n = self.title.text().strip()
        if not n:
            self.err.setText("Bitte eine Bezeichnung eintragen, zum Beispiel „Privat“."); self.title.setFocus(); return
        if n != self.old and n in self.s.get("signatures", {}) and not ask(self, "Schon vorhanden", f"„{n}“ ersetzen?", "Ersetzen"):
            return
        u = self.s.get("sig_use", {})
        if self.old and n != self.old:  # umbenannt
            forget(self.s, self.old); t = self.s.get("signatures", {}); t.pop(self.old, None); self.s.set("signatures", t); u = {k: ["n:" + n if x == "n:" + self.old else x for x in v] for k, v in u.items()}
        save(self.s, n, None if self.foreign else {k: v for k, v in self.values().items()}, self.foreign)
        for a, cs in self.accs.items():
            v = u.get(str(a)) or ["acc", "acc"]; u[str(a)] = ["n:" + n if c.isChecked() else ("acc" if v[k] == "n:" + n else v[k]) for k, c in enumerate(cs)]
        self.s.set("sig_use", u); self.name = n; super().accept()
