"""Updates, Google-Anmeldung, KI und Sortieren in der App: python android/tests/test_assist.py [Browser] [Bilderordner]"""
import base64, datetime, hashlib, http.server, json, os, re, sys, tempfile, threading, time, urllib.parse, urllib.request
from pathlib import Path
HERE = Path(__file__).resolve().parent; os.environ["ZUGPOST_ANDROID"] = "1"; sys.path[:0] = [str(HERE), str(HERE.parent.parent), str(HERE.parent.parent / "tests")]
import types
import dev
K = sys.modules["keyring"]


class Gcm:  # nur die Schnittstelle, Sicherungen prüft der andere Test
    pass


K.Gcm = Gcm
from playwright.sync_api import sync_playwright
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from zugpost import gcal, ki, mailutil as mu, net, update as U
from fake_mail import Box, Server
from zpdroid import api
PORT = 8791; B = dev.Bridge(); api.start(B, tempfile.mkdtemp()); s = lambda: api.A.s; SHOT = Path(sys.argv[2]) if len(sys.argv) > 2 else None
V = Server("ordner"); ME = "kim@firma.example"; V.boxes[ME] = Box("INBOX", "Sent", "Drafts", "Trash", "Junk", "Archive", "Rechnungen"); V.sendas = True
APK = os.urandom(400_000); KEY = Ed25519PrivateKey.generate(); U.KEY = base64.b64encode(KEY.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode(); seen = []


class H(http.server.BaseHTTPRequestHandler):
    """GitHub, Claude und Google in einem"""
    ver = apk = "99.1.0"; bad = False; prompts = []

    def log_message(self, *a): pass

    def out(self, b, c=200):
        b = b if isinstance(b, bytes) else json.dumps(b).encode(); self.send_response(c); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        u = f"http://127.0.0.1:{self.server.server_port}"; n = f"Zugpost-{H.apk}-Android.apk"
        if self.path == "/latest":
            return self.out({"tag_name": "v" + H.ver, "body": f"## {H.ver}\n\n### Neu\n\n- Updates in der App\n\n## 0.0.1\n\n- Uralt", "assets": [{"name": n, "size": len(APK), "browser_download_url": u + "/d/" + n}, {"name": "Zugpost" + U.SIGN, "browser_download_url": u + "/d/s" + U.SIGN}]})
        if self.path.endswith(U.SIGN):
            t = json.dumps(dict(version=H.ver, dateien={n: dict(sha256=hashlib.sha256(APK).hexdigest(), groesse=len(APK))})); return self.out(dict(inhalt=t + (" " if H.bad else ""), signatur=base64.b64encode(KEY.sign(U.MARK + t.encode())).decode()))
        self.out(APK)

    def do_POST(self):
        b = self.rfile.read(int(self.headers["content-length"]))
        if self.path == "/token":
            f = dict(urllib.parse.parse_qsl(b.decode())); seen.append(f); return self.out(dict(access_token=f"tok:{ME}", refresh_token="R1", expires_in=3600, scope=gcal.MAIL))
        j = json.loads(b); H.prompts.append(j); p = j["messages"][-1]["content"]; j["format"] = j["output_config"]["format"]["schema"]; assert self.headers["Authorization"] == "Bearer sk-ant-probe"
        if "gruppen" in j["format"]["properties"]:
            r = dict(gruppen=[dict(nr=int(m[1]), ordner="Newsletter" if "news" in m[2] else "") for m in re.finditer(r"(?m)^(\d+)\. (.*)$", p)])
        else:
            r = dict(gemeint=True, aufgabe="bitte" in p.lower(), titel="Angebot prüfen", frist="", wichtigkeit="hoch", grund="Lena bittet dich um eine Rückmeldung.")
            if "Vereinsheim" in p:
                r.update(termin=True, beginn=(datetime.date.today() + datetime.timedelta(days=3)).isoformat() + "T15:00", ende="", ort="Vereinsheim", titel="Schlüssel holen", grund="Miriam schlägt einen Tag vor.")
        self.out({"content": [{"type": "text", "text": json.dumps(r)}], "stop_reason": "end_turn", "usage": {"input_tokens": 1000, "output_tokens": 100}})


F = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); F.daemon_threads = True; threading.Thread(target=F.serve_forever, daemon=True).start(); BASE = f"http://127.0.0.1:{F.server_port}"; U.API, U.FILES, gcal.TOKEN = BASE + "/latest", BASE + "/d/", BASE + "/token"; ki.API = BASE + "/v1/messages"
net.PRESETS["firma.example"] = ("127.0.0.1", V.ports[0], "none", "127.0.0.1", V.ports[1], "none"); put = lambda subj, text, frm, fl="", **k: V.boxes[ME].add("INBOX", mu.build(frm, [("Kim", ME)], [], [], subj, text, **k).as_bytes(), fl)
threading.Thread(target=dev.serve, args=(PORT, B), daemon=True).start(); time.sleep(.5); api.A.m.emit("busy", False); done = 0


def until(f, n=12):
    e = time.time() + n
    while time.time() < e:
        try:
            r = f()
            if r: return r
        except Exception: pass
        time.sleep(.1)
    raise AssertionError("Zeit abgelaufen: Zeile " + str(sys._getframe(1).f_lineno))


def ok(x, t):
    global done
    assert x, t
    done += 1


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=sys.argv[1] if len(sys.argv) > 1 else None, args=["--no-sandbox"]); errs = []; c = b.new_context(viewport=dict(width=412, height=860), device_scale_factor=2, has_touch=True, is_mobile=True, locale="de-DE", timezone_id="Europe/Berlin"); x = c.new_page(); x.set_default_timeout(8000); x.on("pageerror", lambda e: errs.append(str(e))); x.goto(f"http://127.0.0.1:{PORT}/")
    T = lambda t, **k: x.get_by_text(t, **k).first; R = lambda r, n, **k: x.get_by_role(r, name=n, **k).first; home = lambda: x.evaluate("while(stack.length)stack[stack.length-1].close();module(0)"); shot = lambda n: SHOT and (time.sleep(.3), x.screenshot(path=str(SHOT / f"app17-{n}.png")))
    # Google: Zugangsdatei wählen, im Browser anmelden, Konto prüfen
    R("button", "Konto einrichten").click(); R("menuitem", re.compile("E-Mail-Konto")).click(); g = "Settings.accForm.g"; until(lambda: x.evaluate(f"!!{g}")); real = api.F["discover"]; api.F["discover"] = lambda email: dict(kind="google", imap_host="127.0.0.1", imap_port=V.ports[0], imap_sec="none", smtp_host="127.0.0.1", smtp_port=V.ports[1], smtp_sec="none", domain="x")
    x.evaluate("""()=>{const f=Settings.accForm;for(const q of [f.isec,f.ssec])q.append(new Option('none','none'))}"""); x.locator("input[type=email]").fill(ME); x.locator("input[type=email]").blur(); T("Stattdessen über Google anmelden").click(); T("Dafür brauchst du einmalig").wait_for(); ok(R("button", re.compile("Prüfen")).is_disabled(), "ohne Anmeldung kein Speichern"); shot("google")
    f = api.stash("client.json", "application/json", json.dumps({"installed": {"client_id": "id1", "client_secret": "geheim1"}}).encode()); x.evaluate("f=>{window.devFiles=[f]}", f); R("button", "Zugangsdatei wählen").click(); R("button", "Über Google anmelden").wait_for(); ok(not os.path.exists(f["path"]), "Zugangsdatei wieder gelöscht")
    R("button", "Über Google anmelden").click(); url = until(lambda: x.evaluate("(sysLog.filter(l=>l[0]=='url'&&/accounts.google/.test(l[1].url)).pop()||[0,{}])[1].url")); q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query)); ok(q["scope"] == gcal.MAIL and q["login_hint"] == ME, "nur Zugriff auf Gmail"); ok(x.evaluate("sysLog.some(l=>l[0]=='hold'&&l[1].on)"), "Dienst hält die Anmeldung wach")
    try: urllib.request.urlopen(q["redirect_uri"] + "/?state=falsch&code=1")
    except urllib.error.HTTPError as e: ok(e.code == 400, "falscher Zustand abgelehnt")
    ok(not api.A.g["token"], "noch nicht angemeldet"); [put(f"Ausgabe {i}", "Neues", ("Garten News", "news@garten.example"), fl="\\Seen") for i in range(6)]; put("Rechnung 1", "x", ("Strom", "rechnung@strom.example")); urllib.request.urlopen(q["redirect_uri"] + f"/?state={q['state']}&code=C1").read()
    a = until(lambda: s().one("SELECT * FROM accounts WHERE auth='google'")); ok(seen[0]["code"] == "C1" and seen[0]["code_verifier"], "PKCE"); ok(json.loads(net.secret_get(f"oauth-{a['id']}"))["refresh_token"] == "R1", "Anmeldung gespeichert"); ok(x.evaluate("sysLog.some(l=>l[0]=='hold'&&!l[1].on)"), "Dienst wieder normal"); api.F["discover"] = real; until(lambda: s().one("SELECT COUNT(*) FROM messages")[0] == 7); home()
    # KI: Schlüssel, Test, Vorschlag, anlegen, zurücknehmen
    x.evaluate("void Settings.ai()"); R("combobox", re.compile("")).wait_for(); ok("Ollama" not in x.locator(".page").inner_text(), "keine lokale KI in der App"); x.get_by_placeholder(re.compile("sk-ant")).fill("sk-ant-probe")
    until(lambda: x.locator(".sw1 input").count() > 2); x.locator(".sw1 input").nth(1).check(); x.locator(".sw1 input").nth(0).check(); until(lambda: s().get("ai_on") and s().get("ai_accounts") == [a["id"]]); R("button", "Speichern und testen").click(); T("Funktioniert. Die Testmail ergab").wait_for(); done += 1; x.locator(".page .body").evaluate("e=>e.scrollTop=0"); shot("ki"); home()
    put("Angebot", "Hallo Kim,\n\nkannst du bitte das Angebot prüfen?\n\nLena", ("Lena Voss", "lena@voss.example")); put("Info", "Nur zur Kenntnis, Kim.", ("Bo", "bo@x.example")); api.A.m.sync(); until(lambda: s().one("SELECT 1 FROM hints WHERE status='open'")); ok(s().one("SELECT COUNT(*) FROM hints WHERE status='open'")[0] == 1, "nur die Bitte"); api.A.m.emit("changed"); time.sleep(.6)
    T("Angebot").click(); T("Lena bittet dich").wait_for(); shot("vorschlag"); R("button", "Aufgabe anlegen").click(); T("Aufgabe angelegt: Angebot prüfen").wait_for(); ok(s().one("SELECT title,priority FROM tasks")["priority"] == 1, "Aufgabe"); R("button", "Rückgängig").last.click(); until(lambda: not s().one("SELECT 1 FROM tasks")); done += 1; home()
    s().run("UPDATE hints SET status='open' WHERE msg_id=(SELECT id FROM messages WHERE subject='Angebot')"); x.evaluate("module(3)"); T("Vorschläge der KI (1)").wait_for(); shot("aufgaben"); R("button", "Bearbeiten").click(); x.locator(".page input").first.fill("Angebot Zaun prüfen"); R("button", "Speichern").click(); until(lambda: s().one("SELECT 1 FROM tasks WHERE title='Angebot Zaun prüfen'") and s().one("SELECT 1 FROM hints WHERE status='done'")); until(lambda: x.locator(".aibox").count() == 0); done += 1
    # Termin: auf Knopfdruck prüfen, Formular ist ausgefüllt, eingetragen wird erst mit „Speichern“
    put("Schlüssel", "Hallo Kim, holst du den Schlüssel am Mittwoch um 15 Uhr im Vereinsheim ab?", ("Miriam", "miriam@verein.example")); s().set("ai_since", int(time.time()) + 999); api.A.m.sync(); until(lambda: s().one("SELECT 1 FROM messages WHERE subject='Schlüssel'")); home(); x.evaluate("module(3)"); R("button", "Mails auf Aufgaben und Termine prüfen").click(); T("Mails der letzten 7 Tage").click(); T("1 Vorschlag gefunden").wait_for(); shot("pruefen"); R("button", "OK").click()
    T("Termin " + ki.WD[(datetime.date.today() + datetime.timedelta(days=3)).weekday()][:2]).wait_for(); shot("termin"); R("button", "Termin eintragen").click(); until(lambda: x.locator(".page input").first.input_value() == "Schlüssel holen"); ok(x.locator(".page input[type=time]").first.input_value() == "15:00", "Uhrzeit"); ok(not s().one("SELECT 1 FROM events"), "noch nicht eingetragen"); R("button", "Speichern").click(); T("Termin gespeichert").wait_for(); until(lambda: s().one("SELECT 1 FROM hints WHERE kind='event' AND status='done'")); done += 1; s().set("ai_since", 0); home()
    # Verknüpfte Mail: Zeile im Termin und in der Aufgabe, Rückverweis über der Mail, Hinweis beim Löschen
    mid = s().one("SELECT id FROM messages WHERE subject='Schlüssel'")[0]; e = s().one("SELECT * FROM dlinks"); ok(e and e["mail"] == "Miriam · Schlüssel", "Termin im Gerätekalender kennt seine Mail"); id, key = f"d{e['event']}", str(json.loads(B.cal_event(e["event"]))["start"]); ok(api.event_get(id, key)["mail"]["id"] == mid, "Mail gefunden")
    x.evaluate("([id,key])=>void Cal.openEv({id,key,color:'#888'})", [id, key]); T("Miriam · Schlüssel").wait_for(); shot("termin-mail"); T("Miriam · Schlüssel").click(); T("Termin: Schlüssel holen").wait_for(); shot("mail-termin"); R("button", "Öffnen").last.click(); until(lambda: x.get_by_text("Mail dazu").count() > 1); done += 1; home()
    v = api.event_get(id, key); lok = next(c["id"] for c in api.calendars()["list"] if c["id"][0] == "l" and c["write"]); api.event_save(dict(v, cal=lok)); l = s().one("SELECT * FROM events WHERE summary='Schlüssel holen'"); ok(l["mail"] == e["mail"] and not s().one("SELECT 1 FROM dlinks"), "Kalenderwechsel nimmt die Mail mit")
    v = api.event_get(f"l{l['id']}"); api.event_save(dict(v, title="Schlüssel abholen")); ok(s().one("SELECT mail FROM events WHERE summary='Schlüssel abholen'")[0] == e["mail"], "Bearbeiten behält die Mail"); ok(any("Termin: Schlüssel abholen" in b["text"] for b in api.message(mid, False, False)["bars"]), "Rückverweis"); ok(api.event_from_mail(mid)["from"] == mid, "Von Hand erstellt"); s().run("DELETE FROM events")
    tid = api.task_save(dict(title="Zurückbringen", msg_id=mid)); ok(next(t for t in api.tasks() if t["id"] == tid)["link"]["id"] == mid, "Aufgabe kennt ihre Mail"); x.evaluate("module(3)"); T("Zurückbringen").click(); T("Mail dazu").wait_for(); shot("aufgabe-mail"); home(); r = api.act("trash", [mid]); ok("Zurückbringen" in r["hint"], "Hinweis beim Löschen"); api.undo(); s().run("DELETE FROM tasks WHERE id=?", tid)
    # Post scannen: Formular mit erkanntem Text, Ablage im Ordner „Post“, Vorschlag der KI
    f = api.stash("Scan.pdf", "application/pdf", b"%PDF-1.4 Probe"); x.evaluate("f=>{window.devScan={path:f.path,lines:[[['Bitte zahlen Sie bis 15. Januar.',80,400,700,420],['Zimmer 3',600,130,700,150],['Herrn Kim',80,132,200,152],['Musterweg 1',80,160,220,180],['Auskunft Frau Beispiel',600,160,900,180],['Telefon 5550',600,190,800,210],['Stadtwerke Lindental',80,40,400,60]]],pages:2,size:f.size}}", f); home(); shot("schreiben"); R("button", "Post scannen").click(); until(lambda: x.locator(".page input").first.input_value() == "Stadtwerke Lindental"); shot("scan"); R("button", "Ablegen").click(); T("In „Post“ abgelegt").wait_for(); until(lambda: len(V.boxes[ME].f.get("Post", {})) == 1); m = s().one("SELECT m.*,f.name FROM messages m JOIN folders f ON f.id=m.folder_id WHERE f.name='Post'"); ok(m["subject"] == "Post: Stadtwerke Lindental" and m["has_att"], "Brief abgelegt"); until(lambda: s().one("SELECT 1 FROM hints WHERE msg_id=? AND status='open'", m["id"])); until(lambda: "eingescannter Brief" in json.dumps(H.prompts[-1], ensure_ascii=False)); done += 1; s().run("UPDATE hints SET status='drop' WHERE msg_id=?", m["id"])
    r = json.loads(api.call("scan_save", json.dumps(dict(path="/etc/passwd", text="", title="x", account=a["id"])))); ok(not r["ok"], "nur eigene Dateien"); home()
    # Hinweis unter eigenen Mails, Widerspruch
    x.evaluate("void Compose.open({to:'bo@x.example'})"); until(lambda: "KI-Modell" in x.locator("#ed").inner_text()); done += 1; shot("hinweis"); home(); x.get_by_role("button", name="Verwerfen").count() and R("button", "Verwerfen").click(); n = len(H.prompts); put("Lieber nicht", "Kannst du bitte antworten? Keine KI gewünscht.", ("Ute", "ute@x.example")); api.A.m.sync(); until(lambda: s().get("ai_optout") == ["ute@x.example"]); ok(len(H.prompts) == n, "nichts an die KI"); r = json.loads(api.call("ai_set", json.dumps(dict(key="ai_notice", value="Hier hilft eine KI.")))); ok(not r["ok"], "Hinweis braucht den Satz")
    # Ist die KI nicht erreichbar, wartet die Mail
    ki.API = "http://127.0.0.1:9/"; put("Noch was", "Kim, bitte bis morgen.", ("Lena Voss", "lena@voss.example")); api.A.m.sync(); until(lambda: api.A.m.ai_state); ok(s().one("SELECT status FROM hints ORDER BY id DESC")[0] == "wait", "wartet"); ki.API = BASE + "/v1/messages"; api.A.m.ai_reset(); until(lambda: s().one("SELECT status FROM hints ORDER BY id DESC")[0] == "open"); done += 1
    # Einstellungen mit lokaler KI, etwa aus einer Sicherung vom PC: aus, statt ungefragt zu Claude zu wechseln
    q = api.Store(tempfile.mkdtemp()); q.set("ai_on", True); q.set("ai_kind", "local"); q.set("ai_own", True); m = api.Motor(q, B); ok((q.get("ai_on"), q.get("ai_kind"), q.get("ai_own")) == (False, "claude", False), "lokale KI aus"); m.stop.set(); m.kick.set()
    # Sortieren: Vorschlag, anlegen, rückgängig, neue Mail
    s().run("UPDATE messages SET seen=1"); home(); x.evaluate("Sorter.open()"); R("button", "Vorschläge machen").click(); T("wird neu angelegt").wait_for(); shot("sortieren"); ok("Newsletter" not in V.boxes[ME].f, "vorher nichts angelegt"); ok(not any("Neues" in json.dumps(q) for q in H.prompts if "gruppen" in json.dumps(q["format"])), "KI sieht beim Sortieren keinen Text"); T("Newsletter").click(); T("Garten News").wait_for(); x.locator(".card.p select").select_option("auto"); R("button", "6 Mails einsortieren").click(); T("6 Mails einsortiert.").wait_for(); until(lambda: len(V.boxes[ME].f.get("Newsletter", {})) == 6); done += 1
    R("button", "Rückgängig").click(); T("6 Mails zurückgelegt").wait_for(); until(lambda: len(V.boxes[ME].f["Newsletter"]) == 0); done += 1; home()
    fid = s().one("SELECT id FROM folders WHERE name='Rechnungen'")[0]; i = s().one("SELECT id FROM messages WHERE subject='Rechnung 1'")[0]; api.F["act"]("move", [i], fid); ok(s().one("SELECT folder_id FROM sortmap WHERE sender='rechnung@strom.example'")[0] == fid, "gelernt"); s().set("sort_on", True); put("Rechnung 2", "x", ("Strom", "rechnung@strom.example")); api.A.m.sync(); T("Rechnung 2").click(); T("In „Rechnungen“ einsortieren?").wait_for(); R("button", "Immer „Rechnungen“").click(); until(lambda: len(V.boxes[ME].f["Rechnungen"]) == 2); done += 1; x.evaluate("void Settings.sorting()"); T("rechnung@strom.example").wait_for(state="attached"); shot("sortier-einstellungen"); home()
    # Besprechung beitreten, Link-Warnung
    ics = "BEGIN:VCALENDAR\nMETHOD:REQUEST\nBEGIN:VEVENT\nUID:z1\nSUMMARY:Planung\nLOCATION:https://us02web.zoom.us/j/1?pwd=a\nORGANIZER:mailto:lena@voss.example\nDTSTART:20270112T090000Z\nDTEND:20270112T100000Z\nEND:VEVENT\nEND:VCALENDAR"; put("Einladung Zoom", "x", ("Lena Voss", "lena@voss.example"), calendar=(ics, "REQUEST")); put("Falle", "x", ("Bank", "b@boese.example"), html_body="<a href='https://boese.example/x'>www.bank.example</a>"); api.A.m.sync(); T("Einladung Zoom").click(); R("button", "Zoom-Besprechung beitreten").click(); until(lambda: x.evaluate("sysLog.some(l=>l[0]=='url'&&l[1].url=='https://us02web.zoom.us/j/1?pwd=a')")); done += 1; home()
    T("Falle").click(); x.frame_locator("iframe").locator("a").click(); T("Vorsicht bei diesem Link").wait_for(); ok("boese.example" in x.locator(".dlg").inner_text(), "Ziel genannt"); shot("link"); R("button", "Abbrechen").click(); home()
    # Updates
    x.reload(); T("Version 99.1.0 ist da").wait_for(timeout=15000); ok(T("Updates in der App").count() and not x.get_by_text("Uralt").count(), "nur neue Abschnitte"); shot("update"); R("button", "Überspringen").click(); s().set("update_seen", 0); x.evaluate("void Update.start()"); T("Version 99.1.0 ist da").wait_for(); x.evaluate("window.R0=raw;devSys=(o=>async(f,a)=>{sysLog.push([f,a]);if(f=='install'){window.nn=(window.nn||0)+1;return nn==1?'ask':true}return o(f,a)})(devSys)"); R("button", "Herunterladen").click(); T("Installation erlauben").wait_for(); R("button", "Weiter").click(); until(lambda: x.evaluate("sysLog.filter(l=>l[0]=='install').length") == 2); f = x.evaluate("sysLog.filter(l=>l[0]=='install').pop()[1].path"); ok(Path(f).read_bytes() == APK and os.path.realpath(f).startswith(os.path.realpath(api.A.cache)), "geladene Datei stimmt"); home()
    H.bad = True; r = json.loads(api.call("update_check")); ok(not r["ok"] and "Signatur" in r["error"], "falsche Signatur"); H.bad = False; H.apk = U.VERSION; ok(json.loads(api.call("update_check"))["data"]["version"] == "", "keine neuere App trotz neuerer PC-Version"); H.apk = "99.1.0"; x.evaluate("void setting('update_start',false)"); time.sleep(.3); s().set("update_seen", 0); ok(api.F["update_check"](True) is None, "abgeschaltet")
    # Tablet dunkel
    c2 = b.new_context(viewport=dict(width=1280, height=800), color_scheme="dark", locale="de-DE", timezone_id="Europe/Berlin"); x = c2.new_page(); x.on("pageerror", lambda e: errs.append(str(e))); x.goto(f"http://127.0.0.1:{PORT}/"); x.locator(".mr", has_text="Noch was").click(); T("Lena bittet dich").wait_for(); shot("tablet"); x.evaluate("module(3)"); T("Vorschläge der KI").wait_for(); shot("tablet-aufgaben"); b.close(); ok(not errs, errs)
V.stop(); print("OK", done, "Prüfungen")
