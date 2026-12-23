"""Bilder und Tabellen im Schreibfenster, Vorschau für Anhänge."""
import base64, os, re, uuid
from PySide6.QtCore import QBuffer, QByteArray, QEvent, QIODevice, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QImageReader, QPainter, QPixmap, QTextCharFormat, QTextCursor, QTextFrameFormat, QTextImageFormat, QTextLength, QTextTable, QTextTableCellFormat, QTextTableFormat
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QPlainTextEdit, QScrollArea, QStackedWidget, QVBoxLayout, QWidget, QWidgetAction
from .ui_common import *
try:
    from PySide6.QtPdf import QPdfDocument
    from PySide6.QtPdfWidgets import QPdfView
    PDF = True
except ImportError:
    PDF = False

IMAGES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp"}
EDGE, SHOWN = 1600, 600


# --- Bilder im Text -------------------------------------------------------
def decode(data):
    """Bild lesen, mit Drehung aus den Aufnahmedaten; None, wenn es keins ist"""
    b = QBuffer(); b.setData(QByteArray(data)); b.open(QIODevice.ReadOnly); r = QImageReader(b); r.setAutoTransform(True); r.setDecideFormatFromContent(True); i = r.read()
    return None if i.isNull() else i


def encode(img):
    """Fotos als JPEG, alles mit Durchsicht als PNG"""
    b = QByteArray(); f = QBuffer(b); f.open(QIODevice.WriteOnly); png = img.hasAlphaChannel(); img.save(f, "PNG" if png else "JPG", -1 if png else 88); return bytes(b), "image/png" if png else "image/jpeg"


def prepare(data, mime):
    """Große Bilder verkleinern. Liefert (Daten, Typ, Bild) oder None."""
    img = decode(data)
    if img is None:
        return None
    if mime == "image/gif" and len(data) < 3_000_000:
        return data, mime, img
    if max(img.width(), img.height()) > EDGE or len(data) > 1_000_000 or mime not in ("image/png", "image/jpeg", "image/gif"):
        if max(img.width(), img.height()) > EDGE:
            img = img.scaled(EDGE, EDGE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        d, m = encode(img)
        if len(d) < len(data) or mime not in ("image/png", "image/jpeg"):
            data, mime = d, m
    return data, mime, img


class ImageText:
    """Zusatz für das Textfeld: verwaltet eingebettete Bilder unter cid:-Adressen und bearbeitet Tabellen."""
    def loadResource(self, typ, url):  # niemals Dateien oder Netzadressen laden
        x = self.images.get(url.toString().removeprefix("cid:")); return x[3] if x else QImage()

    def keep(self, data, mime, name, img=None, cid=None):
        cid = cid or f"{uuid.uuid4().hex[:16]}@zugpost"; img = img or decode(data)
        if img is None:
            return None
        self.images[cid] = (mime, data, name, img); return cid

    def insert_image(self, data, mime, name):
        p = prepare(data, mime)
        if not p:
            return False
        name = os.path.splitext(name)[0] + {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif"}[p[1]]; cid = self.keep(p[0], p[1], name, p[2]); f = QTextImageFormat(); f.setName("cid:" + cid); w = min(p[2].width(), SHOWN); f.setWidth(w); f.setHeight(round(w * p[2].height() / max(1, p[2].width()))); self.textCursor().insertImage(f); self.ensureCursorVisible(); return True

    def image_at(self, pos):
        """Schreibmarke auf dem Bild an dieser Stelle"""
        p = self.document().documentLayout().hitTest(pos.toPointF() + self.scroll(), Qt.ExactHit)
        for q in (p, p + 1):
            if q > 0:
                c = QTextCursor(self.document()); c.setPosition(min(q, self.document().characterCount() - 1))
                if c.charFormat().isImageFormat():
                    c.setPosition(c.position() - 1); c.setPosition(c.position() + 1, QTextCursor.KeepAnchor); return c
        return None

    def scroll(self):
        from PySide6.QtCore import QPointF
        return QPointF(self.horizontalScrollBar().value(), self.verticalScrollBar().value())

    def image_menu(self, m, c):
        f = c.charFormat().toImageFormat(); x = self.images.get(f.name().removeprefix("cid:"))
        if not x:
            return

        def size(w):
            f.setWidth(w); f.setHeight(round(w * x[3].height() / max(1, x[3].width()))); c.setCharFormat(f)
        s = m.addMenu("Bildgröße")
        for t, w in (("Klein (200)", 200), ("Mittel (400)", 400), ("Groß (600)", 600), (f"Original ({x[3].width()})", x[3].width())):
            s.addAction(t, lambda w=w: size(w)).setEnabled(w <= x[3].width())

        def alt():
            t, ok = QInputDialog.getText(self, "Bildbeschreibung", "Für Menschen, die das Bild nicht sehen können:", text=f.property(QTextImageFormat.ImageAltText) or "")
            if ok:
                f.setProperty(QTextImageFormat.ImageAltText, t.strip()); c.setCharFormat(f)
        m.addAction("Bildbeschreibung …", alt); m.addAction("Als Anhang statt im Text", lambda: (self.win.add_attachment(x[2], x[0], x[1]), c.removeSelectedText())); m.addAction("Bild entfernen", c.removeSelectedText); m.addSeparator()

    def used_images(self, html):
        return [(k, *self.images[k][:3]) for k in dict.fromkeys(re.findall(r'src="cid:([^"]+)"', html)) if k in self.images]

    def embed(self, html):
        """Bilder fest in den HTML-Text schreiben (für Vorlagen)."""
        return re.sub(r'src="cid:([^"]+)"', lambda m: f'src="data:{self.images[m[1]][0]};base64,{base64.b64encode(self.images[m[1]][1]).decode()}"' if m[1] in self.images else m[0], html)

    def unembed(self, html):
        def one(m):
            try:
                cid = self.keep(base64.b64decode(m[2]), m[1], "Bild." + {"image/jpeg": "jpg"}.get(m[1], m[1][6:]))
            except ValueError:
                cid = None
            return f'src="cid:{cid}"' if cid else 'src=""'
        return re.sub(r'src="data:(image/[\w.+-]+);base64,([^"]+)"', one, html)

    # Tabellen
    def insert_table(self, rows, cols):
        f = QTextTableFormat(); f.setBorder(1); f.setBorderStyle(QTextFrameFormat.BorderStyle_Solid); f.setBorderBrush(QBrush(QColor("#a9b3b9"))); f.setBorderCollapse(True); f.setCellPadding(5); f.setCellSpacing(0); f.setWidth(QTextLength(QTextLength.PercentageLength, 100)); f.setColumnWidthConstraints([QTextLength(QTextLength.PercentageLength, 100 / cols)] * cols); c = self.textCursor(); t = c.insertTable(rows, cols, f); self.setTextCursor(t.cellAt(0, 0).firstCursorPosition()); self.setFocus(); return t

    def step_cell(self, back):
        """Tabulator springt zur nächsten Zelle und legt am Ende eine neue Zeile an."""
        c = self.textCursor(); t = c.currentTable()
        if not t:
            return False
        z = t.cellAt(c); n = z.row() * t.columns() + z.column() + (-1 if back else z.columnSpan())
        if n >= t.rows() * t.columns():
            t.appendRows(1)
        if n >= 0:
            self.setTextCursor(t.cellAt(n // t.columns(), n % t.columns()).firstCursorPosition())
        return True

    def table_menu(self, m):
        c = self.textCursor(); t = c.currentTable()
        if not t:
            m.addAction("Der Cursor steht in keiner Tabelle").setEnabled(False); return
        z = t.cellAt(c); r, k = z.row(), z.column(); r0, rn, k0, kn = c.selectedTableCells() if c.hasComplexSelection() else (r, 1, k, 1)
        for x in (("Zeile darüber einfügen", lambda: t.insertRows(r, 1)), ("Zeile darunter einfügen", lambda: t.insertRows(r + z.rowSpan(), 1)), ("Spalte links einfügen", lambda: self.columns(t, k, 1)), ("Spalte rechts einfügen", lambda: self.columns(t, k + z.columnSpan(), 1)), None, ("Zeile löschen", lambda: t.removeRows(r0, rn)), ("Spalte löschen", lambda: self.columns(t, k0, -kn)), ("Tabelle löschen", lambda: t.removeRows(0, t.rows())), None, ("Erste Zeile als Überschrift", lambda: self.head_row(t))):
            m.addAction(x[0], x[1]) if x else m.addSeparator()
        m.addAction("Zellen verbinden", lambda: t.mergeCells(c)).setEnabled(rn * kn > 1); m.addAction("Zelle teilen", lambda: t.splitCell(r, k, 1, 1)).setEnabled(z.rowSpan() * z.columnSpan() > 1)

    def columns(self, t, at, n):
        t.insertColumns(at, n) if n > 0 else t.removeColumns(at, -n)
        if t.document() and t.columns():
            try:
                f = t.format(); f.setColumnWidthConstraints([QTextLength(QTextLength.PercentageLength, 100 / t.columns())] * t.columns()); t.setFormat(f)
            except RuntimeError:  # Tabelle ist mit der letzten Spalte verschwunden
                pass

    def head_row(self, t):
        for k in range(t.columns()):
            z = t.cellAt(0, k); c = z.firstCursorPosition(); c.setPosition(z.lastCursorPosition().position(), QTextCursor.KeepAnchor); f = QTextCharFormat(); f.setFontWeight(QFont.Bold); c.mergeCharFormat(f); c.mergeBlockCharFormat(f); q = QTextTableCellFormat(z.format().toTableCellFormat()); q.setBackground(QColor("#3a4850" if is_dark() else "#e6ecef")); z.setFormat(q)


def marked(table):
    """Ist das die Tabelle einer gestalteten Signatur?"""
    from .ui_signature import has_mark
    b = table.firstCursorPosition().block(); last = table.lastCursorPosition().block().blockNumber()
    while b.isValid() and b.blockNumber() <= last:
        if has_mark(b):
            return True
        b = b.next()
    return False


def plain(doc):
    """Textfassung: Tabellenzeilen mit | getrennt, Bilder als Hinweis"""
    from PySide6.QtGui import QTextFrame
    clean = lambda s: s.replace("\u2028", "\n").replace("\u00a0", " ").replace("\ufffc", "[Bild]")

    def cell(z):
        out, b = [], z.firstCursorPosition().block(); last = z.lastCursorPosition().block().blockNumber()
        while b.isValid() and b.blockNumber() <= last:
            out.append(clean(b.text())); b = b.next()
        return " ".join(" ".join(out).split())
    out = []; it = doc.rootFrame().begin()
    while not it.atEnd():
        f, b = it.currentFrame(), it.currentBlock()
        if isinstance(f, QTextTable) and marked(f):
            x, b, last = [], f.firstCursorPosition().block(), f.lastCursorPosition().block().blockNumber()
            while b.isValid() and b.blockNumber() <= last:
                x += [l.strip() for l in clean(b.text()).replace("[Bild]", "").split("\n") if l.strip()]; b = b.next()
            out += ["-- "] + x
        elif isinstance(f, QTextTable):
            out += [" | ".join(cell(f.cellAt(r, k)) for k in range(f.columns()) if f.cellAt(r, k).column() == k and f.cellAt(r, k).row() == r) for r in range(f.rows())]
        elif isinstance(f, QTextFrame):
            out.append(clean("\n".join(f.firstCursorPosition().block().text().splitlines())))
        elif b.isValid():
            out.append(clean(b.text()))
        it += 1
    return "\n".join(out)


class TablePicker(QWidget):
    """Raster zum Aufziehen der Tabellengröße"""
    picked = Signal(int, int); C, R, S = 10, 8, 20

    def __init__(self):
        super().__init__(); self.at = (0, 0); self.setMouseTracking(True); self.setFixedSize(self.C * self.S + 12, self.R * self.S + 34)

    def cell(self, e):
        p = e.position(); return min(self.R, max(1, int((p.y() - 28) // self.S) + 1)), min(self.C, max(1, int((p.x() - 6) // self.S) + 1))

    def mouseMoveEvent(self, e):
        self.at = self.cell(e); self.update()

    def leaveEvent(self, e):
        self.at = (0, 0); self.update()

    def mouseReleaseEvent(self, e):
        self.picked.emit(*self.cell(e))

    def paintEvent(self, _):
        q = QPainter(self); pal = self.palette(); q.setPen(pal.text().color()); q.drawText(8, 18, f"{self.at[1]} × {self.at[0]} Tabelle" if self.at[0] else "Tabelle einfügen")
        for r in range(self.R):
            for c in range(self.C):
                on = r < self.at[0] and c < self.at[1]; q.setPen(pal.highlight().color() if on else pal.mid().color()); f = QColor(pal.highlight().color()); f.setAlpha(80); q.setBrush(f if on else pal.base()); q.drawRect(6 + c * self.S, 28 + r * self.S, self.S - 4, self.S - 4)


def fill_table(win, m):
    a = QWidgetAction(m); p = TablePicker(); a.setDefaultWidget(p); p.picked.connect(lambda r, c: (m.close(), win.body.insert_table(r, c))); m.addAction(a); m.addSeparator()

    def own():
        t, ok = QInputDialog.getText(win, "Tabelle", "Spalten × Zeilen, zum Beispiel 4x12:"); x = re.fullmatch(r"\s*(\d+)\s*[x×*,; ]\s*(\d+)\s*", t.lower()) if ok else None
        if x:
            win.body.insert_table(min(200, max(1, int(x[2]))), min(20, max(1, int(x[1]))))
    m.addAction("Andere Größe …", own)
    if win.body.textCursor().currentTable():
        m.addSeparator(); win.body.table_menu(m)


def pick_images(win):
    fs, _ = QFileDialog.getOpenFileNames(win, "Bilder einfügen", win.s.get("save_dir", os.path.expanduser("~")), "Bilder (*.png *.jpg *.jpeg *.gif *.webp *.bmp)")
    for f in fs:
        try:
            with open(f, "rb") as h:
                ok = win.body.insert_image(h.read(), IMAGES.get(os.path.splitext(f)[1].lower(), "image/png"), os.path.basename(f))
        except OSError as e:
            ok = True; tell(win, "Bild", f"Die Datei konnte nicht gelesen werden: {e.strerror}", True)
        ok or tell(win, "Bild", f"„{os.path.basename(f)}“ ist kein lesbares Bild. Du kannst die Datei als Anhang senden.")


# --- Vorschau für Anhänge -------------------------------------------------
TEXTS = (".txt", ".csv", ".log", ".md", ".json", ".xml", ".ini", ".yml", ".yaml", ".tsv")


def kind(a):
    """pdf | image | text | '' – maßgeblich ist der Inhalt, nicht nur der Name"""
    e = os.path.splitext(a["name"])[1].lower(); d = a["data"]
    if d[:1024].find(b"%PDF-") >= 0 and (e == ".pdf" or a["type"] == "application/pdf"):
        return "pdf" if PDF else ""
    if e in IMAGES or a["type"] in IMAGES.values():
        return "image"
    return "text" if (e in TEXTS or a["type"] == "text/plain") and b"\0" not in d[:4096] else ""


class Preview(QWidget):
    """Zeigt PDF, Bilder und Text im Programm, ohne eine Datei anzulegen."""
    def __init__(self, reader):
        super().__init__(); self.r, self.items, self.i, self.z, self.pix, self.k = reader, [], 0, 0, None, ""; v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(0); h = QHBoxLayout(); h.setContentsMargins(10, 4, 8, 4); v.addLayout(h); h.addWidget(button("left", "Zurück zur Nachricht (Esc)", self.close_it, "Nachricht")); self.t = label(""); h.addWidget(self.t, 1); self.prev_b = button("left", "Vorheriger Anhang", lambda: self.step(-1)); self.next_b = button("right", "Nächster Anhang", lambda: self.step(1)); self.info = label("", "dim"); h.addWidget(self.info); [h.addWidget(b) for b in (self.prev_b, self.next_b)]
        self.minus, self.plus, self.fit = button("minus", "Verkleinern", lambda: self.zoom(1 / 1.25)), button("plus", "Vergrößern", lambda: self.zoom(1.25)), button("fitw", "An das Fenster anpassen", lambda: self.zoom(0)); [h.addWidget(b) for b in (self.minus, self.plus, self.fit)]; h.addWidget(button("window", "Mit anderem Programm öffnen", lambda: self.r.open_att(self.items[self.i]))); h.addWidget(button("save", "Speichern unter …", lambda: self.r.save_att(self.items[self.i])))
        self.st = QStackedWidget(); v.addWidget(self.st, 1); self.img = QLabel(); self.img.setAlignment(Qt.AlignCenter); self.sc = QScrollArea(); self.sc.setWidget(self.img); self.sc.setAlignment(Qt.AlignCenter); self.sc.setFrameShape(QScrollArea.NoFrame); self.txt = QPlainTextEdit(); self.txt.setReadOnly(True); self.txt.setFrameShape(QPlainTextEdit.NoFrame); f = QFont("monospace"); f.setStyleHint(QFont.Monospace); self.txt.setFont(f); [self.st.addWidget(w) for w in (self.sc, self.txt)]; self.pdf = None; self.addAction(action(self, "Vorschau schließen", None, self.close_it, "Esc")); self.sc.viewport().installEventFilter(self)

    def show_items(self, items, i):
        self.items = items; self.load(i)

    def step(self, n):
        self.load((self.i + n) % len(self.items))

    def load(self, i):
        self.i, self.z = i, 0; a = self.items[i]; k = self.k = kind(a); self.t.setText(f"{a['name']}   {size_text(len(a['data']))}"); many = len(self.items) > 1; self.prev_b.setVisible(many); self.next_b.setVisible(many); self.info.setText(f"{i + 1} von {len(self.items)}" if many else ""); self.pix = None
        if k == "pdf":
            self.load_pdf(a["data"])
        elif k == "image":
            x = decode(a["data"])
            if x is None:
                self.note("Dieses Bild lässt sich nicht anzeigen.")
            else:
                self.pix = QPixmap.fromImage(x); self.st.setCurrentWidget(self.sc); self.draw(); self.info.setText((self.info.text() + "   " if many else "") + f"{x.width()} × {x.height()}")
        else:
            d = a["data"][:2_000_000]
            for cs in ("utf-8-sig", "cp1252", "latin-1"):
                try:
                    t = d.decode(cs); break
                except UnicodeDecodeError:
                    continue
            self.txt.setPlainText(t + ("\n\n… gekürzt" if len(a["data"]) > len(d) else "")); self.st.setCurrentWidget(self.txt)
        [b.setVisible(k in ("pdf", "image")) for b in (self.minus, self.plus, self.fit)]

    def note(self, t):
        self.k = "note"; self.txt.setPlainText(t); self.st.setCurrentWidget(self.txt)

    def load_pdf(self, data):
        if not self.pdf:
            self.doc = QPdfDocument(self); self.pdf = QPdfView(self); self.pdf.setDocument(self.doc); self.pdf.setPageMode(QPdfView.PageMode.MultiPage); self.pdf.setFrameShape(QPdfView.Shape.NoFrame); self.st.addWidget(self.pdf)
        self.doc.close(); self.doc.setPassword(""); self.buf = QBuffer(self); self.buf.setData(QByteArray(data)); self.buf.open(QIODevice.ReadOnly); self.doc.load(self.buf)
        if self.doc.error() == QPdfDocument.Error.IncorrectPassword:
            t, ok = QInputDialog.getText(self, "PDF", "Dieses PDF ist geschützt. Passwort:", QLineEdit.Password)
            if ok:
                self.doc.setPassword(t); self.buf.seek(0); self.doc.load(self.buf)
        if self.doc.status() == QPdfDocument.Status.Ready:
            self.pdf.setZoomMode(QPdfView.ZoomMode.FitToWidth); self.st.setCurrentWidget(self.pdf); n = self.doc.pageCount(); self.info.setText((self.info.text() + "   " if self.info.text() else "") + f"{n} Seite{'n' if n != 1 else ''}")
        else:
            self.note("Das PDF lässt sich hier nicht anzeigen. Öffne es mit einem anderen Programm oder speichere es.")

    def zoom(self, f):
        if self.k == "pdf":
            if f:
                z = self.pdf.zoomFactor()
                if self.pdf.zoomMode() != QPdfView.ZoomMode.Custom:
                    w = self.doc.pagePointSize(0).width() * self.logicalDpiX() / 72; z = max(.1, (self.pdf.viewport().width() - 12) / max(1, w))
                self.pdf.setZoomMode(QPdfView.ZoomMode.Custom); self.pdf.setZoomFactor(min(8, max(.1, z * f)))
            else:
                self.pdf.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        elif self.pix:
            self.z = min(8, max(.05, (self.z or self.fitted()) * f)) if f else 0; self.draw()

    def fitted(self):
        s = self.sc.viewport().size() * self.devicePixelRatio(); return min(1, (s.width() - 8) / max(1, self.pix.width()), (s.height() - 8) / max(1, self.pix.height()))

    def draw(self):
        if self.pix:
            z = self.z or max(.02, self.fitted()); r = self.devicePixelRatio(); p = self.pix.scaled(QSize(max(1, round(self.pix.width() * z)), max(1, round(self.pix.height() * z))), Qt.KeepAspectRatio, Qt.SmoothTransformation); p.setDevicePixelRatio(r); self.img.setPixmap(p); self.img.resize(p.size() / r)

    def eventFilter(self, o, e):
        if e.type() == QEvent.Resize and not self.z:
            self.draw()
        if e.type() == QEvent.Wheel and e.modifiers() & Qt.ControlModifier:
            self.zoom(1.15 if e.angleDelta().y() > 0 else 1 / 1.15); return True
        return False

    def close_it(self):
        self.r.end_preview()

    def drop(self):
        """Inhalte freigeben"""
        self.items, self.pix = [], None; self.img.clear(); self.txt.clear()
        if self.pdf:
            self.doc.close()
