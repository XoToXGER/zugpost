"""Nachrichten lesen und erzeugen."""
import base64, email, html, mimetypes, re
from email import policy
from email.message import EmailMessage
from .plat import file_name
from email.utils import formataddr, formatdate, getaddresses, make_msgid, parsedate_to_datetime

class Policy(policy.EmailPolicy):
    """Übergroße Kopfzeilen kürzen: Ihre Auswertung könnte sonst den ganzen Speicher füllen."""
    LIMIT = {"to": 60000, "cc": 60000, "bcc": 60000, "references": 60000, "received": 60000, "content-type": 4000, "content-disposition": 4000}

    def header_fetch_parse(self, name, value):
        n = self.LIMIT.get(name.lower(), 8000)
        if not hasattr(value, "name") and len(value) > n:
            value = value[:n].rpartition(",")[0] or value[:n]
        if name.lower() in ("to", "cc", "bcc", "from", "reply-to", "sender") and len(value) > 3000 and max(map(value.count, '"(<')) > 40 + len(value) // 12:
            value = re.sub(r'["()<>]+', " ", value[:3000])
        return super().header_fetch_parse(name, value)


POL = Policy(raise_on_defect=False, utf8=False)


def parse(raw):
    try:
        return email.message_from_bytes(raw, policy=POL)
    except RecursionError:  # tausendfach verschachtelt: nur die Kopfzeilen lesen
        head = re.split(rb"\r?\n\r?\n", raw, maxsplit=1)[0]; head = re.sub(rb"(?im)^(content-|mime-)[^\n]*(\n[ \t][^\n]*)*\n?", b"", head)
        return email.message_from_bytes(head.rstrip() + b"\n\n(Diese Nachricht ist absichtlich oder durch einen Fehler unlesbar aufgebaut.)", policy=POL)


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


# --- HTML zerlegen --------------------------------------------------------
# Eigener Zerleger statt großer Suchmuster: Er läuft immer in einem Durchgang, auch bei absichtlich kaputten Mails.
_NAME, _GAP, _WORD, _BARE = re.compile(r"[^\s/>]+"), re.compile(r"[\s/]*"), re.compile(r"=?[^\s/>=]*"), re.compile(r"[^\s>]*")
_EQ = re.compile(r"\s*=\s*"); RAW = {"script", "style", "title", "noscript", "iframe", "noembed", "noframes"}


def html_tokens(h):
    """Liefert ("text", s), ("start", name, [(attribut, wert)]), ("end", name) und ("raw", name, inhalt)."""
    pos, n = 0, len(h)
    while pos < n:
        i = h.find("<", pos)
        if i < 0:
            yield "text", h[pos:]; return
        if i > pos:
            yield "text", h[pos:i]
        c = h[i + 1:i + 2]
        if c == "!" or c == "?":
            if h.startswith("<!--", i) and not h.startswith(("<!-->", "<!--->"), i):
                e = h.find("-->", i + 4); e = e + 2 if e >= 0 else -1
            else:
                e = h.find(">", i)
            if e < 0:
                return
            pos = e + 1; continue
        end = c == "/"; m = _NAME.match(h, i + 1 + end) if (h[i + 1 + end:i + 2 + end] or " ").isascii() and (h[i + 1 + end:i + 2 + end] or " ").isalpha() else None
        if not m:
            if end:  # </ ohne Namen: wie ein Kommentar
                e = h.find(">", i)
                if e < 0:
                    return
                pos = e + 1; continue
            yield "text", "<"; pos = i + 1; continue
        name, j, at = m[0].lower(), m.end(), []
        while True:
            j = _GAP.match(h, j).end()
            if j >= n:
                return  # nie geschlossen: gilt auch für Browser nicht als Element
            if h[j] == ">":
                j += 1; break
            w = _WORD.match(h, j); j = w.end(); v = ""; q = _EQ.match(h, j)
            if q:
                j = q.end(); c = h[j:j + 1]
                if c in ('"', "'") and c:
                    e = h.find(c, j + 1)
                    if e < 0:
                        return
                    v = h[j + 1:e]; j = e + 1
                else:
                    u = _BARE.match(h, j); v = u[0]; j = u.end()
            at.append((w[0].lower(), html.unescape(v)))
        pos = j
        if end:
            yield "end", name
        elif name in RAW:
            m = re.compile(rf"(?i)</{name}(?=[\s/>])").search(h, pos)
            if not m:
                return
            yield "raw", name, h[pos:m.start()]; e = h.find(">", m.end()); pos = e + 1 if e >= 0 else n
        else:
            yield "start", name, at


BREAKS = {"p", "div", "tr", "li", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6"}


def html_to_text(h):
    out = []
    for t in html_tokens(h):
        out.append(html.unescape(t[1]) if t[0] == "text" else "\n" if t[0] == "end" and t[1] in BREAKS or t[0] == "start" and t[1] == "br" else "" if t[0] == "raw" and t[1] == "noscript" else " ")
    h = re.sub(r"[ \t\xa0\u200b\u200c\u034f\xad]+", " ", "".join(out))
    return re.sub(r"\n\s*\n+", "\n\n", h).strip()


class Content:
    def __init__(self, msg):
        self.text, self.html, self.calendar = None, None, None
        self.attachments, self.inline, self.secret = [], {}, False
        self.encrypted = msg.get_content_type() == "multipart/encrypted" or None
        self.signed = msg.get_content_type() == "multipart/signed"
        self._walk(msg)
        if self.text and "-----BEGIN PGP MESSAGE-----" in self.text:
            self.encrypted = True

    def _walk(self, p, deep=0):
        ct = p.get_content_type()
        if deep > 40 or len(self.attachments) > 2000:
            return
        if p.is_multipart() and ct != "message/rfc822":
            for c in p.iter_parts() if hasattr(p, "iter_parts") else p.get_payload():
                self._walk(c, deep + 1)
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
        sig = ("application/pkcs7-signature", "application/x-pkcs7-signature", "application/pgp-signature") if self.signed else ()
        return [a for a in self.attachments if not (a["inline"] and a["cid"] in shown) and a["type"] not in sig]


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


def _light(t):
    """HTML-Mails erscheinen immer auf weißem Grund. Ihr eigener Dunkel-Stil würde dort weiße Schrift auf Weiß ergeben, deshalb gilt nur ihr heller."""
    t = re.sub(r"(?i)prefers-color-scheme\s*:\s*dark", "max-width:0px", t); t = re.sub(r"(?i)prefers-color-scheme\s*:\s*light", "min-width:0px", t)
    return re.sub(r"(?i)(?<![\w-])(?:supported-)?color-schemes?\s*:\s*[^;}\"'<>]+", "color-scheme:light", t)


GONE = {"meta", "base", "link", "frame", "frameset", "embed", "object", "applet", "param", "form", "input", "button", "select", "option", "textarea", "xmp", "plaintext", "template", "portal", "fencedframe", "audio", "video", "source", "track"}
REMOTE = re.compile(r"(?i)^\s*(?:https?:)?//"); CSS_REMOTE = re.compile(r"(?i)(?:url\(|@import)[\s\"']*(?:https?:)?//")


def clean_html(h, inline):
    """Baut die Mail aus geprüften Teilen neu auf: (html, hatte_externe_inhalte). Was nicht erkannt wird, kommt nicht mit."""
    out, ext = [], False

    def cid(m):
        p = inline.get(html.unescape(m[1])); return f"data:{p[0]};base64,{base64.b64encode(p[1]).decode()}" if p and re.fullmatch(r"image/[\w.+-]+", p[0]) else ""
    for t in html_tokens(h):
        if t[0] == "text":
            out.append(t[1].replace("<", "&lt;"))
        elif t[0] == "raw":
            if t[1] == "style":  # „<“ hat in Stilen nichts zu suchen und könnte in anderem Zusammenhang zu Elementen werden
                c = re.sub(r"cid:([^\"'\s>)]+)", cid, _light(t[2].replace("<", " "))); ext = ext or bool(CSS_REMOTE.search(c)); out.append(f"<style>{c}</style>")
        elif t[1] in GONE or not re.fullmatch(r"[a-z][\w:.-]*", t[1]):
            continue
        elif t[0] == "end":
            out.append(f"</{t[1]}>")
        else:
            xs = []
            for k, v in t[2]:
                if not re.fullmatch(r"[a-z_][\w:.-]*", k) or k.startswith("on") or k in ("srcset", "imagesrcset", "ping", "srcdoc", "formaction", "autofocus", "http-equiv", "nonce", "popover"):
                    continue
                if k in ("src", "background", "poster", "href", "xlink:href") and (t[1] not in ("a", "area")):
                    ext = ext or bool(REMOTE.match(v))
                elif k in ("style", "media"):
                    v = _light(v); ext = ext or bool(CSS_REMOTE.search(v))
                if "cid:" in v and k in ("src", "background", "style", "href", "xlink:href"):
                    v = re.sub(r"cid:([^\"'\s>)]+)", cid, v)
                xs.append(f' {k}="{html.escape(v)}"')
            out.append(f"<{t[1]}{''.join(xs)}>")
    return "".join(out), ext


def render_html(content, remote=False, dark=False):
    """Liefert (html, hatte_externe_inhalte). Skripte, Formulare und Rahmen werden entfernt."""
    if content.html:
        h, ext = clean_html(content.html, content.inline)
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
    """Nur die Bcc-Zeilen entfernen; alles andere bleibt Byte für Byte gleich, sonst würden Signaturen ungültig."""
    g = re.search(rb"\r?\n\r?\n", raw); n = g.start() if g else len(raw); head = re.sub(rb"(?im)^bcc[ \t]*:[^\n]*(?:\n[ \t][^\n]*)*(?:\n|\Z)", b"", raw[:n] + b"\n")
    return head[:-1] + raw[n:]


DOMAIN = re.compile(r"(?i)^(?:https?://)?(?:www\.)?((?:[\w-]+\.)+[a-z]{2,24})(?::\d+)?(?:[/?#]\S*)?$")
SECOND = {"co", "com", "org", "net", "gov", "ac", "edu", "or", "ne", "gv"}


def base_domain(h):
    ps = h.lower().rstrip(".").split("."); n = 3 if len(ps) > 2 and len(ps[-1]) == 2 and ps[-2] in SECOND else 2; return ".".join(ps[-n:])


def link_warning(h, url):
    """Grund, warum ein Link verdächtig ist, sonst leer: Der sichtbare Text nennt eine andere Adresse, oder das Ziel ist verschleiert."""
    from urllib.parse import urlsplit
    try:
        u = urlsplit(url); host = (u.hostname or "").lower()
    except ValueError:
        return "Die Adresse dieses Links ist ungewöhnlich aufgebaut."
    if "@" in u.netloc:
        return f"Der Link täuscht eine andere Adresse vor. Er führt zu {host}."
    texts, href, buf = [], None, []
    norm = lambda x: html.unescape(x or "").strip().rstrip("/")
    for t in html_tokens(h or ""):
        if t[0] == "start" and t[1] == "a":
            href, buf = dict(reversed(t[2])).get("href", ""), []
        elif t[0] == "text" and href is not None:
            buf.append(t[1])
        elif t[0] == "end" and t[1] == "a" and href is not None:
            norm(href).lower() == norm(url).lower() and texts.append(re.sub(r"[\s\u200b\xad]+", " ", html.unescape("".join(buf))).strip()); href = None
    for t in texts:
        m = DOMAIN.match(t)
        if m and "@" not in t and base_domain(m[1]) != base_domain(host) and not re.search(r"(?i)\.(pdf|docx?|xlsx?|pptx?|zip|jpe?g|png|txt|html?|ics)$", m[1]):
            return f"Im Text steht {m[1]}, der Link führt aber zu {host}. Das ist bei Newslettern üblich, bei Betrug aber auch."
    if "xn--" in host:
        try:
            shown = host.encode().decode("idna")
        except UnicodeError:
            shown = host
        return f"Die Adresse enthält besondere Zeichen, die anderen Buchstaben ähneln können: {shown}"
    return ""
