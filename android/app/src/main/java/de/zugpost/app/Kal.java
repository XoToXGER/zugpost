package de.zugpost.app;

import android.Manifest;
import android.content.*;
import android.database.Cursor;
import android.net.Uri;
import android.provider.CalendarContract.*;
import org.json.*;

/** Kalender des Geräts lesen und ändern. Google gleicht sie danach selbst ab. */
final class Kal {
    static String color(int c) { return String.format("#%06x", c & 0xffffff); }
    static String s(Cursor k, int i) { String v = k.getString(i); return v == null ? "" : v; }
    static boolean ok(Core c) { return c.may(Manifest.permission.READ_CALENDAR); }

    static String list(Core c) throws JSONException {
        JSONArray a = new JSONArray(); if (!ok(c)) return "[]";
        try (Cursor k = c.c.getContentResolver().query(Calendars.CONTENT_URI, new String[]{Calendars._ID, Calendars.CALENDAR_DISPLAY_NAME, Calendars.CALENDAR_COLOR, Calendars.ACCOUNT_NAME, Calendars.CALENDAR_ACCESS_LEVEL}, Calendars.VISIBLE + "=1", null, Calendars.ACCOUNT_NAME + "," + Calendars.IS_PRIMARY + " DESC," + Calendars.CALENDAR_DISPLAY_NAME)) {
            while (k != null && k.moveToNext()) a.put(new JSONObject().put("id", k.getLong(0)).put("name", s(k, 1)).put("color", color(k.getInt(2))).put("account", s(k, 3)).put("write", k.getInt(4) >= Calendars.CAL_ACCESS_CONTRIBUTOR));
        }
        return a.toString();
    }

    static String instances(Core c, long lo, long hi) throws JSONException {
        JSONArray a = new JSONArray(); if (!ok(c)) return "[]";
        Uri.Builder b = Instances.CONTENT_URI.buildUpon(); ContentUris.appendId(b, lo - 86400000L); ContentUris.appendId(b, hi + 86400000L);  // Ganztägiges steht in UTC
        String[] p = {Instances.EVENT_ID, Instances.BEGIN, Instances.END, Instances.TITLE, Instances.ALL_DAY, Instances.EVENT_LOCATION, Instances.DESCRIPTION, Instances.DISPLAY_COLOR, Instances.CALENDAR_ID, Instances.RRULE, Instances.CALENDAR_ACCESS_LEVEL, Instances.AVAILABILITY, Instances.UID_2445, Instances.ORIGINAL_ID, Instances.SELF_ATTENDEE_STATUS};
        try (Cursor k = c.c.getContentResolver().query(b.build(), p, Instances.VISIBLE + "=1 AND (" + Instances.STATUS + " IS NULL OR " + Instances.STATUS + "!=" + Events.STATUS_CANCELED + ")", null, Instances.BEGIN)) {
            while (k != null && k.moveToNext()) {
                if (k.getInt(14) == Attendees.ATTENDEE_STATUS_DECLINED) continue;
                a.put(new JSONObject().put("id", k.getLong(0)).put("begin", k.getLong(1)).put("end", k.getLong(2)).put("title", s(k, 3)).put("allday", k.getInt(4) == 1).put("loc", s(k, 5)).put("desc", s(k, 6)).put("color", color(k.getInt(7))).put("cal", k.getLong(8)).put("rrule", s(k, 9)).put("write", k.getInt(10) >= Calendars.CAL_ACCESS_CONTRIBUTOR).put("free", k.getInt(11) == Events.AVAILABILITY_FREE).put("uid", s(k, 12)));
            }
        }
        return a.toString();
    }

    static String event(Core c, long id) throws JSONException {
        ContentResolver r = c.c.getContentResolver(); JSONObject o;
        String[] p = {Events.CALENDAR_ID, Events.TITLE, Events.EVENT_LOCATION, Events.DESCRIPTION, Events.ALL_DAY, Events.DTSTART, Events.DTEND, Events.DURATION, Events.RRULE, Events.EVENT_TIMEZONE, Events.AVAILABILITY, Events.ORGANIZER, Events.CALENDAR_ACCESS_LEVEL, Events.DISPLAY_COLOR};
        try (Cursor k = r.query(ContentUris.withAppendedId(Events.CONTENT_URI, id), p, null, null, null)) {
            if (k == null || !k.moveToFirst()) throw new IllegalStateException("Diesen Termin gibt es nicht mehr.");
            long dur = k.isNull(6) ? duration(s(k, 7)) : k.getLong(6) - k.getLong(5);
            o = new JSONObject().put("id", id).put("cal", k.getLong(0)).put("title", s(k, 1)).put("loc", s(k, 2)).put("desc", s(k, 3)).put("allday", k.getInt(4) == 1).put("start", k.getLong(5)).put("duration", dur).put("rrule", s(k, 8)).put("tz", s(k, 9)).put("free", k.getInt(10) == Events.AVAILABILITY_FREE).put("organizer", s(k, 11)).put("write", k.getInt(12) >= Calendars.CAL_ACCESS_CONTRIBUTOR).put("color", color(k.getInt(13)));
        }
        int rem = -1; try (Cursor k = r.query(Reminders.CONTENT_URI, new String[]{Reminders.MINUTES}, Reminders.EVENT_ID + "=?", new String[]{"" + id}, Reminders.MINUTES)) { if (k != null && k.moveToFirst()) rem = Math.max(0, k.getInt(0)); }
        JSONArray at = new JSONArray(); try (Cursor k = r.query(Attendees.CONTENT_URI, new String[]{Attendees.ATTENDEE_NAME, Attendees.ATTENDEE_EMAIL, Attendees.ATTENDEE_STATUS}, Attendees.EVENT_ID + "=?", new String[]{"" + id}, null)) {
            while (k != null && k.moveToNext()) { int st = k.getInt(2); at.put(new JSONObject().put("name", s(k, 0)).put("email", s(k, 1)).put("partstat", st == Attendees.ATTENDEE_STATUS_ACCEPTED ? "ACCEPTED" : st == Attendees.ATTENDEE_STATUS_DECLINED ? "DECLINED" : st == Attendees.ATTENDEE_STATUS_TENTATIVE ? "TENTATIVE" : "NEEDS-ACTION")); }
        }
        return o.put("reminder", rem).put("attendees", at).toString();
    }

    /** ISO-Dauer wie P3600S, PT1H30M oder P1D in Millisekunden */
    static long duration(String d) {
        long t = 0, n = 0; boolean neg = d.startsWith("-");
        for (char x : d.toCharArray()) { if (x >= '0' && x <= '9') n = n * 10 + x - '0'; else { t += n * (x == 'W' ? 604800 : x == 'D' ? 86400 : x == 'H' ? 3600 : x == 'M' ? 60 : x == 'S' ? 1 : 0); n = 0; } }
        return (neg ? -t : t) * 1000;
    }

    static String save(Core c, JSONObject d) throws JSONException {
        if (!c.may(Manifest.permission.WRITE_CALENDAR)) return error("Zugpost darf den Kalender des Geräts noch nicht ändern. Erlaube das unter Einstellungen > Abruf und Benachrichtigungen > Berechtigungen.");
        ContentResolver r = c.c.getContentResolver(); long id = d.optLong("id"), key = d.optLong("key"); String how = d.optString("how", "all"); Uri u = ContentUris.withAppendedId(Events.CONTENT_URI, id), ex = ContentUris.withAppendedId(Events.CONTENT_EXCEPTION_URI, id);
        if (d.optBoolean("delete")) {
            ContentValues v = new ContentValues();
            if (how.equals("one")) { if (skip(r, u, key)) return "{}"; v.put(Events.ORIGINAL_INSTANCE_TIME, key); v.put(Events.STATUS, Events.STATUS_CANCELED); if (r.insert(ex, v) == null) return error("Der Termin ließ sich nicht löschen."); return "{}"; }
            if (how.equals("rest")) { return !rule(r, u, d.getString("oldrule"))  ? error("Der Termin ließ sich nicht löschen.") : "{}"; }
            return r.delete(u, null, null) == 0 ? error("Diesen Termin gibt es nicht mehr.") : "{}";
        }
        boolean all = d.getBoolean("allday"); String rule = d.optString("rrule"); long a = d.getLong("begin"), b = d.getLong("end"); ContentValues v = new ContentValues();
        v.put(Events.TITLE, d.getString("title")); v.put(Events.EVENT_LOCATION, d.getString("loc")); v.put(Events.DESCRIPTION, d.getString("desc")); v.put(Events.AVAILABILITY, d.optBoolean("free") ? Events.AVAILABILITY_FREE : Events.AVAILABILITY_BUSY); v.put(Events.ALL_DAY, all ? 1 : 0); v.put(Events.EVENT_TIMEZONE, all ? "UTC" : d.getString("tz")); String dur = all ? "P" + Math.max(1, (b - a) / 86400000L) + "D" : "P" + (b - a) / 1000 + "S"; long n = id;
        if (id != 0 && how.equals("one") && skip(r, u, key)) { v.put(Events.CALENDAR_ID, d.getLong("cal")); v.put(Events.DTSTART, a); v.put(Events.DTEND, b); Uri x = r.insert(Events.CONTENT_URI, v); if (x == null) return error("Der Termin ließ sich nicht anlegen."); n = ContentUris.parseId(x); }
        else if (id != 0 && how.equals("one")) {
            v.put(Events.ORIGINAL_INSTANCE_TIME, key); v.put(Events.DTSTART, a); v.put(Events.DURATION, dur); Uri x = r.insert(ex, v); if (x == null) return error("Der Termin ließ sich nicht ändern."); n = ContentUris.parseId(x);
        } else {
            boolean fresh = id == 0 || how.equals("rest");
            if (id != 0 && how.equals("rest")) { if (!rule(r, u, d.getString("oldrule"))) return error("Die Serie ließ sich nicht teilen."); }
            if (!fresh) try (Cursor k = r.query(u, new String[]{Events.DTSTART, Events.RRULE, Events.EVENT_TIMEZONE}, null, null, null)) {
                if (k == null || !k.moveToFirst()) return error("Diesen Termin gibt es nicht mehr.");
                if (!s(k, 1).isEmpty() && key != 0) { long len = b - a; a = k.getLong(0) + a - key; b = a + len; }  // Änderung am angezeigten Termin auf den Beginn der Serie übertragen
                if (!all && !d.optBoolean("zone") && !s(k, 2).isEmpty() && !s(k, 2).equals("UTC")) v.put(Events.EVENT_TIMEZONE, s(k, 2));
            }
            v.put(Events.DTSTART, a);
            if (rule.isEmpty()) { v.put(Events.DTEND, b); v.putNull(Events.RRULE); v.putNull(Events.DURATION); } else { v.put(Events.RRULE, rule); v.put(Events.DURATION, dur); v.putNull(Events.DTEND); }
            if (fresh) { v.put(Events.CALENDAR_ID, d.getLong("cal")); Uri x = r.insert(Events.CONTENT_URI, v); if (x == null) return error("Der Termin ließ sich nicht anlegen."); n = ContentUris.parseId(x); }
            else if (r.update(u, v, null, null) == 0) return error("Der Termin ließ sich nicht ändern.");
        }
        r.delete(Reminders.CONTENT_URI, Reminders.EVENT_ID + "=?", new String[]{"" + n}); int m = d.optInt("reminder", -1);
        if (m >= 0) { ContentValues q = new ContentValues(); q.put(Reminders.EVENT_ID, n); q.put(Reminders.MINUTES, m); q.put(Reminders.METHOD, Reminders.METHOD_ALERT); r.insert(Reminders.CONTENT_URI, q); }
        return new JSONObject().put("id", n).toString();
    }

    /** Neue Wiederholungsregel. Android berechnet die Termine nur neu, wenn der Beginn mitgeschrieben wird. */
    private static boolean rule(ContentResolver r, Uri u, String rule) {
        try (Cursor k = r.query(u, new String[]{Events.DTSTART, Events.DURATION, Events.EVENT_TIMEZONE, Events.ALL_DAY}, null, null, null)) {
            if (k == null || !k.moveToFirst()) return false;
            ContentValues v = new ContentValues(); v.put(Events.RRULE, rule); v.put(Events.DTSTART, k.getLong(0)); v.put(Events.DURATION, k.getString(1)); v.put(Events.EVENT_TIMEZONE, k.getString(2)); v.put(Events.ALL_DAY, k.getInt(3)); return r.update(u, v, null, null) > 0;
        }
    }

    /** Serien ohne Kennung vom Server (gerade angelegt oder nur auf dem Gerät) kennen in Android keine Ausnahmen: dort den Tag über EXDATE auslassen. */
    private static boolean skip(ContentResolver r, Uri u, long key) {
        try (Cursor k = r.query(u, new String[]{Events.DTSTART, Events._SYNC_ID, Events.DURATION, Events.RRULE, Events.EVENT_TIMEZONE, Events.ALL_DAY, Events.EXDATE}, null, null, null)) {
            if (k == null || !k.moveToFirst() || !k.isNull(1)) return false;
            java.text.SimpleDateFormat f = new java.text.SimpleDateFormat(k.getInt(5) == 1 ? "yyyyMMdd" : "yyyyMMdd'T'HHmmss'Z'", java.util.Locale.ROOT); f.setTimeZone(java.util.TimeZone.getTimeZone("UTC")); String x = f.format(new java.util.Date(key)), old = s(k, 6);
            ContentValues v = new ContentValues(); v.put(Events.EXDATE, old.isEmpty() ? x : old + "," + x); v.put(Events.DTSTART, k.getLong(0)); v.put(Events.DURATION, k.getString(2)); v.put(Events.RRULE, k.getString(3)); v.put(Events.EVENT_TIMEZONE, k.getString(4)); v.put(Events.ALL_DAY, k.getInt(5)); return r.update(u, v, null, null) > 0;
        }
    }

    static String error(String t) throws JSONException { return new JSONObject().put("error", t).toString(); }
}
