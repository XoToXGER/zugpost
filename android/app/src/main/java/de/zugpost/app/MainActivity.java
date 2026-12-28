package de.zugpost.app;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.graphics.*;
import android.net.Uri;
import android.os.*;
import android.print.PrintAttributes;
import android.print.PrintManager;
import android.provider.*;
import android.speech.tts.TextToSpeech;
import android.text.TextUtils;
import android.util.*;
import android.view.*;
import android.webkit.*;
import android.widget.*;
import androidx.core.content.FileProvider;
import androidx.webkit.*;
import java.io.*;
import java.util.*;
import org.json.*;

/** Zeigt die Oberfläche an und erledigt, was nur Android kann: Dateien, Drucken, Teilen, Berechtigungen */
public class MainActivity extends Activity implements Core.Sink {
    static final String HOST = "zugpost.local", ORIGIN = "https://" + HOST;
    private WebView w, printer; private FrameLayout root; private Core core; private JavaScriptReplyProxy js; private final Handler ui = new Handler(Looper.getMainLooper()); private final SparseArray<Object[]> waiting = new SparseArray<>(); private int seq = 100; private boolean ready; private JSONObject target; private TextToSpeech tts; private Lock lock;

    @SuppressLint("SetJavaScriptEnabled") @Override protected void onCreate(Bundle b) {
        super.onCreate(b); core = Core.get(this); Notes.channels(this); root = new FrameLayout(this); setContentView(root); boolean dark = (getResources().getConfiguration().uiMode & 48) == 32; root.setBackgroundColor(dark ? 0xff25292c : 0xfff1f3f4);
        if (Build.VERSION.SDK_INT >= 30) { getWindow().setDecorFitsSystemWindows(false); root.setOnApplyWindowInsetsListener((v, i) -> { Insets x = i.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime()); v.setPadding(x.left, x.top, x.right, x.bottom); return WindowInsets.CONSUMED; }); }
        w = new WebView(this); root.addView(w, -1, -1); lock = new Lock(this, root, w); w.setBackgroundColor(0); WebSettings s = w.getSettings(); s.setJavaScriptEnabled(true); s.setAllowFileAccess(false); s.setAllowContentAccess(false); s.setTextZoom(100); s.setSupportZoom(false); s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW); s.setGeolocationEnabled(false);
        WebView.setWebContentsDebuggingEnabled((getApplicationInfo().flags & 2) != 0); w.setWebViewClient(new Client());
        if (!WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) { TextView t = new TextView(this); t.setPadding(60, 200, 60, 60); t.setTextSize(17); t.setText("Bitte aktualisiere „Android System WebView“ im Play Store. Zugpost braucht eine neuere Version."); root.addView(t); return; }
        WebViewCompat.addWebMessageListener(w, "zp", Collections.singleton(ORIGIN), (view, m, origin, main, reply) -> { if (!main || m.getData() == null) return; js = reply; Core.sink = this; message(m.getData()); });
        if (Build.VERSION.SDK_INT >= 33) getOnBackInvokedDispatcher().registerOnBackInvokedCallback(0, this::back);
        intent(getIntent()); w.loadUrl(ORIGIN + "/index.html"); core.run(() -> { core.api(); Fetch.schedule(this); });
    }

    class Client extends WebViewClient {
        @Override public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest r) {
            Uri u = r.getUrl(); if (!HOST.equals(u.getHost())) return null; String p = u.getPath() == null ? "" : u.getPath().replaceFirst("^/", ""); String t = p.endsWith(".js") ? "text/javascript" : p.endsWith(".css") ? "text/css" : p.endsWith(".html") ? "text/html" : "application/octet-stream";
            try { return new WebResourceResponse(t, "utf-8", getAssets().open("www/" + p)); } catch (IOException e) { return new WebResourceResponse("text/plain", "utf-8", 404, "Fehlt", null, new ByteArrayInputStream(new byte[0])); }
        }
        @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) { return !HOST.equals(r.getUrl().getHost()); }
        @Override public boolean onRenderProcessGone(WebView v, RenderProcessGoneDetail d) { ready = false; js = null; recreate(); return true; }
    }

    private void message(String text) {
        try {
            JSONObject o = new JSONObject(text); long id = o.getLong("id"); String fn = o.getString("fn"); JSONObject a = o.optJSONObject("args"); JSONObject x = a == null ? new JSONObject() : a;
            if (fn.startsWith("sys.")) { try { device(id, fn.substring(4), x); } catch (Exception e) { Log.w(Core.TAG, fn, e); fail(id, e instanceof ActivityNotFoundException ? "Dafür ist keine passende App installiert." : String.valueOf(e.getMessage())); } }
            else core.run(() -> { String r = core.call(fn, x.toString()); post("{\"id\":" + id + "," + r.substring(1)); });
        } catch (JSONException e) { Log.e(Core.TAG, "Nachricht", e); }
    }

    private void post(String s) { ui.post(() -> { if (js != null && !isDestroyed()) js.postMessage(s); }); }
    private void done(long id, Object v) { try { post(new JSONObject().put("id", id).put("ok", true).put("data", v).toString()); } catch (JSONException e) { throw new IllegalStateException(e); } }
    private void fail(long id, String t) { try { post(new JSONObject().put("id", id).put("ok", false).put("error", t).toString()); } catch (JSONException e) { throw new IllegalStateException(e); } }
    @Override public void event(String json) { post(json); }
    private void send(String ev, Object d) { try { post(new JSONObject().put("ev", ev).put("data", d).toString()); } catch (JSONException e) { throw new IllegalStateException(e); } }

    private File own(String p) throws IOException { File f = new File(p).getCanonicalFile(); if (!f.getPath().startsWith(core.cache().getCanonicalPath() + File.separator)) throw new IOException("Diese Datei gehört nicht zu Zugpost."); return f; }
    private Uri uri(JSONObject a) throws Exception { return FileProvider.getUriForFile(this, getPackageName() + ".dateien", own(a.getString("path"))); }
    private String mime(JSONObject a) throws JSONException { String n = a.getString("path"), e = n.substring(n.lastIndexOf('.') + 1).toLowerCase(Locale.ROOT), m = MimeTypeMap.getSingleton().getMimeTypeFromExtension(e); return m != null ? m : a.optString("type", "application/octet-stream"); }
    private void start(long id, Intent i, String what, Object x) { int n = ++seq; waiting.put(n, new Object[]{id, what, x}); startActivityForResult(i, n); }

    private void device(long id, String fn, JSONObject a) throws Exception {
        switch (fn) {
            case "ready": ready = true; w.requestFocus(); if (target != null) { send("open", target); target = null; } done(id, true); break;
            case "home": moveTaskToBack(true); done(id, true); break;
            case "theme": { boolean d = a.getBoolean("dark"); int c = d ? 0xff25292c : 0xfff1f3f4; root.setBackgroundColor(c); getWindow().setStatusBarColor(c); getWindow().setNavigationBarColor(c); int f = d ? 0 : View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR; getWindow().getDecorView().setSystemUiVisibility(f); done(id, true); break; }
            case "vibrate": w.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS); done(id, true); break;
            case "url": { Uri u = Uri.parse(a.getString("url")); if (!Arrays.asList("https", "http", "tel", "geo").contains(String.valueOf(u.getScheme()).toLowerCase(Locale.ROOT))) throw new IOException("Diese Adresse öffnet Zugpost nicht."); startActivity(new Intent("tel".equals(u.getScheme()) ? Intent.ACTION_DIAL : Intent.ACTION_VIEW, u)); done(id, true); break; }
            case "open": startActivity(new Intent(Intent.ACTION_VIEW).setDataAndType(uri(a), mime(a)).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)); done(id, true); break;
            case "share": { Intent i = new Intent(Intent.ACTION_SEND); if (a.has("path")) { Uri u = uri(a); i.setType(mime(a)).putExtra(Intent.EXTRA_STREAM, u).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION).setClipData(ClipData.newRawUri("", u)); } else i.setType("text/plain").putExtra(Intent.EXTRA_TEXT, a.getString("text")); startActivity(Intent.createChooser(i, null)); done(id, true); break; }
            case "save": start(id, new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType(mime(a)).putExtra(Intent.EXTRA_TITLE, a.getString("name")), "save", own(a.getString("path"))); break;
            case "pick": start(id, new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType(a.optBoolean("images") ? "image/*" : "*/*").putExtra(Intent.EXTRA_ALLOW_MULTIPLE, a.optBoolean("multiple")), "pick", null); break;
            case "scan": Scan.start(this, a.optInt("pages", 20), s -> { int n = ++seq; waiting.put(n, new Object[]{id, "scan", null}); try { startIntentSenderForResult(s, n, null, 0, 0, 0); } catch (IntentSender.SendIntentException e) { waiting.remove(n); fail(id, "Der Scanner lässt sich nicht starten."); } }, t -> fail(id, t)); break;
            case "read": core.run(() -> { try { File f = own(a.getString("path")); if (f.length() > 40_000_000) throw new IOException("Das Bild ist zu groß."); done(id, "data:" + mime(a) + ";base64," + android.util.Base64.encodeToString(bytes(new FileInputStream(f)), android.util.Base64.NO_WRAP)); } catch (Exception e) { fail(id, String.valueOf(e.getMessage())); } }); break;
            case "lock": if ("set".equals(a.optString("what"))) lock.change(a, ok -> done(id, ok)); else done(id, lock.state()); break;
            case "clipset": getSystemService(ClipboardManager.class).setPrimaryClip(ClipData.newPlainText("Code", a.getString("text"))); done(id, true); break;
            case "clipget": { ClipData c = getSystemService(ClipboardManager.class).getPrimaryClip(); ClipData.Item t = c != null && c.getItemCount() > 0 ? c.getItemAt(0) : null; done(id, new JSONObject().put("html", t == null || t.getHtmlText() == null ? "" : t.getHtmlText()).put("text", t == null || t.getText() == null ? "" : t.getText().toString())); break; }
            case "print": printer = new WebView(this); printer.getSettings().setJavaScriptEnabled(false); printer.getSettings().setAllowFileAccess(false); { String t = a.getString("title"); printer.setWebViewClient(new WebViewClient() { boolean once; @Override public void onPageFinished(WebView v, String u) { if (once) return; once = true; getSystemService(PrintManager.class).print("Zugpost: " + t, v.createPrintDocumentAdapter(t), new PrintAttributes.Builder().build()); } @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) { return true; } }); } printer.loadDataWithBaseURL(null, a.getString("html"), "text/html", "utf-8", null); done(id, true); break;
            case "speak": speak(a.optString("text")); done(id, true); break;
            case "install": if (!getPackageManager().canRequestPackageInstalls()) { done(id, "ask"); break; } startActivity(new Intent(Intent.ACTION_VIEW).setDataAndType(uri(a), "application/vnd.android.package-archive").addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK)); done(id, true); break;
            case "hold": if (a.optBoolean("on")) { startForegroundService(new Intent(this, Fetch.Live.class).putExtra("login", true)); done(id, true); } else core.run(() -> { stopService(new Intent(this, Fetch.Live.class)); Fetch.schedule(this); done(id, true); }); break;
            case "schedule": core.run(() -> { Fetch.schedule(this); done(id, true); }); break;
            case "status": done(id, status()); break;
            case "ask": ask(id, a.getString("what")); break;
            default: fail(id, "Unbekannt: " + fn);
        }
    }

    private JSONObject status() throws JSONException { AlarmManager am = getSystemService(AlarmManager.class); return new JSONObject().put("calendar", core.may(Manifest.permission.WRITE_CALENDAR) && core.may(Manifest.permission.READ_CALENDAR)).put("contacts", core.may(Manifest.permission.READ_CONTACTS)).put("notify", Notes.may(this)).put("battery", getSystemService(PowerManager.class).isIgnoringBatteryOptimizations(getPackageName())).put("exact", Build.VERSION.SDK_INT < 31 || am.canScheduleExactAlarms()); }

    @SuppressLint("BatteryLife") private void ask(long id, String what) {
        Uri me = Uri.parse("package:" + getPackageName()); String[] p = what.equals("calendar") ? new String[]{Manifest.permission.READ_CALENDAR, Manifest.permission.WRITE_CALENDAR} : what.equals("contacts") ? new String[]{Manifest.permission.READ_CONTACTS} : what.equals("notify") && Build.VERSION.SDK_INT >= 33 && !core.may(Manifest.permission.POST_NOTIFICATIONS) ? new String[]{Manifest.permission.POST_NOTIFICATIONS} : null; SharedPreferences s = getSharedPreferences("gefragt", MODE_PRIVATE);
        if (p != null && (!s.getBoolean(what, false) || shouldShowRequestPermissionRationale(p[0]))) { s.edit().putBoolean(what, true).apply(); int n = ++seq; waiting.put(n, new Object[]{id, "ask", null}); requestPermissions(p, n); return; }
        Intent i = what.equals("notify") || what.equals("channel") ? new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName()) : what.equals("battery") ? new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, me) : what.equals("install") ? new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, me) : what.equals("exact") && Build.VERSION.SDK_INT >= 31 ? new Intent(Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM, me) : new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, me); start(id, i, "ask", null);
    }

    @Override public void onRequestPermissionsResult(int n, String[] p, int[] r) { Object[] x = waiting.get(n); waiting.remove(n); if (x != null) done((long) x[0], r.length > 0 && r[0] == PackageManager.PERMISSION_GRANTED); }

    @Override protected void onActivityResult(int n, int code, Intent d) {
        if (lock.result(n, code)) return; Object[] x = waiting.get(n); waiting.remove(n); if (x == null) return; long id = (long) x[0]; if (x[1].equals("ask")) { done(id, true); return; }
        if (x[1].equals("scan")) { if (code != RESULT_OK || d == null) { done(id, JSONObject.NULL); return; } core.run(() -> { try { done(id, Scan.read(this, d, new File(core.cache(), "in/" + UUID.randomUUID()), p -> core.emit("{\"ev\":\"scanpage\",\"data\":\"" + p + "\"}"))); } catch (Exception e) { Log.w(Core.TAG, "Scan", e); fail(id, "Der Scan ließ sich nicht lesen."); } }); return; }
        List<Uri> us = new ArrayList<>(); if (code == RESULT_OK && d != null) { if (d.getClipData() != null) for (int i = 0; i < d.getClipData().getItemCount(); i++) us.add(d.getClipData().getItemAt(i).getUri()); else if (d.getData() != null) us.add(d.getData()); }
        core.run(() -> { try {
            if (x[1].equals("save")) { if (us.isEmpty()) { done(id, false); return; } try (InputStream i = new FileInputStream((File) x[2]); OutputStream o = getContentResolver().openOutputStream(us.get(0), "wt")) { copy(i, o); } done(id, true); send("toast", "Gespeichert"); }
            else done(id, take(us));
        } catch (Exception e) { Log.w(Core.TAG, "Datei", e); fail(id, "Die Datei ließ sich nicht " + (x[1].equals("save") ? "speichern." : "lesen.")); } });
    }

    /** Fremde Dateien in den eigenen Zwischenspeicher kopieren */
    private JSONArray take(List<Uri> us) throws Exception {
        JSONArray out = new JSONArray(); for (Uri u : us) { if (u == null || !"content".equals(u.getScheme()) || (getPackageName() + ".dateien").equals(u.getAuthority())) continue; String n = "Datei", t = getContentResolver().getType(u); try (Cursor k = getContentResolver().query(u, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) { if (k != null && k.moveToFirst() && k.getString(0) != null) n = k.getString(0); } catch (RuntimeException e) { Log.w(Core.TAG, "Name", e); }
            n = n.replaceAll("[\\x00-\\x1f/\\\\]", "_").replaceFirst("^\\.+", ""); if (n.isEmpty()) n = "Datei"; if (n.length() > 120) n = n.substring(n.length() - 120); File f = new File(new File(core.cache(), "in/" + UUID.randomUUID()), n); f.getParentFile().mkdirs(); try (InputStream i = getContentResolver().openInputStream(u); OutputStream o = new FileOutputStream(f)) { copy(i, o); } out.put(new JSONObject().put("path", f.getPath()).put("name", n).put("type", t == null ? "application/octet-stream" : t).put("size", f.length())); }
        return out;
    }
    static void copy(InputStream i, OutputStream o) throws IOException { if (i == null || o == null) throw new IOException("leer"); byte[] b = new byte[65536]; for (int n; (n = i.read(b)) > 0; ) o.write(b, 0, n); }
    static byte[] bytes(InputStream i) throws IOException { ByteArrayOutputStream o = new ByteArrayOutputStream(); try (InputStream x = i) { copy(x, o); } return o.toByteArray(); }

    private void speak(String t) {
        if (tts != null) { tts.stop(); if (t.isEmpty()) return; say(t); return; } if (t.isEmpty()) return;
        tts = new TextToSpeech(this, st -> { if (st == TextToSpeech.SUCCESS) { tts.setLanguage(Locale.GERMAN); say(t); } else send("toast", "Auf diesem Gerät ist keine Sprachausgabe eingerichtet."); });
    }
    private void say(String t) { int m = TextToSpeech.getMaxSpeechInputLength() - 10; for (int i = 0; i < t.length(); ) { int e = Math.min(t.length(), i + m); if (e < t.length()) { int k = t.lastIndexOf(' ', e); if (k > i) e = k; } tts.speak(t.substring(i, e), i == 0 ? TextToSpeech.QUEUE_FLUSH : TextToSpeech.QUEUE_ADD, null, "z" + i); i = e; } }

    // --- Aufrufe von außen -----------------------------------------------------
    @Override protected void onNewIntent(Intent i) { super.onNewIntent(i); setIntent(i); intent(i); }

    private void intent(Intent i) {
        if (i == null || i.getAction() == null || (i.getFlags() & Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY) != 0) return; String a = i.getAction();
        try {
            if (a.equals("de.zugpost.ZEIGEN")) { if (i.hasExtra("ziel")) go(new JSONObject(i.getStringExtra("ziel"))); }
            else if (a.equals("de.zugpost.SCHREIBEN")) go(new JSONObject().put("kind", "compose")); else if (a.equals("de.zugpost.SCANNEN")) go(new JSONObject().put("kind", "scan")); else if (a.equals("de.zugpost.KALENDER")) go(new JSONObject().put("kind", "module").put("n", 1));
            else if ((a.equals(Intent.ACTION_SENDTO) || a.equals(Intent.ACTION_VIEW)) && i.getData() != null && "mailto".equals(i.getData().getScheme())) go(new JSONObject().put("kind", "compose").put("mailto", i.getDataString()));
            else if (a.equals(Intent.ACTION_SEND) || a.equals(Intent.ACTION_SEND_MULTIPLE)) {
                List<Uri> us = new ArrayList<>(); if (a.equals(Intent.ACTION_SEND)) { Uri u = i.getParcelableExtra(Intent.EXTRA_STREAM); if (u != null) us.add(u); } else { List<Uri> l = i.getParcelableArrayListExtra(Intent.EXTRA_STREAM); if (l != null) us.addAll(l); } String[] to = i.getStringArrayExtra(Intent.EXTRA_EMAIL); CharSequence t = i.getCharSequenceExtra(Intent.EXTRA_TEXT); JSONObject o = new JSONObject().put("kind", "compose").put("to", to == null ? "" : TextUtils.join(", ", to)).put("subject", String.valueOf(i.getStringExtra(Intent.EXTRA_SUBJECT) == null ? "" : i.getStringExtra(Intent.EXTRA_SUBJECT))).put("text", t == null ? "" : t.toString());
                core.run(() -> { try { o.put("files", take(us)); ui.post(() -> go(o)); } catch (Exception e) { Log.w(Core.TAG, "Teilen", e); send("toast", "Die geteilte Datei ließ sich nicht lesen."); } });
            } else if (a.equals(Intent.ACTION_VIEW) && i.getData() != null) { Uri u = i.getData(); core.run(() -> { try { JSONArray f = take(Collections.singletonList(u)); if (f.length() > 0) { JSONObject o = new JSONObject().put("kind", "import").put("path", f.getJSONObject(0).getString("path")); ui.post(() -> go(o)); } } catch (Exception e) { Log.w(Core.TAG, "Datei", e); } }); }
        } catch (JSONException e) { Log.w(Core.TAG, "Aufruf", e); }
    }
    private void go(JSONObject o) { if (ready) send("open", o); else target = o; }

    private void back() { if (ready && !lock.shut()) send("back", null); else moveTaskToBack(true); }
    @SuppressWarnings("deprecation") @Override public void onBackPressed() { back(); }
    @Override protected void onStart() { super.onStart(); lock.start(waiting.size() > 0); }
    @Override protected void onStop() { lock.stop(); super.onStop(); }
    @Override protected void onResume() { super.onResume(); lock.resume(); if (js != null) Core.sink = this; if (ready) send("resume", null); }
    @Override protected void onPause() { lock.hide(true); if (ready) send("pause", null); super.onPause(); }
    @Override protected void onDestroy() { if (Core.sink == this) Core.sink = null; if (tts != null) tts.shutdown(); root.removeAllViews(); w.destroy(); super.onDestroy(); }
}
