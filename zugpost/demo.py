"""Erfundene Beispieldaten für zugpost --demo."""
import json, time, uuid
from datetime import date, datetime, timedelta
from email.utils import format_datetime
from . import ical, mailutil as mu

ME = ("Kim Sommer", "kim@example.org")


def fill(s):
    a = s.insert("accounts", kind="imap", name="kim@example.org", email=ME[1], realname=ME[0], imap_host="imap.example.org", smtp_host="smtp.example.org", signature="Kim Sommer\nBeispielweg 1, 12345 Musterstadt")
    f = {}
    for p, r in (("INBOX", "inbox"), ("Drafts", "drafts"), ("Sent", "sent"), ("Archive", "archive"), ("Junk", "junk"), ("Trash", "trash"), ("Projekte", ""), ("Projekte/Dachgarten", ""), ("Rechnungen", "")):
        f[p] = s.insert("folders", account_id=a, path=p, name=p, role=r)
    now = datetime.now().replace(second=0, microsecond=0); ids = {}

    def add(key, box, who, subj, text, ago, seen=0, reply=None, **k):
        fl = {x: k.pop(x) for x in ("pinned", "categories", "flagged") if x in k}; h = s.one("SELECT msgid FROM messages WHERE id=?", ids[reply])[0] if reply else ""
        m = mu.build(who, [ME] if who != ME else [("Lena Vogt", "lena@example.com")], [], [], subj, text, in_reply_to=h, **k); del m["Date"]; m["Date"] = format_datetime((now - ago).astimezone()); i, _ = s.add_message(f[box], m.as_bytes(), seen=seen); s.update("messages", i, **fl) if fl else None; ids[key] = i
    H, D = lambda n: timedelta(hours=n), lambda n: timedelta(days=n); L, T, M, J = ("Lena Vogt", "lena@example.com"), ("Tarek Aydin", "tarek@example.com"), ("Mira Castellan", "mira@example.net"), ("Jonas Brandt", "jonas@example.net")
    add("g1", "INBOX", L, "Dachgarten: Pflanzplan für März", "Hallo Kim,\n\nanbei der erste Entwurf. Die Hochbeete stehen jetzt an der Südseite, der Wasseranschluss bleibt links.\n\nKannst du bis Freitag auf die Maße schauen?\n\nViele Grüße\nLena", D(1) + H(3), 1, attachments=[("Pflanzplan.pdf", "application/pdf", b"%PDF-1.4 demo"), ("Masse.txt", "text/plain", b"Hochbeet 1: 200 x 80 cm")], categories="Arbeit")
    add("g2", "Sent", ME, "Re: Dachgarten: Pflanzplan für März", "Hallo Lena,\n\nsieht gut aus. Beet 2 müsste 20 cm schmaler werden, sonst geht die Tür nicht auf.\n\nKim", D(1), 1, "g1")
    add("g3", "INBOX", L, "Re: Dachgarten: Pflanzplan für März", "Guter Punkt, das ändere ich.\n\nIch habe außerdem beim Händler angerufen: Die Erde kommt am 14., du kannst also ab dem 15. mit dem Befüllen anfangen.\n\nLena\n\n> Beet 2 müsste 20 cm schmaler werden", timedelta(minutes=25), 0, "g1")
    start = (now + D(1)).replace(hour=10, minute=0); ev = dict(uid="demo-einladung", summary="Abstimmung Lieferung", location="Büro, 2. Stock", description="", start=start.isoformat(), end=(start + H(1)).isoformat(), allday=0, tz=ical.local_tz_name(), rrule="", exdates=[], recurrence_id="", reminder=-1, status="busy", private=0, category="", organizer=T[1], attendees=[{"email": ME[1], "name": ME[0]}], sequence=0)
    add("t", "INBOX", T, "Einladung: Abstimmung Lieferung", "Tarek lädt dich zu einer Besprechung ein.", H(2), 0, calendar=(ical.write_ics([ev], "REQUEST"), "REQUEST"))
    add("n", "INBOX", ("Stadtbücherei", "info@buecherei.example"), "Neu im Regal: Winterlektüre", "Unsere Tipps", H(5), 0, html_body='<div style="background:#f3efe6;padding:24px"><div style="max-width:520px;margin:auto;background:#fff;padding:24px;font-family:Georgia,serif"><h2 style="color:#6b3f2a;margin-top:0">Winterlektüre</h2><p>Drei Bücher für lange Abende, ab sofort zum Ausleihen.</p><img src="https://bilder.buecherei.example/regal.jpg" width="200" alt="Regal"><p><a href="https://buecherei.example/neu" style="background:#6b3f2a;color:#fff;padding:10px 16px;text-decoration:none">Zum Katalog</a></p></div></div>')
    add("m", "INBOX", M, "Fotos vom Wochenende", "Hi Kim,\n\nich habe die Bilder sortiert. Die vom See sind die besten geworden!\n\nMira", D(2), 1, flagged=1, categories="Privat")
    add("j", "INBOX", J, "Zugverbindung am Donnerstag", "Moin,\n\nder Zug um 8:12 fällt aus, ich nehme den um 8:42. Treffen wir uns direkt am Gleis?\n\nJonas", D(3), 0, importance=1, categories="Reise")
    add("p", "INBOX", ("Hausverwaltung Linde", "post@linde.example"), "Ablesung der Heizkosten", "Guten Tag,\n\ndie Ablesung findet am 12. Januar zwischen 9 und 12 Uhr statt. Bitte sorgen Sie dafür, dass die Heizkörper zugänglich sind.\n\nIhre Hausverwaltung", D(6), 1, pinned=1)
    for i, (w, x) in enumerate(((T, "Protokoll der letzten Runde"), (M, "Rezept für die Suppe"), (J, "Schlüssel gefunden"), (L, "Angebot für Rankgitter"), (T, "Neue Telefonnummer"), (J, "Kino am Samstag?"), (M, "Buchtipp"))):
        add(f"x{i}", "INBOX", w, x, "Hallo Kim,\n\nkurze Rückmeldung dazu, Einzelheiten besprechen wir am besten am Telefon.\n\nGruß", D(9 + i * 5), 1)
    add("r", "Rechnungen", ("Gartenmarkt", "rechnung@gartenmarkt.example"), "Rechnung 2041", "Ihre Rechnung", D(8), 1); add("d", "Drafts", ME, "Rückfrage zum Rankgitter", "Hallo Lena,\n\n", D(2), 1)
    s.insert("searchfolders", name="Ungelesen und wichtig", query="ist:ungelesen ist:wichtig"); s.insert("rules", name="Rechnungen ablegen", conditions=json.dumps([{"field": "subject", "op": "starts", "value": "Rechnung"}]), actions=json.dumps([{"do": "move", "value": str(f["Rechnungen"])}])); s.insert("templates", name="Terminvorschlag", subject="Terminvorschlag", body="<p>Hallo,</p><p>passt dir Dienstag um 10 Uhr?</p>")
    c = s.one("SELECT id FROM calendars")[0]; p = s.insert("calendars", name="Privat", color="#4f7f3a"); mon = datetime.combine(date.today() - timedelta(days=date.today().weekday()), datetime.min.time())

    def e(t, day, h, dur, cal=c, **k):
        x = mon + D(day) + H(h); s.insert("events", **{**dict(calendar_id=cal, uid=str(uuid.uuid4()), summary=t, start=x.isoformat(), end=(x + H(dur)).isoformat(), tz=ical.local_tz_name(), reminder=-1), **k})
    e("Wochenstart im Team", 0, 9, .75, rrule="FREQ=WEEKLY", category="Arbeit"); e("Pflanzplan prüfen", 1, 10, 2); e("Telefonat mit Gärtnerei", 1, 11, 1, status="tentative"); e("Mittagessen mit Mira", 2, 12.5, 1, p, location="Café am Markt"); e("Zahnarzt", 3, 8, 1, p, private=1); e("Lieferung Hochbeete", 3, 13, 3, location="Hof"); e("Schwimmen", 4, 17.5, 1.5, p, rrule="FREQ=WEEKLY")
    for t, a1, n, cal, cat in (("Baustelle Dachgarten", 1, 3, c, "Arbeit"), ("Mira zu Besuch", 4, 2, p, "Privat")):
        x = (mon + D(a1)).date(); s.insert("events", calendar_id=cal, uid=str(uuid.uuid4()), summary=t, start=x.isoformat(), end=(x + D(n)).isoformat(), allday=1, status="free", category=cat)
    for (n, m), o, t, b in ((L, "Vogt Landschaftsbau", "+49 30 5550101", (date.today() + D(3)).replace(year=1988).isoformat()), (T, "Aydin Logistik", "+49 30 5550102", ""), (M, "", "+49 30 5550103", ""), (J, "", "+49 30 5550104", "")):
        s.insert("contacts", uid=str(uuid.uuid4()), name=n, first=n.split()[0], last=n.split()[1], emails=json.dumps([m]), phones=json.dumps([t]), org=o, birthday=b, favorite=int(n == L[0]))
    s.insert("lists", name="Gartenteam", members=json.dumps([mu.formataddr_u(L), mu.formataddr_u(T)])); td = date.today()
    for t, d, pr in (("Maße für Beet 2 nachmessen", td + D(1), 1), ("Heizkörper freiräumen", td + D(14), 0), ("Bücher zurückgeben", td - D(1), 0), ("Fahrkarte buchen", None, 0)):
        s.insert("tasks", title=t, due=d.isoformat() if d else "", priority=pr)
    s.insert("notes", title="Einkauf Gartenmarkt", body="Einkauf Gartenmarkt\n\n- Blumenerde, 8 Säcke\n- Rankgitter\n- Tropfschlauch", modified=int(time.time())); s.insert("notes", title="Ideen für den Hof", body="Ideen für den Hof\n\nBank an die Westseite, Lichterkette über den Tisch.", modified=int(time.time()) - 9000)
