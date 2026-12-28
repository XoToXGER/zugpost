import json, os, re, uuid
from datetime import date, datetime, timedelta, timezone
from PySide6.QtCore import QDate, QPoint, QRect, QRectF, Qt, QTime, QUrl
from PySide6.QtGui import QAction, QColor, QDesktopServices, QFont, QFontMetrics, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCalendarWidget, QCheckBox, QColorDialog, QComboBox, QDateEdit, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QInputDialog, QLineEdit,
                               QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QScrollArea, QSpinBox, QStackedWidget, QTableWidget, QTableWidgetItem, QTimeEdit, QToolBar, QToolButton, QVBoxLayout, QWidget)
from . import bezug, extras, gcal, ical, mailutil as mu, ui_extra as X
from .ui_common import *

WD = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]


def shift_rule(rule, days):
    """Wochentage einer Serie um ganze Tage mitverschieben. None, wenn das nicht eindeutig geht."""
    if not days or "BY" not in rule:
        return rule
    m = re.search(r"BYDAY=([A-Z,]+)(?=;|$)", rule)
    if "FREQ=WEEKLY" not in rule or not m or re.search(r"BY(?!DAY)", rule):
        return None
    ds = {WD[(WD.index(d) + days) % 7] for d in m[1].split(",")}
    return rule.replace(m[0], "BYDAY=" + ",".join(d for d in WD if d in ds))


VIEWS = [("day", "Tag"), ("three", "3 Tage"), ("work", "Arbeitswoche"), ("week", "Woche"), ("plan", "Planung"), ("month", "Monat"), ("list", "Liste")]
STATUS = [("busy", "Gebucht"), ("tentative", "Mit Vorbehalt"), ("free", "Frei"), ("away", "Abwesend"), ("elsewhere", "Anderer Arbeitsort")]
REMIND = [(-1, "Keine"), (0, "Zum Beginn"), (5, "5 Minuten vorher"), (10, "10 Minuten vorher"), (15, "15 Minuten vorher"), (30, "30 Minuten vorher"), (60, "1 Stunde vorher"), (1440, "1 Tag vorher"), (10080, "1 Woche vorher")]


class Occ:
    __slots__ = ("e", "a", "b", "key", "color", "allday")

    def __init__(self, e, a, b, key, color):
        self.e, self.a, self.b, self.key, self.color, self.allday = e, a, b, key, color, bool(e["allday"]) or (b - a) >= timedelta(days=1)


def block(q, r, o, font, small=False):
    c = QColor(o.color); dark = is_dark(); st = o.e["status"]; bg = QColor(c); bg.setAlpha(80 if dark else 48)
    q.setPen(Qt.NoPen); q.setBrush(bg); q.drawRoundedRect(QRectF(r), 3, 3); q.fillRect(QRectF(r.left(), r.top() + 1, 3, r.height() - 2), c)
    if st in ("tentative", "free"):
        q.setPen(QPen(c, 1, Qt.DashLine)); q.setBrush(Qt.NoBrush); q.drawRoundedRect(QRectF(r).adjusted(.5, .5, -.5, -.5), 3, 3)
    q.setPen(QApplication.palette().text().color()); f = QFont(font); f.setPointSizeF(max(7, f.pointSizeF() * .9)); f.setStrikeOut("partstat" in o.e.keys() and o.e["partstat"] == "DECLINED"); q.setFont(f); fm = QFontMetrics(f); t = (o.e["summary"] or "(ohne Titel)"); w = r.width() - 9
    if block.bell and (o.e["reminder"] if "reminder" in o.e.keys() and o.e["reminder"] is not None else -1) >= 0 and w > 60:
        q.drawPixmap(QRect(r.right() - 15, r.top() + 3, 12, 12), icon("bell").pixmap(24, 24)); w -= 15
    if small or r.height() < 2 * fm.height():
        q.drawText(QRect(r.left() + 7, r.top(), w, r.height()), Qt.AlignVCenter, fm.elidedText((f"{o.a:%H:%M} " if not o.allday else "") + t, Qt.ElideRight, w))
    else:
        q.drawText(QRect(r.left() + 7, r.top() + 2, w, r.height() - 3), Qt.TextWordWrap, f"{t}\n{o.a:%H:%M}–{o.b:%H:%M}" + (f"\n{o.e['location']}" if o.e["location"] else ""))


block.bell = True


class Head(QWidget):
    """Tagesüberschriften und ganztägige Termine."""
    def __init__(self, p):
        super().__init__(); self.p, self.hit = p, []

    def layout_rows(self):
        days = self.p.days; rows, out = [], []
        for o in sorted((o for o in self.p.occ if o.allday), key=lambda o: (o.a, -(o.b - o.a).days)):
            i = max(0, (o.a.date() - days[0]).days); last = (o.b - timedelta(seconds=1)).date(); j = min(len(days) - 1, (last - days[0]).days)
            if j < 0 or i >= len(days):
                continue
            r = next((k for k, e in enumerate(rows) if e < i), None)
            if r is None:
                r = len(rows); rows.append(0)
            rows[r] = j; out.append((o, i, j, r))
        self.setFixedHeight(48 + 21 * min(len(rows), 8) + 4); return out

    def paintEvent(self, _):
        q = QPainter(self); q.setRenderHint(QPainter.Antialiasing); pal = self.palette(); q.fillRect(self.rect(), pal.base()); G = 54; n = len(self.p.days); w = (self.width() - G - self.p.sbw()) / n; self.hit = []; today = date.today()
        f = QFont(self.font()); f.setPointSizeF(f.pointSizeF() * 1.35); q.setPen(pal.placeholderText().color()); q.drawText(QRect(0, 8, G - 8, 34), Qt.AlignRight | Qt.AlignVCenter, f"KW {self.p.days[0].isocalendar()[1]}" if self.p.s.get("week_numbers", True) else "")
        for i, d in enumerate(self.p.days):
            x = int(G + i * w); q.setFont(self.font()); q.setPen(pal.placeholderText().color()); q.drawText(QRect(x + 8, 5, int(w) - 8, 16), Qt.AlignVCenter, DAYS[d.weekday()] if w > 110 else DAYS[d.weekday()][:2]); q.setFont(f); q.setPen(pal.link().color() if d == today else pal.text().color()); fb = QFont(f); fb.setBold(d == today); q.setFont(fb); q.drawText(QRect(x + 8, 20, int(w) - 8, 24), Qt.AlignVCenter, str(d.day))
        q.setFont(self.font())
        for o, i, j, r in self.layout_rows():
            rc = QRect(int(G + i * w) + 2, 46 + r * 21, int((j - i + 1) * w) - 5, 19); block(q, rc, o, self.font(), True); self.hit.append((rc, o))
        q.setPen(pal.mid().color()); q.drawLine(0, self.height() - 1, self.width(), self.height() - 1)

    def mouseDoubleClickEvent(self, e):
        for r, o in self.hit:
            if r.contains(e.position().toPoint()):
                self.p.edit(o); return
        n = len(self.p.days); i = int((e.position().x() - 54) / max(1, (self.width() - 54 - self.p.sbw()) / n))
        if 0 <= i < n:
            self.p.new_event(datetime.combine(self.p.days[i], datetime.min.time()), None, True)

    def contextMenuEvent(self, e):
        for r, o in self.hit:
            if r.contains(e.pos()):
                self.p.menu(o, e.globalPos())


class Grid(QWidget):
    G = 54

    def __init__(self, p):
        super().__init__(); self.p, self.hit, self.drag = p, [], None; self.setMouseTracking(True); self.setMinimumHeight(24 * p.hour)

    def cw(self):
        return (self.width() - self.G) / len(self.p.days)

    def at(self, pt, snap=15):
        i = min(len(self.p.days) - 1, max(0, int((pt.x() - self.G) / self.cw()))); m = min(1440 - snap, max(0, int(pt.y() / self.p.hour * 60) // snap * snap)); return datetime.combine(self.p.days[i], datetime.min.time()) + timedelta(minutes=m)

    def columns(self, day):
        lo = datetime.combine(day, datetime.min.time()); hi = lo + timedelta(days=1); ev = sorted((o for o in self.p.occ if not o.allday and o.a < hi and (o.b > lo or o.a >= lo)), key=lambda o: (o.a, o.a - o.b)); out, group, end = [], [], None

        def flush():
            n = max((c for _, c in group), default=0) + 1; out.extend((o, c, n) for o, c in group)
        ends = []
        for o in ev:
            b = max(o.b, o.a + timedelta(minutes=20))
            if end is not None and o.a >= end:
                flush(); group, ends, end = [], [], None
            c = next((k for k, e in enumerate(ends) if e <= o.a), None)
            if c is None:
                c = len(ends); ends.append(b)
            ends[c] = b; group.append((o, c)); end = max(end or b, b)
        flush(); return out

    def paintEvent(self, _):
        q = QPainter(self); q.setRenderHint(QPainter.Antialiasing); pal = self.palette(); q.fillRect(self.rect(), pal.base()); H, w = self.p.hour, self.cw(); self.hit = []; ws, we, wd = self.p.s.get("work_start", 8), self.p.s.get("work_end", 17), self.p.s.get("work_days", [0, 1, 2, 3, 4])
        for i, d in enumerate(self.p.days):
            x = self.G + i * w
            if d.weekday() in wd:
                q.fillRect(QRectF(x, 0, w, ws * H), pal.alternateBase()); q.fillRect(QRectF(x, we * H, w, (24 - we) * H), pal.alternateBase())
            else:
                q.fillRect(QRectF(x, 0, w, 24 * H), pal.alternateBase())
        line = QColor(pal.mid().color()); half = QColor(line); half.setAlpha(90); zs = [(z, self.p.s.get(k + "_label", "")[:4]) for k in ("second_tz", "third_tz") if (z := self.p.s.get(k, ""))]
        for h in range(24):
            q.setPen(line); q.drawLine(self.G, h * H, self.width(), h * H); q.setPen(half); q.drawLine(self.G, h * H + H // 2, self.width(), h * H + H // 2)
            if h:
                q.setPen(pal.placeholderText().color()); q.drawText(QRect(0, h * H - 9, self.G - 8, 18), Qt.AlignRight | Qt.AlignVCenter, f"{h:02d}:00")
                for n, (tz2, lb) in enumerate(zs):
                    f = QFont(self.font()); o = QFont(f); f.setPointSizeF(f.pointSizeF() * .75); q.setFont(f); t = datetime.combine(self.p.days[0], datetime.min.time().replace(hour=h)).astimezone(ical.zone(tz2)); q.drawText(QRect(0, h * H + 6 + n * 12, self.G - 6, 14), Qt.AlignRight, f"{lb} {t:%H:%M}".strip()); q.setFont(o)
        for i, d in enumerate(self.p.days):
            x = self.G + i * w; q.setPen(line); q.drawLine(int(x), 0, int(x), 24 * H); lo = datetime.combine(d, datetime.min.time())
            for o, c, n in self.columns(d):
                a = max(0, (o.a - lo).total_seconds() / 3600); b = min(24, (o.b - lo).total_seconds() / 3600); cw = (w - 8) / n; r = QRect(int(x + 2 + c * cw), int(a * H) + 1, int(cw) - 2, max(int((b - a) * H) - 2, 18)); block(q, r, o, self.font()); self.hit.append((r, o))
            if d == date.today():
                n = datetime.now(); y = (n.hour + n.minute / 60) * H; q.setPen(QPen(QColor("#c9502e"), 2)); q.drawLine(int(x), int(y), int(x + w), int(y))
        if self.drag and self.drag.get("moved"):
            a, b = self.span(); i = (a.date() - self.p.days[0]).days; y0 = (a.hour + a.minute / 60) * H; h = (b - a).total_seconds() / 3600 * H; c = pal.highlight().color(); c.setAlpha(90); q.setPen(pal.highlight().color()); q.setBrush(c); r = QRectF(self.G + i * w + 2, y0, w - 8, h); q.drawRoundedRect(r, 3, 3); q.setPen(pal.text().color()); q.drawText(r.adjusted(7, 2, 0, 0), f"{a:%H:%M}–{b:%H:%M}")

    def span(self):
        d = self.drag
        if d["o"] is None:
            a, b = sorted((d["from"], d["to"])); return a, b + timedelta(minutes=15)
        if d["size"]:
            return d["o"].a, max(d["o"].a + timedelta(minutes=15), d["to"] + timedelta(minutes=15))
        a = d["o"].a + (d["to"] - d["from"]); return a, a + (d["o"].b - d["o"].a)

    def find(self, pt):
        return next(((r, o) for r, o in reversed(self.hit) if r.contains(pt)), (None, None))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            pt = e.position().toPoint(); r, o = self.find(pt); ro = o and self.p.readonly(o)
            if not ro:
                self.drag = dict(o=o, size=bool(o and pt.y() > r.bottom() - 6), to=self.at(pt), **{"from": self.at(pt)}, start=pt, moved=False)

    def mouseMoveEvent(self, e):
        pt = e.position().toPoint()
        if self.drag:
            self.drag["to"] = self.at(pt)
            if (pt - self.drag["start"]).manhattanLength() > 6:
                self.drag["moved"] = True
            self.update()
        else:
            r, o = self.find(pt); self.setCursor(Qt.SizeVerCursor if o and pt.y() > r.bottom() - 6 else Qt.ArrowCursor); self.setToolTip(plain_tip(self.p.tip(o)) if o else "")

    def mouseReleaseEvent(self, e):
        d = self.drag
        if d and d["moved"]:
            a, b = self.span(); self.drag = None; self.update(); self.p.reschedule(d["o"], a, b) if d["o"] else self.p.new_event(a, b)
        self.drag = None

    def mouseDoubleClickEvent(self, e):
        self.drag = None; _, o = self.find(e.position().toPoint())
        if o:
            self.p.edit(o)
        else:
            a = self.at(e.position(), 30); self.p.new_event(a)

    def contextMenuEvent(self, e):
        _, o = self.find(e.pos())
        if o:
            self.p.menu(o, e.globalPos())


class Month(QWidget):
    def __init__(self, p):
        super().__init__(); self.p, self.hit, self.more = p, [], []

    def paintEvent(self, _):
        q = QPainter(self); q.setRenderHint(QPainter.Antialiasing); pal = self.palette(); q.fillRect(self.rect(), pal.base()); ds = self.p.days; W = 34; T = 26; n = len(ds) // 7; w = (self.width() - W) / 7; h = (self.height() - T) / n; self.hit, self.more = [], []; fm = self.fontMetrics(); L = fm.height() + 4
        for i in range(7):
            q.setPen(pal.placeholderText().color()); q.drawText(QRectF(W + i * w + 8, 0, w, T), Qt.AlignVCenter, DAYS[ds[i].weekday()])
        for k, d in enumerate(ds):
            x, y = W + k % 7 * w, T + k // 7 * h; other = d.month != self.p.anchor.month
            if d.weekday() > 4 or other:
                q.fillRect(QRectF(x, y, w, h), pal.alternateBase())
            q.setPen(pal.mid().color()); q.setBrush(Qt.NoBrush); q.drawRect(QRectF(x, y, w, h))
            if k % 7 == 0 and self.p.s.get("week_numbers", True):
                q.setPen(pal.placeholderText().color()); q.drawText(QRectF(0, y, W - 4, L), Qt.AlignRight | Qt.AlignVCenter, str(d.isocalendar()[1]))
            q.setPen(pal.placeholderText().color() if other else pal.text().color())
            if d == date.today():
                q.setPen(Qt.NoPen); q.setBrush(pal.highlight()); q.drawEllipse(QRectF(x + 4, y + 2, L, L)); q.setPen(QColor("white"))
                q.drawText(QRectF(x + 4, y + 2, L, L), Qt.AlignCenter, str(d.day))
            else:
                q.drawText(QRectF(x + 8, y + 2, w, L), Qt.AlignVCenter, str(d.day))
            lo = datetime.combine(d, datetime.min.time()); hi = lo + timedelta(days=1); ev = sorted((o for o in self.p.occ if o.a < hi and (o.b > lo or o.a >= lo)), key=lambda o: (not o.allday, o.a)); room = max(0, int((h - L - 6) // L))
            for j, o in enumerate(ev[:room if len(ev) <= room else max(0, room - 1)]):
                r = QRect(int(x) + 3, int(y + L + 4 + j * L), int(w) - 6, L - 2); block(q, r, o, self.font(), True); self.hit.append((r, o))
            if len(ev) > room:
                j = max(0, room - 1); r = QRect(int(x) + 8, int(y + L + 4 + j * L), int(w) - 8, L - 2); q.setPen(pal.link().color()); q.drawText(r, Qt.AlignVCenter, f"+ {len(ev) - j} weitere"); self.more.append((r, d))

    def day_at(self, pt):
        n = len(self.p.days) // 7; k = int((pt.x() - 34) / ((self.width() - 34) / 7)) + 7 * int((pt.y() - 26) / ((self.height() - 26) / n)); return self.p.days[k] if 0 <= k < len(self.p.days) and pt.x() > 34 else None

    def mousePressEvent(self, e):
        for r, d in self.more:
            if r.contains(e.position().toPoint()):
                self.p.anchor = d; self.p.set_view("day"); return

    def mouseDoubleClickEvent(self, e):
        for r, o in self.hit:
            if r.contains(e.position().toPoint()):
                self.p.edit(o); return
        d = self.day_at(e.position())
        if d:
            a = datetime.combine(d, datetime.min.time().replace(hour=9)); self.p.new_event(a)

    def contextMenuEvent(self, e):
        for r, o in self.hit:
            if r.contains(e.pos()):
                self.p.menu(o, e.globalPos())


class EventDialog(QDialog):
    REP = [("", "Nie"), ("FREQ=DAILY", "Täglich"), ("FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR", "Jeden Werktag"), ("FREQ=WEEKLY", "Wöchentlich"), ("FREQ=WEEKLY;INTERVAL=2", "Alle 2 Wochen"), ("FREQ=MONTHLY", "Monatlich"), ("FREQ=YEARLY", "Jährlich")]

    def __init__(self, page, e):
        super().__init__(page.window()); self.p, self.s, self.e = page, page.s, e; self.orig = page.local_times(e); self.setWindowTitle("Termin bearbeiten" if e.get("id") else "Neuer Termin"); self.resize(560, 640); v = QVBoxLayout(self); f = QFormLayout(); v.addLayout(f)
        self.title = QLineEdit(e["summary"]); self.loc = QLineEdit(e["location"]); f.addRow("Titel", self.title); lr = QHBoxLayout(); lr.addWidget(self.loc, 1); lr.addWidget(button("link", "Link für eine Online-Besprechung einfügen", self.online)); mt = ical.meeting(e); mt and lr.addWidget(X.push("Beitreten", lambda: QDesktopServices.openUrl(QUrl(mt[1])))); f.addRow("Ort", lr); self.allday = QCheckBox("Ganztägig"); self.allday.setChecked(bool(e["allday"])); a, b = self.p.local_times(e)
        self.d1, self.t1, self.d2, self.t2 = QDateEdit(QDate(a.date())), QTimeEdit(QTime(a.time())), QDateEdit(QDate((b - timedelta(days=1) if e["allday"] and b > a else b).date())), QTimeEdit(QTime(b.time()))
        for d in (self.d1, self.d2):
            d.setCalendarPopup(True); d.setDisplayFormat("ddd dd.MM.yyyy")
        for t in (self.t1, self.t2):
            t.setDisplayFormat("HH:mm")
        self.len = b - a; r1, r2 = QHBoxLayout(), QHBoxLayout(); [r1.addWidget(x) for x in (self.d1, self.t1)]; [r2.addWidget(x) for x in (self.d2, self.t2)]; r1.addWidget(self.allday); r1.addStretch(); r2.addStretch(); f.addRow("Beginn", r1); f.addRow("Ende", r2)
        self.d1.dateChanged.connect(self.follow); self.t1.timeChanged.connect(self.follow); self.t2.timeChanged.connect(self.measure); self.d2.dateChanged.connect(self.measure); self.allday.toggled.connect(lambda x: (self.t1.setVisible(not x), self.t2.setVisible(not x))); self.t1.setVisible(not e["allday"]); self.t2.setVisible(not e["allday"])
        base = re.sub(r";?(UNTIL|COUNT)=[^;]*", "", e["rrule"]); self.rep = QComboBox(); [self.rep.addItem(t, k) for k, t in self.REP]
        if base and base not in [k for k, _ in self.REP]:
            self.rep.addItem("Eigene Regel (" + base + ")", base)
        self.rep.addItem("Eigene Regel eingeben …", "?"); pick(self.rep, base); self.rep.activated.connect(self.custom); self.until = combo([("", "ohne Ende"), ("u", "bis"), ("c", "Anzahl")], "u" if "UNTIL" in e["rrule"] else "c" if "COUNT" in e["rrule"] else ""); self.ud = QDateEdit(QDate(a.date()).addMonths(3)); self.ud.setCalendarPopup(True); self.uc = QSpinBox(minimum=1, maximum=999, value=10)
        if m := re.search(r"UNTIL=(\d{8})", e["rrule"]):
            self.ud.setDate(QDate.fromString(m[1], "yyyyMMdd"))
        if m := re.search(r"COUNT=(\d+)", e["rrule"]):
            self.uc.setValue(int(m[1]))
        rr = QHBoxLayout(); [rr.addWidget(x) for x in (self.rep, self.until, self.ud, self.uc)]; rr.addStretch(); f.addRow("Wiederholen", rr); self.rep.currentIndexChanged.connect(self.show_until); self.until.currentIndexChanged.connect(self.show_until); self.show_until()
        self.cal = combo([(c["id"], c["name"] + (f"  ({c['gacc']})" if c["gacc"] else "")) for c in page.writable()], e["calendar_id"]); f.addRow("Kalender", self.cal); self.cal.setEnabled(not e.get("id") or not (e["rrule"] or e["recurrence_id"] or gcal._j(e["attendees"]))); self.rem = combo(REMIND + ([(e["reminder"], f"{e['reminder']} Minuten vorher")] if e["reminder"] not in [k for k, _ in REMIND] else []), e["reminder"]); f.addRow("Erinnerung", self.rem)
        self.st = combo(STATUS, e["status"]); f.addRow("Anzeigen als", self.st); self.cat = combo([("", "Keine")] + [(c["name"], c["name"]) for c in self.s.all("SELECT name FROM categories")], e["category"]); f.addRow("Kategorie", self.cat); self.priv = QCheckBox("Privat"); self.priv.setChecked(bool(e["private"])); f.addRow("", self.priv)
        from .ui_compose import AddressEdit
        from PySide6.QtCore import QStringListModel
        self.at = json.loads(e["attendees"]) if isinstance(e["attendees"], str) else e["attendees"]; self.who = AddressEdit(QStringListModel(page.main.address_book(), self)); self.who.setText(", ".join(mu.formataddr_u((a.get("name", ""), a["email"])) for a in self.at)); self.who.setPlaceholderText("Adressen eintragen, um einzuladen"); f.addRow("Teilnehmer", self.who)
        P = {"ACCEPTED": "zugesagt", "DECLINED": "abgelehnt", "TENTATIVE": "mit Vorbehalt"}
        if self.at:
            f.addRow("Antworten", label("\n".join(f"{a.get('name') or a['email']}: {P.get(a.get('partstat'), 'offen')}" for a in self.at[:12]), "dim"))
        self.link = X.mail_line(self, page.main, e if e.get("mail") else None); self.link and f.addRow("Mail", self.link)
        self.desc = QPlainTextEdit(e["description"]); v.addWidget(self.desc, 1); self.desc.setPlaceholderText("Beschreibung"); bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel); bb.button(QDialogButtonBox.Save).setText("Speichern"); bb.button(QDialogButtonBox.Cancel).setText("Abbrechen"); bb.accepted.connect(self.ok); bb.rejected.connect(self.reject); v.addWidget(bb); self.title.setFocus()

    def online(self):
        """Nur ein Link mit zufälligem Raumnamen; es wird nichts angelegt."""
        u = self.s.get("meet_base", "https://meet.jit.si/").rstrip("/") + "/" + uuid.uuid4().hex[:20]; self.loc.setText(u) if not self.loc.text().strip() else self.desc.appendPlainText(("\n" if self.desc.toPlainText() else "") + "Online-Besprechung: " + u)

    def times(self):
        z = datetime.min.time(); a = datetime.combine(self.d1.date().toPython(), z if self.allday.isChecked() else self.t1.time().toPython()); b = datetime.combine(self.d2.date().toPython(), z if self.allday.isChecked() else self.t2.time().toPython())
        return a, b + timedelta(days=1) if self.allday.isChecked() else b

    def follow(self):
        a = datetime.combine(self.d1.date().toPython(), self.t1.time().toPython()); b = a + max(self.len, timedelta(0)); [x.blockSignals(True) for x in (self.d2, self.t2)]
        self.d2.setDate(QDate((b - timedelta(days=1) if self.allday.isChecked() and self.len >= timedelta(days=1) else b).date())); self.t2.setTime(QTime(b.time())); [x.blockSignals(False) for x in (self.d2, self.t2)]

    def measure(self):
        a, b = self.times(); self.len = b - a

    def custom(self):
        if self.rep.currentData() == "?":
            t, ok = QInputDialog.getText(self, "Eigene Regel", "RRULE, z. B. FREQ=MONTHLY;BYDAY=2TU für jeden 2. Dienstag:", text="FREQ=MONTHLY;BYDAY=2TU")
            try:
                assert ok; from dateutil.rrule import rrulestr; rrulestr(t, dtstart=datetime(2026, 1, 1)); t = re.sub(r";?(UNTIL|COUNT)=[^;]*", "", t.strip().upper()); self.rep.addItem(t, t); self.rep.setCurrentIndex(self.rep.count() - 1)
            except Exception:
                self.rep.setCurrentIndex(0)
                if ok:
                    tell(self, "Eigene Regel", "Diese Regel ist nicht gültig.", True)

    def show_until(self, *_):
        r = bool(self.rep.currentData()); self.until.setVisible(r); self.ud.setVisible(r and self.until.currentData() == "u"); self.uc.setVisible(r and self.until.currentData() == "c")

    def ok(self):
        a, b = self.times()
        if b < a:
            tell(self, "Zeitraum", "Das Ende liegt vor dem Beginn."); return
        if self.cal.currentData() is None:
            tell(self, "Kalender", "Es gibt keinen Kalender, in den du schreiben kannst."); return
        bad = [x for x in re.split(r'[,;](?=(?:[^"]*"[^"]*")*[^"]*$)', self.who.text()) if x.strip() and not any(mu.valid_address(y[1]) for y in mu.split_addresses(x))]
        if bad:
            tell(self, "Teilnehmer", "Keine gültige Adresse: " + ", ".join(x.strip() for x in bad)); return
        r = self.rep.currentData() or ""; tz = "" if self.allday.isChecked() else ical.local_tz_name()
        if r and self.until.currentData() == "c":
            r += f";COUNT={self.uc.value()}"
        elif r and self.until.currentData() == "u":
            u = self.ud.date().toPython(); r += ";UNTIL=" + (u.strftime("%Y%m%d") if self.allday.isChecked() else datetime.combine(u, datetime.max.time()).replace(microsecond=0, tzinfo=ical.zone(tz)).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
        old = {x["email"].lower(): x for x in self.at}; f = (lambda d: d.date().isoformat()) if self.allday.isChecked() else (lambda d: d.isoformat()); st, en = f(a), f(b); o = self.e; same = (a, b) == self.orig and self.allday.isChecked() == bool(o["allday"])
        if same:  # unveränderte Zeiten behalten ihre ursprüngliche Zeitzone
            st, en, tz = o["start"], o["end"], o["tz"]
        core = lambda x: {p for p in x.split(";") if p and not p.startswith("UNTIL")} | {p[:14] for p in x.split(";") if p.startswith("UNTIL")}
        if core(r) == core(o["rrule"]):
            r = o["rrule"]
        if r and not same and r == o["rrule"]:
            n = shift_rule(r, (a.date() - self.orig[0].date()).days)
            if n is None:
                tell(self, "Serie", "Bei dieser Wiederholungsregel lässt sich der Tag nicht automatisch mitverschieben. Bitte die Regel unter „Wiederholen“ neu wählen."); return
            r = n
        if not self.p.outlook_ok(self.cal.currentData(), mu.split_addresses(self.who.text()) or self.at, self.p.guest(o), "Beim Speichern informiert", "Speichern"):
            return
        self.e.update(summary=self.title.text().strip() or "(ohne Titel)", location=self.loc.text().strip(), start=st, end=en, allday=int(self.allday.isChecked()), tz=tz, rrule=r, calendar_id=self.cal.currentData(), reminder=self.rem.currentData(), status=self.st.currentData(), category=self.cat.currentData(), private=int(self.priv.isChecked()),
                      attendees=[{**old.get(m.lower(), {"partstat": "NEEDS-ACTION"}), "email": m, "name": n or old.get(m.lower(), {}).get("name", "")} for n, m in mu.split_addresses(self.who.text())], description=self.desc.toPlainText()); self.accept()


FIELDS = ("calendar_id", "uid", "summary", "location", "description", "start", "end", "allday", "tz", "rrule", "exdates", "recurrence_id", "reminder", "status", "private", "category", "organizer", "attendees", "sequence", "partstat", "reminded") + bezug.KEYS


class CalendarPage(QWidget):
    def __init__(self, main):
        super().__init__(); self.main, self.s, self.anchor, self.hour, self.occ, self.days = main, main.store, date.today(), main.store.get("hour_px", 48), [], [date.today()]; v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(0); self.tb = tb = QToolBar(); v.addWidget(tb)
        n = QToolButton(); n.setObjectName("primary"); n.setText("Neuer Termin"); n.setIcon(icon("plus", "#ffffff")); n.setToolButtonStyle(Qt.ToolButtonTextBesideIcon); n.clicked.connect(lambda: self.new_event()); tb.addWidget(n); tb.addSeparator(); t = QToolButton(); t.setText("Heute"); t.clicked.connect(lambda: self.goto(date.today())); tb.addWidget(t); tb.addWidget(button("left", "Zurück", lambda: self.step(-1))); tb.addWidget(button("right", "Weiter", lambda: self.step(1)))
        self.title = label("", "h1"); self.title.setContentsMargins(10, 0, 0, 0); tb.addWidget(self.title); sp = QWidget(); sp.setSizePolicy(sp.sizePolicy().Policy.Expanding, sp.sizePolicy().Policy.Preferred); tb.addWidget(sp); self.q = QLineEdit(placeholderText="Termine suchen"); self.q.setClearButtonEnabled(True); self.q.setMaximumWidth(200); self.q.textChanged.connect(self.search); tb.addWidget(self.q)
        self.vc = combo(VIEWS, self.s.get("cal_view", "work")); self.vc.activated.connect(lambda: self.set_view(self.vc.currentData())); tb.addWidget(self.vc); mo = button("more", "Kalender-Optionen"); mo.setPopupMode(QToolButton.InstantPopup); m = QMenu(mo); mo.setMenu(m); tb.addWidget(mo)
        m.addAction("Neue Besprechung über Kontaktliste …", self.group_meeting); m.addSeparator(); m.addAction("Neuer Kalender …", self.new_calendar); m.addAction("Google-Kalender verbinden …", self.google); more = []; ne = m.addAction("Internetkalender abonnieren …", self.subscribe); m.addAction("Kalenderdatei importieren …", self.import_file); m.addAction("Exportieren …", self.export); m.addAction("Drucken …", self.print); z = m.addMenu("Zeitskala")

        def fill():  # was Module beisteuern, je nachdem, welche gerade an sind
            [m.removeAction(a) for a in more]; more.clear()
            for t, f in main.engine.mods.join("cal_sources", main):
                a = QAction(t, m); a.triggered.connect(lambda _=0, f=f: f()); m.insertAction(ne, a); more.append(a)
        m.aboutToShow.connect(fill)
        for px, tx in ((36, "Kompakt"), (48, "Normal"), (72, "Groß"), (110, "Sehr groß")):
            z.addAction(tx, lambda px=px: self.scale(px))
        h = QHBoxLayout(); h.setSpacing(0); v.addLayout(h, 1); side = QWidget(); side.setFixedWidth(300); sv = QVBoxLayout(side); sv.setContentsMargins(6, 6, 6, 6); self.mini = QCalendarWidget(); self.mini.setVerticalHeaderFormat(QCalendarWidget.ISOWeekNumbers); self.mini.setFirstDayOfWeek(Qt.DayOfWeek(self.s.get("first_day", 0) + 1)); mf = self.mini.font(); mf.setPointSizeF(mf.pointSizeF() * .88); self.mini.setFont(mf); self.mini.setMaximumHeight(210); self.mini.clicked.connect(lambda d: self.goto(d.toPython())); sv.addWidget(self.mini)
        self.cl = QListWidget(); self.cl.itemChanged.connect(self.toggled); self.cl.setContextMenuPolicy(Qt.CustomContextMenu); self.cl.customContextMenuRequested.connect(self.cal_menu); self.cl.setAutoFillBackground(False); self.cl.viewport().setAutoFillBackground(False); self.cl.setSpacing(2); sv.addWidget(self.cl, 1); self.state = QToolButton(); self.state.setToolButtonStyle(Qt.ToolButtonTextBesideIcon); self.state.clicked.connect(lambda: self.state_clicked()); sv.addWidget(self.state); self.show_state(); h.addWidget(side); self.stack = QStackedWidget(); h.addWidget(self.stack, 1)
        g = QWidget(); gv = QVBoxLayout(g); gv.setContentsMargins(0, 0, 0, 0); gv.setSpacing(0); self.head = Head(self); gv.addWidget(self.head); self.grid = Grid(self); self.sc = QScrollArea(); self.sc.setWidgetResizable(True); self.sc.setFrameShape(QScrollArea.NoFrame); self.sc.setWidget(self.grid); self.sc.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn); gv.addWidget(self.sc, 1); self.stack.addWidget(g); self.month = Month(self); self.stack.addWidget(self.month); self.plan = X.Planner(self); self.psc = QScrollArea(); self.psc.setWidgetResizable(True); self.psc.setFrameShape(QScrollArea.NoFrame); self.psc.setWidget(self.plan)
        self.table = QTableWidget(0, 5); self.table.setHorizontalHeaderLabels(["Datum", "Zeit", "Termin", "Ort", "Kalender"]); self.table.verticalHeader().hide(); self.table.setSelectionBehavior(QAbstractItemView.SelectRows); self.table.setEditTriggers(QAbstractItemView.NoEditTriggers); self.table.setShowGrid(False); self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch); self.table.setColumnWidth(0, 190); self.table.setColumnWidth(3, 170); self.table.doubleClicked.connect(lambda i: self.edit(self.listed[i.row()])); self.stack.addWidget(self.table); self.stack.addWidget(self.psc)
        self.load_cals(); self.refresh(); self.sc.verticalScrollBar().setValue(0); from PySide6.QtCore import QTimer; QTimer.singleShot(0, lambda: self.sc.verticalScrollBar().setValue(int((self.s.get("work_start", 8) - .5) * self.hour)))

    def sbw(self):
        return self.sc.verticalScrollBar().sizeHint().width()

    def scale(self, px):
        self.hour = px; self.s.set("hour_px", px); self.grid.setMinimumHeight(24 * px); self.refresh()

    def load_cals(self):
        self.cl.blockSignals(True); self.cl.clear()
        for c in self.s.all("SELECT * FROM calendars ORDER BY id"):
            i = QListWidgetItem(c["name"] + ("  (nur lesen)" if c["kind"] == "ics" or (c["kind"] == "google" and c["access"] not in ("owner", "writer")) else "") + ("  ⚠" if c["error"] else "")); i.setData(Qt.UserRole, c["id"]); i.setCheckState(Qt.Checked if c["visible"] else Qt.Unchecked); px = QPixmap(12, 12); px.fill(QColor(c["color"])); i.setIcon(QIcon(px)); i.setToolTip(c["error"] or c["gacc"] or c["url"]); self.cl.addItem(i)
        i = QListWidgetItem("Geburtstage"); i.setData(Qt.UserRole, 0); i.setCheckState(Qt.Checked if self.s.get("birthdays", True) else Qt.Unchecked); px = QPixmap(12, 12); px.fill(QColor("#a8761a")); i.setIcon(QIcon(px)); self.cl.addItem(i); self.cl.blockSignals(False)

    def toggled(self, i):
        c = i.data(Qt.UserRole); on = i.checkState() == Qt.Checked; self.s.update("calendars", c, visible=int(on)) if c else self.s.set("birthdays", on); self.refresh()

    def cal_menu(self, p):
        i = self.cl.itemAt(p); c = i and i.data(Qt.UserRole)
        if not c:
            return
        r = self.s.one("SELECT * FROM calendars WHERE id=?", c); m = QMenu(self); r["kind"] == "google" or m.addAction("Umbenennen …", lambda: self.rename_cal(r)); m.addAction("Farbe …", lambda: self.color_cal(c))
        if r["kind"] == "ics":
            m.addAction("Jetzt aktualisieren", lambda: self.main.engine.fetch_calendars(c))
        if r["kind"] != "ics" and r["access"] in ("", "owner", "writer"):
            m.addAction("Als Standard für neue Termine", lambda: (self.s.set("default_calendar", c), self.main.say(f"Neue Termine landen in „{r['name']}“")))
        if r["kind"] == "google":
            m.addAction(f"{gcal.service(self.s, c)}-Verbindung verwalten …", self.manager(r["gacc"]))
        else:
            m.addAction("Kalender löschen …", lambda: self.delete_cal(r))
        m.exec(self.cl.viewport().mapToGlobal(p))

    def rename_cal(self, r):
        n, ok = QInputDialog.getText(self, "Umbenennen", "Name:", text=r["name"])
        if ok and n.strip():
            self.s.update("calendars", r["id"], name=n.strip()); self.load_cals()

    def color_cal(self, c):
        x = QColorDialog.getColor(parent=self)
        if x.isValid():
            self.s.update("calendars", c, color=x.name()); self.load_cals(); self.refresh()

    def delete_cal(self, r):
        n = self.s.one("SELECT COUNT(*) FROM events WHERE calendar_id=?", r["id"])[0]
        if r["kind"] == "local" and self.s.one("SELECT COUNT(*) FROM calendars WHERE kind='local'")[0] < 2:
            tell(self, "Kalender löschen", "Der letzte lokale Kalender kann nicht gelöscht werden."); return
        if ask(self, "Kalender löschen", f"„{r['name']}“ mit {n} Termin(en) endgültig löschen?", "Endgültig löschen", danger=True):
            self.s.run("DELETE FROM events WHERE calendar_id=?", r["id"]); self.s.run("DELETE FROM calendars WHERE id=?", r["id"]); self.load_cals(); self.refresh()

    def new_calendar(self):
        n, ok = QInputDialog.getText(self, "Neuer Kalender", "Name:")
        if ok and n.strip():
            col = ["#4f7f3a", "#a8761a", "#76508f", "#b8412f", "#2f7f77"][self.s.one("SELECT COUNT(*) FROM calendars")[0] % 5]; self.s.insert("calendars", name=n.strip(), color=col); self.load_cals()

    def subscribe(self):
        u, ok = QInputDialog.getText(self, "Internetkalender", "Adresse des Kalenders (https:// oder webcal://):"); u = re.sub("(?i)^webcals?://", "https://", u.strip())
        if ok and re.match("(?i)https?://", u):
            n, ok = QInputDialog.getText(self, "Internetkalender", "Name:", text=u.split("/")[2])
            if ok:
                c = self.s.insert("calendars", name=n.strip() or u, color="#76508f", kind="ics", url=u); self.load_cals(); self.main.engine.fetch_calendars(c)
        elif ok and u:
            tell(self, "Internetkalender", "Bitte eine vollständige Adresse eingeben.")

    # Datumslogik
    def set_view(self, v):
        self.s.set("cal_view", v); pick(self.vc, v); self.refresh()

    def goto(self, d):
        self.anchor = d; self.refresh()

    def step(self, n):
        v = self.vc.currentData()
        if v in ("month", "list"):
            m = self.anchor.month - 1 + n; self.anchor = date(self.anchor.year + m // 12, m % 12 + 1, 1)
        else:
            self.anchor += timedelta(days=n * {"day": 1, "plan": 1, "three": 3}.get(v, 7))
        self.refresh()

    def compute_days(self):
        v, a, fd = self.vc.currentData(), self.anchor, self.s.get("first_day", 0); wk = a - timedelta(days=(a.weekday() - fd) % 7)
        if v in ("day", "plan"):
            return [a]
        if v == "three":
            return [a + timedelta(days=i) for i in range(3)]
        if v == "work":
            mon = a - timedelta(days=a.weekday()); return [mon + timedelta(days=i) for i in sorted(self.s.get("work_days", [0, 1, 2, 3, 4])) or range(5)]
        if v == "week":
            return [wk + timedelta(days=i) for i in range(7)]
        f = a.replace(day=1); nx = (f + timedelta(days=32)).replace(day=1)
        if v == "list":
            return [f + timedelta(days=i) for i in range((nx - f).days)]
        s = f - timedelta(days=(f.weekday() - fd) % 7); n = -(-(nx - s).days // 7); return [s + timedelta(days=i) for i in range(n * 7)]

    def occurrences(self, lo, hi, all_cals=False):
        cs = {c["id"]: c for c in self.s.all("SELECT * FROM calendars" + ("" if all_cals else " WHERE visible=1"))}; cat = {c["name"]: c["color"] for c in self.s.all("SELECT * FROM categories")}; out = []; ev = [e for e in self.s.all("SELECT * FROM events WHERE start<=? AND (rrule!='' OR end>=?)", (hi + timedelta(days=1)).isoformat(), (lo - timedelta(days=2)).date().isoformat()) if e["calendar_id"] in cs]
        over = {(r["calendar_id"], r["uid"], r["recurrence_id"]) for r in self.s.all("SELECT calendar_id,uid,recurrence_id FROM events WHERE recurrence_id!=''")}
        for e in ev:
            for a, b, k in ical.expand(e, lo, hi):
                if e["rrule"] and (e["calendar_id"], e["uid"], self.rid(e, k)) in over:
                    continue
                out.append(Occ(e, a, b, k, cat.get(e["category"]) or cs[e["calendar_id"]]["color"]))
        for d, n in ((d, n) for y in range(lo.year, hi.year + 1) for d, n in extras.holidays(y, self.s.get("holidays", "")).items()) if not all_cals else ():
            x = datetime.combine(d, datetime.min.time())
            if lo <= x < hi:
                out.append(Occ(dict(id=None, summary=n, location="", description="Feiertag", status="free", private=0, allday=1, calendar_id=0, attendees="[]", uid="f", reminder=-1), x, x + timedelta(days=1), "", self.s.get("color_holiday") or "#7a6a9c"))
        if self.s.get("birthdays", True) and not all_cals:
            for c in self.s.all("SELECT * FROM contacts WHERE birthday!=''"):
                y, m, d = map(int, c["birthday"].split("-"))
                for yr in range(lo.year, hi.year + 1):
                    try:
                        x = datetime(yr, m, d)
                    except ValueError:
                        x = datetime(yr, 2, 28)
                    if lo <= x < hi:
                        out.append(Occ(dict(id=None, summary=f"{c['name']}" + (f" wird {yr - y}" if y > 1604 and yr > y else " hat Geburtstag"), location="", description="", status="free", private=0, allday=1, calendar_id=0, attendees="[]", uid="b"), x, x + timedelta(days=1), "", "#a8761a"))
        return out

    def rid(self, e, key):
        return key if e["allday"] else datetime.fromisoformat(key).replace(tzinfo=ical.zone(e["tz"])).astimezone(timezone.utc).isoformat()

    def refresh(self, *_):
        v = self.vc.currentData(); self.main.sync_ribbon(); block.bell = self.s.get("show_bell", True); self.mini.setVerticalHeaderFormat(QCalendarWidget.ISOWeekNumbers if self.s.get("week_numbers", True) else QCalendarWidget.NoVerticalHeader); self.mini.setFirstDayOfWeek(Qt.DayOfWeek(self.s.get("first_day", 0) + 1)); self.days = self.compute_days(); lo = datetime.combine(self.days[0], datetime.min.time()); hi = datetime.combine(self.days[-1], datetime.min.time()) + timedelta(days=1); self.occ = self.occurrences(lo, hi); a, b = self.days[0], self.days[-1]
        self.title.setText(f"{MONTHS[self.anchor.month - 1]} {self.anchor.year}" if v in ("month", "list") else f"{DAYS[a.weekday()]}, {a.day}. {MONTHS[a.month - 1]} {a.year}" if v in ("day", "plan") else f"{a.day}.{' ' + MONTHS[a.month - 1] if a.month != b.month else ''} – {b.day}. {MONTHS[b.month - 1]} {b.year}")
        self.mini.blockSignals(True); self.mini.setSelectedDate(QDate(self.anchor)); self.mini.blockSignals(False)
        if self.q.text().strip():
            return self.search()
        self.stack.setCurrentIndex({"month": 1, "list": 2, "plan": 3}.get(v, 0)); self.fill(sorted(self.occ, key=lambda o: o.a)) if v == "list" else None; self.head.layout_rows(); [w.update() for w in (self.head, self.grid, self.month, self.plan)]

    def fill(self, occ):
        self.listed = occ; cs = {c["id"]: c["name"] for c in self.s.all("SELECT * FROM calendars")}; self.table.setRowCount(len(occ))
        for r, o in enumerate(occ):
            for c, t in enumerate((f"{DAYS[o.a.weekday()][:2]}, {o.a:%d.%m.%Y}", "ganztägig" if o.allday else f"{o.a:%H:%M}–{o.b:%H:%M}", o.e["summary"], o.e["location"], cs.get(o.e["calendar_id"], "Geburtstage"))):
                self.table.setItem(r, c, QTableWidgetItem(t))
            px = QPixmap(10, 10); px.fill(QColor(o.color)); self.table.item(r, 2).setIcon(QIcon(px))

    def search(self, *_):
        q = self.q.text().strip().lower()
        if not q:
            return self.refresh()
        n = datetime.now(); self.fill(sorted((o for o in self.occurrences(n - timedelta(days=730), n + timedelta(days=730)) if q in f"{o.e['summary']} {o.e['location']} {o.e['description']} {o.e['attendees']}".lower()), key=lambda o: abs(o.a - n))[:300]); self.stack.setCurrentIndex(2)

    def local_times(self, e):
        a, b = datetime.fromisoformat(e["start"]), datetime.fromisoformat(e["end"])
        if e["allday"]:
            return a, max(b, a + timedelta(days=1))
        z, l = ical.zone(e["tz"]), ical.zone(""); return tuple(x.replace(tzinfo=z).astimezone(l).replace(tzinfo=None) for x in (a, b))

    def describe(self, e):
        a, b = self.local_times(e); t = f"{DAYS[a.weekday()]}, {a:%d.%m.%Y}" + ("" if e["allday"] else f", {a:%H:%M} bis {b:%H:%M} Uhr"); return t + (" (Serie)" if e["rrule"] else "")

    def tip(self, o):
        return f"{o.e['summary']}\n" + ("ganztägig" if o.allday else f"{o.a:%H:%M}–{o.b:%H:%M}") + (f"\n{o.e['location']}" if o.e["location"] else "") + (f"\n{o.e['description'][:300]}" if o.e["description"] else "") + (f"\nMail: {o.e['mail']}" if o.e["id"] and o.e["mail"] else "")

    def conflicts(self, e):
        a, b = self.local_times(e)
        return [] if e["allday"] else [o.e["summary"] for o in self.occurrences(a, b, True) if not o.allday and o.e["uid"] != e["uid"] and o.e["status"] != "free" and o.a < b and o.b > a][:3]

    # Ändern
    def writable(self):
        return self.s.all("SELECT * FROM calendars WHERE kind='local' OR (kind='google' AND access IN ('owner','writer')) ORDER BY kind,id")

    def default_cal(self):
        ids = [c["id"] for c in self.writable()]; d = self.s.get("default_calendar"); return d if d in ids else ids[0]

    def guest(self, e):
        """Google-Termin, zu dem jemand anderes eingeladen hat."""
        if not e["id"] or not e["raw"]:
            return False
        r = json.loads(e["raw"]); return any(a.get("self") for a in r.get("attendees") or []) and not (r.get("organizer") or {}).get("self")

    def readonly(self, o):
        r = self.s.one("SELECT kind,access FROM calendars WHERE id=?", o.e["calendar_id"]) if o.e["id"] else None
        if not r or r[0] == "ics" or (r[0] == "google" and r[1] not in ("owner", "writer")):
            return True
        if r[0] == "google" and o.e["raw"]:
            x = json.loads(o.e["raw"]); return bool(x.get("locked")) or x.get("eventType", "default") not in ("default", "fromGmail") or (self.guest(o.e) and not x.get("guestsCanModify"))
        return False

    def answer(self, e, st):
        """Eine Google-Einladung beantworten; Google benachrichtigt die einladende Person."""
        r = self.s.one("SELECT * FROM events WHERE id=?", e["id"])
        if r:
            at = json.loads(r["attendees"]); [a.update(partstat=st) for a in at if a.get("self")]; self.s.update("events", r["id"], attendees=json.dumps(at), partstat=st); gcal.touch(self.s, r["id"], True); self.refresh(); self.synced()

    def synced(self):
        self.show_state(); self.main.engine.google_soon()

    def show_state(self):
        a = [k for k, _ in self.main.engine.cal_accounts()]; n = gcal.pending(self.s); k = self.s.one("SELECT COUNT(*) FROM gconflicts")[0]; err = self.s.get("google_error", ""); self.state.setVisible(bool(a)); r = self.s.one("SELECT MIN(synced) FROM calendars WHERE kind='google'")
        ns = sorted({"Outlook" if x.endswith("(Outlook)") else "Google" for x in a}); who = ns[0] if len(ns) == 1 else "Kalender"; bad = next((x for x, t in self.s.get("cal_errors", {}).items() if t == "auth"), ""); lost = "Outlook" if bad.endswith("(Outlook)") else "Google"
        t, ic, c = (f"{k} Konflikt{'e' if k > 1 else ''} prüfen", "flag", "#c9502e") if k else (f"{lost}: neu anmelden", "lock", "#c9502e") if err == "auth" else (f"{n} Änderung{'en' if n > 1 else ''} noch nicht übertragen", "sync", "#a8761a") if n else (f"{who}: Störung" if err else f"{who} abgeglichen, {short_date(r[0])}" if r and r[0] else f"{who} wird geladen …", "sync", "#a8761a" if err else None)
        self.state.setText(t); self.state.setIcon(icon(ic, c)); self.state.setToolTip(err if err != "auth" else "Die Anmeldung ist abgelaufen. Deine Änderungen bleiben gespeichert.")

    def state_clicked(self):
        if self.s.one("SELECT 1 FROM gconflicts"):
            from .ui_google import ConflictDialog
            ConflictDialog(self.main).exec(); self.refresh(); self.synced()
        elif self.s.get("google_error", "") == "auth":
            self.manager(next((a for a, t in self.s.get("cal_errors", {}).items() if t == "auth"), ""))()
        else:
            self.main.engine.google()

    def google(self):
        from .ui_google import GoogleDialog
        GoogleDialog(self.main).exec(); self.load_cals(); self.refresh(); self.show_state()

    def store_event(self, e, id_=None, **kw):
        e = {**e, **kw}; cal = e.get("calendar_id") or self.default_cal(); d = {k: e[k] for k in FIELDS if k in e}; d["calendar_id"] = cal
        for k in ("exdates", "attendees"):
            if k in d and not isinstance(d[k], str):
                d[k] = json.dumps(d[k])
        if id_:
            self.s.update("events", id_, **d)
        else:
            id_ = self.s.insert("events", **d)
        gcal.touch(self.s, id_); self.synced(); return id_

    def group_meeting(self):
        ls = self.s.all("SELECT * FROM lists ORDER BY name")
        if not ls:
            tell(self, "Kontaktliste", "Lege zuerst unter Kontakte eine Liste an."); return
        n, ok = QInputDialog.getItem(self, "Besprechung", "Einladen:", [x["name"] for x in ls], 0, False)
        if ok:
            self.new_event(summary=n, attendees=[dict(email=a, name=m, partstat="NEEDS-ACTION") for x in ls if x["name"] == n for t in json.loads(x["members"]) for m, a in mu.split_addresses(t)])

    def auto_answer(self, ids):
        """Einladungen bekannter Personen beantworten, wenn das eingeschaltet ist."""
        how = self.s.get("auto_invites", "")
        if not how:
            return
        known = {e.lower() for r in self.s.all("SELECT emails FROM contacts") for e in json.loads(r[0])}; mine = {a[0].lower() for a in self.s.all("SELECT email FROM accounts WHERE kind='imap'")}
        for i in ids:
            m = self.s.one("SELECT m.sender,f.role FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.id=? AND m.deleted=0", i)
            if not m or m["role"] in ("junk", "trash", "sent") or m["sender"] not in known:
                continue
            c = mu.Content(mu.parse(self.s.raw(i)))
            if not c.calendar:
                continue
            me, evs = ical.parse_ics(c.calendar[0])
            if (c.calendar[1] or me) != "REQUEST" or not evs or (evs[0]["organizer"] or "").lower() != m["sender"] or m["sender"] in mine or not any(a["email"].lower() in mine for a in evs[0]["attendees"]) or self.s.one("SELECT 1 FROM events WHERE uid=? AND partstat!=''", evs[0]["uid"]):
                continue
            busy = self.conflicts(evs[0])
            if not busy or how == "decline":
                self.main.mail.reader.rsvp(evs, "DECLINED" if busy else "ACCEPTED", i); self.main.say(f"Einladung automatisch {'abgelehnt' if busy else 'angenommen'}: {evs[0]['summary']}")

    def shorten(self, a, b):
        n = (b - a).total_seconds() / 60; k = self.s.get("end_early_long" if n >= 60 else "end_early_short", 0); return b - timedelta(minutes=k) if n > k + 5 else b

    def new_event(self, a=None, b=None, allday=False, **kw):
        if a is None:
            n = datetime.now(); a = datetime.combine(self.anchor, n.time().replace(minute=0, second=0, microsecond=0)) + timedelta(hours=1)
        b = b or (a + timedelta(days=1) if allday else self.shorten(a, a + timedelta(minutes=self.s.get("default_duration", 30)))); f = (lambda d: d.date().isoformat()) if allday else (lambda d: d.isoformat())
        e = dict(id=None, calendar_id=self.default_cal(), uid=f"{uuid.uuid4()}@zugpost", summary="", location="", description="", start=f(a), end=f(b), allday=int(allday), tz="" if allday else ical.local_tz_name(), rrule="", exdates=[], recurrence_id="", reminder=-1 if allday else self.s.get("default_reminder", 15), status="free" if allday else "busy", private=0, category="", organizer="", attendees=[], sequence=0, **{}); e.update(kw)
        d = EventDialog(self, e)
        if d.exec():
            i = self.store_event(d.e); self.refresh(); self.invite(i); return i

    def scope(self, what):
        b = QMessageBox(self); b.setWindowTitle("Serientermin"); b.setText(f"Was möchtest du {what}?"); bs = [b.addButton(t, QMessageBox.AcceptRole) for t in ("Nur diesen", "Diesen und alle folgenden", "Ganze Serie")]; b.addButton("Abbrechen", QMessageBox.RejectRole); b.exec(); return {id(x): k for x, k in zip(bs, ("one", "rest", "all"))}.get(id(b.clickedButton()))

    def cut(self, e, key):
        """Serie vor dem Vorkommen key enden lassen."""
        d = datetime.fromisoformat(key); u = (d - timedelta(days=1)).strftime("%Y%m%d") if e["allday"] else (d.replace(tzinfo=ical.zone(e["tz"])).astimezone(timezone.utc) - timedelta(seconds=1)).strftime("%Y%m%dT%H%M%SZ"); return re.sub(r";?(UNTIL|COUNT)=[^;]*", "", e["rrule"]) + ";UNTIL=" + u

    def shift(self, e, key):
        d = datetime.fromisoformat(e["end"]) - datetime.fromisoformat(e["start"]); b = datetime.fromisoformat(key) + d; return dict(start=key, end=b.date().isoformat() if e["allday"] else b.isoformat())

    def split(self, o, how, change):
        """Eine Änderung auf ein Vorkommen, den Rest oder die ganze Serie anwenden."""
        e = dict(o.e); e["attendees"] = json.loads(e["attendees"]); seq = (e["sequence"] or 0) + 1
        if how == "all" or not e["rrule"]:
            n = {**e, "sequence": seq}
            if not change(n):
                return
            now = self.s.one("SELECT * FROM events WHERE id=?", e["id"]) or (self.s.one("SELECT * FROM events WHERE calendar_id=? AND gid=?", e["calendar_id"], e["gid"]) if e["gid"] else None)
            if not now or n["calendar_id"] != e["calendar_id"]:  # verschwunden oder in einen anderen Kalender verlegt
                now and gcal.remove(self.s, now["id"]); i = self.store_event({**n, "uid": f"{uuid.uuid4()}@zugpost", "recurrence_id": "", "organizer": "", "sequence": 0, "reminded": 0})
            else:
                if e["rrule"] and (n["rrule"] != e["rrule"] or n["start"] != e["start"]):
                    n["exdates"] = "[]"
                    for x in self.s.all("SELECT id FROM events WHERE calendar_id=? AND uid=? AND recurrence_id!=''", e["calendar_id"], e["uid"]):
                        gcal.remove(self.s, x[0])
                ch = {k: v for k, v in n.items() if k in FIELDS and (json.dumps(v) if isinstance(v, list) else v) != (json.dumps(e[k]) if isinstance(e[k], list) else e[k])}  # nur wirklich Geändertes schreiben
                if {"start", "end", "tz", "allday"} & set(ch):
                    ch.update({k: n[k] for k in ("start", "end", "tz", "allday")})
                i = now["id"]; self.store_event({"calendar_id": e["calendar_id"], **ch, "reminded": 0 if "start" in ch or "reminder" in ch else now["reminded"]}, i) if set(ch) - {"sequence"} else None
        elif how == "one":
            n = {**e, **self.shift(e, o.key), "rrule": "", "exdates": "[]", "recurrence_id": self.rid(e, o.key), "sequence": seq}
            if not change(n):
                return
            n.pop("id"); n["reminded"] = 0; i = self.store_event(n)
        else:
            rr = e["rrule"]; m = re.search(r"COUNT=(\d+)", rr)
            if m:
                past = len(ical.expand({**e, "exdates": "[]"}, datetime.fromisoformat(e["start"]) - timedelta(days=2), self.local_times({**e, **self.shift(e, o.key)})[0])); rr = rr.replace(m[0], f"COUNT={max(1, int(m[1]) - past)}")
            n = {**e, **self.shift(e, o.key), "rrule": rr, "uid": f"{uuid.uuid4()}@zugpost", "sequence": 0}
            if not change(n):
                return
            n.pop("id"); n["reminded"] = 0; i = self.store_event(n)
            self.end_series(e, o.key)
        self.refresh(); self.invite(i)

    def end_series(self, e, key, notify=False):
        """Serie vor key enden lassen; spätere Ausnahmen fallen weg."""
        r = self.rid(e, key)
        for x in self.s.all("SELECT id,recurrence_id FROM events WHERE calendar_id=? AND uid=? AND recurrence_id!=''", e["calendar_id"], e["uid"]):
            if x[1] >= r:
                gcal.remove(self.s, x[0], notify)
        if key == e["start"]:
            gcal.remove(self.s, e["id"], notify)
        else:
            self.s.update("events", e["id"], rrule=self.cut(e, key)); gcal.touch(self.s, e["id"], notify)
        self.synced()

    def edit(self, o):
        if self.readonly(o):
            tell(self, o.e["summary"], self.tip(o)); return
        how = "all"
        if o.e["rrule"]:
            how = self.scope("bearbeiten")
            if not how:
                return

        def ch(n):
            d = EventDialog(self, n); return d.exec()
        self.split(o, how, ch)

    def outlook_ok(self, cal, at, guest, what, do):
        """Outlook schreibt Teilnehmern immer selbst. Das darf nicht unbemerkt passieren."""
        return not at or guest or gcal.service(self.s, cal) != "Outlook" or ask(self, "Teilnehmer informieren", f"{what} Outlook {len(at)} Person(en) automatisch per Mail. Das lässt sich bei Outlook nicht abschalten.", do)

    def manager(self, acc):
        return next(iter(self.main.engine.mods.join("cal_manage", self.main, acc)), self.google)

    def reschedule(self, o, a, b):
        if not self.outlook_ok(o.e["calendar_id"], json.loads(o.e["attendees"]), self.guest(o.e), "Beim Verschieben informiert", "Verschieben"):
            self.refresh(); return
        how = "all"
        if o.e["rrule"]:
            how = self.scope("verschieben")
            if not how:
                return
        da, db = a - o.a, b - o.b

        def ch(n):
            z, l = ical.zone(n["tz"]), ical.zone(""); mv = lambda t, d: (datetime.fromisoformat(t).replace(tzinfo=z).astimezone(l).replace(tzinfo=None) + d).replace(tzinfo=l).astimezone(z).replace(tzinfo=None).isoformat()
            if n["rrule"]:
                x = shift_rule(n["rrule"], (a.date() - o.a.date()).days)
                if x is None:
                    tell(self, "Serie", "Diese Serie ist an feste Tage gebunden. Bitte den Termin öffnen und die Wiederholung neu wählen."); return False
                n["rrule"] = x
            n.update(start=mv(n["start"], da), end=mv(n["end"], db)); return True
        self.split(o, how, ch)

    def menu(self, o, pos):
        m = QMenu(self); ro = self.readonly(o); m.addAction("Öffnen", lambda: self.edit(o))
        if u := ical.meeting(o.e):
            m.addAction(u[0], lambda: QDesktopServices.openUrl(QUrl(u[1])))
        if o.e["id"] and (n := bezug.find(self.s, o.e)):
            m.addAction(icon("mail"), "Mail dazu öffnen", lambda: self.main.show_message(n["id"]))
        if not ro:
            m.addAction("Duplizieren", lambda: self.duplicate(o)); c = m.addMenu("Kategorie"); [c.addAction(n or "Keine", lambda n=n: (self.s.update("events", o.e["id"], category=n), gcal.touch(self.s, o.e["id"]), self.refresh(), self.synced())) for n in [""] + [r[0] for r in self.s.all("SELECT name FROM categories")]]; m.addSeparator(); m.addAction("Löschen …", lambda: self.delete(o))
        if self.guest(o.e) and gcal.is_google(self.s, o.e["calendar_id"]):
            m.addSeparator(); [m.addAction(t, lambda st=st: self.answer(o.e, st)) for t, st in (("Zusagen", "ACCEPTED"), ("Mit Vorbehalt", "TENTATIVE"), ("Ablehnen", "DECLINED"))]
        m.exec(pos)

    def duplicate(self, o):
        e = dict(o.e); [e.pop(k) for k in ("id", "uid", "attendees", "organizer", "sequence", "recurrence_id", "partstat", "reminded", "gid", "etag", "raw", "dirty", "rev", "notify")]; [e.pop("calendar_id") for _ in (1,) if e["calendar_id"] not in [c["id"] for c in self.writable()]]; e.update(self.shift(o.e, o.key)); e.update(rrule="", exdates=[]); a, b = o.a, o.b; self.new_event(a, b, bool(e["allday"]), **{k: v for k, v in e.items()})

    def mine(self, e):
        return self.s.one("SELECT * FROM accounts WHERE kind='imap' AND email=? COLLATE NOCASE", e["organizer"]) if e["organizer"] else None

    def delete(self, o):
        e = o.e; how = self.scope("löschen") if e["rrule"] else "all"
        if not how or (not e["rrule"] and not ask(self, "Termin löschen", f"„{e['summary']}“ löschen?", "Löschen", danger=True)):
            return
        acc, at, g = self.mine(e), json.loads(e["attendees"]), gcal.is_google(self.s, e["calendar_id"]); ou = gcal.service(self.s, e["calendar_id"]) == "Outlook"
        if not self.outlook_ok(e["calendar_id"], at, self.guest(e), "Beim Löschen informiert", "Löschen"):
            return
        nt = bool(g and at and not ou and ask(self, "Teilnehmer informieren", "Soll Google die Teilnehmer benachrichtigen?", "Benachrichtigen", "Nicht benachrichtigen"))
        if how == "one":
            cur = self.s.one("SELECT exdates FROM events WHERE id=?", e["id"]); cur and self.s.update("events", e["id"], exdates=json.dumps(sorted(set(json.loads(cur[0])) | {o.key}))); gcal.touch(self.s, e["id"], nt)
        elif how == "rest" and o.key != e["start"]:
            self.end_series(e, o.key, nt)
        elif e["recurrence_id"]:  # abweichendes Einzelvorkommen: in der Serie als Ausnahme vermerken
            gcal.remove(self.s, e["id"], nt); par = self.s.one("SELECT * FROM events WHERE uid=? AND calendar_id=? AND rrule!=''", e["uid"], e["calendar_id"])
            if par:
                k = e["recurrence_id"] if par["allday"] else datetime.fromisoformat(e["recurrence_id"]).astimezone(ical.zone(par["tz"])).replace(tzinfo=None).isoformat(); self.s.update("events", par["id"], exdates=json.dumps(sorted(set(json.loads(par["exdates"])) | {k}))); gcal.touch(self.s, par["id"])
        else:
            gcal.remove(self.s, e["id"], nt); self.s.run("DELETE FROM events WHERE uid=? AND calendar_id=?", e["uid"], e["calendar_id"])
        self.refresh(); self.synced()
        if acc and at and not g and ask(self, "Teilnehmer informieren", "Den Teilnehmern eine Absage beziehungsweise Änderung schicken?", "Senden", "Nicht senden"):
            if how == "rest" and o.key != e["start"]:
                self.send_invite(acc, dict(self.s.one("SELECT * FROM events WHERE id=?", e["id"])), "REQUEST")
            else:
                n = dict(e, sequence=(e["sequence"] or 0) + 1)
                if how == "one":
                    n.update(self.shift(e, o.key), rrule="", exdates="[]", recurrence_id=self.rid(e, o.key))
                self.send_invite(acc, n, "CANCEL")

    def invite(self, i):
        e = self.s.one("SELECT * FROM events WHERE id=?", i); at = json.loads(e["attendees"]) if e else []
        if at and gcal.service(self.s, e["calendar_id"]) == "Outlook":  # schreibt selbst, gefragt wurde vor dem Speichern
            return
        if at and gcal.is_google(self.s, e["calendar_id"]):
            if e["dirty"] and not self.guest(e) and ask(self, "Teilnehmer informieren", f"Soll Google {len(at)} Person(en) über „{e['summary']}“ benachrichtigen?", "Benachrichtigen", "Nicht benachrichtigen"):
                gcal.touch(self.s, i, True)
            return
        if not at or (e["organizer"] and not self.mine(e)):
            return
        acc = self.mine(e) or self.s.one("SELECT * FROM accounts WHERE kind='imap' AND enabled=1 ORDER BY position,id")
        if not acc:
            tell(self, "Einladung", "Zum Einladen brauchst du ein E-Mail-Konto. Der Termin ist gespeichert."); return
        if ask(self, "Einladung senden", f"Einladung zu „{e['summary']}“ an {len(at)} Person(en) senden?\nAbsender: {acc['email']}", "Senden", "Nicht senden"):
            self.s.update("events", i, organizer=acc["email"]); self.send_invite(acc, dict(self.s.one("SELECT * FROM events WHERE id=?", i)), "REQUEST")

    def send_invite(self, acc, e, method):
        to = [(a.get("name", ""), a["email"]) for a in json.loads(e["attendees"])]; t = ("Abgesagt: " if method == "CANCEL" else "Einladung: ") + e["summary"]; body = f"{t}\n\n{self.describe(e)}\n" + (f"Ort: {e['location']}\n" if e["location"] else "") + (f"\n{e['description']}" if e["description"] else ""); self.main.enqueue(acc, mu.build((acc["realname"], acc["email"]), to, [], [], t, body, calendar=(ical.write_ics([e], method), method)), [x[1] for x in to])

    def remove_uid(self, uid, rid, parent, quiet=False):
        if rid:
            L = "AND calendar_id IN (SELECT id FROM calendars WHERE kind='local')"; par = self.s.one(f"SELECT * FROM events WHERE uid=? AND rrule!='' {L}", uid); self.s.run(f"DELETE FROM events WHERE uid=? AND recurrence_id=? {L}", uid, rid)
            if par:
                k = rid if par["allday"] else datetime.fromisoformat(rid).astimezone(ical.zone(par["tz"])).replace(tzinfo=None).isoformat(); self.s.update("events", par["id"], exdates=json.dumps(json.loads(par["exdates"]) + [k]))
        else:
            self.s.run("DELETE FROM events WHERE uid=? AND calendar_id IN (SELECT id FROM calendars WHERE kind='local')", uid)
        self.refresh()
        if not quiet:
            self.main.say("Termin entfernt")

    # Import und Export
    def import_events(self, evs, cal=None):
        if cal is None:
            cs = sorted(self.writable(), key=lambda c: c["id"] != self.default_cal()); cal = cs[0]["id"]
            if len(cs) > 1:
                n, ok = QInputDialog.getItem(self, "Importieren", f"{len(evs)} Termin(e) übernehmen in:", [c["name"] for c in cs], 0, False)
                if not ok:
                    return
                cal = next(c["id"] for c in cs if c["name"] == n)
        for e in evs:
            old = self.s.one("SELECT id FROM events WHERE uid=? AND recurrence_id=? AND calendar_id=?", e["uid"], e["recurrence_id"], cal); self.store_event(e, old and old[0], calendar_id=cal)
        self.refresh(); self.main.say(f"{len(evs)} Termin(e) übernommen")

    def import_text(self, t):
        evs = ical.parse_ics(t)[1]; self.import_events(evs) if evs else tell(self, "Importieren", "Die Datei enthält keine Termine.")

    def import_file(self):
        f, _ = QFileDialog.getOpenFileName(self, "Kalenderdatei", os.path.expanduser("~"), "Kalender (*.ics)")
        if f:
            self.import_text(open(f, encoding="utf-8", errors="replace").read())

    def export(self):
        f, _ = QFileDialog.getSaveFileName(self, "Sichtbare Kalender exportieren", os.path.expanduser("~/Kalender.ics"), "Kalender (*.ics)")
        if f:
            open(f, "w", encoding="utf-8", newline="").write(ical.write_ics(self.s.all("SELECT * FROM events WHERE calendar_id IN (SELECT id FROM calendars WHERE visible=1)")))

    def print(self):
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        from PySide6.QtGui import QPageLayout
        p = QPrinter(QPrinter.HighResolution); p.setPageOrientation(QPageLayout.Landscape)
        if QPrintDialog(p, self).exec():
            px = self.stack.currentWidget().grab(); q = QPainter(p); r = q.viewport(); s = px.size().scaled(r.size(), Qt.KeepAspectRatio); q.drawPixmap(QRect(QPoint(0, 0), s), px); q.end()
