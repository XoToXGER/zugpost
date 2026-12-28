"""Module: an- und abschalten, nichts laden, nichts verlieren."""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ["ZUGPOST_NOWEB"] = "1"
ROOT = str(Path(__file__).resolve().parent.parent); sys.path.insert(0, ROOT)
KI = ("ki", "sorter", "ollama", "ui_ki", "ui_sort", "ui_local", "mod_ki")
RUN = """
import json, sys, tempfile
from PySide6.QtWidgets import QApplication
from zugpost import app as A; from zugpost.demo import fill; from zugpost.store import Store
q = QApplication([]); s = Store(sys.argv[1]); fill(s); s.set("mods", json.loads(sys.argv[2])); A.apply_theme("light"); w = A.Main(s); w.engine.offline = True; w.show(); q.processEvents()
[w.go(i) or q.processEvents() for i in range(5)]; w.go(0); w.mail.go(s.one("SELECT id FROM messages")[0]); w.engine.minute(); w.mail.move([w.mail.model.rows[1][1]["id"]], s.one("SELECT id FROM folders WHERE role='archive'")[0]); w.mail.undo()
c = A.Settings(w); [r.build_all() for r in w.ribbons]; w.compose(to="a@b.de"); q.processEvents()
print("ERG" + json.dumps(dict(mods=[m[8:] for m in sys.modules if m.startswith("zugpost.")], pages=[c.nav.item(i).text() for i in range(c.nav.count())], cmds=[b.cmd.name for r in w.ribbons for b in r.buttons], filters=[w.mail.filter.itemText(i) for i in range(w.mail.filter.count())])))
"""


class Laden(unittest.TestCase):
    def lauf(self, mods):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            r = subprocess.run([sys.executable, "-c", RUN, d, json.dumps(mods)], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=90, env={**os.environ, "PYTHONIOENCODING": "utf-8"}); z = [x for x in r.stdout.splitlines() if x.startswith("ERG")]
            self.assertTrue(z, r.stderr[-2000:]); self.assertNotIn("Traceback", r.stderr); return json.loads(z[0][3:])

    def test_aus(self):
        x = self.lauf({"ki": False}); self.assertEqual([m for m in KI if m in x["mods"]], [], "abgeschaltet heißt: gar nicht erst geladen")
        self.assertNotIn("KI-Assistent", x["pages"]); self.assertNotIn("Sortieren", x["pages"]); self.assertIn("Module", x["pages"]); self.assertNotIn("Mit KI prüfen", x["cmds"]); self.assertNotIn("Sortieren", x["cmds"]); self.assertNotIn("Mit KI-Vorschlag", x["filters"])

    def test_an(self):
        x = self.lauf({}); self.assertIn("mod_ki", x["mods"]); i = x["pages"].index("Konten"); self.assertEqual(x["pages"][i:i + 3], ["Konten", "KI-Assistent", "Sortieren"]); self.assertIn("Mit KI prüfen", x["cmds"]); self.assertEqual(x["filters"][-1], "Von der KI: wichtig")


class Umschalten(unittest.TestCase):
    def test_im_betrieb(self):
        from PySide6.QtTest import QTest; from PySide6.QtWidgets import QApplication, QCheckBox
        from zugpost import app as A, modules; from zugpost.demo import fill; from zugpost.store import Store
        QApplication.instance() or QApplication([]); d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(d.cleanup); s = Store(d.name); self.addCleanup(s.close); fill(s); mid = s.one("SELECT id FROM messages WHERE subject LIKE 'Zugverbindung%'")[0]
        s.insert("hints", msg_id=mid, title="Zug buchen", prio=1, status="open", why="", due=""); err = []; hook = sys.excepthook; sys.excepthook = lambda *a: err.append(a); self.addCleanup(setattr, sys, "excepthook", hook)
        w = A.Main(s); w.engine.offline = True; w.show(); w.go(0); w.mail.select_key(["unified"]); w.mail.go(mid); self.assertIsNotNone(w.mail.reader.aiw); keys = lambda: [x.data(0, A.Qt.UserRole) for x in w.mail.items()]; self.assertIn(["hints"], keys())
        w.mail.filter.setCurrentIndex(w.mail.filter.count() - 1); self.assertEqual(w.mail.model.total, 1); c = A.Settings(w, "Module"); c.show(); box = lambda: next(x for x in c.findChildren(QCheckBox) if x.text() == modules.ALL[0].name)
        box().setChecked(False); QTest.qWait(150); self.assertEqual(c.nav.currentItem().text(), "Module"); self.assertNotIn("ki", w.engine.mods.live); self.assertGreater(w.mail.model.total, 1, "der Filter des Moduls gilt nicht mehr"); self.assertNotIn(["hints"], keys()); w.mail.go(mid); self.assertIsNone(w.mail.reader.aiw); self.assertFalse(hasattr(w, "ai_check"))
        self.assertIsNone(w.mail.model.full(w.mail.model.rows[w.mail.model.row_of(mid)][1].row)["ai"]); self.assertEqual(s.one("SELECT status FROM hints")[0], "open", "Daten bleiben erhalten")
        box().setChecked(True); QTest.qWait(150); self.assertIn(["hints"], keys()); w.mail.reader.show_message(mid); self.assertIsNotNone(w.mail.reader.aiw); w.ai_accept(s.one("SELECT id FROM hints")[0]); self.assertEqual(s.one("SELECT COUNT(*) FROM tasks WHERE title='Zug buchen'")[0], 1); c.close(); w.mail.read_timer.stop(); w.quit(); w.deleteLater(); QTest.qWait(50); self.assertEqual(err, [])

    def test_etikett(self):
        """Beim Ziehen hängt nur ein kleines Etikett am Zeiger, mit Anzahl und Ziel"""
        from PySide6.QtCore import QItemSelectionModel, QPoint, QPointF, Qt; from PySide6.QtGui import QDragMoveEvent, QDropEvent; from PySide6.QtTest import QTest; from PySide6.QtWidgets import QApplication
        from zugpost import app as A, ui_mail as M; from zugpost.demo import fill; from zugpost.store import Store
        QApplication.instance() or QApplication([]); d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(d.cleanup); s = Store(d.name); self.addCleanup(s.close); fill(s); w = A.Main(s); w.engine.offline = True; w.resize(1200, 800); w.show(); w.go(0); m = w.mail; m.select_key(["unified"]); QTest.qWait(50)
        sm = m.list.selectionModel(); sm.clearSelection(); rows = [i for i, x in enumerate(m.model.rows) if x[0] == "m" and x[3] == 1][:3]; [sm.select(m.model.index(r, 0), QItemSelectionModel.Select | QItemSelectionModel.Rows) for r in rows]; ids = [m.model.rows[r][1]["id"] for r in rows]; it = next(x for x in m.items() if x.data(0, Qt.UserRole + 2) == "Rechnungen"); at = QPointF(m.tree.visualItemRect(it).center()); seen = []

        class Drag(M.QDrag):
            def exec(self, *a):
                seen.append((self.pixmap().width(), self.pixmap().height())); e = QDragMoveEvent(at.toPoint(), Qt.CopyAction, self.mimeData(), Qt.LeftButton, Qt.NoModifier); m.tree.dragMoveEvent(e); seen.append((self.pixmap().width(), m.tree.shown)); m.tree.dropEvent(QDropEvent(at, Qt.CopyAction, self.mimeData(), Qt.LeftButton, Qt.NoModifier)); return Qt.CopyAction
        with mock.patch.object(M, "QDrag", Drag):
            m.list.startDrag(Qt.CopyAction)
        self.assertLess(seen[0][0], 260); self.assertLess(seen[0][1], 50); self.assertGreater(seen[1][0], seen[0][0]); self.assertEqual(seen[1][1], "Rechnungen"); self.assertEqual({s.one("SELECT f.name FROM messages m JOIN folders f ON f.id=m.folder_id WHERE m.id=?", i)[0] for i in ids}, {"Rechnungen"}); self.assertIsNone(m.list.drag); m.read_timer.stop(); w.quit(); w.deleteLater(); QTest.qWait(50)

    def test_defekt(self):
        """Ein kaputtes Modul verhindert den Start nicht"""
        from zugpost import modules; from zugpost.store import Store
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d, mock.patch.object(modules, "ALL", (modules.Info("x", "X", "", "gibtsnicht", "X"),)), mock.patch("traceback.print_exc"):
            s = Store(d); h = modules.Host(s, None); self.assertEqual(h.live, {}); self.assertIn("x", h.errors); self.assertEqual(h.each("due"), []); s.close()


if __name__ == "__main__":
    unittest.main()
