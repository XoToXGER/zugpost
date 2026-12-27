package de.zugpost.app;

import android.app.*;
import android.app.job.*;
import android.content.*;
import android.content.pm.ServiceInfo;
import android.net.*;
import android.os.*;
import android.util.Log;

/** Regelmäßiger Abruf (JobScheduler) und, wenn „Sofort“ gewählt ist, der Dienst mit offener Verbindung */
public class Fetch extends JobService {
    static final int JOB = 7;

    static void schedule(Context c) {
        Core k = Core.get(c); String how = k.api().callAttr("get", "fetch").toString(); boolean any = k.api().callAttr("has_accounts").toBoolean(); JobScheduler s = c.getSystemService(JobScheduler.class);
        if (!any || how.equals("manual")) s.cancel(JOB); else { long min = how.equals("hour") ? 60 : 15; JobInfo old = s.getPendingJob(JOB); if (old == null || old.getIntervalMillis() != min * 60000) s.schedule(new JobInfo.Builder(JOB, new ComponentName(c, Fetch.class)).setPeriodic(min * 60000).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setPersisted(true).build()); }
        Intent i = new Intent(c, Live.class); if (any && how.equals("push")) try { c.startForegroundService(i); } catch (RuntimeException e) { Log.w(Core.TAG, "Dienst startet später", e); } else c.stopService(i);
    }

    @Override public boolean onStartJob(JobParameters p) {
        Core k = Core.get(this); k.run(() -> { try { k.alarm(k.api().callAttr("background", 90).toLong()); if (!Live.on) schedule(this); } finally { jobFinished(p, false); } }); return true;
    }
    @Override public boolean onStopJob(JobParameters p) { return false; }

    public static class Live extends Service {
        static volatile boolean on; private ConnectivityManager.NetworkCallback net; private final Handler h = new Handler(Looper.getMainLooper());

        @Override public void onCreate() {
            on = true; Notes.channels(this); net = new ConnectivityManager.NetworkCallback() { @Override public void onAvailable(Network n) { h.removeCallbacksAndMessages(null); h.postDelayed(() -> { Core k = Core.get(Live.this); k.run(() -> k.api().callAttr("network")); }, 2500); } };
            getSystemService(ConnectivityManager.class).registerDefaultNetworkCallback(net);
        }
        @Override public int onStartCommand(Intent i, int f, int id) {
            Notification n = new Notification.Builder(this, "dienst").setSmallIcon(R.drawable.ic_note).setColor(0xff2f6f8f).setContentTitle(i != null && i.getBooleanExtra("login", false) ? "Zugpost wartet auf deine Anmeldung" : "Zugpost wartet auf neue Mails").setOngoing(true).setShowWhen(false).setContentIntent(PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class), PendingIntent.FLAG_IMMUTABLE)).build();
            if (Build.VERSION.SDK_INT >= 34) startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE); else startForeground(1, n);
            Core k = Core.get(this); k.run(() -> k.api().callAttr("live")); return START_STICKY;
        }
        @Override public void onDestroy() { on = false; h.removeCallbacksAndMessages(null); getSystemService(ConnectivityManager.class).unregisterNetworkCallback(net); }
        @Override public IBinder onBind(Intent i) { return null; }
    }
}
