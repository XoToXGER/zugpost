package de.zugpost.app;

import android.app.AlarmManager;
import android.app.PendingIntent;
import android.content.*;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.os.*;
import android.provider.ContactsContract.CommonDataKinds.Email;
import android.provider.ContactsContract.CommonDataKinds.Phone;
import android.util.Log;
import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;
import java.io.File;
import java.util.*;
import java.util.concurrent.*;
import org.json.*;

/** Startet den Python-Kern einmal je Prozess und ist für ihn die Seite zum Gerät. Python ruft die Methoden mit JSON auf. */
public final class Core {
    interface Sink { void event(String json); }
    static final String TAG = "Zugpost";
    private static Core me;
    static volatile Sink sink;
    static volatile Context app;
    final Context c;
    final ExecutorService pool = Executors.newCachedThreadPool();
    private PyObject api;
    private final Object gate = new Object();
    private PowerManager.WakeLock awake;

    static synchronized Core get(Context c) { if (me == null) me = new Core(c.getApplicationContext()); return me; }
    private Core(Context c) { this.c = c; app = c; Notes.channels(c); }

    File cache() { return new File(c.getCacheDir(), "zp"); }

    /** Darf dauern, deshalb nie auf dem Oberflächen-Thread aufrufen. */
    PyObject api() {
        synchronized (gate) {
            if (api == null) {
                if (!Python.isStarted()) Python.start(new AndroidPlatform(c));
                PyObject boot = Python.getInstance().getModule("zpdroid.boot");
                api = boot.callAttr("start", new File(c.getFilesDir(), "zugpost").getPath(), cache().getPath(), TimeZone.getDefault().getID(), this);
                new Handler(Looper.getMainLooper()).post(() -> {
                    IntentFilter f = new IntentFilter(Intent.ACTION_TIMEZONE_CHANGED);
                    c.registerReceiver(new BroadcastReceiver() { @Override public void onReceive(Context x, Intent i) { run(() -> api().callAttr("timezone", TimeZone.getDefault().getID())); } }, f);
                });
            }
            return api;
        }
    }

    void run(Runnable r) { pool.execute(() -> { try { r.run(); } catch (Throwable t) { Log.e(TAG, "Hintergrund", t); } }); }

    String call(String fn, String args) {
        try { return api().callAttr("call", fn, args).toString(); }
        catch (Throwable t) { Log.e(TAG, fn, t); try { return new JSONObject().put("ok", false).put("error", String.valueOf(t.getMessage())).toString(); } catch (JSONException e) { return "{\"ok\":false}"; } }
    }

    // --- von Python aufgerufen ------------------------------------------------
    public void emit(String json) {
        if (json.startsWith("{\"ev\": \"busy\"")) hold(json.contains("true"));
        Sink s = sink; if (s != null) s.event(json);
    }

    private synchronized void hold(boolean on) {
        if (awake == null) { awake = c.getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "zugpost:abruf"); awake.setReferenceCounted(false); }
        if (on) awake.acquire(120_000); else if (awake.isHeld()) awake.release();
    }

    public void notify(String json) { try { Notes.show(c, new JSONArray(json)); } catch (JSONException e) { Log.e(TAG, "Benachrichtigung", e); } }
    public void cancel(String json) { try { Notes.cancel(c, new JSONArray(json)); } catch (JSONException e) { Log.e(TAG, "Benachrichtigung", e); } }

    public void rearm() { run(() -> alarm(api().callAttr("wake").toLong())); }

    void alarm(long seconds) {
        AlarmManager am = c.getSystemService(AlarmManager.class);
        PendingIntent p = PendingIntent.getBroadcast(c, 1, new Intent(c, Wake.class).setAction("de.zugpost.WECKER"), PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        if (seconds <= 0) { am.cancel(p); return; }
        long t = Math.max(seconds * 1000 + 500, System.currentTimeMillis() + 1000);
        if (Build.VERSION.SDK_INT < 31 || am.canScheduleExactAlarms()) am.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, t, p); else am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, t, p);
    }

    boolean may(String p) { return c.checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED; }

    public String contacts(String q) throws JSONException {
        JSONArray out = new JSONArray();
        if (!may(android.Manifest.permission.READ_CONTACTS)) return "[]";
        Map<Long, JSONObject> m = new LinkedHashMap<>(); String like = "%" + q.replace("%", "").replace("_", "") + "%"; boolean all = q.isEmpty();
        try (Cursor k = c.getContentResolver().query(Email.CONTENT_URI, new String[]{Email.CONTACT_ID, Email.DISPLAY_NAME_PRIMARY, Email.ADDRESS}, all ? null : Email.ADDRESS + " LIKE ? OR " + Email.DISPLAY_NAME_PRIMARY + " LIKE ?", all ? null : new String[]{like, like}, Email.DISPLAY_NAME_PRIMARY + (all ? "" : " LIMIT 20"))) { while (k != null && k.moveToNext()) add(m, k, "emails"); }
        if (all) try (Cursor k = c.getContentResolver().query(Phone.CONTENT_URI, new String[]{Phone.CONTACT_ID, Phone.DISPLAY_NAME_PRIMARY, Phone.NUMBER}, null, null, Phone.DISPLAY_NAME_PRIMARY)) { while (k != null && k.moveToNext()) add(m, k, "phones"); }
        for (JSONObject o : m.values()) out.put(o); return out.toString();
    }

    private static void add(Map<Long, JSONObject> m, Cursor k, String key) throws JSONException {
        String v = k.getString(2); if (v == null || v.isEmpty()) return; JSONObject o = m.get(k.getLong(0));
        if (o == null) { o = new JSONObject().put("id", k.getLong(0)).put("name", k.getString(1) == null ? v : k.getString(1)).put("emails", new JSONArray()).put("phones", new JSONArray()); m.put(k.getLong(0), o); }
        JSONArray a = o.getJSONArray(key); String n = v.replaceAll("\\s", ""); for (int i = 0; i < a.length(); i++) if (a.getString(i).replaceAll("\\s", "").equalsIgnoreCase(n)) return; a.put(v);
    }

    public String cal_list() throws JSONException { return Kal.list(this); }
    public String cal_instances(long lo, long hi) throws JSONException { return Kal.instances(this, lo, hi); }
    public String cal_event(long id) throws JSONException { return Kal.event(this, id); }
    public String cal_save(String json) throws JSONException { return Kal.save(this, new JSONObject(json)); }
}
