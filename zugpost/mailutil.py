"""Nachrichten lesen und erzeugen."""
import base64, email, html, mimetypes, re
from email import policy
from email.message import EmailMessage
from .plat import file_name
from email.utils import formataddr, formatdate, getaddresses, make_msgid, parsedate_to_datetime

POL = policy.default.clone(raise_on_defect=False)


def parse(raw):
    return email.message_from_bytes(raw, policy=POL)


def hdr(m, name):
    try:
        v = m[name]
        return re.sub(r"[\r\n\t]+", " ", str(v)) if v is not None else ""
    except Exception:
        for k, v in getattr(m, "_headers", []):
            if k.lower() == name.lower():
                return re.sub(r"\s+", " ", str(v))
        return ""


def text_of(part):
    data = part.get_payload(decode=True) or b""
    for cs in (part.get_content_charset(), "utf-8", "cp1252"):
        try:
            return data.decode(cs or "utf-8")
        except (LookupError, UnicodeDecodeError):
            continue
    return data.decode("latin-1")


def html_to_text(h):
    h = re.sub(r"(?is)<(script|style|head|title)\b.*?</\1\s*>", " ", h)
    h = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|h\d|li|blockquote)>", "\n", h)
    h = html.unescape(re.sub(r"(?s)<[^>]*>", " ", h))
    h = re.sub(r"[ \t\xa0\u200b\u200c\u034f\xad]+", " ", h)
    return re.sub(r"\n\s*\n+", "\n\n", h).strip()


class Content:
    def __init__(self, msg):
        self.text, self.html, self.calendar = None, None, None
        self.attachments, self.inline = [], {}
        self.encrypted = msg.get_content_type() == "multipart/encrypted" or None
        self.signed = msg.get_content_type() == "multipart/signed"
        self._walk(msg)
        if self.text and "-----BEGIN PGP MESSAGE-----" in self.text:
            self.encrypted = True

    def _walk(self, p):
        ct = p.get_content_type()
        if p.is_multipart() and ct != "message/rfc822":
            for c in p.iter_parts() if hasattr(p, "iter_parts") else p.get_payload():
                self._walk(c)
            return
        try:
            name, disp = p.get_filename(), p.get_content_disposition()
        except Exception:
            name, disp = None, "attachment"
        if ct == "text/calendar" and self.calendar is None:
            self.calendar = (text_of(p), str(p.get_param("method") or "").upper())
            if not name:
                return
        if disp != "attachment" and not name:
            if ct == "text/plain":
                self.text = (self.text + "\n" if self.text else "") + text_of(p); return
            if ct == "text/html":
                self.html = (self.html or "") + text_of(p); return
        if ct == "message/rfc822":
            inner = p.get_payload()
            data = inner[0].as_bytes() if isinstance(inner, list) and inner else b""
            name = name or "Nachricht.eml"
        else:
            data = p.get_payload(decode=True) or b""
        cid = (p.get("Content-ID") or "").strip("<> ")
        if cid:
            self.inline[cid] = (ct, data)
        hidden = bool(cid and ct.startswith("image/") and disp != "attachment")
        self.attachments.append({"name": safe_name(name or f"Anhang{mimetypes.guess_extension(ct) or ''}"), "type": ct, "data": data, "inline": hidden, "cid": cid})

    def body_text(self):
        return self.text if self.text is not None else html_to_text(self.html or "")

    def visible_attachments(self):
        shown = self.html or ""
        return [a for a in self.attachments if not (a["inline"] and a["cid"] in shown)]


def safe_name(n):
    n = re.sub(r"[\x00-\x1f/\\]", "_", str(n)).strip().lstrip(".")
    n = re.sub("[\u202a-\u202e\u2066-\u2069]", "", n)
    return file_name(n[-150:]) or "Anhang"


def summarize(raw):
    m = parse(raw)
    try:
        c = Content(m)
        body, att, cal = c.body_text(), bool(c.visible_attachments()), c.calendar
    except Exception:
        body, att = "", False
    frm = getaddresses([hdr(m, "From")])
    n, a = frm[0] if frm else ("", "")
    rc = getaddresses([hdr(m, "To"), hdr(m, "Cc")])
    try:
        d = max(86400, int(parsedate_to_datetime(hdr(m, "Date")).timestamp()))
    except Exception:
        d = 0
    refs = re.findall(r"<[^<>\s]+>", hdr(m, "References") + " " + hdr(m, "In-Reply-To"))
    pr = (hdr(m, "Importance") + hdr(m, "X-Priority")).lower()
    quoted_free = "\n".join(l for l in body.splitlines() if not l.startswith(">"))
    return dict(msgid=(re.findall(r"<[^<>\s]+>", hdr(m, "Message-ID")) or [""])[0], refs=list(dict.fromkeys(refs)), subject=hdr(m, "Subject"),
                sender_name=n, sender=a.lower(), rcpt=", ".join(formataddr_u(x) for x in rc), date=d, body=body[:200000],
                preview=re.sub(r"\s+", " ", quoted_free)[:220].strip(), has_att=int(att),
                importance=1 if "high" in pr or re.search(r"\b[12]\b", pr) else (-1 if "low" in pr or re.search(r"\b[45]\b", pr) else 0))


def formataddr_u(pair):
    n, a = pair
    if not n:
        return a
    return f'"{n}" <{a}>' if re.search(r'[,;<>@"]', n) else f"{n} <{a}>"


def split_addresses(s):
    s = s.replace(";", ",")
    return [(n, a) for n, a in getaddresses([s]) if a]


def valid_address(a):
    return bool(re.fullmatch(r"[^\s@,;<>\"]+@[^\s@,;<>\"]+", a))


CSP = ('<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; '
       'img-src data:%s; font-src data:">')


def on_paper(h):
    """HTML-Mails erscheinen immer auf weißem Grund. Ihr eigener Dunkel-Stil würde dort weiße Schrift auf Weiß ergeben, deshalb gilt nur ihr heller."""
    def css(t):
        t = re.sub(r"(?i)prefers-color-scheme\s*:\s*dark", "max-width:0px", t); t = re.sub(r"(?i)prefers-color-scheme\s*:\s*light", "min-width:0px", t)
        return re.sub(r"(?i)(?<![\w-])(?:supported-)?color-schemes?\s*:\s*[^;}\"'<>]+", "color-scheme:light", t)
    h = re.sub(r"(?is)(<style\b[^>]*>)(.*?)(</style\s*>|\Z)", lambda m: m[1] + css(m[2]) + m[3], h)
    return re.sub(r"(?s)<[a-zA-Z][^>]*color-scheme[^>]*>", lambda m: css(m[0]), h)


def render_html(content, remote=False, dark=False):
    """Liefert (html, hatte_externe_inhalte). Skripte, Formulare und Rahmen werden entfernt."""
    if content.html:
        h = content.html
        h = re.sub(r"(?is)<(script|iframe|object|embed|applet|form|frameset|noscript)\b.*?</\1\s*>", "", h)
        h = re.sub(r"(?is)</?(script|iframe|object|embed|applet|form|meta|base|link|frame)\b[^>]*>", "", h)
        h = re.sub(r"(?is)\s(on\w+|srcset|ping)\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", h)

        def cid(m):
            p = content.inline.get(html.unescape(m[1]))
            return f"data:{p[0]};base64,{base64.b64encode(p[1]).decode()}" if p and p[0].startswith("image/") else ""
        h = on_paper(h)
        h = re.sub(r"cid:([^\"'\s>)]+)", cid, h)
        ext = bool(re.search(r"""(?is)(<img[^>]+src\s*=\s*["']?\s*(https?:)?//|url\(\s*["']?\s*(https?:)?//|background\s*=\s*["']?\s*https?:)""", h))
        css = "html{color-scheme:light;background:#fff}body{margin:14px;font-family:sans-serif;overflow-wrap:anywhere}img{max-width:100%;height:auto}"
        return f'<html><head>{CSP % (" https: http:" if remote else "")}<style>{css}</style></head><body>{h}</body></html>', ext
    t = html.escape((content.text or "").replace("\r\n", "\n").replace("\r", "\n"))
    t = re.sub(r"(https?://[^\s<>\"]+[^\s<>\".,;:!?)])", r'<a href="\1">\1</a>', t)
    lines = []
    for l in t.split("\n"):
        lines.append(f'<span class="q">{l}</span>' if l.startswith("&gt;") else l)
    fg, bg, q, a = ("#e6e6e6", "#1f2224", "#94a3ab", "#8fc3dc") if dark else ("#1c1f21", "#ffffff", "#5d6b73", "#1f5f80")
    css = f"body{{margin:14px;color:{fg};background:{bg};font:14px/1.5 sans-serif;white-space:pre-wrap;overflow-wrap:anywhere}}.q{{color:{q}}}a{{color:{a}}}"
    return f'<html><head>{CSP % ""}<style>{css}</style></head><body>' + "\n".join(lines) + "</body></html>", False


def header_address(x):
    """Adresse als fertige Kopfzeile (Bytes, Umlaute kodiert)"""
    from email.utils import formataddr
    return formataddr((re.sub(r"[\r\n]+", " ", x[0] or ""), x[1])).encode("ascii", "ignore")


def build(sender, to, cc, bcc, subject, text, html_body=None, attachments=(), importance=0, receipt=False, in_reply_to="", references="", calendar=None, inline=(), extra=None):
    """attachments: [(name, mime, bytes)]; inline: [(cid, mime, bytes, name)]; calendar: (ics_text, method)"""
    m = EmailMessage(policy=policy.SMTP)
    clean = lambda s: re.sub(r"[\r\n]+", " ", s or "")
    m["From"] = clean(formataddr_u(sender))
    for k, v in (("To", to), ("Cc", cc), ("Bcc", bcc)):
        if v:
            m[k] = ", ".join(clean(formataddr_u(x)) for x in v)
    m["Subject"] = clean(subject)
    m["Date"] = formatdate(localtime=True)
    m["Message-ID"] = make_msgid(domain=sender[1].split("@")[-1] or "localhost")
    m["User-Agent"] = "Zugpost"
    if in_reply_to:
        m["In-Reply-To"] = clean(in_reply_to)
        m["References"] = clean((references + " " + in_reply_to).strip())
    if importance:
        m["Importance"] = "high" if importance > 0 else "low"
        m["X-Priority"] = "1" if importance > 0 else "5"
    if receipt:
        m["Disposition-Notification-To"] = clean(formataddr_u(sender))
    for k, v in (extra or {}).items():
        if v:
            m[k] = clean(v)
    m.set_content(text or "", cte="quoted-printable")
    if html_body:
        m.add_alternative(html_body, subtype="html", cte="quoted-printable")
        for cid, mime, data, name in inline:  # Bilder im Text: multipart/related um den HTML-Teil
            p = m.get_payload()[-1]; a, _, b = mime.partition("/"); p.add_related(data, maintype=a, subtype=b, cid=f"<{cid}>", filename=name, disposition="inline")
    if calendar:
        m.add_alternative(calendar[0], subtype="calendar", params={"method": calendar[1]}, cte="base64")
    for name, mime, data in attachments:
        a, _, b = (mime or "application/octet-stream").partition("/")
        if a == "message":
            a, b = "application", "octet-stream"
        m.add_attachment(data, maintype=a, subtype=b or "octet-stream", filename=name)
    return m


def strip_bcc(raw):
    m = email.message_from_bytes(raw, policy=policy.SMTP)
    del m["Bcc"]
    return m.as_bytes()
