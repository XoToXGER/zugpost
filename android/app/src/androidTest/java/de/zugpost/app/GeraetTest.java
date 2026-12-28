package de.zugpost.app;

import static org.junit.Assert.*;
import android.app.*;
import android.content.*;
import android.graphics.Bitmap;
import android.util.Log;
import android.net.Uri;
import android.os.*;
import android.provider.CalendarContract.*;
import android.service.notification.StatusBarNotification;
import android.webkit.WebView;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import com.chaquo.python.*;
import java.io.*;
import java.util.concurrent.*;
import org.json.*;
import org.junit.*;
import org.junit.runner.RunWith;
import org.junit.runners.MethodSorters;

/** Läuft auf einem echten Android: Kern, Schlüsselspeicher, Kalender, Benachrichtigungen, Oberfläche */
@RunWith(AndroidJUnit4.class) @FixMethodOrder(MethodSorters.NAME_ASCENDING)
public class GeraetTest {
    static Instrumentation in; static Context c; static Core k; static Activity act;

    @BeforeClass public static void auf() throws Exception {
        in = InstrumentationRegistry.getInstrumentation(); c = in.getTargetContext(); String p = c.getPackageName();
        for (String x : new String[]{"READ_CALENDAR", "WRITE_CALENDAR", "READ_CONTACTS"}) in.getUiAutomation().grantRuntimePermission(p, "android.permission." + x);
        if (Build.VERSION.SDK_INT >= 33) in.getUiAutomation().grantRuntimePermission(p, "android.permission.POST_NOTIFICATIONS");
        k = Core.get(c); k.api();
    }
    static String sh(String s) throws Exception { try (InputStream i = new ParcelFileDescriptor.AutoCloseInputStream(in.getUiAutomation().executeShellCommand(s))) { return new String(MainActivity.bytes(i)); } }
    static JSONObject o() { return new JSONObject(); }
    static Object call(String f, JSONObject a) throws Exception { JSONObject r = new JSONObject(k.call(f, a.toString())); assertTrue(f + ": " + r.optString("error"), r.getBoolean("ok")); return r.opt("data"); }
    interface Ask { boolean ok() throws Exception; }
    static void until(String t, Ask a) throws Exception { for (int i = 0; i < 200; i++) { if (a.ok()) return; Thread.sleep(150); } fail(t); }
    static PyObject py(String code) { PyObject g = Python.getInstance().getModule("__main__").get("__dict__"); Python.getInstance().getBuiltins().callAttr("exec", code, g); return g; }
    static File asset(String n) throws Exception { File f = new File(k.cache(), "in/" + n); f.getParentFile().mkdirs(); try (InputStream i = in.getContext().getAssets().open(n); OutputStream q = new FileOutputStream(f)) { MainActivity.copy(i, q); } return f; }
    static String js(String s) throws Exception { CompletableFuture<String> f = new CompletableFuture<>(); in.runOnMainSync(() -> ((WebView) ((android.view.ViewGroup) ((android.view.ViewGroup) act.findViewById(android.R.id.content)).getChildAt(0)).getChildAt(0)).evaluateJavascript(s, f::complete)); return f.get(20, TimeUnit.SECONDS); }
    static void bild(String n) throws Exception { Thread.sleep(4000); Bitmap b = in.getUiAutomation().takeScreenshot(); File d = c.getExternalFilesDir("bilder"); d.mkdirs(); try (OutputStream q = new FileOutputStream(new File(d, n + ".jpg"))) { b.compress(Bitmap.CompressFormat.JPEG, 82, q); } }

    @Test public void a_kern() throws Exception {
        py("from zugpost import net\nfrom zugpost.plat import ANDROID\nassert ANDROID\nassert net.secret_set('probe','geheim äöü €'), 'Schluesselspeicher'\nnet._memory.clear()\nassert net.secret_get('probe')=='geheim äöü €'\nnet.secret_del('probe')\nassert net.secret_get('probe') is None\nimport ssl,sqlite3,hashlib\nssl.create_default_context()\nassert ssl.create_default_context().cert_store_stats()['x509_ca']>0 or ssl.get_default_verify_paths().cafile, 'Zertifikate'\nimport datetime\nfrom zugpost import ical\nassert ical.local_tz_name()!='' ");
        for (String f : c.getSharedPreferences("geheim", 0).getAll().keySet()) assertFalse(String.valueOf(c.getSharedPreferences("geheim", 0).getString(f, "")).contains("geheim"));
        String z = java.util.TimeZone.getDefault().getID(); assertEquals(z, py("from zugpost import ical as I\nTZN=I.local_tz_name()").callAttr("get", "TZN").toString());
    }

    @Test public void b_sicherungVomPc() throws Exception {
        String p = asset("pc.zugpost").getPath(); assertTrue(((JSONObject) call("restore", o().put("path", p))).getBoolean("password")); assertFalse(new JSONObject(k.call("restore", o().put("path", p).put("password", "falsch falsch").toString())).getBoolean("ok"));
        assertTrue(((JSONObject) call("restore", o().put("path", p).put("password", "Garten Zaun Leiter"))).getBoolean("done")); assertTrue(call("notes", o()).toString().contains("Vom PC")); JSONObject li = (JSONObject) call("list", o().put("q", "Hochbeete")); assertTrue(li.toString() + py("import sqlite3\nfrom zpdroid import api as q\nW=str([tuple(r) for r in q.A.s.all('SELECT rowid,substr(subject,1,20) FROM fts LIMIT 4')])+sqlite3.sqlite_version").callAttr("get", "W"), li.getJSONArray("rows").length() > 0);
        JSONObject b = (JSONObject) call("backup", o()); assertTrue(b.getBoolean("crypt")); assertTrue(b.getString("name").endsWith(".zugpost"));
    }

    @Test public void c_handykalender() throws Exception {
        ContentValues v = new ContentValues(); v.put(Calendars.ACCOUNT_NAME, "kim@gmail.example"); v.put(Calendars.ACCOUNT_TYPE, android.provider.CalendarContract.ACCOUNT_TYPE_LOCAL); v.put(Calendars.NAME, "kim"); v.put(Calendars.CALENDAR_DISPLAY_NAME, "kim@gmail.example"); v.put(Calendars.CALENDAR_COLOR, 0xff4f7f3a); v.put(Calendars.CALENDAR_ACCESS_LEVEL, Calendars.CAL_ACCESS_OWNER); v.put(Calendars.OWNER_ACCOUNT, "kim@gmail.example"); v.put(Calendars.SYNC_EVENTS, 1); v.put(Calendars.VISIBLE, 1);
        Uri u = Calendars.CONTENT_URI.buildUpon().appendQueryParameter(android.provider.CalendarContract.CALLER_IS_SYNCADAPTER, "true").appendQueryParameter(Calendars.ACCOUNT_NAME, "kim@gmail.example").appendQueryParameter(Calendars.ACCOUNT_TYPE, android.provider.CalendarContract.ACCOUNT_TYPE_LOCAL).build(); long id = ContentUris.parseId(c.getContentResolver().insert(u, v)); String cal = "d" + id;
        assertEquals(cal, ((JSONObject) call("calendars", o())).getString("default")); serie(cal, u, false); serie(cal, u, true);
    }

    /** Einmal wie frisch angelegt, einmal wie ein Termin, den Google schon kennt */
    static void serie(String cal, Uri u, boolean synced) throws Exception {
        save(ev("", "", "Kurs", "2027-03-01T18:00", "2027-03-01T19:00", cal, "FREQ=WEEKLY;COUNT=6"), "all"); JSONArray x = seh("Kurs"); if (synced) { ContentValues q = new ContentValues(); q.put(Events._SYNC_ID, "google-1"); Uri z = ContentUris.withAppendedId(Events.CONTENT_URI, Long.parseLong(x.getJSONObject(0).getString("id").substring(1))).buildUpon().appendQueryParameter(android.provider.CalendarContract.CALLER_IS_SYNCADAPTER, "true").appendQueryParameter(Calendars.ACCOUNT_NAME, "kim@gmail.example").appendQueryParameter(Calendars.ACCOUNT_TYPE, android.provider.CalendarContract.ACCOUNT_TYPE_LOCAL).build(); assertEquals(1, c.getContentResolver().update(z, q, null, null)); x = seh("Kurs"); } assertEquals(6, x.length()); assertEquals("2027-03-29T18:00", x.getJSONObject(4).getString("a"));  // über die Zeitumstellung hinweg
        JSONObject e = x.getJSONObject(1); save(ev(e.getString("id"), e.getString("key"), "Kurs neu", "2027-03-09T17:00", "2027-03-09T18:30", cal, ""), "one"); assertEquals(dump(), 5, seh2("Kurs").length()); JSONArray n = seh("Kurs neu"); assertEquals(1, n.length()); assertEquals("2027-03-09T17:00", n.getJSONObject(0).getString("a")); assertEquals("2027-03-09T18:30", n.getJSONObject(0).getString("b"));
        e = seh2("Kurs").getJSONObject(3); assertEquals("2027-03-29T18:00", e.getString("a")); JSONObject g = (JSONObject) call("event_get", o().put("id", e.getString("id")).put("key", e.getString("key"))); assertEquals(15, g.getInt("reminder")); save(ev(e.getString("id"), e.getString("key"), "Kurs spät", "2027-03-29T20:00", "2027-03-29T21:00", cal, g.getString("rrule")), "rest"); assertEquals(3, seh2("Kurs").length()); x = seh("Kurs spät"); assertEquals(2, x.length()); assertEquals("2027-04-05T20:00", x.getJSONObject(1).getString("a"));
        e = seh2("Kurs").getJSONObject(1); call("event_delete", o().put("id", e.getString("id")).put("key", e.getString("key")).put("how", "one")); assertEquals(2, seh2("Kurs").length());
        e = seh2("Kurs").getJSONObject(1); save(ev(e.getString("id"), e.getString("key"), "Kurs", "2027-03-22T19:00", "2027-03-22T20:00", cal, ((JSONObject) call("event_get", o().put("id", e.getString("id")).put("key", e.getString("key")))).getString("rrule")), "all"); assertEquals("2027-03-01T19:00", seh2("Kurs").getJSONObject(0).getString("a"));
        JSONObject t = ev("", "", "Urlaub", "2027-04-10T00:00", "2027-04-13T00:00", cal, "").put("allday", true); save(t, "all"); e = seh("Urlaub").getJSONObject(0); assertEquals("2027-04-10T00:00", e.getString("a")); assertEquals("2027-04-13T00:00", e.getString("b")); assertTrue(e.getBoolean("allday"));
        call("event_move", o().put("id", e.getString("id")).put("key", e.getString("key")).put("a", "2027-04-11T00:00").put("b", "2027-04-14T00:00")); assertEquals("2027-04-11T00:00", seh("Urlaub").getJSONObject(0).getString("a")); e = seh("Urlaub").getJSONObject(0); call("event_delete", o().put("id", e.getString("id")).put("key", e.getString("key")).put("how", "all")); assertEquals(0, seh("Urlaub").length());
        e = seh2("Kurs").getJSONObject(0); call("event_delete", o().put("id", e.getString("id")).put("key", e.getString("key")).put("how", "all")); assertEquals(0, seh2("Kurs").length()); for (String n2 : new String[]{"Kurs neu", "Kurs spät"}) { x = seh(n2); if (x.length() > 0) call("event_delete", o().put("id", x.getJSONObject(0).getString("id")).put("key", x.getJSONObject(0).getString("key")).put("how", "all")); assertEquals(n2, 0, seh(n2).length()); }
    }
    static JSONObject ev(String id, String key, String t, String a, String b, String cal, String r) throws Exception { return o().put("id", id).put("key", key).put("title", t).put("a", a).put("b", b).put("cal", cal).put("rrule", r).put("allday", false).put("loc", "").put("desc", "").put("reminder", 15).put("status", "busy").put("private", false).put("category", "").put("attendees", new JSONArray()); }
    static void save(JSONObject v, String how) throws Exception { call("event_save", o().put("v", v).put("how", how)); }
    static JSONArray seh(String t) throws Exception { JSONArray a = (JSONArray) call("events", o().put("lo", "2027-02-25").put("hi", "2027-04-30")), r = new JSONArray(); for (int i = 0; i < a.length(); i++) if (a.getJSONObject(i).getString("title").equals(t)) r.put(a.get(i)); return r; }
    static String dump() { StringBuilder b = new StringBuilder(); for (Uri u : new Uri[]{Events.CONTENT_URI, ContentUris.withAppendedId(ContentUris.withAppendedId(Instances.CONTENT_URI, 1803855600000L), 1809295200000L)}) try (android.database.Cursor k = c.getContentResolver().query(u, u == Events.CONTENT_URI ? new String[]{"_id", "title", "dtstart", "dtend", "duration", "rrule", "eventStatus", "original_id", "originalInstanceTime", "lastDate"} : new String[]{"event_id", "title", "begin", "end", "eventStatus", "visible"}, null, null, null)) { while (k.moveToNext()) { b.append("\n"); for (int i = 0; i < k.getColumnCount(); i++) b.append(k.getColumnName(i)).append("=").append(k.getString(i)).append(" "); } } return b.toString(); }
    static JSONArray seh2(String t) throws Exception { return seh(t); }

    @Test public void d_postUndHinweise() throws Exception {
        asset("fake_mail.py"); py("import sys\nsys.path.insert(0,'" + new File(k.cache(), "in").getPath() + "')\nfrom fake_mail import Box, Server\nfrom zugpost import mailutil as mu\nV=Server('365')\nME='uli@firma.example'\nV.boxes[ME]=Box('INBOX','Sent','Drafts','Trash','Junk','Archive')\ndef put(t): V.boxes[ME].add('INBOX', mu.build(('Bo Lind','bo@x.example'),[('',ME)],[],[],t,'Hallo').as_bytes())\nput('Erste')");
        JSONArray ports = new JSONArray(py("P=str(V.ports)").callAttr("get", "P").toString()); JSONObject d = o().put("email", "uli@firma.example").put("realname", "Uli").put("imap_host", "127.0.0.1").put("imap_port", ports.getInt(0)).put("imap_sec", "none").put("smtp_host", "127.0.0.1").put("smtp_port", ports.getInt(1)).put("smtp_sec", "none").put("save_sent", 1).put("sync_days", 30);
        JSONObject r = (JSONObject) call("account_save", o().put("d", d).put("password", "geheim")); assertTrue(r.getBoolean("kept")); until("Abruf", () -> ((JSONObject) call("list", o().put("q", "betreff:Erste"))).getJSONArray("rows").length() == 1); Thread.sleep(1500); py("put('Zweite')"); call("sync", o()); NotificationManager m = c.getSystemService(NotificationManager.class); until("Hinweis fehlt", () -> hin(m, "Zweite")); Notification.Action[] a = null; for (StatusBarNotification s : m.getActiveNotifications()) if ("Zweite".contentEquals(String.valueOf(s.getNotification().extras.getCharSequence("android.text")))) a = s.getNotification().actions; assertNotNull(a); assertEquals(3, a.length);
        a[1].actionIntent.send(); until("Archivieren aus dem Hinweis", () -> "1".equals(py("N=str(len(V.boxes[ME].f['Archive']))").callAttr("get", "N").toString())); until("Hinweis bleibt stehen", () -> !hin(m, "Zweite"));
        String mail = "{\"account\":" + r.getInt("id") + ",\"to\":\"bo@x.example\",\"cc\":\"\",\"bcc\":\"\",\"subject\":\"Vom Handy\",\"html\":\"<b>Hallo</b>\",\"text\":\"Hallo\\n\",\"atts\":[],\"headers\":[\"\",\"\"]}"; call("set", o().put("key", "undo_seconds").put("value", 0)); call("send", o().put("d", new JSONObject(mail))); until("Versand", () -> "1".equals(py("N=str(len(V.sent))").callAttr("get", "N").toString()));
        // Wecker: Termin in Zugposts eigenem Kalender, Erinnerung kommt über AlarmManager
        java.text.SimpleDateFormat f = new java.text.SimpleDateFormat("yyyy-MM-dd'T'HH:mm", java.util.Locale.ROOT); long t = System.currentTimeMillis() / 60000 * 60000 + 6 * 60000; save(ev("", "", "Gleich los", f.format(new java.util.Date(t)), f.format(new java.util.Date(t + 3600000)), "l1", "").put("reminder", 5), "all"); for (int i = 0; i < 160 && !hin2(m, "Gleich los"); i++) Thread.sleep(1000); assertTrue("Erinnerung", hin2(m, "Gleich los"));
        // Dienst mit offener Verbindung
        in.getTargetContext(); sh("dumpsys deviceidle whitelist +" + c.getPackageName()); Fetch.schedule(c); until("Dienst", () -> Fetch.Live.on); assertTrue(sh("dumpsys jobscheduler " + c.getPackageName()).contains("Fetch"));
    }
    static boolean hin(NotificationManager m, String t) { for (StatusBarNotification s : m.getActiveNotifications()) if (t.contentEquals(String.valueOf(s.getNotification().extras.getCharSequence("android.text")))) return true; return false; }
    static boolean hin2(NotificationManager m, String t) { for (StatusBarNotification s : m.getActiveNotifications()) if (t.contentEquals(String.valueOf(s.getNotification().extras.getCharSequence("android.title")))) return true; return false; }

    @Test public void e_oberflaeche() throws Exception {
        py("from zpdroid import api\nx=api.A.s.one(\"SELECT id FROM accounts WHERE email='uli@firma.example'\")\nx and api.A.m.remove_account(x[0])\napi.A.s.set('offline',True)"); assertTrue(call("export_contacts", o()).toString().contains("Kontakte.vcf"));
        Intent i = new Intent(c, MainActivity.class).setAction(Intent.ACTION_MAIN).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK); act = in.startActivitySync(i); until("Oberfläche", () -> js("document.querySelectorAll('.mrw').length").matches("[1-9]\\d*")); assertEquals("true", js("IN_APP")); bild("1-handy-liste");
        js("[...document.querySelectorAll('.mr')].find(e=>e.textContent.includes('Dachgarten')).click()"); until("Lesen", () -> js("(()=>{const f=document.querySelector('iframe');return !!(f&&f.contentDocument&&f.contentDocument.body.textContent.includes('Erde'))})()").equals("true")); bild("2-handy-lesen");
        in.sendKeyDownUpSync(android.view.KeyEvent.KEYCODE_BACK); until("Zurück", () -> js("stack.length").equals("0")); bild("9-handy-liste"); js("module(1)"); until("Kalender", () -> js("document.querySelectorAll('.tg').length").equals("1")); js("Cal.setView('month')"); until("Monat", () -> js("document.querySelectorAll('.wk .evb').length").matches("[1-9]\\d*")); bild("3-handy-monat"); js("Cal.setView('day')"); until("Tag", () -> js("document.querySelectorAll('.strip button').length").equals("7")); bild("3b-handy-tag"); js("module(0);Settings.open()"); bild("4-handy-einstellungen"); js("stack[0].close();Mail.drawer()"); bild("4b-handy-konten"); js("stack[0].close()");
        // Schreiben über mailto: und Tastatur
        act.startActivity(new Intent(Intent.ACTION_SENDTO, Uri.parse("mailto:lena@example.com?subject=Hallo%20Lena"), c, MainActivity.class)); until("mailto", () -> js("!!Compose.last&&Compose.last.sub.value").equals("\"Hallo Lena\"")); js("Compose.last.ed.focus()"); in.sendStringSync("Test"); until("Tippen", () -> js("Compose.last.ed.innerText").contains("Test")); bild("5-handy-schreiben"); js("Compose.last.p.close()");
        // Tablet: gleiche App, größere Anzeige
        sh("wm size 1600x2560"); sh("wm density 240"); Thread.sleep(2500); act.runOnUiThread(() -> act.setRequestedOrientation(android.content.pm.ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE)); until("Menüband", () -> js("S.wide&&document.querySelectorAll('#rib .grp').length>4").equals("true")); until("Liste", () -> js("[...document.querySelectorAll('.mr')].some(e=>e.textContent.includes('Winterlektüre'))").equals("true")); js("[...document.querySelectorAll('.mr')].find(e=>e.textContent.includes('Winterlektüre')).click()"); until("Lesebereich", () -> js("document.querySelectorAll('#reader iframe').length").equals("1")); bild("6-tablet-mail"); js("setting('cal_view','week').then(()=>module(1))"); until("Woche", () -> js("document.querySelectorAll('.tg .col').length").equals("7")); bild("7-tablet-kalender"); js("setting('theme','dark').then(()=>{applyLook();module(0)})"); bild("8-tablet-dunkel"); act.runOnUiThread(() -> act.setRequestedOrientation(android.content.pm.ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED)); sh("wm size reset"); sh("wm density reset"); Thread.sleep(2500);
    }

    static String overlay() throws Exception { CompletableFuture<String> f = new CompletableFuture<>(); in.runOnMainSync(() -> { for (androidx.test.runner.lifecycle.Stage s : new androidx.test.runner.lifecycle.Stage[]{androidx.test.runner.lifecycle.Stage.STOPPED, androidx.test.runner.lifecycle.Stage.PAUSED, androidx.test.runner.lifecycle.Stage.RESUMED}) for (Activity x : androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(s)) if (x instanceof MainActivity && !x.isDestroyed()) act = x; android.view.ViewGroup r = (android.view.ViewGroup) ((android.view.ViewGroup) act.findViewById(android.R.id.content)).getChildAt(0); f.complete(r.getChildCount() + (r.getChildAt(0).getVisibility() == android.view.View.VISIBLE ? "offen" : "zu")); }); return f.get(20, TimeUnit.SECONDS); }

    /** Neu in 0.17: Signaturprüfung gegen die echte Ablage, Anmeldung über die eigene Adresse, Dienst während der Anmeldung, KI und Sortieren */
    @Test public void ea_neues() throws Exception {
        assertEquals("", ((JSONObject) call("update_check", o())).optString("version")); py("import json\nfrom zugpost import update as U\nwith U.fetch(U.API) as f: J=json.loads(f.read())\nD=U.signature(J['assets'],U.number(J['tag_name']))\nassert any(n.endswith('.apk') for n in D),D\nB=json.dumps({'inhalt':'{}','signatur':'AAAA'})\ntry:\n  U.signed(B,(1,0,0)); raise AssertionError('nicht geprueft')\nexcept U.Problem: pass");
        for (String f : new String[]{"ai_get", "sort_get", "hints", "google_state"}) call(f, o()); call("ai_set", o().put("key", "ai_on").put("value", true)); call("ai_set", o().put("key", "ai_on").put("value", false));
        py("from zugpost import gcal\ngcal.save_client('id','sec')\nassert gcal.client(__import__('zpdroid.api',fromlist=['A']).A.s)==('id','sec')"); String u = ((JSONObject) call("google_begin", o().put("email", "kim@gmail.com"))).getString("url"); assertFalse(u, u.contains("calendar")); String r = Uri.parse(u).getQueryParameter("redirect_uri");
        py("import urllib.request,urllib.error\ntry:\n  urllib.request.urlopen('" + r + "/?state=x&code=1',timeout=10); raise AssertionError('offen')\nexcept urllib.error.HTTPError as e: assert e.code==400"); call("google_cancel", o());
        c.startActivity(new Intent(c, MainActivity.class).setAction(Intent.ACTION_MAIN).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)); Thread.sleep(3000); overlay(); until("Oberfläche", () -> js("String(typeof sys)+document.querySelectorAll('.mrw').length").matches("\"function[1-9]\\d*\""));
        js("sys('hold',{on:true})"); until("Dienst für die Anmeldung", () -> Fetch.Live.on); js("sys('hold',{on:false})"); js("window.INST=0;sys('install',{path:'/nicht/da'}).then(x=>INST=x,e=>INST='fehler')"); until("Installation", () -> js("String(INST)").matches("\"(ask|fehler)\"")); js("void Settings.ai()"); bild("ki"); js("while(stack.length)stack[stack.length-1].close()");
    }

    /** Texterkennung auf dem Gerät: Zeilen in der richtigen Reihenfolge, auch ohne die Meldebausteine von Google */
    @Test public void eb_texterkennung() throws Exception {
        Bitmap b = Bitmap.createBitmap(1240, 900, Bitmap.Config.ARGB_8888); android.graphics.Canvas v = new android.graphics.Canvas(b); v.drawColor(0xffffffff); android.graphics.Paint p = new android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG); p.setTextSize(44); String[] t = {"Stadtwerke Lindental", "Rechnung Nummer 4711", "Bitte zahlen Sie bis 15.01.2027"}; for (int i = 0; i < 3; i++) v.drawText(t[i], 90, 140 + i * 130, p); v.drawText("Betrag", 90, 620, p); v.drawText("84,20 EUR", 800, 620, p);
        com.google.mlkit.vision.text.TextRecognizer x = com.google.mlkit.vision.text.TextRecognition.getClient(com.google.mlkit.vision.text.latin.TextRecognizerOptions.DEFAULT_OPTIONS); JSONArray w = Scan.lines(com.google.android.gms.tasks.Tasks.await(x.process(com.google.mlkit.vision.common.InputImage.fromBitmap(b, 0)), 60, TimeUnit.SECONDS)); x.close(); String s = ((JSONObject) call("scan_info", o().put("lines", new JSONArray().put(w)))).getString("text"); Log.i("Zugpost", "SCAN " + s.replace("\n", " | "));
        assertTrue(s, s.startsWith("Stadtwerke Lindental") && s.indexOf("Rechnung") < s.indexOf("Bitte")); assertTrue(s, s.contains("15.01.2027")); assertTrue(s, s.matches("(?s).*Betrag +84,20 EUR.*")); android.content.pm.PackageInfo i = c.getPackageManager().getPackageInfo(c.getPackageName(), android.content.pm.PackageManager.GET_SERVICES | android.content.pm.PackageManager.GET_RECEIVERS); for (android.content.pm.ServiceInfo y : i.services) assertFalse(y.name, y.name.contains("datatransport"));
    }

    /** App-Sperre mit der Geräte-PIN: sperren, abbrechen, entsperren */
    @Test public void f_sperre() throws Exception {
        c.startActivity(new Intent(c, MainActivity.class).setAction(Intent.ACTION_MAIN).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)); Thread.sleep(3000); assertEquals("1offen", overlay()); assertTrue(sh("locksettings set-pin 1234").contains("1234")); try {
            c.getSharedPreferences("sperre", 0).edit().putBoolean("on", true).putInt("after", 0).commit(); sh("input keyevent 3"); Thread.sleep(2500); Intent i = new Intent(c, MainActivity.class).setAction(Intent.ACTION_MAIN).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK); c.startActivity(i); until("gesperrt", () -> overlay().equals("2zu")); Thread.sleep(3000); bild("91-sperre-pin");
            sh("input keyevent 4"); Thread.sleep(1500); sh("input keyevent 4"); Thread.sleep(2000); assertEquals("2zu", overlay()); c.startActivity(i); Thread.sleep(2500); if (!sh("dumpsys window").contains("BiometricPrompt")) { androidx.test.uiautomator.UiDevice u = androidx.test.uiautomator.UiDevice.getInstance(in); androidx.test.uiautomator.UiObject2 b = u.wait(androidx.test.uiautomator.Until.findObject(androidx.test.uiautomator.By.text("Entsperren")), 5000); bild("92-sperre"); if (b != null) b.click(); Thread.sleep(2500); }
            sh("input text 1234"); sh("input keyevent 66"); until("entsperrt", () -> overlay().equals("1offen"));
        } finally { c.getSharedPreferences("sperre", 0).edit().clear().commit(); sh("locksettings clear --old 1234"); }
    }
}
