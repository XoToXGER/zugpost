package de.zugpost.app;

import android.app.NotificationManager;
import android.content.*;

/** Wecker, Knöpfe in Benachrichtigungen, Neustart des Geräts */
public class Wake extends BroadcastReceiver {
    @Override public void onReceive(Context c, Intent i) {
        String a = String.valueOf(i.getAction()); Core k = Core.get(c); PendingResult r = goAsync();
        k.run(() -> {
            try {
                if (a.equals("de.zugpost.KNOPF")) {
                    String kind = i.getStringExtra("kind"), what = i.getStringExtra("what"); long id = i.getLongExtra("id", 0); c.getSystemService(NotificationManager.class).cancel(kind, (int) id);
                    k.call("notification", "{\"kind\":\"" + kind + "\",\"id\":" + id + ",\"what\":\"" + what + "\"}");
                } else {
                    if (!a.equals("de.zugpost.WECKER")) Fetch.schedule(c);
                    k.alarm(k.api().callAttr("tick").toLong());
                }
            } finally { r.finish(); }
        });
    }
}
