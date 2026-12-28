"""Menüband mit eigenen Symbolen: Reiter, Gruppen, große und kleine Schaltflächen."""
import os, re
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QDialog, QFrame, QGridLayout, QHBoxLayout, QLineEdit, QMenu, QSizePolicy, QStackedWidget, QTabBar, QTextBrowser, QToolButton, QVBoxLayout, QWidget
from . import APP, VERSION, rules, ui_common as U, ui_extra as X, ui_insert as I
from .ui_common import *
from .plat import keys
from PySide6.QtSvg import QSvgRenderer

# Strichzeichnungen auf 24 x 24; hinter „|“ steht der farbig gezeichnete Teil
U.P.update({
    "r_image": "M3 5h18v14H3z|M3 16l5-5 5 5 3-3 5 5M16 9h.1", "r_table": "M3 5h18v14H3z|M3 10h18M3 14.500h18M9 5v14M15 5v14",
    "r_new": "M3 6h12M3 6v12h16v-7M3 7l8 6 3-2|M14 11l6-7 2 2-6 7-3 1z", "r_items": "M3 8h12v11H3zM3 9l6 4 6-4|M18 3v8M14 7h8", "r_ignore": "M4 5h16v10h-9l-4 4v-4H4z|M8 8l8 4M16 8l-8 4", "r_clean": "M14 4l-3 8M7 12h9l2 9H4z|M9 16v5M13 16v5M18 5l1 2 2 1-2 1-1 2-1-2-2-1 2-1z", "r_junk": "M4 6h16v12H4zM4 7l8 6 8-6|M15 14l6 6M21 14l-6 6",
    "r_delete": "M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14|M10 11v6M14 11v6", "r_archive": "M3 4h18v5H3zM5 9v11h14V9|M12 11v6M9 14l3 3 3-3", "r_reply": "M4 12h9c4 0 7 2 7 6|M10 6L4 12l6 6", "r_replyall": "M7 12h8c4 0 6 2 6 6|M8 6l-6 6 6 6M13 6l-6 6 6 6", "r_forward": "M20 12h-9c-4 0-7 2-7 6|M14 6l6 6-6 6",
    "r_meeting": "M4 5h16v15H4zM4 10h16M8 3v4M16 3v4|M9 15a2 2 0 1 0 0-.1M6.500 19c0-2 5-2 5 0M15 15h3", "r_attfwd": "M3 6h11v9H3zM3 7l5.500 4L14 7|M20 12l-5 5a2.500 2.500 0 0 1-3.500-3.500l5-5a1.700 1.700 0 0 1 2.500 2.500l-5 5", "r_again": "M4 8h13v10H4zM4 9l6.500 5L17 9|M15 4a6 6 0 0 1 6 6M19 8l2 2 2-2", "r_step": "M5 21l4-8H4l9-10|M13 3L9 11h6L8 21",
    "r_move": "M3 6h6l2 2h9v11H3z|M8 13h7M12 10l3 3-3 3", "r_rules": "M4 5h11M4 10h7M4 15h5|M12 17l3 3 6-8", "r_copy": "M8 8h12v12H8z|M16 8V4H4v12h4", "r_read": "M3 10l9-6 9 6v10H3z|M3 10l9 6 9-6", "r_tag": "M3 4h9l9 9-8 8-10-9z|M7.500 8.500h.1", "r_flag": "M6 21V4|M6 4h12l-3 4 3 4H6", "r_pin": "M12 14v7|M9 3h6l-1 7 4 4H6l4-4z", "r_snooze": "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18|M12 7v5l4 2",
    "r_sound": "M4 9v6h4l5 4V5L8 9z|M16 9a4 4 0 0 1 0 6M18.500 6.500a8 8 0 0 1 0 11", "r_book": "M5 3h13v18H5zM8 3v18|M13 9a1.700 1.700 0 1 0 0-.1M10.500 14c0-2.500 5-2.500 5 0", "r_filter": "M3 5h18l-7 8v6l-4 2v-8z", "r_sfolder": "M3 6h6l2 2h9v5M3 6v13h8|M16 13a3 3 0 1 0 0 6 3 3 0 0 0 0-6M18.500 18.500L21 21", "r_sync": "M20 11a8 8 0 0 0-14-4L4 9M4 4v5h5|M4 13a8 8 0 0 0 14 4l2-2M20 20v-5h-5",
    "r_send": "M3 11l18-8-7 18-3-7z|M11 14L21 3", "r_outbox": "M4 13v7h16v-7M4 13h5l1 2h4l1-2h5|M12 11V3M9 6l3-3 3 3", "r_rss": "M5 18h.1|M5 11a8 8 0 0 1 8 8M5 5a14 14 0 0 1 14 14", "r_status": "M4 4h16v12H4zM9 20h6|M7 12l3-3 3 2 4-4", "r_cancel": "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18|M9 9l6 6M15 9l-6 6", "r_offline": "M4 9a12 12 0 0 1 16 0M7 13a7 7 0 0 1 10 0M12 18h.1|M4 3l16 18", "r_time": "M7 3h10M7 21h10M8 3c0 6 8 6 8 18M16 3c0 6-8 6-8 18|M10 19h4",
    "r_folder": "M3 6h6l2 2h9v11H3z|M12 10v6M9 13h6", "r_rename": "M3 8h9M3 8v8h9M17 8h4v8h-4|M14.500 5v14M12.500 5h4M12.500 19h4", "r_fdelete": "M3 6h6l2 2h9v11H3z|M9 11l5 5M14 11l-5 5", "r_empty": "M5 9l1 12h12l1-12M4 9h16|M12 2v4M8 3l1 3M16 3l-1 3", "r_star": "M12 3l3 6 6 1-4.500 4.500 1 6.500-5.500-3-5.500 3 1-6.500L3 10l6-1z", "r_props": "M5 3h14v18H5z|M8 8h8M8 12h8M8 16h5", "r_size": "M12 3v9h9a9 9 0 1 1-9-9|M15 3.500A9 9 0 0 1 20.500 9H15z", "r_color": "M12 3a9 9 0 1 0 0 18c2 0 2-2 1-3s0-3 2-3h3c2 0 3-1 3-3 0-5-4-9-9-9|M8 9h.1M12 7h.1M16 9h.1M7 13h.1",
    "r_view": "M3 4h18v16H3zM9 4v16|M12 9h6M12 13h6M12 17h4", "r_reset": "M5 5v5h5|M5 10a8 8 0 1 1-1 5", "r_thread": "M4 5h12v7H8l-4 3z|M20 9v10l-4-3h-6", "r_group": "M4 5h16M4 14h16|M7 9h13M7 18h13", "r_preview": "M4 4h16v16H4z|M7 9h10M7 13h10M7 17h6", "r_sort": "M7 4v16M4 17l3 3 3-3|M13 6h8M13 11h6M13 16h4", "r_reverse": "M7 4v16M4 17l3 3 3-3|M17 20V4M14 7l3-3 3 3", "r_density": "M9 5h11M9 12h11M9 19h11|M4 4v16M2.500 6L4 4l1.500 2M2.500 18L4 20l1.500-2", "r_fold": "M4 4h16M4 20h16|M12 6v4M9.500 8.500L12 11l2.500-2.500M12 18v-4M9.500 15.500L12 13l2.500 2.500", "r_unfold": "M4 12h16|M12 9V3M9.500 5.500L12 3l2.500 2.500M12 15v6M9.500 18.500L12 21l2.500-2.500",
    "r_pane": "M3 4h18v16H3z|M9 4v16M5.500 8h1M5.500 12h1", "r_reading": "M3 4h18v16H3zM11 4v16|M14 9h4M14 12h4M14 15h3", "r_taskbar": "M3 4h18v16H3zM15 4v16|M17 9h2M17 13h2M17 17h2", "r_bell": "M6 17V11a6 6 0 0 1 12 0v6l2 2H4z|M10 21h4", "r_window": "M3 7h13v13H3zM3 11h13|M8 4h13v12", "r_close": "M3 5h18v14H3z|M9 9l6 6M15 9l-6 6", "r_immersive": "M12 6c-3-2-6-2-9-1v14c3-1 6-1 9 1 3-2 6-2 9-1V5c-3-1-6-1-9 1|M12 6v14", "r_bar": "M3 5h18v14H3z|M3 10h18M6 7.500h3M11 7.500h3",
    "r_news": "M4 5h13v14H6a2 2 0 0 1-2-2zM17 9h3v8a2 2 0 0 1-2 2h-1|M7 9h7M7 12.500h7M7 16h4", "r_update": "M4 15v5h16v-5|M12 3v11M7.500 9.500l4.500 4.500 4.500-4.500", "r_sorter": "M3 4h7v6H3zM3 14h7v6H3z|M14 7h7M14 17h7M18 4l3 3-3 3M18 14l3 3-3 3",
    "r_help": "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18|M9.500 9.500a2.500 2.500 0 1 1 3.500 2.300c-1 .5-1 1-1 2M12 17h.1", "r_keys": "M3 6h18v12H3z|M6 10h.1M10 10h.1M14 10h.1M18 10h.1M8 14h8", "r_info": "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18|M12 11v6M12 7.500h.1", "r_ai": "M4 5h10M4 5v14h16v-7M8 15h7|M17 2l1.300 3.700L22 7l-3.700 1.300L17 12l-1.300-3.700L12 7l3.700-1.300z", "r_settings": "M4 7h8M20 7h-2M4 17h2M20 17h-8|M15 4.500a2.500 2.500 0 1 0 0 5 2.500 2.500 0 0 0 0-5M9 14.500a2.500 2.500 0 1 0 0 5 2.500 2.500 0 0 0 0-5",
    "r_today": "M4 5h16v15H4zM4 10h16M8 3v4M16 3v4|M10 13h4v4h-4z", "r_day": "M4 5h16v15H4zM4 10h16|M9 10v10M15 10v10M10.500 13h3M10.500 16h3", "r_work": "M3 5h18v15H3zM3 9h18|M6.500 9v11M10 9v11M14 9v11M17.500 9v11", "r_week": "M3 5h18v15H3zM3 9h18|M8 9v11M12.500 9v11M17 9v11M4.500 13h2M13.500 15h2", "r_month": "M3 5h18v15H3zM3 9h18|M3 12.500h18M3 16h18M8 9v11M12.500 9v11M17 9v11", "r_plan": "M3 4h18v16H3zM8 4v16|M10 8h6M12 12h7M10 16h4", "r_three": "M4 5h16v15H4zM4 9h16|M9.500 9v11M14.500 9v11", "r_list": "M9 6h11M9 12h11M9 18h11|M4 6h.1M4 12h.1M4 18h.1",
    "r_event": "M4 5h16v15H4zM4 10h16M8 3v4M16 3v4|M12 12v6M9 15h6", "r_calplus": "M4 5h12v6M4 5v15h8M4 10h12M7 3v4M13 3v4|M18 13v8M14 17h8", "r_cloud": "M7 18a4 4 0 0 1 0-8 5.500 5.500 0 0 1 10.500 1.500A3.500 3.500 0 0 1 17 18|M12 20v-7M9.500 15.500L12 13l2.500 2.500", "r_print": "M7 8V3h10v5M7 17H4V8h16v9h-3|M7 14h10v7H7z", "r_import": "M4 14v6h16v-6|M12 3v11M8 10l4 4 4-4", "r_export": "M4 14v6h16v-6|M12 15V4M8 8l4-4 4 4", "r_scale": "M5 3v18M5 5h4M5 9h2M5 13h4M5 17h2|M15 6v12M12.500 8.500L15 6l2.500 2.500M12.500 15.500L15 18l2.500-2.500", "r_left": "M20 12H5|M11 6l-6 6 6 6", "r_right": "M4 12h15|M13 6l6 6-6 6",
    "r_person": "M10 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8M2 21c0-5 4-7 8-7 2 0 3 .3 4 .8|M18 14v7M14.500 17.500h7", "r_people": "M9 11a3.500 3.500 0 1 0 0-7 3.500 3.500 0 0 0 0 7M2 20c0-4 3-6 7-6s7 2 7 6|M16 4.500a3 3 0 0 1 0 6M18 14c2.500 .500 4 2.500 4 5", "r_edit": "M4 20h4L19 9l-4-4L4 16z|M13 7l4 4", "r_mail": "M3 6h18v12H3z|M3 7l9 7 9-7", "r_task": "M4 4h16v16H4z|M8 12l3 3 5-6", "r_done": "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18|M8 12l3 3 5-6", "r_note": "M5 3h14v12l-5 6H5z|M14 21v-6h5M8 8h8M8 12h5",
    "r_paste": "M6 5h12v16H6z|M9 3h6v4H9zM9 12h6M9 16h4", "r_cut": "M6 15a3 3 0 1 0 0 6 3 3 0 0 0 0-6M18 15a3 3 0 1 0 0 6 3 3 0 0 0 0-6|M8 16L17 3M16 16L7 3", "r_plain": "M6 5h12v16H6zM9 3h6v4H9z|M9 11h6M12 11v6", "r_attach": "M20 11l-8 8a5 5 0 0 1-7-7l9-9a3.500 3.500 0 0 1 5 5l-9 9a2 2 0 0 1-3-3l8-8", "r_link": "M10 14a4 4 0 0 0 6 0l3-3a4 4 0 0 0-6-6l-1 1|M14 10a4 4 0 0 0-6 0l-3 3a4 4 0 0 0 6 6l1-1", "r_sign": "M4 22h16|M4 18c4 0 3-10 6-10s0 9 3 9 2-4 4-4 1 3 3 3", "r_template": "M5 3h14v18H5z|M8 7h8v4H8zM8 15h8M8 18h5", "r_high": "M12 17v.1M12 20h.1|M12 4v11", "r_low": "M12 4v15|M7 14l5 5 5-5",
    "r_spell": "M4 14L8 4l4 10M5.500 11h5|M11 17l3 3 6-8", "r_lock": "M6 11h12v10H6z|M8 11V8a4 4 0 0 1 8 0v3", "r_receipt": "M3 6h18v7M3 6v12h9M3 7l9 6 9-6|M14 18l2.500 2.500L21 16", "r_options": "M5 3h14v18H5z|M8 8h3M8 13h3M8 17h3M14 8l1 1 2-2M14 13l1 1 2-2", "r_bcc": "M8 11a3.500 3.500 0 1 0 0-7 3.500 3.500 0 0 0 0 7M2 19c0-4 3-5 6-5s6 1 6 5|M15 8h7M15 12h5", "r_save": "M4 4h13l3 3v13H4z|M8 4v5h8V4M8 20v-7h8v7", "r_later": "M3 11l15-7-5 14-3-6z|M18 14a4 4 0 1 0 0 8 4 4 0 0 0 0-8M18 16v2l1.500 1",
})


def ribbon_icon(name, color=None):
    dark = is_dark(); k = ("ribbon", name, dark, color)
    if k not in U._cache:
        a, _, b = U.P[name].partition("|"); pal = QApplication.palette(); fg = color or pal.windowText().color().name(); ac = color or ("#8fc3dc" if dark else "#2f7fa8"); i = QIcon()
        for mode, c1, c2 in ((QIcon.Normal, fg, ac), (QIcon.Disabled, pal.color(QPalette.Disabled, QPalette.WindowText).name(), pal.color(QPalette.Disabled, QPalette.WindowText).name())):
            s = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="{a}" stroke="{c1}"/>' + (f'<path d="{b}" stroke="{c2}"/>' if b else "") + "</svg>"; px = QPixmap(96, 96); px.fill(Qt.transparent); q = QPainter(px); q.setRenderHint(QPainter.Antialiasing); QSvgRenderer(QByteArray(s.encode())).render(q); q.end(); i.addPixmap(px, mode)
        U._cache[k] = i
    return U._cache[k]


class Cmd:
    """Ein Befehl: go = Funktion, menu = Funktion zum Füllen eines Menüs, check = Funktion für den Haken, when = Funktion für „verfügbar“"""
    def __init__(self, text, icon, go=None, menu=None, check=None, when=None, big=False, key=""):
        self.text, self.icon, self.go, self.menu, self.check, self.when, self.big, self.key = text, icon, go, menu, check, when, big, key; self.name = re.sub(r"-\n(?=[a-zäöü])", "", text).replace("-\n", "-").replace("\n", " ")


class Group(QWidget):
    """Drei Breiten: normal, nur kleine Schaltflächen, ein einziges Menü"""
    def __init__(self, bar, name, cmds):
        super().__init__(); self.bar, self.name, self.cmds, self.level = bar, name, cmds, 0; self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred); v = QVBoxLayout(self); v.setContentsMargins(5, 2, 5, 1); v.setSpacing(0); self.forms = [self.full(cmds, True), self.full(cmds, False), self.single()]
        for w in self.forms:
            v.addWidget(w, 1); w.hide()
        self.cap = label(name, "ribcap"); self.cap.setAlignment(Qt.AlignHCenter | Qt.AlignBottom); v.addWidget(self.cap); cw = self.cap.sizeHint().width(); self.widths = [max(w.sizeHint().width(), cw) + 11 for w in self.forms]; self.set_level(0)

    def set_level(self, n):
        self.level = n; [w.setVisible(i == n) for i, w in enumerate(self.forms)]; self.setFixedWidth(self.widths[n]); self.cap.setText("" if n == 2 else self.name)

    def full(self, cmds, large):
        w = QWidget(); g = QGridLayout(w); g.setContentsMargins(0, 0, 0, 0); g.setSpacing(0); g.setRowStretch(3, 1); col = row = 0
        for c in cmds:
            if c.big and large:
                col += bool(row); row = 0; g.addWidget(self.make(c, True), 0, col, 3, 1, Qt.AlignTop); col += 1
            else:
                g.addWidget(self.make(c, False), row, col); row += 1
                if row == 3:
                    row, col = 0, col + 1
        return w

    def make(self, c, big):
        b = QToolButton(); b.setObjectName("ribbig" if big else "ribsmall"); b.cmd = c; b.setFocusPolicy(Qt.NoFocus); b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon if big else Qt.ToolButtonTextBesideIcon); b.setIconSize(QSize(28, 28) if big else QSize(16, 16)); b.setAccessibleName(c.name); b.setToolTip(c.name + (f" ({keys(c.key)})" if c.key else "")); t = c.text if big else c.name
        if big and "\n" not in t and (c.menu or len(t) < 9):
            t += "\n"
        if c.menu:
            t = t.rstrip("\n") + ("\n▾" if big and "\n" not in t.rstrip("\n") else " ▾"); m = QMenu(b); b.setMenu(m); b.setPopupMode(QToolButton.InstantPopup); m.aboutToShow.connect(lambda: (m.clear(), c.menu(m))); m.triggered.connect(self.bar.used)
        else:
            b.clicked.connect(lambda *_: (c.go(), self.bar.used(), self.bar.sync()))
        b.setCheckable(bool(c.check)); b.setText(t); fm = QFontMetrics(QApplication.font()); b.setMinimumWidth(max(fm.horizontalAdvance(x) for x in t.split("\n")) + (16 if big else 36)); b.setSizePolicy(QSizePolicy.Expanding if not big else QSizePolicy.Preferred, QSizePolicy.Fixed); self.bar.buttons.append(b); return b

    def single(self):
        c = self.cmds[0]; b = QToolButton(); b.setObjectName("ribbig"); b.cmd = Cmd(self.name, c.icon); b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon); b.setIconSize(QSize(28, 28)); b.setText(self.name.replace(" ", "\n", 1) + ("\n▾" if " " not in self.name else " ▾")); m = QMenu(b); b.setMenu(m); b.setPopupMode(QToolButton.InstantPopup); b.setFocusPolicy(Qt.NoFocus)

        def fill():
            m.clear()
            for c in self.cmds:
                if c.menu:
                    s = m.addMenu(ribbon_icon(c.icon), c.name); s.aboutToShow.connect(lambda s=s, c=c: (s.clear(), c.menu(s)))
                else:
                    a = m.addAction(ribbon_icon(c.icon), c.name, lambda c=c: (c.go(), self.bar.sync())); a.setCheckable(bool(c.check)); c.check and a.setChecked(bool(c.check())); a.setEnabled(not c.when or bool(c.when()))
        m.aboutToShow.connect(fill); m.triggered.connect(self.bar.used); self.bar.buttons.append(b); w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0); h.addWidget(b, 0, Qt.AlignTop); return w


class Page(QWidget):
    def __init__(self, groups):
        super().__init__(); self.groups = groups; h = QHBoxLayout(self); h.setContentsMargins(4, 0, 4, 0); h.setSpacing(0)
        for g in groups:
            h.addWidget(g); l = QFrame(); l.setObjectName("ribline"); l.setFixedWidth(1); h.addWidget(l)
        h.addStretch(); self.setMinimumWidth(1)

    def minimumSizeHint(self):
        return QSize(1, super().minimumSizeHint().height())

    def fit(self, width):
        lv = [0] * len(self.groups); total = lambda: sum(g.widths[l] + 1 for g, l in zip(self.groups, lv)) + 8
        back = range(len(lv) - 1, -1, -1)
        for i, n in [(i, 1) for i in back if i > 2] + [(i, 2) for i in back if i > 4] + [(i, 1) for i in back] + [(i, 2) for i in back]:  # vorn steht das Wichtigste, es schrumpft zuletzt
            if total() <= width:
                break
            if n > lv[i] and self.groups[i].widths[n] < self.groups[i].widths[lv[i]]:
                lv[i] = n
        [g.set_level(l) for g, l in zip(self.groups, lv) if g.level != l]

    def resizeEvent(self, e):
        super().resizeEvent(e); self.fit(self.width())


def page_height():
    """Höhe eines vollen Reiters, damit alle gleich hoch sind, ohne sie alle anzulegen"""
    k = ("ribbon height", QApplication.font().toString(), QApplication.instance().styleSheet())
    if k not in U._cache:
        class Bar:
            buttons, used, sync = [], (lambda *_: None), (lambda *_: None)
        p = Page([Group(Bar(), "Ag", [Cmd("Ag\nAg", "r_new", big=True, go=print)] + [Cmd("Ag", "r_new", go=print) for _ in range(3)])]); p.ensurePolished(); U._cache[k] = p.sizeHint().height()
    return U._cache[k]


class Ribbon(QWidget):
    """tabs: [(Name, [(Gruppe, [Cmd, …]), …]), …]"""
    def __init__(self, main, module, tabs, file_menu=None, search=None):
        super().__init__(); self.main, self.s, self.module, self.tabs, self.buttons, self.peek = main, main.store, module, tabs, [], False; self.setObjectName("ribbon"); self.setAttribute(Qt.WA_StyledBackground); v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(0); h = QHBoxLayout(); h.setContentsMargins(6, 3, 8, 0); h.setSpacing(4); v.addLayout(h)
        if file_menu:
            f = QToolButton(); f.setFocusPolicy(Qt.NoFocus); f.setObjectName("ribfile"); f.setText("Datei"); f.setPopupMode(QToolButton.InstantPopup); m = QMenu(f); f.setMenu(m); m.aboutToShow.connect(lambda: (m.clear(), file_menu(m))); h.addWidget(f)
        self.bar = QTabBar(); self.bar.setObjectName("ribtabs"); self.bar.setDrawBase(False); self.bar.setExpanding(False); self.bar.setFocusPolicy(Qt.NoFocus); h.addWidget(self.bar); h.addStretch(1); self.search = None
        if search is not None:  # Suchfeld in der Reiterzeile, gekoppelt mit dem eigentlichen Feld
            q = self.search = QLineEdit(placeholderText=search.placeholderText()); q.setClearButtonEnabled(True); q.setMinimumWidth(150); q.setMaximumWidth(330); q.setToolTip(search.toolTip()); q.setAccessibleName("Suchen"); q.textChanged.connect(lambda t: t == search.text() or search.setText(t)); search.textChanged.connect(self.mirror); self.source = search; h.addWidget(q, 2)
        self.fold = button("fold", "Menüband ein- oder ausklappen", self.toggle); h.addWidget(self.fold); self.st = QStackedWidget(); v.addWidget(self.st); hid = set(self.s.get("ribbon_hidden", [])); self.shown = []
        self.plan = []
        for t, gs in tabs:
            ws = []
            for g, cs in gs:
                key = f"{module}/{t}/{g}"; cs = [c for c in cs if f"{key}/{c.name}" not in hid]
                cs and key not in hid and ws.append((g, cs))
            if ws:
                self.st.addWidget(QWidget()); self.plan.append(ws); self.bar.addTab(t); self.shown.append(t)
        self.st.setFixedHeight(page_height() if self.plan else 80); self.bar.currentChanged.connect(self.picked); self.bar.tabBarClicked.connect(self.clicked); self.bar.tabBarDoubleClicked.connect(lambda _: self.toggle()); last = self.s.get("ribbon_tab", {}).get(module); last in self.shown and self.bar.setCurrentIndex(self.shown.index(last)); self.st.setCurrentIndex(self.bar.currentIndex()); self.apply()

    def build(self, i):
        """Schaltflächen eines Reiters erst anlegen, wenn er gezeigt wird"""
        if 0 <= i < len(self.plan) and self.plan[i]:
            ws, self.plan[i] = self.plan[i], None; n, old, on = len(self.buttons), self.st.widget(i), self.st.currentIndex(); self.st.insertWidget(i, Page([Group(self, g, cs) for g, cs in ws])); self.st.removeWidget(old); old.deleteLater(); self.st.setCurrentIndex(on); self.retheme(self.buttons[n:])

    def build_all(self):
        [self.build(i) for i in range(len(self.plan))]; self.sync()

    def showEvent(self, e):
        self.build(self.bar.currentIndex()); self.sync(); super().showEvent(e)

    def mirror(self, t):
        t == self.search.text() or self.search.setText(t)

    def detach(self):
        self.search and self.source.textChanged.disconnect(self.mirror)

    def folded(self):
        return self.s.get("ribbon_folded", False)

    def apply(self):
        self.fold.setIcon(icon("unfold" if self.folded() else "fold")); self.fold._ic = "unfold" if self.folded() else "fold"; self.st.setVisible(not self.folded() or self.peek)

    def toggle(self):
        self.peek = False; self.s.set("ribbon_folded", not self.folded()); self.main.ribbon_changed(False)

    def clicked(self, i):
        if self.folded() and i >= 0:
            self.peek = not self.peek or i != self.bar.currentIndex(); self.main.ribbon_changed()

    def picked(self, i):
        self.build(i); self.st.setCurrentIndex(i); d = self.s.get("ribbon_tab", {}); d[self.module] = self.shown[i]; self.s.set("ribbon_tab", d); self.sync()

    def used(self, *_):
        if self.peek:
            self.peek = False; self.main.ribbon_changed()

    def sync(self):
        """Haken und Verfügbarkeit nachführen"""
        for b in self.buttons:
            c = b.cmd
            if c.when:
                b.setEnabled(bool(c.when()))
            if c.check:
                b.setChecked(bool(c.check()))

    def retheme(self, some=None):
        for b in self.buttons if some is None else some:
            b.setIcon(ribbon_icon(b.cmd.icon, "#d1503a" if b.cmd.icon in ("r_flag", "r_high") else None))


# --- Befehle --------------------------------------------------------------
def option(main, key, default):
    s = main.store; return dict(go=lambda: (s.set(key, not s.get(key, default)), main.apply_settings()), check=lambda: s.get(key, default))


def choice(main, key, pairs, default):
    def fill(m):
        for v, t in pairs:
            a = m.addAction(t); a.setCheckable(True); a.setChecked(main.store.get(key, default) == v); a.triggered.connect(lambda _=0, v=v: (main.store.set(key, v), main.apply_settings()))
    return fill


def common(main):
    """Reiter, die in jedem Bereich gleich sind"""
    s, e = main.store, main.engine
    sync = ("Senden/Empfangen", [("Senden und Empfangen", [Cmd("Alle Ordner\nabrufen", "r_sync", main.sync_now, big=True, key="F9"), Cmd("Nur senden", "r_send", main.send_only), Cmd("Postausgang", "r_outbox", main.show_outbox), Cmd("RSS-Feeds", "r_rss", lambda: X.FeedDialog(main).exec())]),
                                 ("Verlauf", [Cmd("Status\nanzeigen", "r_status", main.sync_status, big=True), Cmd("Alle\nabbrechen", "r_cancel", e.cancel, big=True)]),
                                 ("Einstellungen", [Cmd("Offline\narbeiten", "r_offline", lambda: main.a_off.toggle(), check=lambda: e.offline, big=True), Cmd("Abruf-\nintervall", "r_time", menu=choice(main, "interval", [(1, "Jede Minute"), (5, "Alle 5 Minuten"), (15, "Alle 15 Minuten"), (60, "Stündlich"), (0, "Nur von Hand")], 5), big=True)])])
    hilfe = ("Hilfe", [("Hilfe", [Cmd("Anleitung", "r_help", lambda: manual(main), big=True), Cmd("Tasten-\nkürzel", "r_keys", lambda: main.settings("Hilfe"), big=True)]), ("Programm", [Cmd("Einstellungen", "r_settings", main.settings, big=True, key="Strg+,"), Cmd("Neuig-\nkeiten", "r_news", lambda: paper(main, "Neuigkeiten", "NEUIGKEITEN.md", 640), big=True), Cmd("Auf Updates\nprüfen", "r_update", main.check_updates, big=True), Cmd("Über\nZugpost", "r_info", lambda: about(main), big=True)])])
    band = ("Menüband", [Cmd("Menüband\nanpassen", "r_bar", lambda: main.settings("Menüband"), big=True), Cmd("Schmale\nLeiste", "r_fold", lambda: (s.set("ribbon", False), main.apply_settings()), big=True)])
    fenster = ("Fenster", [Cmd("Erinne-\nrungen", "r_bell", main.show_reminders, big=True), Cmd("Aufgaben-\nleiste", "r_taskbar", big=True, **option(main, "taskbar", False)), Cmd("Alle weiteren schließen", "r_close", main.close_windows)])
    return sync, hilfe, band, fenster


def mail_tabs(main):
    m, s = main.mail, main.store; sel = lambda: bool(m.ids()); one = lambda: len(m.ids()) == 1; row = lambda: s.one("SELECT * FROM messages WHERE id=?", m.current_id()); T = lambda k: m.tools[k].trigger; F = m.current_folder; sync, hilfe, band, fenster = common(main)

    def need(fn, own=False):
        def go(*a):
            f = F()
            if not f:
                main.say("Wähle zuerst links einen Ordner aus."); return
            if own and f["role"]:
                main.say("Dieser Ordner gehört zum Konto und lässt sich nicht ändern."); return
            fn(f, *a)
        return go

    def items(x):
        for t, i, f in (("E-Mail", "r_mail", main.compose), ("Termin", "r_event", lambda: (main.go(1), main.cal.new_event())), ("Besprechung über Kontaktliste", "r_meeting", main.cal.group_meeting), ("Kontakt", "r_person", lambda: (main.go(2), main.people.new())), ("Kontaktliste", "r_people", lambda: (main.go(2), main.people.new_list())), ("Aufgabe", "r_task", lambda: main.tasks.edit()), ("Notiz", "r_note", lambda: (main.go(4), main.notes.new())), ("Ordner", "r_folder", lambda: m.new_folder_here())):
            x.addAction(ribbon_icon(i), t, f)

    def junk(x):
        x.addAction("In den Junk-Ordner", lambda: m.to_role("junk")).setEnabled(sel()); x.addAction("Absender blockieren", lambda: m.block(row()["sender"])).setEnabled(one()); x.addAction("Alle von diesem Absender aufräumen …", lambda: m.sweep(row()["sender"])).setEnabled(one()); x.addSeparator(); x.addAction("Blockierte Absender …", lambda: main.settings("Blockiert"))

    def rule(x):
        f = F(); x.addAction("Regel aus dieser Nachricht erstellen …", lambda: main.rule_from_mail(m.current_id())).setEnabled(one()); x.addAction("Regeln auf diesen Ordner anwenden", lambda: (rules.apply(s, [r[0] for r in s.all("SELECT id FROM messages WHERE folder_id=? AND deleted=0", f["id"])]), m.changed())).setEnabled(bool(f)); x.addSeparator(); x.addAction("Regeln verwalten …", lambda: main.settings("Regeln"))

    def filters(x):
        for i in range(m.filter.count()):
            a = x.addAction(m.filter.itemText(i), lambda i=i: m.filter.setCurrentIndex(i)); a.setCheckable(True); a.setChecked(i == m.filter.currentIndex())
    st = s.get("quicksteps", X.STEPS)[:5]; steps = [Cmd(q["name"], "r_step", lambda q=q: X.run_step(m, q), key=q.get("key", "").replace("Ctrl", "Strg").replace("Shift", "Umschalt")) for q in st] + [Cmd("Verwalten", "r_settings", lambda: main.settings("QuickSteps"))]
    muted = lambda: bool(one() and s.one("SELECT 1 FROM messages WHERE muted=1 AND thread=(SELECT thread FROM messages WHERE id=?)", m.current_id())); hs = lambda: {x[1] for x in m.model.rows if x[0] == "h"}; C = Cmd
    return [
        ("Start", [("Neu", [C("Neue\nE-Mail", "r_new", main.compose, big=True, key="Strg+N"), C("Neue\nElemente", "r_items", menu=items, big=True)]),
                   ("Löschen", [C("Ignorieren", "r_ignore", lambda: m.mute(row()["thread"], not muted()), check=muted, when=one), C("Aufräumen", "r_clean", menu=m.fill_clean), C("Junk-E-Mail", "r_junk", menu=junk), C("Löschen", "r_delete", T("delete"), when=sel, big=True, key="Entf"), C("Archivieren", "r_archive", T("archive"), when=sel, big=True, key="Rücktaste")]),
                   ("Antworten", [C("Antworten", "r_reply", T("reply"), when=sel, big=True, key="Strg+R"), C("Allen\nantworten", "r_replyall", T("replyall"), when=sel, big=True, key="Strg+Umschalt+R"), C("Weiter-\nleiten", "r_forward", T("forward"), when=sel, big=True, key="Strg+Umschalt+F"), C("Besprechung", "r_meeting", T("meeting"), when=one, key="Strg+Alt+R"), C("Als Anlage", "r_attfwd", T("attfwd"), when=sel, key="Strg+Alt+F"), C("Erneut senden", "r_again", lambda: m.reply("again"), when=one)]),
                   ("QuickSteps", steps),
                   ("Verschieben", [C("Verschieben", "r_move", menu=m.fill_move, when=sel, big=True), C("Regeln", "r_rules", menu=rule, big=True), C("Kopieren", "r_copy", menu=lambda x: m.fill_move(x, True), when=sel), *main.engine.mods.join("commands", "mail/move", main, sel)]),
                   ("Kategorien", [C("Ungelesen/Gelesen", "r_read", T("read"), when=sel, key="Strg+Q"), C("Kategorisieren", "r_tag", menu=m.fill_cats, when=sel), C("Nachverfolgung", "r_flag", menu=lambda x: X.fill_due(m, x), when=sel), C("Anheften", "r_pin", T("pin"), when=sel), C("Zurückstellen", "r_snooze", menu=m.fill_snooze, when=sel), *main.engine.mods.join("commands", "mail/mark", main, sel)]),
                   ("Suchen", [C("Kontakte", "r_book", lambda: main.go(2)), C("E-Mail filtern", "r_filter", menu=filters), C("Als Suchordner", "r_sfolder", m.save_search)]),
                   ("Sprache", [C("Laut\nvorlesen", "r_sound", T("aloud"), when=one, big=True)])]),
        sync,
        ("Ordner", [("Neu", [C("Neuer\nOrdner", "r_folder", m.new_folder_here, big=True), C("Neuer\nSuchordner", "r_sfolder", m.new_search, big=True)]),
                    ("Aktionen", [C("Umbenennen", "r_rename", need(m.rename_folder, True), big=True), C("Kopieren", "r_copy", menu=need(lambda f, x: m.folder_targets(x, f, m.copy_folder))), C("Verschieben", "r_move", menu=need(lambda f, x: m.folder_targets(x, f, m.move_folder), True)), C("Ordner löschen", "r_fdelete", need(m.delete_folder, True))]),
                    ("Aufräumen", [C("Alle als\ngelesen", "r_read", m.all_read, big=True), C("Ordner\naufräumen", "r_clean", menu=m.fill_clean, big=True), C("Alle löschen", "r_delete", need(m.trash_all)), C("Papierkörbe leeren", "r_empty", lambda: X.empty_trash(main)), C("Alte archivieren", "r_archive", lambda: (X.ArchiveDialog(main, F() and F()["id"]).exec(), m.changed()))]),
                    ("Favoriten", [C("Zu\nFavoriten", "r_star", need(lambda f: (s.update("folders", f["id"], favorite=1 - f["favorite"]), m.build_tree())), check=lambda: bool(F() and F()["favorite"]), big=True)]),
                    ("Eigenschaften", [C("Ordner-\neigenschaften", "r_props", need(lambda f: X.folder_props(m, f)), big=True), C("Postfachgröße", "r_size", lambda: X.SizeDialog(main).exec()), C("Farbe", "r_color", need(lambda f: m.folder_color(f["id"]))), C("Konten", "r_mail", lambda: main.settings("Konten"))])]),
        ("Ansicht", [("Aktuelle Ansicht", [C("Ansicht\nändern", "r_view", menu=choice(main, "columns", [(False, "Mehrzeilig"), (True, "Tabelle mit Spalten")], False), big=True), C("Ansicht\nzurücksetzen", "r_reset", m.reset_view, big=True)]),
                     ("Nachrichten", [C("Als Unterhaltungen", "r_thread", **option(main, "threads", True)), C("In Gruppen", "r_group", **option(main, "groups", True)), C("Kürzel anzeigen", "r_person", **option(main, "avatars", True))]),
                     ("Anordnung", [C("Nachrichten-\nvorschau", "r_preview", menu=choice(main, "preview", [(0, "Aus"), (1, "1 Zeile"), (2, "2 Zeilen"), (3, "3 Zeilen")], 1), big=True), C("Sortieren\nnach", "r_sort", menu=m.sort_menu, big=True), C("Umkehren", "r_reverse", lambda: m.set_sort(m.model.sort_col, not m.model.desc)), C("Alle zuklappen", "r_fold", lambda: (m.model.folded.update(hs()), m.reload())), C("Alle aufklappen", "r_unfold", lambda: (m.model.folded.clear(), m.reload())), C("Zeilen-\nabstand", "r_density", menu=choice(main, "density", [("tight", "Eng"), ("normal", "Normal"), ("roomy", "Weit")], "normal"), big=True)]),
                     ("Layout", [C("Ordner-\nbereich", "r_pane", big=True, **option(main, "folder_pane", True)), C("Lese-\nbereich", "r_reading", menu=choice(main, "pane", [("right", "Rechts"), ("bottom", "Unten"), ("off", "Aus")], "right"), big=True), C("Aufgaben-\nleiste", "r_taskbar", big=True, **option(main, "taskbar", False))]),
                     ("Fenster", [C("Erinne-\nrungen", "r_bell", main.show_reminders, big=True), C("In neuem Fenster", "r_window", m.open_current, when=one), C("Lesemodus", "r_immersive", T("immersive"), when=one), C("Alle weiteren schließen", "r_close", main.close_windows)]), band]),
        hilfe]


def calendar_tabs(main):
    c, s, C = main.cal, main.store, Cmd; sync, hilfe, band, fenster = common(main); V = lambda v: dict(go=lambda: c.set_view(v), check=lambda: c.vc.currentData() == v)

    def add(x):
        x.addAction("Neuer Kalender …", c.new_calendar); x.addAction("Google-Kalender verbinden …", c.google); [x.addAction(t, f) for t, f in main.engine.mods.join("cal_sources", main)]; x.addAction("Internetkalender abonnieren …", c.subscribe); x.addAction("Kalenderdatei importieren …", c.import_file)

    def scale(x):
        for px, t in ((36, "Kompakt"), (48, "Normal"), (72, "Groß"), (110, "Sehr groß")):
            a = x.addAction(t, lambda px=px: c.scale(px)); a.setCheckable(True); a.setChecked(c.hour == px)
    return [("Start", [("Neu", [C("Neuer\nTermin", "r_event", lambda: c.new_event(), big=True, key="Strg+N"), C("Neue\nBesprechung", "r_meeting", c.group_meeting, big=True), C("Ganztägig", "r_today", lambda: c.new_event(X.datetime.combine(c.anchor, X.datetime.min.time()), None, True)), C("Aufgabe", "r_task", lambda: main.tasks.edit()), C("E-Mail", "r_mail", main.compose)]),
                       ("Gehe zu", [C("Heute", "r_today", lambda: c.goto(X.date.today()), big=True), C("Zurück", "r_left", lambda: c.step(-1)), C("Weiter", "r_right", lambda: c.step(1))]),
                       ("Anordnen", [C("Tag", "r_day", big=True, **V("day")), C("Arbeits-\nwoche", "r_work", big=True, **V("work")), C("Woche", "r_week", big=True, **V("week")), C("Monat", "r_month", big=True, **V("month")), C("Planung", "r_plan", big=True, **V("plan")), C("3 Tage", "r_three", **V("three")), C("Liste", "r_list", **V("list")), C("Zeitskala", "r_scale", menu=scale)]),
                       ("Kalender verwalten", [C("Kalender\nhinzufügen", "r_calplus", menu=add, big=True), C("Google-\nKalender", "r_cloud", c.google, big=True), C("Exportieren", "r_export", c.export), C("Drucken", "r_print", c.print), C("Einstellungen", "r_settings", lambda: main.settings("Kalender"))])]),
            sync, ("Ansicht", [("Anzeigen", [C("Kalenderwochen", "r_week", **option(main, "week_numbers", True)), C("Geburtstage", "r_star", **option(main, "birthdays", True)), C("Glocke bei Erinnerung", "r_bell", **option(main, "show_bell", True))]), fenster, band]), hilfe]


def people_tabs(main):
    p, C = main.people, Cmd; sync, hilfe, band, fenster = common(main); has = lambda: bool(p.cur()[1]); con = lambda: p.cur()[0] == "c"
    return [("Start", [("Neu", [C("Neuer\nKontakt", "r_person", lambda: p.new(), big=True, key="Strg+N"), C("Neue\nListe", "r_people", lambda: p.new_list(), big=True)]),
                       ("Kommunizieren", [C("E-Mail", "r_mail", p.write, when=has, big=True), C("Besprechung", "r_meeting", p.meet, when=has, big=True)]), ("Verwalten", [C("Bearbeiten", "r_edit", p.edit, when=has, big=True), C("Löschen", "r_delete", p.delete, when=has, big=True), C("Favorit", "r_star", p.fav, check=lambda: bool(con() and p.cur()[1]["favorite"]), when=con)]),
                       ("Datei", [C("Importieren", "r_import", p.import_file, big=True), C("Exportieren", "r_export", p.export, big=True)]), ("Ansicht", [C("Sortieren\nnach", "r_sort", menu=choice(main, "contact_sort", [("name", "Anzeigename"), ("last", "Nachname"), ("org", "Firma")], "name"), big=True), C("Namens-\nfolge", "r_list", menu=choice(main, "name_order", [("first", "Vorname Nachname"), ("last", "Nachname, Vorname")], "first"), big=True)])]),
            sync, ("Ansicht", [fenster, band]), hilfe]


def task_tabs(main):
    t, C = main.tasks, Cmd; sync, hilfe, band, fenster = common(main); has = lambda: t.row() is not None
    return [("Start", [("Neu", [C("Neue\nAufgabe", "r_task", lambda: t.edit(), big=True, key="Strg+N"), C("Neue\nE-Mail", "r_new", main.compose, big=True)]), ("Verwalten", [C("Erledigt", "r_done", t.toggle_done, when=has, big=True), C("Bearbeiten", "r_edit", lambda: t.edit(t.row()), when=has, big=True), C("Löschen", "r_delete", lambda: t.remove(t.row()), when=has, big=True)]), ("Senden", [C("Per E-Mail\nsenden", "r_forward", lambda: t.mail(t.row()), when=has, big=True)]),
                       ("Ansicht", [C("Erledigte\nanzeigen", "r_view", lambda: t.dn.toggle(), check=t.dn.isChecked, big=True), C("KI-Assistent", "r_ai", lambda: main.settings("KI-Assistent")), C("Erinnerung und Farben", "r_settings", lambda: main.settings("Kontakte und Aufgaben"))])]), sync, ("Ansicht", [fenster, band]), hilfe]


def note_tabs(main):
    n, C = main.notes, Cmd; sync, hilfe, band, fenster = common(main); has = lambda: bool(n.id)
    return [("Start", [("Neu", [C("Neue\nNotiz", "r_note", n.new, big=True, key="Strg+N")]), ("Verwalten", [C("Löschen", "r_delete", n.delete, when=has, big=True), C("Per E-Mail\nsenden", "r_forward", lambda: main.compose(subject=n.e.toPlainText().split("\n")[0][:80], body_text=n.e.toPlainText()), when=has, big=True)])]), sync, ("Ansicht", [fenster, band]), hilfe]


def compose_tabs(w):
    C = Cmd; g = lambda a: dict(go=a.toggle, check=a.isChecked)

    def imp(v):
        return dict(go=lambda: w.set_importance(0 if w.importance == v else v), check=lambda: w.importance == v)
    pg = [("Verschlüsselung", [C("Signieren", "r_sign", big=True, **g(w.a_sign)), C("Ver-\nschlüsseln", "r_lock", big=True, **g(w.a_enc))])] if w.has_pgp else []; send = ("Senden", [C("Senden", "r_send", lambda: w.send(), big=True, key="Strg+Eingabe"), C("Später\nsenden", "r_later", w.send_later, big=True)])
    return [("Nachricht", [send, ("Zwischenablage", [C("Einfügen", "r_paste", w.body.paste, big=True, key="Strg+V"), C("Ausschneiden", "r_cut", w.body.cut, key="Strg+X"), C("Kopieren", "r_copy", w.body.copy, key="Strg+C"), C("Nur Text einfügen", "r_plain", w.paste_plain, key="Strg+Umschalt+V")]), ("Namen", [C("Adress-\nbuch", "r_book", lambda: X.AddressPicker(w).exec(), big=True, key="Strg+Umschalt+B")]),
                           ("Einschließen", [C("Datei\nanfügen", "r_attach", w.pick_files, big=True, key="Strg+Umschalt+A"), C("Signatur", "r_sign", menu=w.fill_signatures, big=True), C("Bild", "r_image", lambda: I.pick_images(w)), C("Tabelle", "r_table", menu=lambda m: I.fill_table(w, m)), C("Link", "r_link", w.link, key="Strg+K")]), ("Markierungen", [C("Wichtigkeit: hoch", "r_high", **imp(1)), C("Wichtigkeit: niedrig", "r_low", **imp(-1))]), ("Dokumentprüfung", [C("Recht-\nschreibung", "r_spell", lambda: w.check_spelling(), big=True, key="F7")])]),
            ("Einfügen", [("Einschließen", [C("Datei\nanfügen", "r_attach", w.pick_files, big=True), C("Signatur", "r_sign", menu=w.fill_signatures, big=True)]), ("Tabellen", [C("Tabelle", "r_table", menu=lambda m: I.fill_table(w, m), big=True)]), ("Illustrationen", [C("Bilder", "r_image", lambda: I.pick_images(w), big=True)]), ("Links", [C("Link", "r_link", w.link, big=True)]), ("Text", [C("Vorlage", "r_template", menu=w.fill_templates, big=True)])]),
            ("Optionen", [("Felder anzeigen", [C("Bcc", "r_bcc", w.show_bcc, big=True)]), ("Format", [C("Nur Text", "r_plain", big=True, **g(w.a_plain))])] + pg + [("Verlauf", [C("Lese-\nbestätigung", "r_receipt", big=True, **g(w.a_receipt)), C("Übermittlungs-\nbestätigung", "r_done", lambda: w.opts.pop("dsn", None) or w.opts.update(dsn=True), check=lambda: bool(w.opts.get("dsn")), big=True)]), ("Weitere Optionen", [C("Nachrichten-\noptionen", "r_options", lambda: X.MessageOptions(w).exec(), big=True), C("Entwurf speichern", "r_save", lambda: w.save_draft(True), key="Strg+S"), C("Als Vorlage speichern", "r_template", w.save_template)])])]


MODULES = [("mail", "E-Mail", mail_tabs), ("calendar", "Kalender", calendar_tabs), ("people", "Kontakte", people_tabs), ("tasks", "Aufgaben", task_tabs), ("notes", "Notizen", note_tabs)]


def file_menu(main):
    def fill(m):
        for x in (("Einstellungen …", main.settings), ("Konto hinzufügen …", main.add_account), ("Freigegebenes Postfach öffnen …", main.add_shared), None, ("Nachrichten importieren …", main.import_mail), ("Outlook-Datei importieren …", main.import_pst), ("Kalenderdatei importieren …", main.cal.import_file), ("Kontakte importieren …", main.people.import_file), None, ("Sicherung erstellen …", main.backup), ("Sicherung zurückspielen …", main.restore), ("Postfach aufräumen …", lambda: X.SizeDialog(main).exec()), ("Automatische Antworten …", lambda: main.settings("Abwesenheit")), None, ("Nachricht speichern unter …", lambda: main.mail.ids() and main.mail.export()), ("Drucken …", lambda: main.cal.print() if main.stack.currentIndex() == 1 else main.mail.current_id() and main.mail.print()), None, ("Beenden", main.quit)):
            m.addAction(x[0], lambda f=x[1]: f()) if x else m.addSeparator()
    return fill


def paper(main, title, name, width=820):
    """Mitgelieferten Text in einem Fenster zeigen"""
    here = os.path.dirname(os.path.abspath(__file__)); f = next((p for p in (os.path.join(here, name), os.path.join(here, "..", name), "/usr/share/doc/zugpost/" + name) if os.path.exists(p)), None); d = QDialog(main); d.setAttribute(Qt.WA_DeleteOnClose); d.setWindowTitle(title); d.resize(width, 700); v = QVBoxLayout(d); v.setContentsMargins(0, 0, 0, 0); b = QTextBrowser(); b.setFrameShape(b.Shape.NoFrame); b.setOpenExternalLinks(True); b.document().setDocumentMargin(24); b.setMarkdown(open(f, encoding="utf-8").read() if f else "Der Text wurde nicht gefunden."); v.addWidget(b); d.show(); return d


def manual(main):
    return paper(main, "Anleitung", "LIESMICH.md")


def about(main):
    tell(main, "Über Zugpost", f"{APP} {VERSION}\nE-Mail, Kalender, Kontakte, Aufgaben und Notizen\n\nDaten: {main.store.dir}\nLizenz: GPL-3.0-or-later")
