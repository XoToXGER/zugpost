import json, os, re, time
from datetime import datetime, timedelta
from PySide6.QtCore import QAbstractTableModel, QByteArray, QItemSelectionModel, QMimeData, QModelIndex, QPersistentModelIndex, QPoint, QRect, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QCursor, QDesktopServices, QDrag, QIcon, QPixmap, QFont, QFontMetrics, QPainter, QPen, QTextDocument
from PySide6.QtWidgets import (QAbstractItemView, QColorDialog, QDialog, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QInputDialog, QLineEdit, QMenu, QPlainTextEdit, QSplitter,
                               QStackedWidget, QStyle, QStyledItemDelegate, QTextBrowser, QToolBar, QToolButton, QToolTip, QTreeView, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)
from . import bezug, gcal, ical, mailutil as mu, pgp, plat, rules, smime, ui_extra as X, ui_insert as I
from .ui_common import *
try:
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings, QWebEngineUrlRequestInterceptor
    from PySide6.QtWebEngineWidgets import QWebEngineView
    WEB = not os.environ.get("ZUGPOST_NOWEB")
except ImportError:
    WEB = False

ROLE_ICON = {"inbox": "inbox", "sent": "send", "drafts": "drafts", "trash": "delete", "junk": "junk", "archive": "archive"}
ROLE_NAME = {"inbox": "Posteingang", "sent": "Gesendet", "drafts": "Entwürfe", "trash": "Papierkorb", "junk": "Junk", "archive": "Archiv"}
COLS = ["Von / An", "Betreff", "Datum", "Größe", "Kategorien", "Ordner", "Empfänger", "Wichtigkeit", "Kennzeichnung", "Fällig", "Anhang"]
KEYS = ["m.sender_name COLLATE NOCASE", "m.subject COLLATE NOCASE", "m.date", "m.size", "m.categories", "f.name COLLATE NOCASE", "m.rcpt COLLATE NOCASE", "m.importance", "m.flagged", "CASE WHEN m.flagged=1 AND m.due!='' THEN m.due ELSE '9999' END", "m.has_att"]
HIDDEN = [4, 5, 6, 7, 8, 9, 10]
DESC = (2, 3, 4, 7, 8, 10)
MIME = "application/x-zugpost-messages"


def safe_url(u):
    return u.scheme().lower() in ("http", "https", "mailto")


if WEB:
    class Guard(QWebEngineUrlRequestInterceptor):
        remote = False

        def interceptRequest(self, i):
            u = i.requestUrl().scheme()
            if u in ("data", "about", "blob") or (self.remote and u in ("http", "https") and i.resourceType() in (i.ResourceType.ResourceTypeImage, i.ResourceType.ResourceTypeStylesheet)):
                return
            i.block(True)

    class Page(QWebEnginePage):
        link = Signal(QUrl)

        def acceptNavigationRequest(self, url, typ, main):
            if typ == QWebEnginePage.NavigationTypeLinkClicked:
                self.link.emit(url)
                return False
            return url.scheme() in ("data", "about")

        def createWindow(self, _):
            return None


class Browser(QTextBrowser):
    def loadResource(self, t, url):
        if url.scheme() == "data":
            return super().loadResource(t, url)
        return QByteArray()


class SafeDocument(QTextDocument):
    """Zum Drucken und für PDF: lädt nur Bilder, die in der Nachricht selbst stecken, nie Dateien oder Netzlaufwerke."""
    def loadResource(self, t, url):
        return super().loadResource(t, url) if url.scheme() == "data" else QByteArray()


class HtmlView(QStackedWidget):
    link = Signal(QUrl); hover = Signal(str)

    def __init__(self):
        super().__init__(); self.zoom, self.back = 1.0, False; self.text = Browser(); self.text.setFrameShape(QFrame.NoFrame); self.text.setOpenLinks(False); self.text.anchorClicked.connect(self.link); self.text.highlighted.connect(lambda u: self.hover.emit(u.toString())); self.web = None
        self.addWidget(self.text)

    def make_web(self):
        self.prof = QWebEngineProfile(self); self.guard = Guard(self); self.prof.setUrlRequestInterceptor(self.guard); self.web = QWebEngineView(self); self.page = Page(self.prof, self.web); self.web.setPage(self.page)
        st = self.page.settings()
        for a in ("JavascriptEnabled", "PluginsEnabled", "LocalStorageEnabled", "LocalContentCanAccessFileUrls", "LocalContentCanAccessRemoteUrls", "FullScreenSupportEnabled", "WebGLEnabled", "DnsPrefetchEnabled"):
            st.setAttribute(getattr(QWebEngineSettings.WebAttribute, a), False)
        self.page.link.connect(self.link); self.page.linkHovered.connect(self.hover); self.web.setContextMenuPolicy(Qt.NoContextMenu); self.prof.downloadRequested.connect(lambda d: d.cancel()); self.addWidget(self.web)

    def release(self):
        """Den eingebauten Browser beenden, solange niemand hinsieht; showEvent holt die Nachricht zurück."""
        if self.web:
            w, g, f, self.web = self.web, self.page, self.prof, None; self.back = self.currentWidget() is w; self.setCurrentWidget(self.text); self.text.clear(); self.removeWidget(w); g.destroyed.connect(f.deleteLater); g.deleteLater(); w.deleteLater()

    def showEvent(self, e):
        super().showEvent(e)
        if self.back:
            self.back = False; self.show_html(*self.last)

    def show_html(self, h, remote=False, rich=True):
        self.html = h; self.marks = []; self.last, self.back = (h, remote, rich), False
        if WEB and rich and len(h) < 1_300_000:
            if not self.web:
                self.make_web()
            self.guard.remote = remote; self.page.setBackgroundColor(QColor("white")); self.web.setHtml(h, QUrl("about:blank")); self.web.setZoomFactor(self.zoom); self.setCurrentWidget(self.web)
        else:
            self.text.setHtml(re.sub(r"<meta[^>]*>", "", h)); self.setCurrentWidget(self.text)

    def highlight(self, words):
        """Suchbegriffe in der Nachricht hervorheben."""
        if not words:
            return
        if self.web and self.currentWidget() is self.web:
            def go(ok, w=words[0]):
                try:
                    self.page.loadFinished.disconnect(go)
                except (RuntimeError, TypeError):
                    pass
                self.page.findText(w)
            self.page.loadFinished.connect(go); return
        from PySide6.QtGui import QTextCharFormat
        from PySide6.QtWidgets import QTextEdit
        f = QTextCharFormat(); f.setBackground(QColor("#ffe08a")); f.setForeground(QColor("#1c2225")); d = self.text.document()
        for w in words:
            c = d.find(w)
            while not c.isNull() and len(self.marks) < 500:
                s = QTextEdit.ExtraSelection(); s.cursor, s.format = c, f; self.marks.append(s); c = d.find(w, c)
        self.text.setExtraSelections(self.marks)

    def set_zoom(self, z):
        old, self.zoom = self.zoom, min(3, max(.5, z)); f = self.text.font(); f.setPointSizeF(max(6, 10 * self.zoom)); self.text.setFont(f)
        if self.web:
            self.web.setZoomFactor(self.zoom)


# Je Sortierung die Spalten, nach denen gruppiert wird; alles andere holt eine Zeile erst, wenn sie gezeigt wird
NEED = {0: "m.sender_name,m.sender,m.rcpt,f.role frole", 3: "m.size", 4: "m.categories", 5: "f.name fname,f.role frole", 6: "m.rcpt", 7: "m.importance", 8: "m.flagged", 9: "m.flagged,m.due", 10: "m.has_att"}
FULL = """SELECT m.id,m.folder_id,m.thread,m.subject,m.sender_name,m.sender,m.rcpt,m.date,m.size,m.preview,m.seen,m.flagged,m.answered,m.has_att,m.importance,m.pinned,m.categories,m.snooze_until,m.due,f.name fname,f.role frole,(SELECT prio FROM hints WHERE msg_id=m.id AND status='open') ai
    FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.id=?"""
EMPTY = dict(folder_id=0, subject="", sender_name="", sender="", rcpt="", size=0, preview="", flagged=0, answered=0, has_att=0, importance=0, categories="", snooze_until=0, due="", fname="", frole="", ai=None)


class Mail:
    """Eine Zeile der Liste: wenige Angaben sofort, der Rest bei Bedarf."""
    __slots__ = ("row", "model")

    def __init__(self, row, model):
        self.row, self.model = row, model

    def __getitem__(self, k):
        try:
            return self.row[k]
        except IndexError:
            return self.model.full(self.row)[k]

    def keys(self):
        return self.model.full(self.row).keys()


class Model(QAbstractTableModel):
    PLAIN, PICK = Qt.ItemIsEnabled, Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled  # fertig berechnet: Qt fragt für jede Zeile

    def __init__(self, page):
        super().__init__(page); self.p, self.s, self.rows, self.open, self.where, self.args = page, page.s, [], set(), "0", []
        self.sort_col, self.desc, self.threads, self.sent = 2, True, True, False; self.folded, self.seen = set(), {}

    def columnCount(self, _=QModelIndex()):
        return len(COLS)

    def rowCount(self, p=QModelIndex()):
        return 0 if p.isValid() else len(self.rows)

    def headerData(self, s, o, r=Qt.DisplayRole):
        if o == Qt.Horizontal and r == Qt.DisplayRole:
            return COLS[s]

    def flags(self, i):
        return self.PLAIN if not i.isValid() or self.rows[i.row()][0] == "h" else self.PICK

    def mimeTypes(self):
        return [MIME]

    def mimeData(self, ix):
        m = QMimeData(); m.setData(MIME, json.dumps(self.p.expand_ids({self.rows[i.row()][1]["id"] for i in ix if self.rows[i.row()][0] == "m"})).encode()); return m

    def full(self, row):
        """Alle Angaben zu einer Nachricht; behalten werden nur die zuletzt gezeigten."""
        d = self.seen.get(row["id"])
        if d is None:
            if len(self.seen) > 500:
                self.seen.clear()
            f = self.s.one(FULL, row["id"]); d = self.seen[row["id"]] = {**(dict(f) if f else EMPTY), **dict(row)}
            if d["ai"] is not None:  # Farbe des KI-Zeichens; ohne das Modul gibt es keins
                d["ai"] = next(iter(self.p.mods.each("color", d["ai"])), None)
        return d

    def load(self, where=None, args=None):
        if where is not None:
            self.where, self.args = where, args or []
        key = KEYS[self.sort_col]
        need = NEED.get(self.sort_col)
        data = [Mail(x, self) for x in self.s.all(f"""SELECT m.id,m.thread,m.date,m.seen,m.pinned{"," + need if need else ""} FROM messages m JOIN folders f ON f.id=m.folder_id
            WHERE m.deleted=0 AND {self.where} ORDER BY m.pinned DESC,{key} {'DESC' if self.desc else 'ASC'},m.date DESC LIMIT 20000""", *self.args)]
        rows, count, fresh = [], {}, {}
        if self.threads:
            for d in data:
                t = d["thread"]; count[t] = count.get(t, 0) + 1
                if not d["seen"]:
                    fresh[t] = fresh.get(t, 0) + 1
        done, head, show = set(), None, self.s.get("groups", True)
        for d in data:
            if self.threads:
                if d["thread"] in done:
                    continue
                done.add(d["thread"])
            if show and (self.sort_col != 1 or d["pinned"]):
                h = "Angeheftet" if d["pinned"] else self.group(d)
                if h != head:
                    head = h; rows.append(["h", h, 0])
                rows and head in self.folded and self.count_up(rows)
                if h in self.folded:
                    continue
            t = d["thread"]; n = count.get(t, 1)
            rows.append(("m", d, 0, n, fresh.get(t, 0) if self.threads else int(not d["seen"])))
            if n > 1 and t in self.open:
                rows += [("m", x, 1, 1, int(not x["seen"])) for x in data if x["thread"] == t and x["id"] != d["id"]]
        self.beginResetModel(); self.rows = rows; self.seen = {}; self.total = len(data); self.endResetModel()

    @staticmethod
    def count_up(rows):
        rows[-1][2] += 1

    def group(self, d):
        """Gruppenüberschrift passend zur Sortierung"""
        c = self.sort_col
        if c == 2:
            return day_group(d["date"])
        if c == 3:
            return next(t for n, t in ((10485760, "Über 10 MB"), (1048576, "1 bis 10 MB"), (102400, "100 KB bis 1 MB"), (-1, "Unter 100 KB")) if d["size"] >= n)
        if c == 9:
            if not d["flagged"] or not d["due"]:
                return "Ohne Datum"
            from datetime import date
            n = (date.fromisoformat(d["due"]) - date.today()).days; return "Überfällig" if n < 0 else "Heute" if n == 0 else "Morgen" if n == 1 else "Nächste 7 Tage" if n < 8 else "Später"
        return {0: lambda: self.who(d), 4: lambda: d["categories"].replace(",", ", ") or "Ohne Kategorie", 5: lambda: ROLE_NAME.get(d["frole"]) or d["fname"], 6: lambda: d["rcpt"] or "(kein Empfänger)", 7: lambda: ("Niedrige", "Normale", "Hohe")[(d["importance"] > 0) - (d["importance"] < 0) + 1] + " Wichtigkeit",
                8: lambda: "Gekennzeichnet" if d["flagged"] else "Nicht gekennzeichnet", 10: lambda: "Mit Anhang" if d["has_att"] else "Ohne Anhang"}.get(c, lambda: "")()

    def who(self, d):
        if d["frole"] in ("sent", "drafts"):
            return ", ".join(n or a for n, a in mu.split_addresses(d["rcpt"] or "")) or "(kein Empfänger)"
        return d["sender_name"] or d["sender"] or "(unbekannt)"

    def data(self, i, r=Qt.DisplayRole):
        x = self.rows[i.row()]; c = i.column()
        if r == Qt.UserRole:
            return x
        if x[0] == "h":
            if r == Qt.DisplayRole and c == 0:
                return ("▸ " if x[1] in self.folded else "▾ ") + x[1] + (f"  ({x[2]})" if x[2] else "")
            if r == Qt.FontRole:
                f = QFont(); f.setBold(True); return f
            return None
        d = x[1]
        if r in (Qt.DisplayRole, Qt.AccessibleTextRole):
            if c == 0:
                return ("     " * x[2]) + self.who(d) + (f"  ({x[3]})" if x[3] > 1 else "")
            return [None, ("! " if d["importance"] > 0 else "") + (d["subject"] or "(kein Betreff)"), short_date(d["date"]), size_text(d["size"]), d["categories"].replace(",", ", "), d["fname"], d["rcpt"], {1: "Hoch", -1: "Niedrig"}.get(d["importance"], ""), "Ja" if d["flagged"] else "", self.due(d), "Ja" if d["has_att"] else ""][c]
        if r == Qt.FontRole and x[4]:
            f = QFont(); f.setBold(True); return f
        if r == Qt.DecorationRole and c == 0:
            return icon("flag", "#c9502e") if d["flagged"] else icon("attach") if d["has_att"] else None
        if r == Qt.DecorationRole and c == 1 and d["ai"] is not None:
            return icon("ai", d["ai"])
        if r == Qt.ToolTipRole:
            return plain_tip(f"{d['subject']}\n{d['sender']}\n{long_date(d['date'])}")

    @staticmethod
    def due(d):
        return f"{d['due'][8:]}.{d['due'][5:7]}." if d["flagged"] and d["due"] else ""

    def sort(self, col, order=Qt.DescendingOrder):
        self.sort_col, self.desc = col, order == Qt.DescendingOrder; self.load()

    def row_of(self, mid):
        for i, x in enumerate(self.rows):
            if x[0] == "m" and x[1]["id"] == mid:
                return i
        return -1


class Delegate(QStyledItemDelegate):
    """Mehrzeilige Darstellung; Dichte und Vorschauzeilen sind einstellbar."""
    def __init__(self, page):
        super().__init__(page); self.p = page

    def sizeHint(self, o, i):
        if self.p.columns:
            return QSize(0, {"tight": 21, "normal": 26, "roomy": 32}[self.p.density])
        x = i.data(Qt.UserRole); h = QFontMetrics(o.font).height(); pad = {"tight": 3, "normal": 7, "roomy": 11}[self.p.density]
        return QSize(100, h + 10) if x[0] == "h" else QSize(100, h * (2 + self.p.preview) + 2 * pad + 4)

    # Schnellaktionen beim Überfahren mit der Maus, links neben dem Datum
    def quick(self, r, font, d):
        """[(Aktion, Symbol, Hinweis, Fläche)] und ob das Datum daneben noch Platz hat"""
        if self.p.columns or not self.p.s.get("hover_actions", True):
            return [], True
        fm = QFontMetrics(font); pad = {"tight": 3, "normal": 7, "roomy": 11}[self.p.density]; h = fm.height() + 6; w = max(26, h); f = QFont(font); f.setBold(True); date_w = QFontMetrics(f).horizontalAdvance(short_date(d["date"])) + 8; room = r.width() - 26 - (44 if self.p.avatars else 0) - 4 * w - date_w >= 70
        e = r.right() - 12 - (date_w if room else 0); y = r.top() + pad - 3; gone = d["frole"] == "trash"
        return [(k, ic, t, QRect(e - (4 - n) * w, y, w, h)) for n, (k, ic, t) in enumerate((("read", "mail" if d["seen"] else "read", "Als ungelesen markieren" if d["seen"] else "Als gelesen markieren"), ("flag", "flag", "Kennzeichnung entfernen" if d["flagged"] else "Kennzeichnen"), ("pin", "pin", "Lösen" if d["pinned"] else "Anheften"), ("delete", "delete", "Endgültig löschen" if gone else "Löschen")))], room

    def hit(self, view, pos):
        """(Aktion, Hinweis, Nachricht) unter dem Mauszeiger"""
        i = view.indexAt(pos); x = i.data(Qt.UserRole) if i.isValid() else None
        return next(((k, t, x[1]) for k, _, t, a in self.quick(view.visualRect(i), view.font(), self.shown(x))[0] if a.contains(pos)), None) if x and x[0] == "m" else None

    @staticmethod
    def shown(x):
        """Eine zugeklappte Unterhaltung gilt als ungelesen, wenn eine Nachricht darin es ist"""
        d = dict(x[1]); d["seen"] = 0 if x[4] else 1; return d

    def helpEvent(self, e, view, o, i):
        z = self.hit(view, e.pos())
        if z:
            QToolTip.showText(e.globalPos(), z[1], view); return True
        return super().helpEvent(e, view, o, i)

    def paint(self, q, o, i):
        x = i.data(Qt.UserRole)
        if self.p.columns:
            return super().paint(q, o, i)
        q.save(); q.setRenderHint(QPainter.Antialiasing); r = o.rect; pal = o.palette; h = QFontMetrics(o.font).height(); pad = {"tight": 3, "normal": 7, "roomy": 11}[self.p.density]
        line = pal.mid().color(); dim = pal.placeholderText().color()
        if x[0] == "h":
            f = QFont(o.font); f.setBold(True); f.setPointSizeF(f.pointSizeF() * .9); q.setFont(f); q.fillRect(r, pal.alternateBase()); q.setPen(dim); q.drawText(r.adjusted(14, 0, -8, 0), Qt.AlignVCenter, i.data(Qt.DisplayRole)); q.restore(); return
        _, d, depth, n, unread = x; sel = o.state & QStyle.State_Selected
        if sel:
            q.fillRect(r, pal.highlight())
        elif d["flagged"] and self.p.tint:
            q.fillRect(r, QColor("#3d3222" if is_dark() else "#fff6da"))
        elif o.state & QStyle.State_MouseOver:
            q.fillRect(r, QColor("#263842" if is_dark() else "#e3eef4"))
        fg = pal.highlightedText().color() if sel else pal.text().color(); sub = QColor(fg) if sel else dim; accent = QColor("white") if sel else pal.link().color()
        if unread:
            q.fillRect(QRect(r.left(), r.top() + 2, 3, r.height() - 4), accent)
        L, R, y = r.left() + 14 + depth * 20, r.right() - 12, r.top() + pad
        if self.p.avatars:
            s = min(34, h * 2); q.setPen(Qt.NoPen); c = QColor.fromHsl(sum(map(ord, d["sender"] or "x")) * 47 % 360, 90, 110); q.setBrush(c); q.drawEllipse(QRectF(L, y + 1, s, s)); q.setPen(QColor("white")); f = QFont(o.font); f.setBold(True); q.setFont(f)
            q.drawText(QRectF(L, y + 1, s, s), Qt.AlignCenter, (self.p.model.who(d) or "?").strip('"( ')[:1].upper()); L += s + 10
        if n > 1:
            q.setPen(QPen(sub, 1.6)); cy = y + h / 2; from PySide6.QtCore import QPointF
            pts = [QPointF(L, cy - 2), QPointF(L + 4, cy + 2), QPointF(L + 8, cy - 2)] if d["thread"] in self.p.model.open else [QPointF(L + 2, cy - 4), QPointF(L + 6, cy), QPointF(L + 2, cy + 4)]
            q.drawPolyline(pts)
        x0 = L + (15 if n > 1 else 0)
        f = QFont(o.font); f.setBold(bool(unread)); q.setFont(f); fm = QFontMetrics(f)
        dt = short_date(d["date"]); w = fm.horizontalAdvance(dt); acts, room = self.quick(r, o.font, self.shown(x)) if o.state & QStyle.State_MouseOver else ([], True)
        if room:
            q.setPen(accent if unread else sub); q.drawText(QRect(R - w, y, w + 2, h), Qt.AlignVCenter, dt)
        if acts:
            m = self.p.list.viewport().mapFromGlobal(QCursor.pos()); w = R - acts[0][3].left()
            for k, ic, _, a in acts:
                on = a.contains(m)
                if on:
                    q.setPen(Qt.NoPen); q.setBrush(QColor(255, 255, 255, 60) if sel else line); q.drawRoundedRect(QRectF(a).adjusted(1, 1, -1, -1), 4, 4)
                c = "#ffffff" if sel else "#c9502e" if k == "flag" and d["flagged"] or k == "delete" and on else pal.link().color().name() if k == "pin" and d["pinned"] else fg.name(); s = min(16, a.height() - 4); q.drawPixmap(QRect(a.center().x() - s // 2 + 1, a.center().y() - s // 2 + 1, s, s), icon(ic, c).pixmap(32, 32))
        q.setPen(fg); t = self.p.model.who(d) + (f"  {n}" if n > 1 else ""); q.drawText(QRect(x0, y, R - w - 12 - x0, h), Qt.AlignVCenter, fm.elidedText(t, Qt.ElideRight, R - w - 12 - x0))
        y += h + 1; e = R
        for on, ic, col in ((d["ai"] is not None, "ai", None if sel else d["ai"]), (d["flagged"], "flag", "#e07a5f" if sel else "#c9502e"), (d["pinned"], "pin", None), (d["has_att"], "attach", None), (d["answered"], "reply", None)):
            if on:
                e -= 17; q.drawPixmap(QRect(e, y + (h - 14) // 2, 14, 14), icon(ic, col or sub.name()).pixmap(28, 28))
        if self.p.model.due(d):
            t = "bis " + self.p.model.due(d); from datetime import date
            w = fm.horizontalAdvance(t) + 6; e -= w; q.setPen(fg if sel else QColor("#e07a5f" if is_dark() else "#b8412f") if d["due"] < date.today().isoformat() else sub); q.drawText(QRect(e, y, w, h), Qt.AlignVCenter, t)
        for c in reversed([c for c in d["categories"].split(",") if c]):
            fs = QFont(o.font); fs.setPointSizeF(fs.pointSizeF() * .82); m2 = QFontMetrics(fs); cw = m2.horizontalAdvance(c) + 12
            if e - cw < L + 90:
                break
            e -= cw + 4; q.setPen(Qt.NoPen); q.setBrush(QColor(self.p.cats.get(c, "#78848a"))); q.drawRoundedRect(QRectF(e, y + 1, cw, h - 2), 4, 4); q.setPen(QColor("white")); q.setFont(fs); q.drawText(QRectF(e, y + 1, cw, h - 2), Qt.AlignCenter, c)
        q.setFont(f); q.setPen(fg); s = d["subject"] or "(kein Betreff)"
        if d["importance"] > 0:
            q.setPen(QColor("#ffb4a2") if sel else QColor("#c9502e")); q.drawText(QRect(L, y, 10, h), Qt.AlignVCenter, "!"); L2 = L + 9; q.setPen(fg)
        else:
            L2 = L
        q.drawText(QRect(L2, y, e - 6 - L2, h), Qt.AlignVCenter, fm.elidedText(s, Qt.ElideRight, e - 6 - L2)); y += h + 1
        if self.p.preview:
            q.setFont(o.font); q.setPen(sub); fm = QFontMetrics(o.font); t = d["preview"] or ""
            if self.p.preview == 1:
                q.drawText(QRect(L, y, R - L, h), Qt.AlignVCenter, fm.elidedText(t, Qt.ElideRight, R - L))
            else:
                q.drawText(QRect(L, y, R - L, h * self.p.preview + 1), Qt.TextWordWrap, t)
        if not sel:
            q.setPen(line); q.drawLine(r.left() + 14, r.bottom(), r.right(), r.bottom())
        q.restore()


def drag_label(n, to="", ratio=1.0):
    """Kleines Etikett am Mauszeiger, damit die Ordner beim Ziehen sichtbar bleiben"""
    f = QFont(QApplication.font()); f.setBold(True); fm = QFontMetrics(f); t = fm.elidedText(f"{n} Nachricht{'en' * (n != 1)}" + (f" nach {to}" if to else ""), Qt.ElideRight, 320); w, h = fm.horizontalAdvance(t) + 40, fm.height() + 12
    px = QPixmap(int(w * ratio), int(h * ratio)); px.setDevicePixelRatio(ratio); px.fill(Qt.transparent); q = QPainter(px); q.setRenderHint(QPainter.Antialiasing); q.setPen(Qt.NoPen); q.setBrush(QColor("#2f6f8f")); q.drawRoundedRect(QRectF(0, 0, w, h), 6, 6)
    q.drawPixmap(QRect(9, (h - 16) // 2, 16, 16), icon("mail", "#ffffff").pixmap(32, 32)); q.setPen(QColor("white")); q.setFont(f); q.drawText(QRect(31, 0, w - 34, h), Qt.AlignVCenter, t); q.end(); return px


class ListView(QTreeView):
    eat = False; over = None; drag = None

    def startDrag(self, actions):
        m = self.model().mimeData(self.selectionModel().selectedRows()); self.n = len(json.loads(bytes(m.data(MIME))))
        if self.n:
            d = self.drag = QDrag(self); d.setMimeData(m); self.drag_to(""); d.exec(actions, Qt.CopyAction); self.drag = None

    def drag_to(self, name):
        """Ziel im Etikett zeigen; es steht rechts unter dem Mauszeiger"""
        if self.drag:
            self.drag.setPixmap(drag_label(self.n, name, self.devicePixelRatioF())); self.drag.setHotSpot(QPoint(-14, -10))

    def mouseMoveEvent(self, e):
        """Symbol unter der Maus hervorheben"""
        if not e.buttons():
            z = self.itemDelegate().hit(self, e.position().toPoint()); z = z and (z[0], z[2]["id"])
            if z != self.over:
                self.over = z; self.viewport().update(); self.viewport().setCursor(Qt.PointingHandCursor if z else Qt.ArrowCursor)
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        self.over = None; self.viewport().unsetCursor(); super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        if self.eat:
            self.eat = False; return
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        if self.itemDelegate().hit(self, e.position().toPoint()):  # zweiter Klick trifft nach dem Löschen sonst die nächste Mail
            self.eat = True; return
        super().mouseDoubleClickEvent(e)

    def mousePressEvent(self, e):
        z = e.button() == Qt.LeftButton and not e.modifiers() and self.itemDelegate().hit(self, e.position().toPoint())
        if z:
            self.eat = True; self.window_page.quick(z[0], z[2]["id"]); return
        i = self.indexAt(e.position().toPoint()); p = self.window_page
        if i.isValid():
            x = i.data(Qt.UserRole)
            if x[0] == "h" and e.button() == Qt.LeftButton:
                p.model.folded ^= {x[1]}; p.reload(); return
            if x[0] == "m" and x[3] > 1 and e.button() == Qt.LeftButton and not p.columns:
                r = self.visualRect(i); L = r.left() + 14 + (min(34, self.fontMetrics().height() * 2) + 10 if p.avatars else 0)
                if L - 6 <= e.position().x() <= L + 13 and e.position().y() < r.top() + self.fontMetrics().height() + 14:
                    p.toggle_thread(x[1]["thread"]); return
        super().mousePressEvent(e)


HOVER = lambda: QColor("#33505f" if is_dark() else "#cfe2ec")


class Folders(QTreeWidget):
    """Ordnerbereich: Die Zeile unter der Maus wird auf ganzer Breite hervorgehoben und bekommt einen Menüknopf."""
    dropped = Signal(list, int); menu = Signal(QPoint); over = Signal(str); shown = ""

    def __init__(self):
        super().__init__(); self.hot = QPersistentModelIndex(); self.setMouseTracking(True); b = self.dots = QToolButton(self.viewport()); b.setIcon(icon("more")); b._ic = "more"; b.setToolTip("Ordnermenü"); b.setAccessibleName("Ordnermenü"); b.setFocusPolicy(Qt.NoFocus); b.setCursor(Qt.ArrowCursor); b.hide()
        b.clicked.connect(lambda: self.hot.isValid() and self.menu.emit(self.visualRect(QModelIndex(self.hot)).center())); self.verticalScrollBar().valueChanged.connect(lambda _: self.point())

    def point(self, pos=None):
        """Zeile unter der Maus bestimmen; ohne Angabe an der jetzigen Mausstelle"""
        if pos is None:
            pos = self.viewport().mapFromGlobal(QCursor.pos()) if self.viewport().underMouse() else QPoint(-1, -1)
        i = self.indexAt(pos) if self.viewport().rect().contains(pos) else QModelIndex(); k = i.data(Qt.UserRole) if i.isValid() else None
        if not k or k[0].startswith("h-"):
            i = QModelIndex()
        self.hot = QPersistentModelIndex(i); self.viewport().update(); r = self.visualRect(i)
        if i.isValid() and k[0] in ("folder", "search"):
            s = min(24, r.height() - 2); self.dots.setIconSize(QSize(16, 16)); on = self.currentIndex() == i; self.dots.setIcon(icon("more", "#ffffff" if on else None)); self.dots.setStyleSheet(f"QToolButton{{padding:0;border-radius:4px}} QToolButton:hover{{background:{'rgba(255,255,255,60)' if on else 'rgba(120,132,138,90)'}}}"); self.dots.setGeometry(self.viewport().width() - s - 4, r.center().y() - s // 2 + 1, s, s); self.dots.show()
        else:
            self.dots.hide()

    def mouseMoveEvent(self, e):
        self.point(e.position().toPoint()); super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        self.point(QPoint(-1, -1)); super().leaveEvent(e)

    def drawRow(self, q, o, i):
        if self.hot.isValid() and QModelIndex(self.hot) == i and i != self.currentIndex():
            q.fillRect(QRect(0, o.rect.y(), self.viewport().width(), o.rect.height()), HOVER())
        super().drawRow(q, o, i)

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(MIME):
            e.acceptProposedAction()

    def target(self, e):
        i = self.itemAt(e.position().toPoint()); k = i.data(0, Qt.UserRole) if i else None
        return k[1] if k and k[0] == "folder" else None

    def name_target(self, name):
        if name != self.shown:
            self.shown = name; self.over.emit(name)

    def dragMoveEvent(self, e):
        t = self.target(e); self.point(e.position().toPoint() if t else QPoint(-1, -1)); self.dots.hide(); self.name_target(self.itemAt(e.position().toPoint()).data(0, Qt.UserRole + 2) if t else "")  # Ziel zeigen
        e.acceptProposedAction() if self.target(e) else e.ignore()

    def dragLeaveEvent(self, e):
        self.point(QPoint(-1, -1)); self.name_target(""); super().dragLeaveEvent(e)

    def dropEvent(self, e):
        t = self.target(e); self.point(QPoint(-1, -1)); self.shown = ""
        if t:
            self.dropped.emit(json.loads(bytes(e.mimeData().data(MIME))), t); e.setDropAction(Qt.CopyAction); e.accept()


class Reader(QWidget):
    def __init__(self, page):
        super().__init__(); self.p, self.s, self.mid, self.c = page, page.s, None, None
        v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(0)
        self.head = QWidget(); h = QVBoxLayout(self.head); h.setContentsMargins(16, 12, 12, 10); h.setSpacing(3)
        self.subj = label("", "h1", True); self.subj.setTextInteractionFlags(Qt.TextSelectableByMouse); h.addWidget(self.subj)
        self.frm, self.to = label(), label("", "dim", True); self.frm.setTextInteractionFlags(Qt.TextSelectableByMouse); self.to.setTextInteractionFlags(Qt.TextSelectableByMouse); h.addWidget(self.frm); h.addWidget(self.to)
        v.addWidget(self.head); self.bars = QVBoxLayout(); v.addLayout(self.bars); self.attw = QWidget(); self.att = QHBoxLayout(self.attw); self.att.setContentsMargins(12, 4, 12, 4); self.att.setAlignment(Qt.AlignLeft); v.addWidget(self.attw)
        self.view = HtmlView(); v.addWidget(self.view, 1); self.pre = None; self.view.link.connect(self.open_link); self.view.hover.connect(lambda u: page.main.statusBar().showMessage(u)); self.clear()

    def clear(self, text="Keine Nachricht ausgewählt"):
        self.end_preview(); self.mid = None; self.head.hide(); self.attw.hide(); self.reset_bars(); col = QApplication.palette().placeholderText().color().name()
        self.view.show_html(f'<html><body style="color:{col}"><p align="center"><br><br><br>{text}</p></body></html>', rich=False)

    def preview(self, a):
        """Anhang an der Stelle der Nachricht anzeigen."""
        items = [x for x in self.c.visible_attachments() if I.kind(x)]; i = next((n for n, x in enumerate(items) if x["data"] is a["data"] and x["name"] == a["name"]), None)
        if i is None:
            return self.open_att(a)
        if not self.pre:
            self.pre = I.Preview(self); self.layout().addWidget(self.pre, 1)
        self.view.hide(); self.pre.show(); self.pre.show_items(items, i); self.pre.setFocus()

    def end_preview(self):
        if self.pre and not self.pre.isHidden():
            self.pre.hide(); self.pre.drop(); self.view.show()

    def reset_bars(self):
        self.aiw = self.sow = self.mdw = None
        while self.bars.count():
            w = self.bars.takeAt(0).widget(); w.hide(); w.deleteLater()

    def ai_bar(self):
        """Leisten der Module zur geöffneten Mail, immer ganz oben"""
        if getattr(self, "aiw", None):
            self.bars.removeWidget(self.aiw); self.aiw.hide(); self.aiw.deleteLater(); self.aiw = None
        if getattr(self, "sow", None):
            self.bars.removeWidget(self.sow); self.sow.hide(); self.sow.deleteLater(); self.sow = None
        for n, w in self.p.mods.join("reader", self.p.main, self.mid) if self.mid else ():
            setattr(self, n, w); self.bars.insertWidget(0, w)
        self.made_bar()

    def made_bar(self):
        """Was aus dieser Mail entstanden ist, mit Weg dorthin"""
        if getattr(self, "mdw", None):
            self.bars.removeWidget(self.mdw); self.mdw.hide(); self.mdw.deleteLater(); self.mdw = None
        skip = self.p.mods.join("covers", self.mid) if self.mid else (); xs = [x for x in bezug.made(self.s, self.mid) if (x["kind"], x["id"]) not in skip] if self.mid else []
        if xs:
            n = self.bars.count(); self.bar("\n".join(bezug.text(x) for x in xs[:4]) + (f"\nund {len(xs) - 4} weitere" if len(xs) > 4 else ""), [("Öffnen" if len(xs) == 1 else ("Termin" if x["kind"] == "event" else "Aufgabe") + " öffnen", lambda x=x: self.p.main.open_made(x)) for x in xs[:2]]); self.mdw = self.bars.itemAt(n).widget()

    def bar(self, text, buttons=(), kind="bar"):
        w = QFrame(); w.setObjectName(kind); h = QHBoxLayout(w); h.setContentsMargins(16, 6, 12, 6); h.addWidget(label(text, wrap=True), 1)
        for t, fn in buttons:
            b = QToolButton(); b.setText(t); b.clicked.connect(lambda _=0, fn=fn: fn()); h.addWidget(b)
        self.bars.addWidget(w)

    def show_message(self, mid, content=None, images=False, verdict=None):
        r = self.s.one("SELECT * FROM messages WHERE id=?", mid)
        if not r:
            return self.clear()
        self.end_preview(); raw = self.s.raw(mid); self.mid, self.m = mid, mu.parse(raw); sm = None if content or not smime.available() else smime.kind(self.m); self.c = c = content or mu.Content(self.m); self.reset_bars(); self.head.show()
        self.subj.setText(r["subject"] or "(kein Betreff)"); self.frm.setText(mu.formataddr_u((r["sender_name"], r["sender"])) + "   ·   " + long_date(r["date"]))
        t = "An: " + mu.hdr(self.m, "To") + ("\nCc: " + mu.hdr(self.m, "Cc") if mu.hdr(self.m, "Cc") else ""); self.to.setText(t if len(t) < 400 else t[:400] + " …"); self.to.setToolTip(plain_tip(t) if len(t) >= 400 else "")
        rep = mu.split_addresses(mu.hdr(self.m, "Reply-To"))
        if rep and rep[0][1].lower().split("@")[-1] != r["sender"].split("@")[-1]:
            self.bar(f"Antworten gehen an eine andere Adresse: {rep[0][1]}")
        if r["sender_name"] and re.search(r"\S+@\S+\.\w+", r["sender_name"]) and r["sender"] not in r["sender_name"].lower():
            self.bar(f"Vorsicht: Der angezeigte Name enthält eine andere Adresse. Tatsächlicher Absender: {r['sender']}", kind="badbar")
        if verdict:
            self.bar(verdict[1], [("Zertifikat vertrauen …", lambda: self.trust(verdict[2]))] if len(verdict) > 2 and verdict[2] else (), kind={"gut": "goodbar", "schlecht": "badbar"}.get(verdict[0], "bar"))
        elif sm:
            self.bar("S/MIME: wird geprüft …" if sm != "encrypted" else "S/MIME: wird entschlüsselt …"); background(self.s, lambda _: smime.open_mail(self.s, raw, r["sender"]), lambda o: self.mid == mid and self.smime_done(mid, o), lambda e: self.mid == mid and (self.reset_bars(), self.bar(str(e) if isinstance(e, pgp.PGPError) else "Die S/MIME-Daten sind nicht lesbar.", kind="badbar")))
        elif c.encrypted and pgp.available():
            self.bar("Diese Nachricht ist mit PGP verschlüsselt.", [("Entschlüsseln", self.decrypt)])
        elif c.signed and pgp.available():
            sender = r["sender"]
            background(self.s, lambda _: pgp.verify(raw, sender), lambda v: self.mid == mid and self.bar(v[1], kind={"gut": "goodbar", "schlecht": "badbar"}.get(v[0], "bar")))
        allow = not c.secret and (images or r["sender"] in self.s.get("image_senders", []) or self.s.get("remote_images", False))
        html, ext = mu.render_html(c, allow, is_dark())
        if ext and c.secret:
            self.bar("Externe Bilder bleiben bei verschlüsselten Nachrichten aus. Über sie könnte der entschlüsselte Text nach außen gelangen.")
        elif ext and not allow:
            self.bar("Externe Bilder sind blockiert, damit Absender nicht sehen, ob du gelesen hast.", [("Bilder laden", lambda: self.show_message(mid, content, True, verdict)), ("Immer für diesen Absender", lambda: self.always_images(r["sender"]))])
        if c.calendar:
            self.invite()
        x = mu.hdr(self.m, "Expires") or mu.hdr(self.m, "Expiry-Date")
        if x:
            from email.utils import parsedate_to_datetime
            try:
                t = parsedate_to_datetime(x).timestamp(); self.bar(f"{'Abgelaufen seit' if t < time.time() else 'Gültig bis'} {long_date(t)}")
            except (TypeError, ValueError, OverflowError, OSError):
                pass
        sens = {"personal": "Persönlich", "private": "Privat", "company-confidential": "Vertraulich"}.get(mu.hdr(self.m, "Sensitivity").strip().lower())
        if sens:
            self.bar(f"Vom Absender gekennzeichnet als: {sens}")
        if r["flagged"] and r["due"]:
            self.bar("Nachverfolgung: fällig am " + "{2}.{1}.{0}".format(*r["due"].split("-")) + (f", Erinnerung {long_date(r['remind'])}" if r["remind"] else ""), [("Erledigt", lambda: (X.set_due(self.s, [mid], None), self.show_message(mid, self.c), self.p.changed()))])
        pol = self.s.get("receipt_policy", "ask")
        if pol != "never" and mu.hdr(self.m, "Disposition-Notification-To") and not r["answered"] and mid not in self.s.get("receipts", []) and self.p.folder_role(r["folder_id"]) not in ("sent", "drafts", "junk", "trash"):
            if pol == "always":
                self.receipt(True, False)
            else:
                self.bar("Der Absender bittet um eine Lesebestätigung.", [("Bestätigen", lambda: self.receipt(True)), ("Ignorieren", lambda: self.receipt(False))])
        self.ai_bar(); self.view.show_html(html, allow, rich=bool(c.html)); self.s.get("highlight", True) and self.view.highlight(self.p.terms())
        while self.att.count():
            w = self.att.takeAt(0).widget(); w and w.deleteLater()
        vis = c.visible_attachments(); self.attw.setVisible(bool(vis))
        for a in vis[:12]:
            b = button("attach", a["name"], text=f"{short_name(a['name'])}  {size_text(len(a['data']))}"); m = QMenu(b); k = I.kind(a); k and m.addAction("Vorschau", lambda a=a: self.preview(a)); m.addAction("Öffnen", lambda a=a: self.open_att(a)); m.addAction("Speichern unter …", lambda a=a: self.save_att(a))
            if a["type"] == "text/calendar" or a["name"].lower().endswith(".ics"):
                m.addAction("In den Kalender übernehmen", lambda a=a: self.p.main.cal.import_text(a["data"].decode("utf-8", "replace")))
            if a["name"].lower().endswith(".vcf"):
                m.addAction("Zu den Kontakten hinzufügen", lambda a=a: self.p.main.people.import_text(a["data"].decode("utf-8", "replace")))
            b.setMenu(m); b.setPopupMode(QToolButton.MenuButtonPopup if k else QToolButton.InstantPopup); k and (b.clicked.connect(lambda _=0, a=a: self.preview(a)), b.setToolTip("Vorschau: " + a["name"]), b.setIcon(icon({"pdf": "drafts", "image": "image"}.get(k, "note")))); self.att.addWidget(b)
        if len(vis) > 1:
            self.att.addWidget(button("folder", "Alle Anhänge speichern", self.save_all, "Alle speichern"))

    def always_images(self, sender):
        self.s.set("image_senders", sorted(set(self.s.get("image_senders", []) + [sender]))); self.show_message(self.mid, self.c)

    def decrypt(self):
        mid, raw, r = self.mid, self.s.raw(self.mid), self.s.one("SELECT sender FROM messages WHERE id=?", self.mid)

        def done(x):
            if self.mid != mid:
                return
            out, mime, v = x
            if mime:
                c = mu.Content(mu.parse(out))
            else:
                c = mu.Content(mu.parse(b"")); c.text, c.html = out.decode("utf-8", "replace"), None
            c.encrypted = None; c.secret = True; self.show_message(mid, c, False, v or ("unklar", "Entschlüsselt. Die Nachricht ist nicht signiert, der Absender ist damit nicht belegt."))
        background(self.s, lambda _: pgp.decrypt(raw, r[0]), done, lambda e: tell(self, "Entschlüsseln", str(e), True))

    def smime_done(self, mid, o):
        c = mu.Content(mu.parse(o["raw"])); c.secret = o["encrypted"]; v = o["verdict"] or ("unklar", "Die Nachricht ist nicht signiert, der Absender ist damit nicht belegt.")
        self.show_message(mid, c, False, (v[0], ("Verschlüsselt. " if o["encrypted"] else "") + v[1], o["fp"]))

    def trust(self, fp):
        r = self.s.one("SELECT * FROM certs WHERE fp=?", fp)
        if r and ask(self, "Zertifikat vertrauen?", f"Name: {r['name']}\nAdresse: {r['email']}\nAusgestellt von: {r['issuer']}\nGültig bis: {'.'.join(reversed(r['until'].split('-')))}\n\nFingerabdruck (SHA-256):\n{' '.join(fp[i:i + 4] for i in range(0, 64, 4)).upper()}\n\nVergleiche den Fingerabdruck am besten am Telefon mit der Person. Danach gelten Mails mit diesem Zertifikat als geprüft, und du kannst der Person verschlüsselt schreiben.", "Vertrauen"):
            smime.trust(self.s, fp); self.show_message(self.mid)

    def receipt(self, yes, again=True):
        mid = self.mid
        if yes:
            acc = self.s.account_of(mid); r = self.s.one("SELECT * FROM messages WHERE id=?", mid)
            to = mu.split_addresses(mu.hdr(self.m, "Disposition-Notification-To"))
            if acc["kind"] == "imap" and to:
                m = mu.build((acc["realname"], acc["email"]), to[:1], [], [], "Gelesen: " + r["subject"], f"Deine Nachricht „{r['subject']}“ vom {long_date(r['date'])} wurde angezeigt.", in_reply_to=r["msgid"]); self.p.main.enqueue(acc, m, [to[0][1]])
        self.s.set("receipts", (self.s.get("receipts", []) + [mid])[-2000:]); again and self.show_message(mid, self.c)

    # Besprechungseinladungen
    def invite(self):
        text, method = self.c.calendar; me2, evs = ical.parse_ics(text); method = method or me2
        if not evs:
            return
        e = evs[0]; cal = self.p.main.cal; when = cal.describe(e); mine = {a[0].lower() for a in self.s.all("SELECT email FROM accounts WHERE kind='imap'")}; have = self.s.one("SELECT * FROM events WHERE uid=? AND recurrence_id=?", e["uid"], e["recurrence_id"])
        sender = self.s.one("SELECT sender FROM messages WHERE id=?", self.mid)[0]
        if method == "REPLY":
            a = next((x for x in e["attendees"] if x["email"].lower() == sender), None)
            if have and a and not gcal.is_google(self.s, have["calendar_id"]):
                at = json.loads(have["attendees"]); hit = [x for x in at if x["email"].lower() == sender]
                for x in hit:
                    x["partstat"] = a["partstat"]
                if hit:
                    self.s.update("events", have["id"], attendees=json.dumps(at)); cal.refresh()
            st = {"ACCEPTED": "hat zugesagt", "DECLINED": "hat abgelehnt", "TENTATIVE": "hat mit Vorbehalt zugesagt"}.get(a["partstat"] if a else "", "hat geantwortet"); self.bar(f"{sender} {st}: {e['summary']}, {when}", kind="goodbar" if a and a["partstat"] == "ACCEPTED" else "bar"); return
        if method == "CANCEL":
            ok = have and sender == (have["organizer"] or "").lower() and not gcal.is_google(self.s, have["calendar_id"])
            self.bar(f"Abgesagt: {e['summary']}, {when}", [("Aus Kalender entfernen", lambda: cal.remove_uid(e["uid"], e["recurrence_id"], self))] if ok else (), "badbar"); return
        if method == "COUNTER":
            ok = have and (have["organizer"] or "").lower() in mine and any(x["email"].lower() == sender for x in json.loads(have["attendees"])) and not have["rrule"]
            self.bar(f"{sender} schlägt für „{e['summary']}“ eine andere Zeit vor: {when}" + (f"\nBisher: {cal.describe(have)}" if have else "") + (f"\n{e['description']}" if e["description"] else ""), [("Übernehmen", lambda: self.accept_counter(have["id"], e))] if ok else ()); return
        if (e["organizer"] or "").lower() in mine:
            return
        clash = cal.conflicts(e); st = {"ACCEPTED": "Du hast zugesagt.", "TENTATIVE": "Du hast mit Vorbehalt zugesagt.", "DECLINED": "Du hast abgelehnt."}.get(have["partstat"] if have else "", "")
        t = f"Einladung: {e['summary']}\n{when}" + (f"\nOrt: {e['location']}" if e["location"] else "") + (f"\nÜberschneidet sich mit: {', '.join(clash)}" if clash else "") + (f"\n{st}" if st else "")
        self.bar(t, self.join(e) + [("Zusagen", lambda: self.rsvp(evs, "ACCEPTED")), ("Vorbehalt", lambda: self.rsvp(evs, "TENTATIVE")), ("Ablehnen", lambda: self.rsvp(evs, "DECLINED"))] + ([("Andere Zeit …", lambda: self.propose(e))] if not e["rrule"] and not e["allday"] else []) if method == "REQUEST" else self.join(e) + [("In den Kalender", lambda: cal.import_events(evs))])

    def join(self, e):
        u = ical.meeting(e); return [(u[0], lambda: QDesktopServices.openUrl(QUrl(u[1])))] if u else []

    def accept_counter(self, i, e):
        cal = self.p.main.cal; h = self.s.one("SELECT * FROM events WHERE id=?", i); a, b = cal.local_times(e); z = ical.zone(h["tz"]); f = lambda d: d.replace(tzinfo=ical.zone("")).astimezone(z).replace(tzinfo=None).isoformat()
        cal.store_event({"calendar_id": h["calendar_id"]}, i, start=f(a), end=f(b), sequence=(h["sequence"] or 0) + 1, reminded=0); cal.refresh(); cal.invite(i); self.show_message(self.mid, self.c)

    def propose(self, e):
        """Gegenvorschlag nach RFC 5546 an die einladende Person."""
        acc = self.s.account_of(self.mid); cal = self.p.main.cal
        if acc["kind"] != "imap" or not mu.valid_address(e["organizer"]):
            tell(self, "Andere Zeit", "Die Einladung nennt keine Adresse für Antworten."); return
        d = X.ProposeDialog(self, *cal.local_times(e))
        if d.exec():
            a, b, t = d.values(); mine = {x[0].lower() for x in self.s.all("SELECT email FROM accounts WHERE kind='imap'")}; me = next((x["email"] for x in e["attendees"] if x["email"].lower() in mine), acc["email"]); z = ical.zone(e["tz"]); f = lambda x: x.replace(tzinfo=ical.zone("")).astimezone(z).replace(tzinfo=None).isoformat(); n = {**e, "start": f(a), "end": f(b), "description": t, "attendees": [{"email": me, "name": acc["realname"], "partstat": "TENTATIVE"}]}; s = f"Neue Zeit vorgeschlagen: {e['summary']}"
            self.p.main.enqueue(acc, mu.build((acc["realname"], acc["email"]), [("", e["organizer"])], [], [], s, f"{s}\n\nVorschlag: {cal.describe(n)}\nBisher: {cal.describe(e)}" + (f"\n\n{t}" if t else ""), calendar=(ical.write_ics([n], "COUNTER"), "COUNTER")), [e["organizer"]])

    def rsvp(self, evs, st, mid=None):
        cur = mid is None; mid = mid or self.mid; again = lambda: self.show_message(mid, self.c) if cur else None; acc = self.s.account_of(mid); e = evs[0]
        if acc["kind"] != "imap":
            tell(self, "Antworten", "Die Nachricht liegt in einem lokalen Ordner ohne E-Mail-Konto."); return
        mine = {a[0].lower() for a in self.s.all("SELECT email FROM accounts WHERE kind='imap'")}; me = next((a["email"] for a in e["attendees"] if a["email"].lower() in mine), acc["email"]); cal = self.p.main.cal
        for x in evs:
            for a in x["attendees"]:
                if a["email"].lower() == me.lower():
                    a["partstat"] = st
        g = [r for r in self.s.all("SELECT * FROM events WHERE uid=?", e["uid"]) if gcal.is_google(self.s, r["calendar_id"])]; own = next((r for r in g if r["recurrence_id"] == e["recurrence_id"] and cal.guest(r)), None)
        if own:  # Google kennt die Einladung und antwortet selbst
            cal.answer(own, st); bezug.by_uid(self.s, e["uid"], mid); again(); return
        for r in g:
            gcal.remove(self.s, r["id"])
        cal.remove_uid(e["uid"], None, None, quiet=True)
        if st != "DECLINED" or self.s.get("keep_declined", False):
            for x in evs:
                x["status"] = {"ACCEPTED": x["status"], "TENTATIVE": "tentative", "DECLINED": "free"}[st]; x["reminder"] = x["reminder"] if x["reminder"] >= 0 else self.s.get("default_reminder", 15); cal.store_event(x, partstat=st)
        bezug.by_uid(self.s, e["uid"], mid); cal.refresh()
        if mu.valid_address(e["organizer"]):
            r = {**e, "attendees": [{"email": me, "name": acc["realname"], "partstat": st}]}; w = {"ACCEPTED": "Zugesagt", "TENTATIVE": "Mit Vorbehalt", "DECLINED": "Abgelehnt"}[st]
            self.p.main.enqueue(acc, mu.build((acc["realname"], acc["email"]), [("", e["organizer"])], [], [], f"{w}: {e['summary']}", f"{w}: {e['summary']}", calendar=(ical.write_ics([r], "REPLY"), "REPLY")), [e["organizer"]])
        if self.s.get("invite_delete", False) and self.p.folder_role(self.s.one("SELECT folder_id FROM messages WHERE id=?", mid)[0]) == "inbox" and (t := self.s.folder_by_role(acc["id"], "trash")):
            self.s.move(mid, t["id"]); self.p.changed()
        else:
            again()

    def open_link(self, u):
        if not safe_url(u):
            return
        if u.scheme() == "mailto":
            from urllib.parse import parse_qs, unquote
            q = parse_qs(u.query()); self.p.main.compose(to=unquote(u.path()), subject=(q.get("subject") or [""])[0], cc=(q.get("cc") or [""])[0]); return
        why = mu.link_warning(self.c.html if self.c and self.p.s.get("link_check", True) else "", u.toString(QUrl.FullyEncoded))
        if why and not ask(self, "Link öffnen?", f"{why}\n\nVollständige Adresse:\n{u.toString(QUrl.FullyEncoded)[:300]}", "Trotzdem öffnen", danger=True):
            return
        QDesktopServices.openUrl(u)

    RISKY = (".desktop", ".sh", ".py", ".exe", ".jar", ".appimage", ".run", ".js", ".bat", ".cmd", ".msi", ".scr", ".html", ".htm", ".svg", ".vbs", ".lnk", ".iso", ".pl", ".rb", ".deb", ".rpm", ".zst", ".docm", ".dotm", ".xlsm", ".xltm", ".xlsb", ".xlam", ".xll", ".pptm", ".potm", ".ppsm", ".ppam", ".sldm", ".mht", ".mhtml", ".xhtml", ".xht", ".shtml", ".jnlp", ".php", ".flatpakref", ".flatpakrepo", ".snap", ".rdp", ".one", ".vhdx", ".img", ".ova")

    def open_att(self, a):
        n = a["name"]
        if n.lower().rstrip(". ").endswith(self.RISKY + plat.RISKY) and not ask(self, "Anhang öffnen?", f"„{n}“ kann Programmcode enthalten. Öffne die Datei nur, wenn du sie erwartet hast.", "Trotzdem öffnen", danger=True):
            return
        import tempfile
        d = tempfile.mkdtemp(prefix="zugpost-"); self.p.main.tempdirs.append(d); f = os.path.join(d, n)
        with open(os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL | plat.O_BINARY, 0o600 if plat.WIN else 0o400), "wb") as h:
            h.write(a["data"])
        plat.mark_foreign(f)
        QDesktopServices.openUrl(QUrl.fromLocalFile(f))

    def save_att(self, a):
        f, _ = QFileDialog.getSaveFileName(self, "Anhang speichern", os.path.join(self.s.get("save_dir", os.path.expanduser("~")), a["name"]))
        if f and self.write(f, a["data"]):
            plat.mark_foreign(f)

    def write(self, f, data):
        try:
            with open(f, "wb") as h:
                h.write(data)
            self.s.set("save_dir", os.path.dirname(f)); return True
        except OSError as e:
            tell(self, "Speichern", f"Nicht gespeichert: {e.strerror}", True)

    def save_all(self):
        d = QFileDialog.getExistingDirectory(self, "Ordner wählen", self.s.get("save_dir", os.path.expanduser("~")))
        for a in self.c.visible_attachments() if d else ():
            b, x = os.path.splitext(a["name"]); f, n = os.path.join(d, a["name"]), 1
            while os.path.exists(f):
                f = os.path.join(d, f"{b} ({n}){x}"); n += 1
            self.write(f, a["data"]) and plat.mark_foreign(f)


TOOLBAR = ["new", "reply", "replyall", "forward", "archive", "delete", "junk", "read", "flag", "move", "cats", "due", "snooze", "steps", "view", "more"]


class MailPage(QWidget):
    def __init__(self, main):
        super().__init__(); self.main, self.s = main, main.store; self.current = None; self.undo_stack = []; self.load_prefs()
        v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(0); self.tb = tb = QToolBar(); tb.setIconSize(QSize(18, 18)); v.addWidget(tb); self.tools = {}

        def A(key, *a, **k):
            x = action(self, *a, **k); self.addAction(x); self.tools[key] = x; return x

        def M(key, ic, tip, fill):
            b = button(ic, tip); b.setPopupMode(QToolButton.InstantPopup); m = QMenu(b); b.setMenu(m); m.aboutToShow.connect(lambda: (m.clear(), fill(m))); b._ic = ic; W(key, b, tip)

        def W(key, w, name):
            x = tb.addWidget(w); x.setText(name); self.tools[key] = x
        n = QToolButton(); n.setObjectName("primary"); n.setText("Neue E-Mail"); n.setIcon(icon("new", "#ffffff")); n.setToolButtonStyle(Qt.ToolButtonTextBesideIcon); n.clicked.connect(lambda: main.compose()); n.setPopupMode(QToolButton.MenuButtonPopup); nm = QMenu(n); n.setMenu(nm); W("new", n, "Neue E-Mail")
        for t, i, f in (("E-Mail", "mail", lambda: main.compose()), ("Termin", "calendar", lambda: (main.go(1), main.cal.new_event())), ("Kontakt", "people", lambda: (main.go(2), main.people.new())), ("Kontaktliste", "people", lambda: (main.go(2), main.people.new_list())), ("Aufgabe", "task", lambda: main.tasks.edit()), ("Notiz", "note", lambda: (main.go(4), main.notes.new()))):
            nm.addAction(icon(i), t, f)
        self.acts = [A("reply", "Antworten", "reply", lambda: self.reply("reply"), "Ctrl+R"), A("replyall", "Allen antworten", "replyall", lambda: self.reply("all"), "Ctrl+Shift+R"), A("forward", "Weiterleiten", "forward", lambda: self.reply("forward"), "Ctrl+Shift+F"), A("archive", "Archivieren", "archive", lambda: self.to_role("archive"), "Backspace"),
                     A("delete", "Löschen", "delete", self.delete, "Del"), A("junk", "Als Junk verschieben", "junk", lambda: self.to_role("junk")), A("read", "Gelesen / ungelesen", "read", self.toggle_read, "Ctrl+Q"), A("flag", "Kennzeichnen", "flag", self.toggle_flag, "Ctrl+G"), A("pin", "Anheften", "pin", self.toggle_pin)]
        self.acts += [A("attfwd", "Als Anlage weiterleiten", "attach", self.forward_attached, "Ctrl+Alt+F"), A("meeting", "Mit Besprechung antworten", "calendar", self.meeting_reply, "Ctrl+Alt+R")]; A("allread", "Alle als gelesen markieren", "read", self.all_read); A("print", "Drucken", "print", lambda: self.current_id() and self.print()); A("aloud", "Vorlesen oder anhalten", "sound", self.read_aloud); A("immersive", "Lesemodus", "note", self.immersive); A("undo", "Rückgängig", "undo", self.undo, "Ctrl+Z")
        for x in (("move", "folder", "Verschieben", self.fill_move), ("cats", "tag", "Kategorie", self.fill_cats), ("due", "bell", "Nachverfolgung", lambda m: X.fill_due(self, m)), ("snooze", "clock", "Zurückstellen", self.fill_snooze), ("steps", "bolt", "QuickSteps", self.fill_steps), ("clean", "broom", "Aufräumen", self.fill_clean), ("view", "view", "Ansicht", self.fill_view), ("more", "more", "Weitere Aktionen", self.fill_more)):
            M(*x)
        sp = QWidget(); sp.setSizePolicy(sp.sizePolicy().Policy.Expanding, sp.sizePolicy().Policy.Preferred); W("_space", sp, "")
        self.q = QLineEdit(placeholderText="Suchen, z. B. von:ana hat:anhang"); self.q.setClearButtonEnabled(True); self.q.setMinimumWidth(180); self.q.setMaximumWidth(330); self.q.setAccessibleName("Suchen")
        self.q.setToolTip("von:  an:  betreff:  ordner:  kategorie:  ist:ungelesen|markiert|fällig|wichtig|angeheftet  hat:anhang\nvor:24.12.2026  nach:…  größer:5M  „genaue Wortfolge“  -ausgeschlossen"); W("_search", self.q, "")
        self.q_timer = QTimer(self, singleShot=True, interval=250); self.q_timer.timeout.connect(self.reload); self.q.textChanged.connect(lambda: self.q_timer.start())
        W("_save", button("star", "Suche als Suchordner speichern", self.save_search), ""); self.addAction(action(self, "Suchen", None, self.focus_search, "Ctrl+E")); self.step_keys = []; self.fill_toolbar(); self.bind_steps()
        self.split = QSplitter(); self.split.setHandleWidth(1); v.addWidget(self.split, 1); self.tree = Folders(); self.tree.setObjectName("folders"); self.tree.setHeaderHidden(True); self.tree.setIndentation(14); self.tree.setAcceptDrops(True); self.tree.setMinimumWidth(150)
        self.tree.itemCollapsed.connect(lambda i: self.fold(i, 1)); self.tree.itemExpanded.connect(lambda i: self.fold(i, 0)); self.tree.dropped.connect(self.move); self.tree.over.connect(lambda n: self.list.drag_to(n)); self.tree.currentItemChanged.connect(self.folder_picked); self.tree.setContextMenuPolicy(Qt.CustomContextMenu); self.tree.customContextMenuRequested.connect(self.folder_menu); self.tree.menu.connect(self.folder_menu); self.split.addWidget(self.tree)
        self.inner = QSplitter(); self.inner.setHandleWidth(1); self.split.addWidget(self.inner); self.model = Model(self); left = QWidget(); lv = QVBoxLayout(left); lv.setContentsMargins(0, 0, 0, 0); lv.setSpacing(0)
        top = QHBoxLayout(); top.setContentsMargins(14, 6, 6, 6); self.title = label("", "h1"); top.addWidget(self.title, 1); self.filter = combo([("", "Alle"), ("m.seen=0", "Ungelesen"), ("m.flagged=1", "Markiert"), ("m.has_att=1", "Mit Anhang"), ("m.importance>0", "Wichtig"), ("m.categories!=''", "Mit Kategorie"), ("m.flagged=1 AND m.due!=''", "Mit Fälligkeit"), ("ich", "An mich"), ("wir", "Erwähnt meinen Namen")]); self.plain = self.filter.count(); self.filter.setMaximumWidth(150); self.filter.currentIndexChanged.connect(self.reload); self.scope = combo([("all", "Alle Konten"), ("account", "Dieses Konto"), ("folder", "Dieser Ordner"), ("tree", "Mit Unterordnern")], self.s.get("search_scope", "all")); self.scope.setToolTip("Suchbereich"); self.scope.currentIndexChanged.connect(self.reload); self.scope.setMaximumWidth(150); self.scope.hide(); top.addWidget(self.scope); top.addWidget(self.filter); lv.addLayout(top); self.heads = QVBoxLayout(); lv.addLayout(self.heads); self.fill_modules()
        self.list = ListView(); self.list.window_page = self; self.list.setModel(self.model); self.list.setItemDelegate(Delegate(self)); self.list.setRootIsDecorated(False); self.list.setSelectionMode(QAbstractItemView.ExtendedSelection); self.list.setDragEnabled(True); self.list.setUniformRowHeights(False); self.list.setMouseTracking(True); self.list.setMinimumWidth(220)
        self.list.setSortingEnabled(False); self.list.header().setSectionsClickable(True); self.list.header().sectionClicked.connect(self.sort_clicked); self.list.header().setContextMenuPolicy(Qt.CustomContextMenu); self.list.header().customContextMenuRequested.connect(self.column_menu); self.list.setAccessibleName("Nachrichten")
        self.list.setContextMenuPolicy(Qt.CustomContextMenu); self.list.customContextMenuRequested.connect(lambda p: (m := QMenu(self), self.fill_more(m), m.exec(self.list.viewport().mapToGlobal(p)))); self.list.selectionModel().selectionChanged.connect(self.selected); self.list.doubleClicked.connect(self.opened); lv.addWidget(self.list, 1); self.inner.addWidget(left)
        self.reader = Reader(self); self.inner.addWidget(self.reader); self.split.setSizes([245, 1000]); self.inner.setSizes([390, 640]); self.split.setStretchFactor(1, 1); self.inner.setStretchFactor(1, 1)
        for k, w in (("split", self.split), ("inner", self.inner), ("header2", self.list.header())):
            if self.s.get("ui_" + k):
                w.restoreState(QByteArray.fromHex(self.s.get("ui_" + k).encode()))
        self.read_timer = QTimer(self, singleShot=True); self.read_timer.timeout.connect(self.mark_read); self.apply_prefs(); self.build_tree(); self.select_key((self.s.get("last_folder") if self.s.get("start_folder", "last") == "last" else None) or ["unified"])

    def load_prefs(self):
        g = self.s.get; self.density, self.preview, self.columns, self.pane, self.avatars, self.threads = g("density", "normal"), g("preview", 1), g("columns", False), g("pane", "right"), g("avatars", True), g("threads", True); self.tint = g("tint_flagged", False)
        self.cats = {r["name"]: r["color"] for r in self.s.all("SELECT * FROM categories")}

    def apply_prefs(self):
        self.load_prefs(); self.inner.setOrientation(Qt.Vertical if self.pane == "bottom" else Qt.Horizontal); self.reader.setVisible(self.pane != "off"); self.tree.setVisible(self.s.get("folder_pane", True)); self.fill_toolbar(); self.bind_steps(); self.list.setHeaderHidden(not self.columns); self.model.threads = self.threads
        hidden = self.s.get("hidden_cols2", HIDDEN); h = self.list.header()
        for i in range(len(COLS)):
            h.setSectionHidden(i, (i in hidden) if self.columns else i > 0)
        h.setStretchLastSection(not self.columns); h.setSectionResizeMode(QHeaderView.Interactive); self.columns and h.setSectionResizeMode(1, QHeaderView.Stretch)
        if self.columns and not self.s.get("ui_header2"):
            for i, w in enumerate((190, 330, 95, 75, 120, 120, 180, 90, 100, 80, 70)):
                h.resizeSection(i, w)
        self.list.setSelectionBehavior(QAbstractItemView.SelectRows); self.list.scheduleDelayedItemsLayout()

    def save_state(self):
        for k, w in (("split", self.split), ("inner", self.inner)) + ((("header2", self.list.header()),) if self.columns else ()):
            self.s.set("ui_" + k, bytes(w.saveState().toHex()).decode())

    def column_menu(self, p):
        m = QMenu(self); hid = set(self.s.get("hidden_cols2", HIDDEN))
        for i, c in enumerate(COLS):
            a = m.addAction(c); a.setCheckable(True); a.setChecked(i not in hid); a.setEnabled(i > 0); a.toggled.connect(lambda on, i=i: (self.s.set("hidden_cols2", sorted(hid - {i} if on else hid | {i})), self.apply_prefs()))
        m.exec(self.list.header().mapToGlobal(p))

    def sort_clicked(self, c):
        self.set_sort(c, not self.model.desc if c == self.model.sort_col else c in DESC)

    def set_sort(self, c, desc):
        self.model.sort_col, self.model.desc = c, desc; self.model.folded.clear(); self.list.header().setSortIndicatorShown(True); self.list.header().setSortIndicator(c, Qt.DescendingOrder if desc else Qt.AscendingOrder); self.reload()

    # Ordnerbaum
    def folder_role(self, fid):
        r = self.s.one("SELECT role FROM folders WHERE id=?", fid); return r[0] if r else ""

    def build_tree(self):
        cur = self.current; closed = set(self.s.get("closed", [])); t = self.tree; t.blockSignals(True); t.clear()
        cnt = {r[0]: r[1] for r in self.s.all("SELECT folder_id,COUNT(*) FROM messages WHERE seen=0 AND deleted=0 AND snooze_until=0 GROUP BY folder_id")}; tot = {r[0]: r[1] for r in self.s.all("SELECT folder_id,COUNT(*) FROM messages WHERE deleted=0 GROUP BY folder_id")}

        def add(parent, text, key, ic, n=0, col=None):
            i = QTreeWidgetItem(parent, [text + (f"   {n}" if n else "")]); i.setData(0, Qt.UserRole, key); i.setData(0, Qt.UserRole + 2, text); i.setIcon(0, icon(ic, col)); f = i.font(0); f.setBold(bool(n)); i.setFont(0, f); i.setSizeHint(0, QSize(0, self.fontMetrics().height() + 10)); return i

        def head(text, key):
            i = QTreeWidgetItem(t, [text]); i.setData(0, Qt.UserRole, [key]); i.setFlags(Qt.ItemIsEnabled); f = i.font(0); f.setBold(True); f.setPointSizeF(f.pointSizeF() * .92); i.setFont(0, f); i.setSizeHint(0, QSize(0, self.fontMetrics().height() + 14)); i.setExpanded(key not in closed); return i
        h = head("Favoriten", "h-fav"); inb = [f["id"] for f in self.s.all("SELECT id FROM folders WHERE role='inbox'")]; add(h, "Alle Posteingänge", ["unified"], "inbox", sum(cnt.get(i, 0) for i in inb))
        if self.s.one("SELECT 1 FROM messages WHERE snooze_until>0 AND deleted=0"):
            add(h, "Zurückgestellt", ["snoozed"], "clock")
        add(h, "Gekennzeichnet", ["flagged"], "flag")
        [add(h, *x) for x in self.mods.join("favorites")]
        for f in self.s.all("SELECT f.*,a.name an FROM folders f JOIN accounts a ON a.id=f.account_id WHERE favorite=1 ORDER BY f.name"):
            add(h, f"{self.fname(f)} ({f['an']})", ["folder", f["id"]], ROLE_ICON.get(f["role"], "folder"), cnt.get(f["id"], 0), f["color"] or None)
        n = self.s.one("SELECT COUNT(*) FROM outbox")[0]
        if n:
            add(h, "Postausgang", ["outbox"], "send", n)
        for sf in self.s.all("SELECT * FROM searchfolders ORDER BY name"):
            add(h, sf["name"], ["search", sf["id"]], "search")
        order = {"inbox": 0, "drafts": 1, "sent": 2, "archive": 3, "junk": 5, "trash": 6}
        for a in self.s.all("SELECT * FROM accounts WHERE enabled=1 ORDER BY position,id"):
            h = head(a["name"], f"h-{a['id']}"); nodes = {}
            for f in sorted(self.s.all("SELECT * FROM folders WHERE account_id=? AND role!='all'", a["id"]), key=lambda f: (order.get(f["role"], 4), f["name"].lower())):
                pt = f["name"].split("/"); par = next((nodes[p] for p in ("/".join(pt[:k]) for k in range(len(pt) - 1, 0, -1)) if p in nodes), h)
                nm = ROLE_NAME.get(f["role"]) or f["name"][len(par.data(0, Qt.UserRole + 1) or "") + (1 if par is not h else 0):]
                c = tot.get(f["id"], 0) if f["role"] == "drafts" else cnt.get(f["id"], 0) if f["role"] not in ("trash", "sent") else 0
                i = add(par, nm, ["folder", f["id"]], ROLE_ICON.get(f["role"], "folder"), c, f["color"] or None); i.setData(0, Qt.UserRole + 1, f["name"]); i.setExpanded(f"f-{f['id']}" not in closed); nodes[f["name"]] = i
        for i in self.items():  # Hinweis beim Überfahren: Name, Anzahl, ungelesen
            k = i.data(0, Qt.UserRole); fs = [k[1]] if k[0] == "folder" else inb if k[0] == "unified" else []
            if fs:
                a, b = (sum(x.get(f, 0) for f in fs) for x in (tot, cnt)); n = i.text(0).split("   ")[0]; i.setToolTip(0, plain_tip(f"{n}: {a} {'Mail' if a == 1 else 'Mails'}, {b} ungelesen")); i.setData(0, Qt.AccessibleTextRole, f"{n}, {b} ungelesen" if b else n)
        t.blockSignals(False); t.point(); self.unread = sum(cnt.get(i, 0) for i in inb)
        if cur:
            self.select_key(cur, quiet=True)

    def fold(self, i, c):
        k = i.data(0, Qt.UserRole); k = k[0] if k[0].startswith("h-") else f"f-{k[1]}"; s = set(self.s.get("closed", [])); s = s | {k} if c else s - {k}; self.s.set("closed", sorted(s))

    def fname(self, f):
        return ROLE_NAME.get(f["role"]) or f["name"].split("/")[-1]

    def items(self):
        st = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while st:
            i = st.pop(0); yield i; st = [i.child(k) for k in range(i.childCount())] + st

    def select_key(self, key, quiet=False):
        for i in self.items():
            if i.data(0, Qt.UserRole) == list(key):
                self.tree.blockSignals(quiet); self.tree.setCurrentItem(i); self.tree.blockSignals(False); return True
        if not quiet and list(key) != ["unified"]:
            self.select_key(["unified"])

    def folder_picked(self, i, _=None):
        if not i:
            return
        k = i.data(0, Qt.UserRole)
        if k[0].startswith("h-"):
            return
        if k[0] == "outbox":
            self.main.show_outbox(); return
        self.main.sync_ribbon(); self.model.folded.clear(); self.current = list(k); self.s.set("last_folder", self.current); self.model.open.clear(); self.q.blockSignals(True); self.q.clear(); self.q.blockSignals(False); self.reload(); self.reader.clear(); self.list.scrollToTop()

    def first(self):
        """Oberste Mail auswählen, wenn noch keine ausgewählt ist"""
        n = next((r for r, x in enumerate(self.model.rows) if x[0] == "m"), -1)
        if n >= 0 and not self.ids():
            self.list.setCurrentIndex(self.model.index(n, 0))

    def reload(self, *_):
        ids = set(self.ids()); cur = self.current_id(); k = self.current or ["unified"]; w, a, t = "0", [], ""; sb = self.list.verticalScrollBar().value()
        if k[0] == "folder":
            f = self.s.one("SELECT * FROM folders WHERE id=?", k[1]); w, a, t = "m.folder_id=? AND m.snooze_until=0", [k[1]], self.fname(f) if f else ""
        elif k[0] == "unified":
            w, t = "f.role='inbox' AND m.snooze_until=0", "Alle Posteingänge"
        elif k[0] == "snoozed":
            w, t = "m.snooze_until>0", "Zurückgestellt"
        elif k[0] == "flagged":
            w, t = "m.flagged=1 AND f.role NOT IN ('trash','junk')", "Gekennzeichnet"
        elif k[0] == "hints":
            w, t = "m.id IN (SELECT msg_id FROM hints WHERE status='open')", "KI-Vorschläge"
        elif k[0] == "search":
            sf = self.s.one("SELECT * FROM searchfolders WHERE id=?", k[1])
            if sf:
                w, a = self.s.search_sql(sf["query"]); w += " AND f.role NOT IN ('trash','junk')"; t = sf["name"]
        q = self.q.text().strip()
        if q:
            f = self.s.one("SELECT * FROM folders WHERE id=?", k[1]) if k[0] == "folder" else None; sc = self.scope.currentData() if f else "all"; w, a = self.s.search_sql(q); t = "Suchergebnisse"
            if sc == "account":
                w += " AND f.account_id=?"; a.append(f["account_id"])
            elif sc == "folder":
                w += " AND f.id=?"; a.append(f["id"])
            elif sc == "tree":
                w += " AND f.account_id=? AND (f.id=? OR substr(f.name,1,?)=?)"; a += [f["account_id"], f["id"], len(f["name"]) + 1, f["name"] + "/"]
            w += " AND f.role NOT IN ('trash','junk')" if "ordner:" not in q and sc in ("all", "account") and not self.s.get("search_trash", False) else ""
        self.scope.setVisible(bool(q) and k[0] == "folder"); self.mods.each("list_shown", k, q)
        fl = self.filter.currentData()
        if fl in ("ich", "wir"):
            me = self.s.all("SELECT email,realname FROM accounts WHERE kind='imap'"); xs = [r[0] for r in me if r[0]] if fl == "ich" else []; ns = ['"' + r[1].replace('"', '""') + '"' for r in me if r[1].strip()] if fl == "wir" else []
            w += (" AND (" + " OR ".join(["m.rcpt LIKE ?"] * len(xs)) + ")") if xs else " AND m.id IN (SELECT rowid FROM fts WHERE fts MATCH ?)" if ns else " AND 0"; a = list(a) + [f"%{x}%" for x in xs] + (["body : (" + " OR ".join(ns) + ")"] if ns else [])
        elif fl:
            w += " AND " + fl
        self.title.setText(t); sm = self.list.selectionModel(); sm.blockSignals(True); self.model.load(w, a); from PySide6.QtCore import QItemSelection; sel = QItemSelection()
        for r, x in enumerate(self.model.rows):
            if x[0] == "m" and x[1]["id"] in ids:
                sel.select(self.model.index(r, 0), self.model.index(r, len(COLS) - 1))
        sm.select(sel, QItemSelectionModel.ClearAndSelect); r = self.model.row_of(cur) if cur else -1
        if r >= 0:
            sm.setCurrentIndex(self.model.index(r, 0), QItemSelectionModel.NoUpdate)
        sm.blockSignals(False); self.list.viewport().update(); self.list.verticalScrollBar().setValue(sb); self.main.say(f"{self.model.total} Nachrichten")
        if ids and not self.ids():
            self.reader.clear()

    def focus_search(self):
        r = self.main.ribbons; q = r[0].search if r else self.q; q.setFocus(); q.selectAll()

    def current_folder(self):
        k = self.current or [""]; return self.s.one("SELECT * FROM folders WHERE id=?", k[1]) if k[0] == "folder" else None

    def new_folder_here(self):
        f = self.current_folder()
        if f and f["role"] in ("", "inbox"):
            self.new_folder(f["account_id"], None if f["role"] else f); return
        accs = self.s.all("SELECT * FROM accounts WHERE enabled=1 ORDER BY position,id"); n, ok = (f and next(a["name"] for a in accs if a["id"] == f["account_id"]), True) if f or len(accs) < 2 else QInputDialog.getItem(self, "Neuer Ordner", "In welchem Konto?", [a["name"] for a in accs], 0, False)
        if ok:
            self.new_folder(next((a["id"] for a in accs if a["name"] == n), accs[0]["id"]))

    def new_search(self):
        i = self.s.insert("searchfolders", name="Neuer Suchordner", query=self.q.text().strip() or "ist:ungelesen"); self.edit_search(i)
        if self.s.one("SELECT name FROM searchfolders WHERE id=?", i)[0] == "Neuer Suchordner":
            self.s.run("DELETE FROM searchfolders WHERE id=?", i)
        self.build_tree()

    def open_current(self):
        i = self.list.selectionModel().selectedRows(); i and self.opened(i[0])

    def terms(self):
        """Freie Suchwörter zum Hervorheben"""
        return [a or b for neg, k, a, b in re.findall(r'(-?)(?:(\w+):)?(?:"([^"]*)"|(\S+))', self.q.text()) if not neg and not k and len(a or b) > 1]

    @property
    def mods(self):
        return self.main.engine.mods

    def fill_modules(self):
        """Leisten und Filter der eingeschalteten Module"""
        while self.heads.count():
            w = self.heads.takeAt(0).widget(); w.hide(); w.deleteLater()
        for w in self.mods.each("list_head", self.main):
            w.hide(); self.heads.addWidget(w)
        self.filter.blockSignals(True); self.filter.currentIndex() >= self.plain and self.filter.setCurrentIndex(0)
        while self.filter.count() > self.plain:
            self.filter.removeItem(self.plain)
        [self.filter.addItem(t, v) for v, t in self.mods.join("filters")]; self.filter.blockSignals(False)

    def search_all(self, q):
        pick(self.scope, "all"); self.q.setText(q); self.q_timer.stop(); self.reload()

    def refresh(self):
        self.cats = {r["name"]: r["color"] for r in self.s.all("SELECT * FROM categories")}; self.build_tree(); self.reload()

    # Auswahl
    def ids(self):
        return [x[1]["id"] for i in self.list.selectionModel().selectedRows() if (x := i.data(Qt.UserRole)) and x[0] == "m"] if hasattr(self, "model") else []

    def expand_ids(self, ids):
        """Zugeklappte Unterhaltungen stehen für alle ihre Nachrichten."""
        out = []
        for x in self.model.rows:
            if x[0] == "m" and x[1]["id"] in ids:
                if x[2] == 0 and x[3] > 1 and x[1]["thread"] not in self.model.open:
                    out += [r[0] for r in self.s.all(f"SELECT m.id FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.deleted=0 AND m.thread=? AND {self.model.where}", x[1]["thread"], *self.model.args)]
                else:
                    out.append(x[1]["id"])
        return list(dict.fromkeys(out))

    def all_ids(self):
        return self.expand_ids(set(self.ids()))

    def current_id(self):
        i = self.ids(); return i[0] if i else None

    def selected(self, *_):
        i = self.ids(); self.read_timer.stop()
        for a in self.acts:
            a.setEnabled(bool(i))
        self.main.sync_ribbon()
        if len(i) == 1:
            if self.pane != "off" and self.reader.mid != i[0]:
                self.reader.show_message(i[0])
                if self.s.get("mark_read", 2) >= 0:
                    self.read_timer.start(self.s.get("mark_read", 2) * 1000)
        else:
            self.reader.clear(f"{len(i)} Nachrichten ausgewählt" if i else "Keine Nachricht ausgewählt")

    def mark_read(self):
        m = self.reader.mid
        if m and self.s.one("SELECT seen FROM messages WHERE id=?", m)[0] == 0:
            self.s.set_flag(m, "seen", True); self.changed()

    def changed(self, sync=True):
        self.build_tree(); self.reload(); self.main.update_badge(); self.main.sync_ribbon()
        if sync:
            self.main.engine.push_soon()

    def opened(self, i):
        x = i.data(Qt.UserRole)
        if x[0] != "m":
            return
        if x[1]["frole"] == "drafts":
            self.reply("draft"); return
        self.window(x[1]["id"]); self.s.set_flag(x[1]["id"], "seen", True); self.changed()

    def window(self, mid, parent=None):
        """Mail in einem eigenen Fenster; aus einem offenen Dialog heraus gehört es zu diesem und lässt sich daneben lesen"""
        w = QDialog(parent or self.main); w.setAttribute(Qt.WA_DeleteOnClose); w.setWindowFlag(Qt.Window); w.setWindowTitle(self.s.one("SELECT subject FROM messages WHERE id=?", mid)[0] or "(kein Betreff)"); w.resize(800, 700); v = QVBoxLayout(w); v.setContentsMargins(0, 0, 0, 0); r = Reader(self); v.addWidget(r); r.show_message(mid); w.show(); return w

    def toggle_thread(self, t):
        self.model.open ^= {t}; self.reload()

    def next_after(self):
        rs = sorted(i.row() for i in self.list.selectionModel().selectedRows()); gone = set(self.all_ids())
        if not rs:
            return None
        rows = self.model.rows
        for r in list(range(rs[-1] + 1, len(rows))) + list(range(rs[0] - 1, -1, -1)):
            if rows[r][0] == "m" and rows[r][1]["id"] not in gone:
                return rows[r][1]["id"]

    def go(self, mid):
        r = self.model.row_of(mid) if mid else -1
        if r >= 0:
            self.list.setCurrentIndex(self.model.index(r, 0))

    # Aktionen
    def reply(self, mode):
        m = self.current_id()
        if m:
            c = self.reader.c if self.reader.mid == m else None
            if c is not None and c.encrypted is None and (self.reader.m.get_content_type() == "multipart/encrypted" or smime.available() and smime.kind(self.reader.m) in ("encrypted", "opaque")):
                tell(self, "Verschlüsselte Nachricht", "Beim Antworten wird der entschlüsselte Text zitiert. Schalte im Schreibfenster die Verschlüsselung ein, wenn er vertraulich bleiben soll.")
            self.main.open_reply(m, mode, c)

    def move(self, ids, fid, nxt=None):
        if self.s.get("read_on_delete", False) and self.folder_role(fid) == "trash":
            [self.s.set_flag(i, "seen", True) for i in ids]
        hint = bezug.warn(self.s, ids) if self.folder_role(fid) == "trash" else ""; old = [(i, self.s.one("SELECT folder_id FROM messages WHERE id=?", i)[0]) for i in ids]; go = self.next_after() if set(ids) >= set(self.ids()) else None
        for i in ids:
            self.s.move(i, fid)
        [self.mods.each("moved", i, f, fid) for i, f in old]
        self.undo_stack.append([(i, f) for i, f in old if self.s.one("SELECT 1 FROM messages WHERE id=? AND deleted=0", i)]); self.changed()
        if self.s.get("after_move", "next") == "next":
            self.go(go)
        self.main.say(f"{len(ids)} verschoben · {keys('Strg+Z')} macht es rückgängig" + (f" · {hint}" if hint else ""))

    def undo(self):
        if self.undo_stack:
            for i, f in self.undo_stack.pop():
                r = self.s.one("SELECT folder_id FROM messages WHERE id=? AND deleted=0", i)
                if r:
                    self.s.move(i, f); self.mods.each("moved", i, r[0], f)
            self.changed(); self.main.say("Rückgängig gemacht")

    def by_account(self, ids, role):
        g = {}
        for i in ids:
            a = self.s.account_of(i)["id"]; f = self.s.role_folder(a, role, False) if role == "trash" else self.s.folder_by_role(a, role); g.setdefault(f["id"] if f else None, []).append(i)
        return g

    def to_role(self, role):
        for f, ids in self.by_account(self.all_ids(), role).items():
            if f:
                self.move(ids, f)
            else:
                tell(self, "Ordner fehlt", f"Für dieses Konto gibt es keinen Ordner „{ROLE_NAME[role]}“. Du kannst ihn per Rechtsklick auf das Konto anlegen.")

    def quick(self, what, mid):
        """Schnellaktion auf eine Zeile anwenden, ohne die Auswahl zu ändern; zugeklappte Unterhaltungen als Ganzes"""
        ids = self.expand_ids({mid}); one = lambda c: self.s.one(f"SELECT {c} FROM messages WHERE id=?", mid)[0]
        if what == "delete":
            self.delete(ids)
        elif what == "read":
            on = any(not self.s.one("SELECT seen FROM messages WHERE id=?", i)[0] for i in ids); self.read_timer.stop(); [self.s.set_flag(i, "seen", on) for i in ids]; self.changed()
        elif what == "flag":
            X.set_due(self.s, [mid], None if one("flagged") else ""); self.changed()
        else:
            self.s.update("messages", mid, pinned=1 - one("pinned")); self.changed(False)

    def linked(self, ids):
        t = bezug.warn(self.s, ids); return f"\n\n{t}. Termine und Aufgaben bleiben, die Mail lässt sich dort aber nicht mehr öffnen." if t else ""

    def delete(self, only=None):
        keep = self.current_id() if only and self.current_id() not in only else None; ids = only or self.all_ids(); final = [i for i in ids if self.folder_role(self.s.one("SELECT folder_id FROM messages WHERE id=?", i)[0]) == "trash" or not self.s.role_folder(self.s.account_of(i)["id"], "trash", False)]
        if final:
            if not self.s.get("confirm_delete", True) or ask(self, "Endgültig löschen", f"{len(final)} Nachricht(en) endgültig löschen? Das lässt sich nicht rückgängig machen." + self.linked(final), "Endgültig löschen", danger=True):
                go = keep or self.next_after()
                for i in final:
                    self.s.expunge(i)
                self.changed(); self.go(go)
        rest = [i for i in ids if i not in final]
        for f, x in self.by_account(rest, "trash").items():
            self.move(x, f)

    def toggle_read(self):
        ids = self.all_ids(); on = any(not self.s.one("SELECT seen FROM messages WHERE id=?", i)[0] for i in ids); self.read_timer.stop(); [self.s.set_flag(i, "seen", on) for i in ids]; self.changed()

    def toggle_flag(self):
        ids = self.ids(); on = any(not self.s.one("SELECT flagged FROM messages WHERE id=?", i)[0] for i in ids); X.set_due(self.s, ids, "" if on else None); self.changed()

    def toggle_pin(self):
        ids = self.ids(); on = any(not self.s.one("SELECT pinned FROM messages WHERE id=?", i)[0] for i in ids); [self.s.update("messages", i, pinned=int(on)) for i in ids]; self.changed(False)

    def fill_move(self, m, copy=False):
        ids = self.all_ids(); go = self.copy if copy else self.move; acc = self.s.account_of(ids[0])["id"] if ids else None
        for a in self.s.all("SELECT * FROM accounts WHERE enabled=1 ORDER BY id!=?,position", acc or 0):
            sub = m.addMenu(a["name"])
            for f in self.s.all("SELECT * FROM folders WHERE account_id=? AND selectable=1 AND role!='all' ORDER BY role='',name", a["id"]):
                sub.addAction(icon(ROLE_ICON.get(f["role"], "folder")), ROLE_NAME.get(f["role"]) or f["name"], lambda f=f["id"]: ids and go(ids, f))

    def copy(self, ids, fid):
        [self.s.copy(i, fid) for i in ids]; self.changed(); self.main.say(f"{len(ids)} kopiert")

    def fill_toolbar(self):
        ks = [k for k in self.s.get("toolbar", TOOLBAR) if k in self.tools and k[0] != "_"]; now = (ks, self.s.get("toolbar_labels", False))
        if getattr(self, "tb_now", None) == now:
            return
        self.tb_now = now; tb = self.tb; [tb.removeAction(a) for a in tb.actions()]; tb.setToolButtonStyle(Qt.ToolButtonTextUnderIcon if now[1] else Qt.ToolButtonIconOnly)
        for k in ks + ["_space", "_search", "_save"]:
            a = self.tools[k]; a.setVisible(True); tb.addAction(a); w = tb.widgetForAction(a)
            if isinstance(w, QToolButton) and k not in ("new", "_save"):
                w.setToolButtonStyle(tb.toolButtonStyle()); w.setText(a.text()) if w.menu() else None
            k == "new" and tb.addSeparator()

    def bind_steps(self):
        [(self.removeAction(a), a.deleteLater()) for a in self.step_keys]; self.step_keys = [action(self, q["name"], None, lambda q=q: X.run_step(self, q), q["key"]) for q in self.s.get("quicksteps", X.STEPS) if q.get("key")]; self.addActions(self.step_keys)

    def fill_steps(self, m):
        for q in self.s.get("quicksteps", X.STEPS):
            m.addAction(q["name"] + (f"\t{keys(q['key'].replace('Ctrl', 'Strg').replace('Shift', 'Umschalt'))}" if q.get("key") else ""), lambda q=q: X.run_step(self, q))
        m.addSeparator(); m.addAction("QuickSteps verwalten …", lambda: self.main.settings("QuickSteps"))

    def fill_clean(self, m):
        k = self.current or [""]; fid = k[1] if k[0] == "folder" else (self.s.one("SELECT folder_id FROM messages WHERE id=?", self.current_id()) or [None])[0] if self.current_id() else None
        m.addAction("Unterhaltung aufräumen", lambda: X.clean_up(self, "thread")); m.addAction("Ordner aufräumen", lambda: X.clean_up(self, "folder", fid)); m.addAction("Ordner und Unterordner aufräumen", lambda: X.clean_up(self, "tree", fid)); m.addSeparator(); m.addAction("Alte Nachrichten archivieren …", lambda: (X.ArchiveDialog(self.main, fid).exec(), self.changed())); m.addAction("Papierkörbe leeren …", lambda: X.empty_trash(self.main)); m.addAction("Postfachgröße anzeigen …", lambda: X.SizeDialog(self.main).exec())

    def fill_view(self, m):
        def opt(sub, key, pairs, d):
            for v, t in pairs:
                a = sub.addAction(t); a.setCheckable(True); a.setChecked(self.s.get(key, d) == v); a.triggered.connect(lambda _=0, v=v: (self.s.set(key, v), self.main.apply_settings()))
        opt(m.addMenu("Lesebereich"), "pane", [("right", "Rechts"), ("bottom", "Unten"), ("off", "Aus")], "right"); opt(m.addMenu("Vorschautext"), "preview", [(0, "Aus"), (1, "1 Zeile"), (2, "2 Zeilen"), (3, "3 Zeilen")], 1); opt(m.addMenu("Zeilenabstand"), "density", [("tight", "Eng"), ("normal", "Normal"), ("roomy", "Weit")], "normal"); opt(m.addMenu("Nachrichtenliste"), "columns", [(False, "Mehrzeilig"), (True, "Tabelle mit Spalten")], False); self.sort_menu(m.addMenu("Sortieren nach")); m.addSeparator()
        for key, t, d in (("threads", "Als Unterhaltungen anzeigen", True), ("groups", "In Gruppen anzeigen", True), ("folder_pane", "Ordnerbereich", True), ("taskbar", "Aufgabenleiste", False)):
            a = m.addAction(t); a.setCheckable(True); a.setChecked(self.s.get(key, d)); a.toggled.connect(lambda on, key=key: (self.s.set(key, on), self.main.apply_settings()))
        hs = {x[1] for x in self.model.rows if x[0] == "h"}; m.addAction("Alle Gruppen zuklappen", lambda: (self.model.folded.update(hs), self.reload())).setEnabled(bool(hs)); m.addAction("Alle Gruppen aufklappen", lambda: (self.model.folded.clear(), self.reload())); m.addSeparator(); m.addAction("Lesemodus", self.immersive).setEnabled(bool(self.current_id())); m.addAction("Status von Senden/Empfangen …", self.main.sync_status); m.addAction("Erinnerungen", self.main.show_reminders); m.addAction("Alle weiteren Fenster schließen", self.main.close_windows); m.addSeparator(); m.addAction("Ansicht zurücksetzen", self.reset_view)

    def sort_menu(self, s):
        for c in range(len(COLS)):
            a = s.addAction(COLS[c], lambda c=c: self.set_sort(c, c in DESC)); a.setCheckable(True); a.setChecked(c == self.model.sort_col)
        s.addSeparator(); s.addAction("Reihenfolge umkehren", lambda: self.set_sort(self.model.sort_col, not self.model.desc))

    def reset_view(self):
        self.s.run("DELETE FROM settings WHERE key IN ('density','preview','columns','pane','avatars','threads','groups','hidden_cols2','ui_header2','ui_split','ui_inner','folder_pane','taskbar','tint_flagged')"); self.model.sort_col, self.model.desc = 2, True; self.model.folded.clear(); self.split.setSizes([245, 1000]); self.inner.setSizes([390, 640]); self.main.apply_settings()

    def meeting_reply(self):
        i = self.current_id()
        if i:
            m = mu.parse(self.s.raw(i)); mine = {a[0].lower() for a in self.s.all("SELECT email FROM accounts WHERE kind='imap'")}; who = {}
            for h in ("From", "To", "Cc"):
                for n, a in mu.split_addresses(mu.hdr(m, h)):
                    if a.lower() not in mine and mu.valid_address(a):
                        who.setdefault(a.lower(), dict(email=a, name=n, partstat="NEEDS-ACTION"))
            self.main.event_from_mail(i, attendees=list(who.values()))

    def forward_attached(self):
        ids = self.ids()
        if ids:
            r = [(self.s.one("SELECT subject FROM messages WHERE id=?", i)[0] or "Nachricht", self.s.raw(i)) for i in ids]; self.main.compose(subject="Fwd: " + r[0][0] if len(r) == 1 else "", attachments=[(mu.safe_name(re.sub(r'[:*?"<>|]', "_", s))[:80] + ".eml", "application/octet-stream", d) for s, d in r])

    def read_aloud(self):
        i = self.current_id()
        if i:
            c = self.reader.c if self.reader.mid == i else mu.Content(mu.parse(self.s.raw(i))); self.main.read_aloud(c.body_text())

    def immersive(self):
        i = self.current_id()
        if i:
            c = self.reader.c if self.reader.mid == i else mu.Content(mu.parse(self.s.raw(i))); X.Immersive(self.main, self.s.one("SELECT subject FROM messages WHERE id=?", i)[0] or "(kein Betreff)", c.body_text()).show()

    def fill_cats(self, m):
        ids = self.ids(); have = set.intersection(*[set(self.s.one("SELECT categories FROM messages WHERE id=?", i)[0].split(",")) for i in ids]) if ids else set()
        for n, c in self.cats.items():
            px = QPixmap(14, 14); px.fill(QColor(c)); a = m.addAction(QIcon(px), n); a.setCheckable(True); a.setChecked(n in have); a.setEnabled(bool(ids)); a.toggled.connect(lambda on, n=n: self.set_cat(ids, n, on))
        m.addSeparator(); m.addAction("Kategorien verwalten …", lambda: self.main.settings("Kategorien"))

    def set_cat(self, ids, n, on):
        for i in ids:
            c = [x for x in self.s.one("SELECT categories FROM messages WHERE id=?", i)[0].split(",") if x and x != n]; self.s.update("messages", i, categories=",".join(c + [n] if on else c))
        self.reload()

    def fill_snooze(self, m):
        n = datetime.now(); tm = (n + timedelta(days=1)).replace(hour=8, minute=0, second=0); mo = (n + timedelta(days=(7 - n.weekday()) or 7)).replace(hour=8, minute=0, second=0)
        for t, d in (("In 1 Stunde", n + timedelta(hours=1)), ("In 3 Stunden", n + timedelta(hours=3)), ("Morgen früh (8:00)", tm), ("Nächsten Montag (8:00)", mo), ("In 1 Monat", n + timedelta(days=30))):
            m.addAction(t, lambda d=d: self.snooze(int(d.timestamp())))
        if self.current == ["snoozed"]:
            m.addSeparator(); m.addAction("Sofort zurückholen", lambda: self.snooze(0))

    def snooze(self, t):
        go = self.next_after(); [self.s.update("messages", i, snooze_until=t) for i in self.all_ids()]; self.changed(False); self.go(go)

    def fill_more(self, m):
        ids = self.ids(); one = len(ids) == 1; r = self.s.one("SELECT * FROM messages WHERE id=?", ids[0]) if ids else None
        if ids:
            m.addActions(self.acts[:3]); m.addAction("Erneut senden", lambda: self.reply("again")).setEnabled(one); m.addSeparator(); self.fill_move(m.addMenu("Verschieben nach")); self.fill_move(m.addMenu("Kopieren nach"), True); X.fill_due(self, m.addMenu("Nachverfolgung")); self.fill_steps(m.addMenu("QuickSteps")); self.fill_cats(m.addMenu("Kategorie")); self.fill_snooze(m.addMenu("Zurückstellen")); m.addActions(self.acts[3:]); m.addSeparator()
            m.addAction("Termin daraus erstellen", lambda: self.main.event_from_mail(r["id"])).setEnabled(one); m.addAction("Aufgabe daraus erstellen", lambda: self.main.task_from_mail(r["id"])).setEnabled(one); [m.addAction(icon(ic), t, f) for ic, t, f in self.mods.join("mail_menu", self.main)]; m.addAction("Absender zu Kontakten", lambda: self.main.contact_from_mail(r["id"])).setEnabled(one); m.addSeparator()
            m.addAction("Regel erstellen …", lambda: self.main.rule_from_mail(r["id"])).setEnabled(one); m.addAction("Alle von diesem Absender aufräumen …", lambda: self.sweep(r["sender"])).setEnabled(one); m.addAction("Absender blockieren", lambda: self.block(r["sender"])).setEnabled(one)
            muted = self.s.one("SELECT 1 FROM messages WHERE thread=? AND muted=1", r["thread"]); m.addAction("Unterhaltung wieder beachten" if muted else "Unterhaltung ignorieren", lambda: self.mute(r["thread"], not muted)).setEnabled(one); m.addSeparator()
            m.addAction(icon("print"), "Drucken …", self.print).setEnabled(one); m.addAction("Speichern unter …", self.export); m.addAction("Quelltext anzeigen", self.source).setEnabled(one)
        m.addSeparator(); self.sort_menu(m.addMenu("Sortieren nach")); m.addAction("Alle als gelesen markieren", self.all_read); m.addAction(icon("undo"), "Rückgängig", self.undo).setEnabled(bool(self.undo_stack))

    def all_read(self):
        for r in self.s.all(f"SELECT m.id FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.deleted=0 AND m.seen=0 AND {self.model.where}", *self.model.args):
            self.s.set_flag(r[0], "seen", True)
        self.changed()

    def mute(self, t, on):
        self.s.run("UPDATE messages SET muted=? WHERE thread=?", int(on), t); self.main.say("Neue Antworten gehen in den Papierkorb" if on else "Unterhaltung wird wieder beachtet")

    def block(self, a):
        if a and ask(self, "Absender blockieren", f"Künftige Nachrichten von {a} direkt in den Junk-Ordner verschieben?", "Blockieren"):
            self.s.set("blocked", sorted(set(self.s.get("blocked", []) + [a]))); self.to_role("junk")

    def sweep(self, a):
        ids = [r[0] for r in self.s.all("SELECT m.id FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.sender=? AND f.role='inbox' AND m.deleted=0 ORDER BY m.date DESC", a)]
        t, ok = QInputDialog.getItem(self, "Aufräumen", f"{len(ids)} Nachricht(en) von {a} im Posteingang:", ["Alle in den Papierkorb", "Alle außer der neuesten in den Papierkorb", "Alle archivieren"], 0, False)
        if ok:
            for f, x in self.by_account(ids[1:] if "außer" in t else ids, "archive" if "archiv" in t else "trash").items():
                if f:
                    self.move(x, f)

    def print(self):
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        p = QPrinter(QPrinter.HighResolution)
        if self.reader.mid != self.current_id():
            self.reader.show_message(self.current_id())
        if QPrintDialog(p, self).exec():
            d = SafeDocument(); d.setHtml(X.message_html(self.reader)); d.print_(p)

    def export(self):
        ids = self.all_ids(); r = self.s.one("SELECT subject FROM messages WHERE id=?", ids[0]); n = mu.safe_name(re.sub(r'[:*?"<>|]', "_", r[0] or "Nachricht"))[:80]
        f, how = QFileDialog.getSaveFileName(self, "Speichern", os.path.expanduser("~/") + n + (".eml" if len(ids) == 1 else ".mbox"), "Nachricht (*.eml);;PDF (*.pdf);;Webseite (*.html);;Nur Text (*.txt)" if len(ids) == 1 else "Nachrichtensammlung (*.mbox)")
        x = re.search(r"\*(\.\w+)", how or ""); x = x[1] if x else ".eml"
        if f and len(ids) == 1 and x != ".eml":
            f = re.sub(r"\.eml$", "", f); f = f if f.lower().endswith(x) else f + x
            if self.reader.mid != ids[0]:
                self.reader.show_message(ids[0])
            r = self.reader; X.save_pdf(r, f) if x == ".pdf" else r.write(f, ("<!DOCTYPE html><meta charset=utf-8>" + X.message_html(r) if x == ".html" else f"{r.subj.text()}\n{r.frm.text()}\n{r.to.text()}\n\n{r.c.body_text()}\n").encode())
        elif f and len(ids) == 1:
            self.reader.write(f, self.s.raw(ids[0]))
        elif f:
            import mailbox
            b = mailbox.mbox(f); [b.add(self.s.raw(i)) for i in ids]; b.close()

    def source(self):
        d = QDialog(self); d.setWindowTitle("Quelltext"); d.resize(800, 600); v = QVBoxLayout(d); e = QPlainTextEdit(self.s.raw(self.current_id())[:2_000_000].decode("utf-8", "replace")); e.setReadOnly(True); e.setFont(QFont("monospace")); v.addWidget(e); d.exec()

    def save_search(self):
        q = self.q.text().strip()
        if not q:
            tell(self, "Suchordner", "Gib zuerst eine Suche ein, zum Beispiel „ist:ungelesen von:chef“."); return
        n, ok = QInputDialog.getText(self, "Suchordner", "Name:", text=q)
        if ok and n.strip():
            i = self.s.insert("searchfolders", name=n.strip(), query=q); self.build_tree(); self.select_key(["search", i])

    # Ordnerverwaltung
    def folder_menu(self, p):
        i = self.tree.itemAt(p); k = i.data(0, Qt.UserRole) if i else None; m = QMenu(self)
        if not k:
            return
        if k[0].startswith("h-") and k[0] != "h-fav":
            m.addAction("Neuer Ordner …", lambda: self.new_folder(int(k[0][2:])))
        elif k[0] == "search":
            m.addAction("Suchordner bearbeiten …", lambda: self.edit_search(k[1])); m.addAction("Suchordner löschen", lambda: (self.s.run("DELETE FROM searchfolders WHERE id=?", k[1]), self.select_key(["unified"]), self.build_tree()))
        elif k[0] == "folder":
            f = self.s.one("SELECT * FROM folders WHERE id=?", k[1]); m.addAction("Alle als gelesen markieren", lambda: ([self.s.set_flag(r[0], "seen", True) for r in self.s.all("SELECT id FROM messages WHERE folder_id=? AND seen=0", f["id"])], self.changed()))
            m.addAction("Regeln auf diesen Ordner anwenden", lambda: (rules.apply(self.s, [r[0] for r in self.s.all("SELECT id FROM messages WHERE folder_id=? AND deleted=0", f["id"])]), self.changed())); m.addSeparator()
            m.addAction("Aus Favoriten entfernen" if f["favorite"] else "Zu Favoriten", lambda: (self.s.update("folders", f["id"], favorite=1 - f["favorite"]), self.build_tree())); m.addAction("Farbe …", lambda: self.folder_color(f["id"]))
            m.addAction("Farbe entfernen", lambda: (self.s.update("folders", f["id"], color=""), self.build_tree())).setEnabled(bool(f["color"])); m.addSeparator(); m.addAction("Neuer Unterordner …", lambda: self.new_folder(f["account_id"], f))
            if not f["role"]:
                m.addAction("Umbenennen …", lambda: self.rename_folder(f)); mm = m.addMenu("Ordner verschieben nach"); self.folder_targets(mm, f, self.move_folder); m.addAction("Ordner löschen …", lambda: self.delete_folder(f))
            self.folder_targets(m.addMenu("Ordner kopieren nach"), f, self.copy_folder); m.addSeparator(); m.addAction("Ordner aufräumen", lambda: X.clean_up(self, "folder", f["id"])); m.addAction("Alte Nachrichten archivieren …", lambda: (X.ArchiveDialog(self.main, f["id"]).exec(), self.changed())); f["role"] == "trash" or m.addAction("Alle Nachrichten löschen …", lambda: self.trash_all(f)); m.addAction("Eigenschaften", lambda: X.folder_props(self, f))
            if f["role"] in ("trash", "junk"):
                m.addAction("Ordner leeren …", lambda: self.empty(f))
        if not m.isEmpty():
            m.exec(self.tree.viewport().mapToGlobal(p))

    def edit_search(self, i):
        r = self.s.one("SELECT * FROM searchfolders WHERE id=?", i); d = QDialog(self); d.setWindowTitle("Suchordner"); from PySide6.QtWidgets import QFormLayout; f = QFormLayout(d); n, q = QLineEdit(r["name"]), QLineEdit(r["query"]); q.setMinimumWidth(340); q.setToolTip(self.q.toolTip()); f.addRow("Name", n); f.addRow("Suche", q); f.addRow(X.ok_cancel(d, "Speichern"))
        if d.exec() and n.text().strip() and q.text().strip():
            self.s.update("searchfolders", i, name=n.text().strip(), query=q.text().strip()); self.refresh()

    def folder_targets(self, m, f, go):
        m.addAction("Oberste Ebene", lambda: go(f, None))
        for x in self.s.all("SELECT * FROM folders WHERE account_id=? AND selectable=1 AND role NOT IN ('all','trash','junk','drafts') ORDER BY role='',name", f["account_id"]):
            if x["id"] != f["id"] and not (x["name"] + "/").startswith(f["name"] + "/"):
                m.addAction(ROLE_NAME.get(x["role"]) or x["name"], lambda x=x: go(f, x))

    def move_folder(self, f, to):
        full = (to["name"] + "/" if to else "") + f["name"].split("/")[-1]
        if full != f["name"]:
            self.rename_to(f, full)

    def copy_folder(self, f, to):
        aid = f["account_id"]; base = (to["name"] + "/" if to else "") + self.fname(f); full, n = base, 1
        while self.s.one("SELECT 1 FROM folders WHERE account_id=? AND name=?", aid, full):
            full = f"{base} (Kopie{'' if n == 1 else f' {n}'})"; n += 1
        p = self.path_for(aid, full)

        def done(_):
            i = self.s.insert("folders", account_id=aid, path=p, name=full); [self.s.copy(r[0], i) for r in self.s.all("SELECT id FROM messages WHERE folder_id=? AND deleted=0", f["id"])]; self.changed(); self.main.say(f"Ordner kopiert nach „{full}“")
        self.server(aid, "create", [p], done)

    def trash_all(self, f):
        ids = [r[0] for r in self.s.all("SELECT id FROM messages WHERE folder_id=? AND deleted=0", f["id"])]
        if ids and ask(self, "Alle löschen", f"Alle {len(ids)} Nachricht(en) aus „{self.fname(f)}“ in den Papierkorb verschieben?", "Verschieben", danger=True):
            for t, x in self.by_account(ids, "trash").items():
                t and self.move(x, t)

    def folder_color(self, i):
        c = QColorDialog.getColor(parent=self)
        if c.isValid():
            self.s.update("folders", i, color=c.name()); self.build_tree()

    def server(self, aid, cmd, paths, done):
        from . import net
        a = self.s.one("SELECT * FROM accounts WHERE id=?", aid)
        if not self.s.remote(a):
            done(None)
        else:
            background(self.s, lambda _: net.folder_command(self.s, a, cmd, *paths), done, lambda e: tell(self, "Ordner", net.friendly(e), True))

    def path_for(self, aid, name):
        from . import net
        if not self.s.remote(self.s.one("SELECT * FROM accounts WHERE id=?", aid)):
            return name
        d = self.s.get(f"delim-{aid}", "/"); root = self.s.one("SELECT root FROM accounts WHERE id=?", aid)[0]
        return (root + d if root else "") + net.utf7_enc(name.replace("/", d))

    def new_folder(self, aid, parent=None):
        n, ok = QInputDialog.getText(self, "Neuer Ordner", "Name:"); n = n.strip().replace("/", "-")
        if ok and n:
            full = (parent["name"] + "/" if parent else "") + n; p = self.path_for(aid, full); self.server(aid, "create", [p], lambda _: (self.s.run("INSERT OR IGNORE INTO folders(account_id,path,name) VALUES(?,?,?)", aid, p, full), self.build_tree()))

    def rename_folder(self, f):
        old = f["name"].split("/"); n, ok = QInputDialog.getText(self, "Umbenennen", "Name:", text=old[-1]); n = n.strip().replace("/", "-")
        if ok and n and n != old[-1]:
            self.rename_to(f, "/".join(old[:-1] + [n]))

    def rename_to(self, f, full):
        if self.s.one("SELECT 1 FROM folders WHERE account_id=? AND name=?", f["account_id"], full):
            tell(self, "Ordner", f"„{full}“ gibt es schon."); return
        p = self.path_for(f["account_id"], full)

        def done(_):
            for x in self.s.all("SELECT * FROM folders WHERE account_id=? AND (id=? OR substr(name,1,?)=?)", f["account_id"], f["id"], len(f["name"]) + 1, f["name"] + "/"):
                self.s.update("folders", x["id"], name=full + x["name"][len(f["name"]):], path=p + x["path"][len(f["path"]):])
            self.build_tree()
        self.server(f["account_id"], "rename", [f["path"], p], done)

    def delete_folder(self, f):
        if self.s.one("SELECT 1 FROM folders WHERE account_id=? AND substr(name,1,?)=?", f["account_id"], len(f["name"]) + 1, f["name"] + "/"):
            tell(self, "Ordner löschen", "Der Ordner enthält Unterordner. Bitte zuerst diese löschen."); return
        n = self.s.one("SELECT COUNT(*) FROM messages WHERE folder_id=?", f["id"])[0]
        if ask(self, "Ordner löschen", f"„{f['name']}“ mit allen Nachrichten endgültig löschen?\nHier sind {n} davon geladen, auf dem Server können es mehr sein.", "Endgültig löschen", danger=True):
            self.server(f["account_id"], "delete", [f["path"]], lambda _: ([self.s.drop_message(r[0]) for r in self.s.all("SELECT id FROM messages WHERE folder_id=?", f["id"])], self.s.run("DELETE FROM folders WHERE id=?", f["id"]), self.select_key(["unified"]), self.refresh()))

    def empty(self, f):
        ids = [r[0] for r in self.s.all("SELECT id FROM messages WHERE folder_id=? AND deleted=0", f["id"])]
        if ids and ask(self, "Ordner leeren", f"{len(ids)} Nachricht(en) in „{self.fname(f)}“ endgültig löschen?" + self.linked(ids), "Endgültig löschen", danger=True):
            [self.s.expunge(i) for i in ids]; self.changed()
