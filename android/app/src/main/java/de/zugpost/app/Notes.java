package de.zugpost.app;

import android.app.*;
import android.content.*;
import android.os.Build;
import org.json.*;

/** Benachrichtigungen für Mails, Termine, Aufgaben und Fehler */
final class Notes {
    static void channels(Context c) {
        NotificationManager m = c.getSystemService(NotificationManager.class);
        m.createNotificationChannel(new NotificationChannel("mail", "Neue Nachrichten", NotificationManager.IMPORTANCE_DEFAULT)); m.createNotificationChannel(new NotificationChannel("remind", "Erinnerungen", NotificationManager.IMPORTANCE_HIGH)); m.createNotificationChannel(new NotificationChannel("error", "Probleme beim Senden und Abrufen", NotificationManager.IMPORTANCE_DEFAULT));
        NotificationChannel s = new NotificationChannel("dienst", "Verbindung für sofortige Mails", NotificationManager.IMPORTANCE_MIN); s.setShowBadge(false); m.createNotificationChannel(s);
    }

    static boolean may(Context c) { return c.getSystemService(NotificationManager.class).areNotificationsEnabled(); }

    static PendingIntent open(Context c, JSONObject o) { return PendingIntent.getActivity(c, o.toString().hashCode(), new Intent(c, MainActivity.class).setAction("de.zugpost.ZEIGEN").putExtra("ziel", o.toString()).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE); }

    static Notification.Action act(Context c, String kind, long id, String what, String text) {
        Intent i = new Intent(c, Wake.class).setAction("de.zugpost.KNOPF").putExtra("kind", kind).putExtra("id", id).putExtra("what", what);
        return new Notification.Action.Builder(null, text, PendingIntent.getBroadcast(c, (kind + id + what).hashCode(), i, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE)).build();
    }

    static void show(Context c, JSONArray a) throws JSONException {
        NotificationManager m = c.getSystemService(NotificationManager.class); int mails = 0;
        for (int i = 0; i < a.length(); i++) {
            JSONObject o = a.getJSONObject(i); String k = o.getString("kind"); long id = o.getLong("id"); boolean mail = k.equals("mail"), err = k.equals("error"); JSONObject z = err ? new JSONObject().put("kind", id <= -1000 ? "outbox" : "module").put("n", 0) : new JSONObject().put("kind", k).put("id", id).put("day", o.optString("day"));
            Notification.Builder b = new Notification.Builder(c, mail ? "mail" : err ? "error" : "remind").setSmallIcon(R.drawable.ic_note).setColor(0xff2f6f8f).setContentTitle(o.getString("title")).setContentText(o.optString("text")).setAutoCancel(true).setContentIntent(open(c, z)).setCategory(mail ? Notification.CATEGORY_EMAIL : err ? Notification.CATEGORY_ERROR : Notification.CATEGORY_EVENT);
            String more = o.optString("more"); b.setStyle(new Notification.BigTextStyle().bigText(more.isEmpty() ? o.optString("text") : o.optString("text") + "\n" + more));
            if (mail) { mails++; b.setGroup("mail").setGroupAlertBehavior(Notification.GROUP_ALERT_CHILDREN).setWhen(o.optLong("when") * 1000).setShowWhen(true).addAction(act(c, k, id, "read", "Gelesen")).addAction(act(c, k, id, "archive", "Archivieren")).addAction(act(c, k, id, "trash", "Löschen")); }
            if (k.equals("task")) b.addAction(act(c, k, id, "done", "Erledigt"));
            m.notify(k, (int) id, b.build());
        }
        if (mails > 0) m.notify("mail", 0, new Notification.Builder(c, "mail").setSmallIcon(R.drawable.ic_note).setColor(0xff2f6f8f).setGroup("mail").setGroupSummary(true).setGroupAlertBehavior(Notification.GROUP_ALERT_CHILDREN).setAutoCancel(true).setContentTitle("Neue Nachrichten").setContentIntent(open(c, new JSONObject().put("kind", "module").put("n", 0))).build());
    }

    static void cancel(Context c, JSONArray ids) throws JSONException {
        NotificationManager m = c.getSystemService(NotificationManager.class); for (int i = 0; i < ids.length(); i++) m.cancel("mail", ids.getInt(i));
        int n = 0; for (android.service.notification.StatusBarNotification s : m.getActiveNotifications()) if ("mail".equals(s.getTag()) && s.getId() != 0) { boolean gone = false; for (int i = 0; i < ids.length(); i++) gone |= ids.getInt(i) == s.getId(); if (!gone) n++; }
        if (n == 0) m.cancel("mail", 0);
    }
}
