package de.zugpost.app;

import android.app.*;
import android.content.*;
import android.hardware.biometrics.BiometricManager;
import android.hardware.biometrics.BiometricPrompt;
import android.os.*;
import android.util.Log;
import android.view.*;
import android.widget.*;
import org.json.*;

/** App-Sperre: verdeckt die Oberfläche, bis Android Fingerabdruck, Gesicht oder Geräte-PIN bestätigt hat. Die Einstellung liegt nur auf diesem Gerät. */
final class Lock {
    private static final int ASK = 77; private static boolean open; private static long left;  // gelten, solange der Prozess lebt
    private final MainActivity a; private final FrameLayout root; private final View web; private View cover; private boolean asking, refused;

    Lock(MainActivity a, FrameLayout root, View web) { this.a = a; this.root = root; this.web = web; }

    private SharedPreferences set() { return a.getSharedPreferences("sperre", Context.MODE_PRIVATE); }
    private boolean on() { return set().getBoolean("on", false); }
    private boolean able() { return a.getSystemService(KeyguardManager.class).isDeviceSecure(); }
    boolean shut() { return cover != null; }

    JSONObject state() throws JSONException { return new JSONObject().put("on", on()).put("after", set().getInt("after", 60)).put("able", able()); }

    /** Ein- und Ausschalten nur nach Bestätigung */
    void change(JSONObject x, java.util.function.Consumer<Boolean> done) throws JSONException {
        if (x.has("after")) set().edit().putInt("after", x.getInt("after")).apply();
        if (!x.has("on")) { done.accept(true); return; } boolean v = x.getBoolean("on"); if (v && !able()) { done.accept(false); return; }
        ask(v ? "App-Sperre einschalten" : "App-Sperre ausschalten", ok -> { if (ok) { set().edit().putBoolean("on", v).apply(); open = true; hide(false); } done.accept(ok); });
    }

    /** Beim Öffnen und Zurückkommen; busy: Zugpost wartet selbst auf eine Datei oder Berechtigung */
    void start(boolean busy) {
        hide(false); if (asking || !on()) return; if (!able()) { set().edit().putBoolean("on", false).apply(); Toast.makeText(a, "Dein Gerät hat keine Bildschirmsperre mehr. Die App-Sperre ist deshalb aus.", Toast.LENGTH_LONG).show(); drop(); return; }
        long gone = left == 0 ? 0 : SystemClock.elapsedRealtime() - left; if (open && left != 0 && gone >= (busy ? Math.max(300, set().getInt("after", 60)) : set().getInt("after", 60)) * 1000L) open = false; left = 0; if (open) return; cover();
    }
    void resume() { if (shut() && !asking && !refused) unlock(); }
    void stop() { if (!asking) { left = SystemClock.elapsedRealtime(); refused = false; } }
    /** Inhalt in der Übersicht der letzten Apps verdecken, Bildschirmfotos bleiben möglich */
    void hide(boolean leaving) {
        if (Build.VERSION.SDK_INT >= 33) a.setRecentsScreenshotEnabled(!on()); else if (on() && leaving) a.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE); else a.getWindow().clearFlags(WindowManager.LayoutParams.FLAG_SECURE);
    }

    private void cover() {
        web.setVisibility(View.INVISIBLE); if (cover != null) return; boolean dark = (a.getResources().getConfiguration().uiMode & 48) == 32; int px = Math.round(a.getResources().getDisplayMetrics().density * 20);
        LinearLayout l = new LinearLayout(a); l.setOrientation(LinearLayout.VERTICAL); l.setGravity(Gravity.CENTER); l.setBackgroundColor(dark ? 0xff25292c : 0xfff1f3f4); l.setClickable(true); TextView t = new TextView(a); t.setText("Zugpost ist gesperrt"); t.setTextSize(20); t.setTextColor(dark ? 0xffe4e7e9 : 0xff1c2225); t.setPadding(px, px, px, px); t.setGravity(Gravity.CENTER); Button b = new Button(a); b.setText("Entsperren"); b.setAllCaps(false); b.setOnClickListener(v -> unlock()); l.addView(t); l.addView(b, new LinearLayout.LayoutParams(-2, -2)); root.addView(l, -1, -1); cover = l;
    }
    private void drop() { if (cover != null) root.removeView(cover); cover = null; web.setVisibility(View.VISIBLE); web.requestFocus(); }
    private void unlock() { if (!asking) ask("Zugpost entsperren", ok -> { if (ok) { open = true; left = 0; drop(); } else refused = true; }); }

    private void ask(String title, java.util.function.Consumer<Boolean> done) {
        if (asking) { done.accept(false); return; } asking = true; boolean[] once = {false}; java.util.function.Consumer<Boolean> end = ok -> { if (once[0]) return; once[0] = true; asking = false; done.accept(ok); };
        if (Build.VERSION.SDK_INT >= 30) try {
            new BiometricPrompt.Builder(a).setTitle(title).setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_WEAK | BiometricManager.Authenticators.DEVICE_CREDENTIAL).build().authenticate(new CancellationSignal(), a.getMainExecutor(), new BiometricPrompt.AuthenticationCallback() {
                @Override public void onAuthenticationSucceeded(BiometricPrompt.AuthenticationResult r) { end.accept(true); }
                @Override public void onAuthenticationError(int c, CharSequence m) { Log.i(Core.TAG, "Sperre " + c); end.accept(false); }
            }); return;
        } catch (RuntimeException e) { Log.w(Core.TAG, "Sperre", e); }
        Intent i = a.getSystemService(KeyguardManager.class).createConfirmDeviceCredentialIntent(title, null); if (i == null) { end.accept(false); return; }
        result = end; a.startActivityForResult(i, ASK);
    }
    private java.util.function.Consumer<Boolean> result;
    boolean result(int n, int code) { if (n != ASK) return false; java.util.function.Consumer<Boolean> r = result; result = null; if (r != null) r.accept(code == Activity.RESULT_OK); return true; }
    static void forget() { open = false; left = 0; }  // nur für den Gerätetest: wie nach einem Neustart
}
