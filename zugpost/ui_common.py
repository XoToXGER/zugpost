import threading, time, traceback
from datetime import datetime, timedelta
from PySide6.QtCore import QByteArray, QObject, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QMessageBox, QToolButton
from .plat import keys, seq

ACCENT = "#2f6f8f"
DAYS = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"]
P = {
    "mail": "M3 6h18v12H3zM3 7l9 7 9-7", "calendar": "M4 5h16v15H4zM4 10h16M8 3v4M16 3v4", "people": "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8M4 21c0-5 4-7 8-7s8 2 8 7",
    "task": "M4 12l5 5L20 6", "note": "M5 3h14v12l-5 6H5zM14 21v-6h5M8 8h8M8 12h5", "new": "M4 20h4L19 9l-4-4L4 16zM13 7l4 4", "reply": "M10 6L4 12l6 6M4 12h9c4 0 7 2 7 6",
    "replyall": "M8 6l-6 6 6 6M13 6l-6 6 6 6M7 12h8c4 0 6 2 6 6", "forward": "M14 6l6 6-6 6M20 12h-9c-4 0-7 2-7 6", "archive": "M3 4h18v5H3zM5 9v11h14V9M10 13h4",
    "delete": "M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14M10 11v6M14 11v6", "junk": "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18M6 6l12 12", "folder": "M3 6h7l2 3h9v10H3z", "flag": "M6 21V4h12l-3 4 3 4H6",
    "pin": "M9 3h6l-1 7 4 4H6l4-4zM12 14v7", "clock": "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18M12 7v5l4 2", "attach": "M20 11l-8 8a5 5 0 0 1-7-7l9-9a3.500 3.500 0 0 1 5 5l-9 9a2 2 0 0 1-3-3l8-8",
    "sync": "M20 11a8 8 0 0 0-14-4L4 9M4 4v5h5M4 13a8 8 0 0 0 14 4l2-2M20 20v-5h-5", "settings": "M4 7h10M18 7h2M4 17h2M10 17h10M16 5v4M8 15v4", "send": "M3 11l18-8-7 18-3-7zM11 14L21 3",
    "search": "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14M16 16l5 5", "tag": "M3 4h9l9 9-8 8-10-9zM7.500 8.500h.1", "inbox": "M4 4h16l1 10v6H3v-6zM3 14h5l2 3h4l2-3h5", "star": "M12 3l3 6 6 1-4.500 4.500 1 6.500-5.500-3-5.500 3 1-6.500L3 10l6-1z",
    "left": "M15 5l-7 7 7 7", "right": "M9 5l7 7-7 7", "plus": "M12 5v14M5 12h14", "print": "M7 8V3h10v5M7 17H4V8h16v9h-3M7 14h10v7H7z", "lock": "M6 11h12v10H6zM8 11V8a4 4 0 0 1 8 0v3",
    "sign": "M4 19c4 0 3-9 6-9s0 8 3 8 2-4 4-4 1 3 3 3M4 22h16", "more": "M5 12h.1M12 12h.1M19 12h.1", "read": "M3 10l9-6 9 6v10H3zM3 10l9 6 9-6", "bold": "M7 4h6a4 4 0 0 1 0 8H7zM7 12h7a4 4 0 0 1 0 8H7z",
    "italic": "M10 4h8M6 20h8M14 4l-4 16", "underline": "M7 4v8a5 5 0 0 0 10 0V4M5 21h14", "list": "M9 6h11M9 12h11M9 18h11M4 6h.1M4 12h.1M4 18h.1", "link": "M10 14a4 4 0 0 0 6 0l3-3a4 4 0 0 0-6-6l-1 1M14 10a4 4 0 0 0-6 0l-3 3a4 4 0 0 0 6 6l1-1",
    "fold": "M6 14l6-6 6 6", "unfold": "M6 9l6 6 6-6", "minus": "M5 12h14", "fitw": "M4 5v14M20 5v14M8 12h8M10 9l-3 3 3 3M14 9l3 3-3 3", "window": "M14 4h6v6M20 4l-9 9M18 14v6H4V6h6", "save": "M12 4v11M8 11l4 4 4-4M4 18v2h16v-2", "table": "M3 5h18v14H3zM3 10h18M3 14.500h18M9 5v14M15 5v14", "bell": "M6 17V11a6 6 0 0 1 12 0v6l2 2H4zM10 21h4", "sound": "M4 9v6h4l5 4V5L8 9zM16 9a4 4 0 0 1 0 6M18.500 6.500a8 8 0 0 1 0 11", "bolt": "M13 3L5 14h6l-1 7 8-11h-6z", "broom": "M14 4l-3 8M7 12h9l2 9H4zM9 16v5M13 16v5", "view": "M3 5h18v14H3zM9 5v14M9 11h12", "spell": "M4 14L8 4l4 10M5.500 11h5M11 17l3 3 6-8",
    "ai": "M10 3l1.800 5.200L17 10l-5.200 1.800L10 17l-1.800-5.200L3 10l5.200-1.800zM18 14l1 3 3 1-3 1-1 3-1-3-3-1 3-1z",
    "color": "M6 18L12 4l6 14M8 13h8M4 22h16", "undo": "M9 5L4 10l5 5M4 10h10a5 5 0 0 1 0 10h-4", "image": "M3 5h18v14H3zM3 16l5-5 5 5 3-3 5 5M16 9h.1", "drafts": "M5 3h10l4 4v14H5zM8 12h8M8 16h5", "filter": "M3 5h18l-7 8v6l-4 2v-8z",
}
_cache = {}


def is_dark():
    return QApplication.palette().window().color().lightness() < 128


def svg_pixmap(name, color, size=20, scale=2):
    s = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{P[name]}" fill="none" stroke="{color}" stroke-width="1.700" stroke-linecap="round" stroke-linejoin="round"/></svg>'
    px = QPixmap(size * scale, size * scale); px.fill(Qt.transparent)
    q = QPainter(px); q.setRenderHint(QPainter.Antialiasing); QSvgRenderer(QByteArray(s.encode())).render(q); q.end()
    px.setDevicePixelRatio(scale)
    return px


def icon(name, color=None):
    pal = QApplication.palette()
    c = color or pal.windowText().color().name()
    k = (name, c)
    if k not in _cache:
        i = QIcon(svg_pixmap(name, c))
        i.addPixmap(svg_pixmap(name, pal.color(QPalette.Disabled, QPalette.WindowText).name()), QIcon.Disabled)
        _cache[k] = i
    return _cache[k]


def app_icon(badge=0):
    px = QPixmap(128, 128); px.fill(Qt.transparent)
    q = QPainter(px); q.setRenderHint(QPainter.Antialiasing)
    q.setPen(Qt.NoPen); q.setBrush(QColor(ACCENT)); q.drawRoundedRect(QRectF(6, 18, 116, 92), 18, 18)
    from PySide6.QtGui import QPainterPath, QPen
    q.setPen(QPen(QColor("white"), 9, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)); q.setBrush(Qt.NoBrush)
    p = QPainterPath(); p.moveTo(24, 42); p.lineTo(64, 74); p.lineTo(104, 42); q.drawPath(p); q.drawLine(26, 92, 62, 92)
    if badge:
        q.setPen(Qt.NoPen); q.setBrush(QColor("#c9502e")); q.drawEllipse(QRectF(80, 4, 46, 46))
    q.end()
    return QIcon(px)


def apply_theme(mode):
    app = QApplication.instance()
    app.setStyle("Fusion")
    dark = mode == "dark" or (mode == "system" and app.styleHints().colorScheme() == Qt.ColorScheme.Dark)
    c = dict(window="#25292c", base="#1c1f21", alt="#22262a", text="#e4e7e9", dim="#8b969c", button="#30363a", line="#3a4146", hi="#2f6f8f", link="#8fc3dc") if dark else \
        dict(window="#f1f3f4", base="#ffffff", alt="#f6f8f9", text="#1c2225", dim="#78848a", button="#f8f9fa", line="#d5dadd", hi="#2f6f8f", link="#1f5f80")
    p = QPalette()
    for r, k in ((QPalette.Window, "window"), (QPalette.Base, "base"), (QPalette.AlternateBase, "alt"), (QPalette.WindowText, "text"), (QPalette.Text, "text"), (QPalette.ButtonText, "text"),
                 (QPalette.Button, "button"), (QPalette.Highlight, "hi"), (QPalette.Link, "link"), (QPalette.ToolTipBase, "base"), (QPalette.ToolTipText, "text"), (QPalette.PlaceholderText, "dim"), (QPalette.Mid, "line")):
        p.setColor(r, QColor(c[k]))
    p.setColor(QPalette.HighlightedText, QColor("white"))
    for r in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, r, QColor(c["dim"]))
    app.setPalette(p); _cache.clear()
    app.setStyleSheet(f"""
      QToolBar{{border:0;border-bottom:1px solid {c['line']};spacing:2px;padding:4px 6px}} QToolButton{{border:0;border-radius:5px;padding:5px 7px}}
      QToolButton:hover{{background:{c['line']}}} QToolButton:checked{{background:{c['line']}}} QToolButton::menu-indicator{{width:0;image:none}}
      QToolButton#primary,QPushButton#primary{{background:{c['hi']};color:white;border-radius:5px;padding:6px 12px;font-weight:600}} QToolButton#primary:hover,QPushButton#primary:hover{{background:#3b83a8}}
      QTreeView,QListView,QTableView,QTreeWidget,QListWidget,QTableWidget{{border:0;outline:0}} QSplitter::handle{{background:{c['line']}}}
      QTreeWidget#folders{{background:{c['window']}}} QTreeWidget#folders::item{{height:27px}} QHeaderView::section{{background:{c['window']};border:0;border-bottom:1px solid {c['line']};padding:5px 6px}}
      QListWidget::indicator:unchecked{{border:1px solid {c['dim']};border-radius:2px;width:11px;height:11px;background:{c['base']}}} QCheckBox::indicator:unchecked{{border:1px solid {c['dim']};border-radius:2px;width:11px;height:11px;background:{c['base']}}}
      QLineEdit,QComboBox,QSpinBox,QDateEdit,QTimeEdit,QDateTimeEdit{{padding:4px 6px;min-height:20px}} QStatusBar{{border-top:1px solid {c['line']}}} QStatusBar::item{{border:0}}
      #ribbon{{background:{c['window']};border-bottom:1px solid {c['line']}}} #ribtabs::tab{{padding:5px 11px;border:0;border-bottom:2px solid transparent;color:{c['text']}}} #ribtabs::tab:selected{{border-bottom:2px solid {'#8fc3dc' if dark else c['hi']};color:{'#8fc3dc' if dark else c['hi']}}} #ribtabs::tab:hover{{background:{c['line']}}}
      QToolButton#maillink{{color:{c['hi']};text-align:left;padding:4px 6px}} QToolButton#maillink:disabled{{color:{c['dim']}}}
      #ribline{{background:{c['line']};margin:6px 0}} QLabel#ribcap{{font-size:10px;color:{c['dim']};padding-bottom:2px}} QToolButton#ribbig{{padding:4px 6px 2px 6px;border-radius:4px}} QToolButton#ribsmall{{padding:3px 6px;border-radius:4px;text-align:left}} QToolButton#ribfile{{background:{c['hi']};color:white;border-radius:4px;padding:5px 14px;font-weight:600}} QToolButton#ribfile:hover{{background:#3b83a8}}
      #ribbon QToolButton:checked{{background:{'#33505f' if dark else '#cfe2ec'}}}
      #rail{{background:{'#1c1f21' if dark else '#e4e8ea'};border-right:1px solid {c['line']}}} #rail QToolButton{{padding:9px;margin:2px 5px}} #bar{{background:{'#3a3426' if dark else '#fbf3dc'};border-bottom:1px solid {c['line']}}}
      #aibar{{background:{'#20323c' if dark else '#e6f0f5'};border-bottom:1px solid {c['line']}}} #aibar QScrollArea,#ailist{{background:transparent}} #airow{{border-top:1px solid {c['line']}}} #aibar QToolButton[popupMode="1"]{{padding-right:22px}} #aibar QToolButton::menu-button{{border:0;width:18px}}
      #goodbar{{background:{'#25382a' if dark else '#e3f1e4'}}} #badbar{{background:{'#472b27' if dark else '#fae0db'}}} QLabel#h1{{font-size:18px;font-weight:600}} QLabel#dim{{color:{c['dim']}}}""")
    return dark


class _Call(QObject):
    done = Signal(object); fail = Signal(object); note = Signal(object)


_live = set()


def background(store, fn, done=None, fail=None, note=None):
    """fn(note) in einem Thread ausführen, Rückmeldungen kommen im Hauptthread an."""
    c = _Call(); _live.add(c)
    if done:
        c.done.connect(done, Qt.QueuedConnection)
    if note:
        c.note.connect(note, Qt.QueuedConnection)
    c.fail.connect(fail or (lambda e: None), Qt.QueuedConnection)
    c.done.connect(lambda *_: _live.discard(c), Qt.QueuedConnection); c.fail.connect(lambda *_: _live.discard(c), Qt.QueuedConnection)

    def w():
        try:
            r = fn(c.note.emit)
        except Exception as e:
            traceback.print_exc()
            _emit(c.fail, e)
        else:
            _emit(c.done, r)
        finally:
            store.close()
    t = threading.Thread(target=w, daemon=True); t.start()
    return t


def _emit(sig, v):
    try:
        sig.emit(v)
    except RuntimeError:  # Programm wird gerade beendet
        pass


def action(parent, text, ic=None, slot=None, key=None, check=False, tip=None):
    a = QAction(text, parent)
    if ic:
        a.setIcon(icon(ic)); a._ic = ic
    if slot:
        (a.toggled if check else a.triggered).connect((lambda v: slot(v)) if check else (lambda *_: slot()))
    a.setCheckable(check)
    if key:
        a.setShortcut(seq(key))
        a.setToolTip(f"{tip or text} ({a.shortcut().toString(QKeySequence.NativeText)})")
    elif tip:
        a.setToolTip(tip)
    return a


def button(ic, tip, slot=None, text=None):
    b = QToolButton(); b.setIcon(icon(ic)); b.setToolTip(tip); b.setIconSize(QSize(18, 18)); b.setAccessibleName(tip)
    if text:
        b.setText(text); b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    if slot:
        b.clicked.connect(lambda *_: slot())
    return b


def label(text="", name=None, wrap=False):
    l = QLabel(text); l.setTextFormat(Qt.PlainText); l.setWordWrap(wrap)
    if name:
        l.setObjectName(name)
    return l


def combo(pairs, value=None):
    c = QComboBox()
    for k, t in pairs:
        c.addItem(t, k)
    pick(c, value)
    return c


def pick(c, value):
    for i in range(c.count()):
        if c.itemData(i) == value:
            c.setCurrentIndex(i)
            return


def ask(parent, title, text, yes="Ja", no="Abbrechen", danger=False):
    b = QMessageBox(parent); b.setWindowTitle(title); b.setText(text); b.setTextFormat(Qt.PlainText)
    b.setIcon(QMessageBox.Warning if danger else QMessageBox.Question)
    y = b.addButton(yes, QMessageBox.AcceptRole); n = b.addButton(no, QMessageBox.RejectRole); b.setDefaultButton(n if danger else y); b.setEscapeButton(n)
    b.exec()
    return b.clickedButton() is y


def tell(parent, title, text, bad=False):
    b = QMessageBox(parent); b.setWindowTitle(title); b.setText(text); b.setTextFormat(Qt.PlainText); b.setIcon(QMessageBox.Warning if bad else QMessageBox.Information); b.exec()


def short_date(ts):
    d, n = datetime.fromtimestamp(ts), datetime.now()
    if d.date() == n.date():
        return d.strftime("%H:%M")
    if d.date() > n.date() - timedelta(days=6) and d < n:
        return DAYS[d.weekday()][:2] + d.strftime(" %H:%M")
    return d.strftime("%d.%m." if d.year == n.year else "%d.%m.%y")


def long_date(ts):
    d = datetime.fromtimestamp(ts)
    return f"{DAYS[d.weekday()]}, {d.day}. {MONTHS[d.month - 1]} {d.year}, {d:%H:%M} Uhr"


def day_group(ts):
    d, t = datetime.fromtimestamp(ts).date(), datetime.now().date()
    n = (t - d).days
    if n < 0:
        return "Zukunft"
    if n < 2:
        return ("Heute", "Gestern")[n]
    if n <= t.weekday():
        return DAYS[d.weekday()]
    if n <= t.weekday() + 7:
        return "Letzte Woche"
    return "Diesen Monat" if (d.year, d.month) == (t.year, t.month) else f"{MONTHS[d.month - 1]} {d.year}"


def size_text(n):
    return f"{n} B" if n < 1024 else f"{n / 1024:.0f} KB" if n < 1048576 else f"{n / 1048576:.1f} MB".replace(".", ",")


def plain_tip(t):
    """Kurzhinweise deuten Text sonst als HTML; Betreffzeilen und Termine sind fremder Text."""
    import html
    return "<p style='white-space:pre-wrap'>" + html.escape(t) + "</p>" if t else ""


def short_name(n, k=36):
    """Dateinamen in der Mitte kürzen, damit die Endung immer sichtbar bleibt"""
    return n if len(n) <= k else n[:k - 15] + " … " + n[-12:]


def guarded(w, fn, ok, bad):
    """background(), dessen Antwort verfällt, wenn das Fenster inzwischen geschlossen ist"""
    from shiboken6 import isValid
    background(w.s, fn, lambda r: isValid(w) and w.isVisible() and ok(r), lambda x: isValid(w) and w.isVisible() and bad(x))
