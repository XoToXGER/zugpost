"""Sortier-Assistent gegen eine nachgestellte KI; es geht nichts ins Internet."""
import json, re, sys, time, traceback, unittest
from unittest import mock
from tests.test_ki import Base
from zugpost import ki, net, sorter as S


def smart(pairs):
    """Antwortet je Gruppe nach Stichwort"""
    def f(j):
        t = j["messages"][-1]["content"]; return {"gruppen": [{"nr": int(n), "ordner": next((o for k, o in pairs if k in l), "")} for n, l in re.findall(r"(?m)^(\d+)\. (.*)$", t)]}
    return f


class B(Base):
    def setUp(self):
        super().setUp(); s = self.s; self.p = {i: s.insert("folders", account_id=i, path="Papierkorb", name="Papierkorb", role="trash") for i in (self.a, self.b)}; s.set("ai_on", True); self.made = []
        m = mock.patch.object(net, "folder_command", lambda st, acc, cmd, *p: self.made.append((cmd, p))); m.start(); self.addCleanup(m.stop)

    def bulk(self, n, frm, subject="Rechnung", seen=1, **k):
        return [self.mail(frm=frm, subject=f"{subject} {i}", seen=seen, **k) for i in range(n)]

    def fold(self, name, aid=None):
        return self.s.insert("folders", account_id=aid or self.a, path=name, name=name)

    where = lambda self, i: self.s.one("SELECT folder_id FROM messages WHERE id=?", i)[0]


class Core(B):
    def test_plan(self):
        s = self.s; amt = self.fold("Arbeitsamt"); r = self.bulk(4, ("Strom AG", "rechnung@strom.example")); r2 = self.bulk(2, ("Netz", "bill@netz.example")); am = self.bulk(1, ("Amt", "post@amt.example"), "Termin"); wenig = self.bulk(2, ("Reise", "a@reise.example"), "Flug"); self.bulk(3, ("Eva", "eva@y.example"), "Hallo")
        self.f.answer = smart([("strom", "Rechnungen"), ("netz", "rechnungen"), ("amt.", "arbeitsamt"), ("reise", "Reisen")]); ps, rest = S.plan(s, self.a); self.assertEqual([(p["name"], p["fid"], sum(len(g["ids"]) for g in p["senders"])) for p in ps], [("Arbeitsamt", amt, 1), ("Rechnungen", None, 6)]); self.assertEqual(rest, 5)
        self.assertEqual(self.made, [], "der Plan ändert nichts"); self.assertTrue(all(self.where(i) == self.fo[self.a] for i in r + r2 + am)); t = self.f.got[0][2]; self.assertEqual(t["output_config"]["format"]["schema"], S.SCHEMA); self.assertNotIn("Kannst du das Angebot", json.dumps(t, ensure_ascii=False), "kein Mailtext"); self.assertEqual(len(self.f.got), 1)
        n, new = S.apply(s, self.a, [dict(p, mode="auto" if p["name"] == "Rechnungen" else "ask") for p in ps]); self.assertEqual((n, new, self.made), (7, ["Rechnungen"], [("create", ("Rechnungen",))])); f = S.folders(s, self.a)["Rechnungen"]; self.assertEqual({self.where(i) for i in r + r2}, {f}); self.assertEqual((S.mode(s, f), S.mode(s, amt)), ("auto", "ask")); self.assertEqual(s.one("SELECT COUNT(*) FROM ops WHERE op='move'")[0], 7); self.assertEqual({self.where(i) for i in wenig}, {self.fo[self.a]})
        self.assertEqual(S.undo(s), 7); self.assertEqual({self.where(i) for i in r + r2 + am}, {self.fo[self.a]}); self.assertEqual(S.undo(s), 0); self.assertIn("Rechnungen", S.folders(s, self.a)); self.assertEqual(S.known(s, self.a, "rechnung@strom.example"), (None, False))

    def test_was_bleibt(self):
        s = self.s; self.f.answer = smart([("", "Kram")]); ids = self.bulk(12, ("X", "x@x.example")); s.set_flag(ids[0], "flagged", True); s.update("messages", ids[1], pinned=1); s.insert("tasks", title="t", msg_id=ids[2]); s.set_flag(ids[3], "seen", False); s.insert("hints", msg_id=ids[4], status="open"); s.insert("tasks", title="t", msg_id=ids[5], done=1); s.update("messages", ids[6], snooze_until=int(time.time()) + 99)
        ps, rest = S.plan(s, self.a); self.assertEqual(sorted(ps[0]["senders"][0]["ids"]), [ids[5]] + ids[7:]); self.assertEqual(rest, 6); self.assertIn(ids[3], S.plan(s, self.a, unread=True)[0][0]["senders"][0]["ids"])

    def test_ohne_ki(self):
        s = self.s; s.set("ai_accounts", []); f = self.fold("Bank"); [s.move(i, f) for i in self.bulk(4, ("Bank", "b@bank.example"))]; neu = self.bulk(1, ("Bank", "b@bank.example")); self.bulk(9, ("N", "n@n.example")); ps, rest = S.plan(s, self.a); self.assertEqual([(p["name"], p["senders"][0]["ids"]) for p in ps], [("Bank", neu)]); self.assertEqual(rest, 9); self.assertEqual(self.f.got, [])

    def test_newsletter_ohne_ki(self):
        s = self.s; li = {"List-Unsubscribe": "<https://x.example/ab>"}; s.set("ai_kind", "local"); s.set("ai_url", self.f.url); s.set("ai_local", "m"); self.f.answer = smart([("", "Kram")])
        n = self.bulk(6, ("Blatt", "news@blatt.example"), "Angebote der Woche", extra=li); shop = self.bulk(6, ("Shop", "x@shop.example"), "Ihre Rechnung", extra=li); ps, _ = S.plan(s, self.a); by = {p["name"]: p for p in ps}
        self.assertEqual(sorted(by["Newsletter"]["senders"][0]["ids"]), sorted(n)); self.assertEqual(sorted(by["Kram"]["senders"][0]["ids"]), sorted(shop)); self.assertNotIn("blatt", json.dumps(self.f.got)); self.assertIs(self.f.got[-1][2]["think"], False)
        s.set("ai_on", False); self.assertEqual([p["name"] for p in S.plan(s, self.a)[0]], ["Newsletter"], "geht auch ohne KI"); f = self.fold("Werbung"); self.assertEqual(S.plan(s, self.a)[0][0]["fid"], f); self.assertEqual(self.bulk(0, ("", "")), [])

    def test_warum(self):
        s = self.s; self.assertIn("leer", S.why(s, self.a)); self.bulk(6, ("N", "n@n.example"), seen=0); t = S.why(s, self.a); self.assertIn("6 von 6 Mails sind ungelesen", t); self.assertNotIn("nicht eingeschaltet", t); self.assertIn("fand die KI", S.why(s, self.a, True)); s.set("ai_on", False); self.assertIn("nicht eingeschaltet", S.why(s, self.a, True))

    def test_vertraulich(self):
        self.f.answer = smart([("", "Kram")]); self.bulk(6, ("G", "g@g.example"), "Streng geheim", extra={"Sensitivity": "Private"}); self.assertEqual(S.plan(self.s, self.a)[0], []); self.assertEqual(self.f.got, [])

    def test_namen(self):
        for a, b in (("Rechnungen", "Rechnungen"), (" a / b / c ", "a/b"), ("../../etc", "etc"), ("x" * 90, "x" * 40), ('B\n\u202e*%"ö', "B ö"), ("///", ""), (None, "")):
            self.assertEqual(S.clean(a), b)
        s = self.s; self.f.answer = smart([("x@", "Papierkorb"), ("y@", "Gesendet"), ("z@", "INBOX")]); [self.bulk(5, (k, f"{k}@k.example")) for k in "xyz"]; self.assertEqual(S.plan(s, self.a)[0], [], "nie in Systemordner"); self.assertRaises(ValueError, S.ensure, s, self.a, "Papierkorb"); self.assertRaises(ValueError, S.ensure, s, self.a, " / ")
        S.ensure(s, self.a, "Käufe/Amazon"); self.assertEqual([p[0] for _, p in self.made], ["K&AOQ-ufe", "K&AOQ-ufe/Amazon"]); S.ensure(s, self.a, "käufe/amazon"); self.assertEqual(len(self.made), 2)

    def test_unter_posteingang(self):
        s = self.s; s.set(f"delim-{self.b}", "."); s.run("UPDATE folders SET name='INBOX/Trash',path='INBOX.Trash' WHERE id=?", self.p[self.b]); S.ensure(s, self.b, "Bank"); self.assertEqual(self.made, [("create", ("INBOX.Bank",))]); self.assertEqual(list(S.folders(s, self.b)), ["Bank"])

    def test_lernen_und_laufend(self):
        s = self.s; s.set("ai_accounts", []); f = self.fold("News"); s.set("sort_on", True); fr = ("N", "n@n.example"); a, b = self.bulk(2, fr); S.learn(s, a, self.fo[self.a], f); S.set_mode(s, f, "auto"); [c] = self.bulk(1, fr); S.incoming(s, [c]); self.assertEqual(S.of(s, c)["fname"], "News", "einmal gelernt: nur fragen"); S.learn(s, b, self.fo[self.a], f)
        [d] = self.bulk(1, fr, seen=0); S.incoming(s, [d]); self.assertIsNone(S.of(s, d)); self.assertEqual(S.run_ready(s), 0, "ungelesen bleibt"); s.set_flag(d, "seen", True); self.assertEqual(S.run_ready(s, {d}), 0, "geöffnete Mail bleibt"); self.assertEqual(S.run_ready(s), 1); self.assertEqual(self.where(d), f); [e] = self.bulk(1, fr, seen=0); S.incoming(s, [e]); s.set("sort_unread", True); self.assertEqual(S.run_ready(s), 1); self.assertEqual(S.undo(s), 2)
        S.learn(s, a, self.fo[self.a], f); S.learn(s, a, f, self.fo[self.a]); self.assertEqual(S.known(s, self.a, "n@n.example"), (None, False)); S.incoming(s, [a]); self.assertIsNone(S.of(s, a)); S.learn(s, b, self.fo[self.a], self.p[self.a]); self.assertIsNone(s.one("SELECT 1 FROM sortmap")); s.set("sort_on", False); [g] = self.bulk(1, fr); S.incoming(s, [g]); self.assertIsNone(s.one("SELECT 1 FROM sorts WHERE msg_id=?", g))
        s.set("sort_on", True); S.remember(s, self.a, "n@n.example", f); S.incoming(s, [g]); S.drop(s, g); self.assertIsNone(S.of(s, g)); self.assertIsNone(s.one("SELECT 1 FROM sortmap"))

    def test_laufend_mit_ki(self):
        s = self.s; s.set("sort_on", True); r, n = self.fold("Rechnungen"), self.fold("News"); S.set_mode(s, n, "auto"); self.f.answer = smart([("strom", "Rechnungen"), ("news", "News"), ("neu", "Ganz neu")]); ids = [self.bulk(1, (k, f"x@{k}.example"))[0] for k in ("strom", "news", "neu", "eva")]; S.incoming(s, ids); self.assertEqual(S.judge(s), 2); self.assertEqual(len(self.f.got), 1); self.assertEqual([x[0] for x in s.all("SELECT status FROM sorts ORDER BY id")], ["open", "ready", "none", "none"]); self.assertEqual([p["name"] for p in S.open_plan(s, self.a)], ["Rechnungen"]); self.assertEqual(S.run_ready(s), 1); self.assertEqual(self.where(ids[1]), n)
        self.f.answer = "quatsch"; [i] = self.bulk(1, ("w", "w@w.example")); S.incoming(s, [i]); [S.judge(s) for _ in range(5)]; self.assertEqual(s.one("SELECT status FROM sorts WHERE msg_id=?", i)[0], "none"); self.f.code = 401; [i] = self.bulk(1, ("v", "v@w.example")); S.incoming(s, [i]); self.assertRaises(ki.Pause, S.judge, s); self.assertEqual(s.one("SELECT status FROM sorts WHERE msg_id=?", i)[0], "wait")

    def test_lokal_und_viele(self):
        s = self.s; s.set("ai_kind", "local"); s.set("ai_url", self.f.url); s.set("ai_local", "m"); [self.bulk(1, (f"F{i}", f"f{i}@x.example")) for i in range(45)]; self.f.answer = smart([("", "Alles")]); ps, _ = S.plan(s, self.a); self.assertEqual(len(ps[0]["senders"]), 45); self.assertEqual(len(self.f.got), 3); self.assertIn("Alles", self.f.got[-1][2]["messages"][1]["content"].split("\n")[0])


class Gui(B):
    def test_ablauf(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication, QInputDialog, QToolButton
        from shiboken6 import isValid
        from zugpost import app as A, ui_sort as O
        q = QApplication.instance() or QApplication([]); err, said, hook = [], [], sys.excepthook; sys.excepthook = lambda *a: (err.append(a), traceback.print_exception(*a)); O.tell = lambda p, t, x, bad=False: said.append(x); s = self.s; s.set("module", 0); A.apply_theme("light"); amt = self.fold("Arbeitsamt")
        r = self.bulk(6, ("Strom AG", "r@strom.example")); n = self.bulk(5, ("Blatt", "n@news.example")); a = self.bulk(1, ("Amt", "p@amt.example")); self.f.answer = smart([("strom", "Rechnungen"), ("news", "Newsletter"), ("amt.", "Arbeitsamt")]); w = A.Main(s); w.show(); w.engine.sync = lambda *a: None; w.engine.push_soon = lambda *a: None

        def until(f, t=30):
            e = time.time() + t
            while not f():
                self.assertLess(time.time(), e, "Zeit abgelaufen"); QTest.qWait(20)
        try:
            d = O.SortDialog(w); pick = lambda t: next(i for i in d.tops() if i.data(0, Qt.UserRole) == t); self.assertFalse(d.b_ok.isEnabled()); d.b_go.click(); until(lambda: d.tops()); self.assertEqual([i.text(0) for i in d.tops()], ["Arbeitsamt", "Newsletter   (neu)", "Rechnungen   (neu)"]); self.assertEqual(d.b_ok.text(), "12 Mails einsortieren")
            d.t.setCurrentItem(pick("Newsletter")); d.put(d.t.currentItem(), "Papierkorb"); self.assertTrue(said); d.put(pick("Newsletter"), "Zeitung"); d.put(pick("Zeitung"), "zeitung"); self.assertEqual(len(d.tops()), 3); d.put(pick("Arbeitsamt").child(0), "zeitung"); self.assertEqual(len(d.tops()), 2); d.fill_to(); self.assertTrue(d.m_to.actions()); x = next(i for i in d.tops() if i.childCount() == 2); amt_i = next(x.child(k) for k in range(2) if x.child(k).data(0, Qt.UserRole)["sender"] == "p@amt.example"); amt_i.setCheckState(0, Qt.Unchecked); self.assertEqual(d.b_ok.text(), "11 Mails einsortieren")
            z = x.data(0, Qt.UserRole); O.pick(d.t.itemWidget(x, 2), "auto"); d.b_ok.click(); until(lambda: self.where(n[0]) != self.fo[self.a] and self.where(r[0]) != self.fo[self.a] and not isValid(d)); have = S.folders(s, self.a); self.assertEqual({self.where(i) for i in n}, {have[z]}); self.assertEqual({self.where(i) for i in r}, {have["Rechnungen"]}); self.assertEqual(self.where(a[0]), self.fo[self.a]); self.assertTrue(s.get("sort_on")); self.assertEqual(S.mode(s, have[z]), "auto")
            O.undo(w); self.assertEqual({self.where(i) for i in n + r}, {self.fo[self.a]})
            # Leiste über der Mail und laufender Betrieb
            w.mail.select_key(["unified"]); S.remember(s, self.a, "p@amt.example", amt); [k, k2] = self.bulk(2, ("Amt", "p@amt.example"), "Neu", seen=0); S.incoming(s, [k, k2]); w.hints_changed(); w.mail.go(k); self.assertIsNotNone(w.mail.reader.sow); b = lambda t: next(x for x in w.mail.reader.sow.findChildren(QToolButton) if x.text() == t); b("Verschieben").click(); self.assertEqual(self.where(k), amt); w.mail.undo(); self.assertEqual(self.where(k), self.fo[self.a]); w.mail.go(k2); QTest.qWait(30); self.assertIsNotNone(w.mail.reader.sow)
            d = O.SortDialog(w, True); self.assertEqual([i.data(0, Qt.UserRole) for i in d.tops()], ["Arbeitsamt"]); d.close(); b("Hier lassen").click(); self.assertIsNone(w.mail.reader.sow); S.remember(s, self.a, "p@amt.example", amt, 2); S.set_mode(s, amt, "auto"); [m, m2] = self.bulk(2, ("Amt", "p@amt.example"), "Auto"); S.incoming(s, [m, m2]); w.mail.reload(); w.mail.go(m); w.engine.sort_ready(); self.assertEqual((self.where(m), self.where(m2)), (self.fo[self.a], amt), "geöffnete Mail bleibt")
            st = A.Settings(w, "Sortieren"); st.show(); st.close(); A.apply_theme("dark"); d = O.SortDialog(w); d.close(); from PySide6.QtWidgets import QMenu; g = QMenu(); O.fill_menu(w, g); self.assertEqual(len([x for x in g.actions() if not x.isSeparator()]), 4); self.f.code = 401; self.bulk(5, ("Q", "q@q.example")); d = O.SortDialog(w); d.b_go.click(); until(lambda: "Schlüssel" in d.st.text()); d.close(); self.assertEqual(err, [])
        finally:
            sys.excepthook = hook; w.quit()


if __name__ == "__main__":
    unittest.main()
