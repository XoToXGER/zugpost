# Zugpost 0.17

E-Mail, Kalender, Kontakte, Aufgaben und Notizen in einem Programm für CachyOS und andere Arch-Systeme, Windows und macOS.

## Installieren

Die neueste Version liegt hier: https://github.com/XoToXGER/zugpost-updates/releases/latest

Ab 0.13 geht es auch im Programm: Hilfe > Auf Updates prüfen.

### CachyOS und Arch Linux

```
sudo pacman -U zugpost-0.19.0-1-any.pkg.tar.zst
sudo pacman -S --needed hunspell hunspell-de hunspell-en_us espeak-ng sound-theme-freedesktop libpst
```

Die zweite Zeile ist freiwillig: Rechtschreibprüfung, Vorlesen, Töne und Import von Outlook-Dateien. Selbst bauen geht im entpackten Quelltext mit `makepkg -si`, ohne `sudo`.

Entfernen: `sudo pacman -R zugpost`. Daten: `~/.local/share/zugpost`

### Windows 10 und 11

`Zugpost-0.19.0-Windows.exe` starten. Administratorrechte sind nicht nötig. Zugpost ist nicht mit einem kostenpflichtigen Zertifikat signiert, deshalb warnt Windows beim ersten Start: „Weitere Informationen“, dann „Trotzdem ausführen“. Tu das nur bei der Datei von deiner eigenen Projektseite.

Als Standard für E-Mail-Links: Windows-Einstellungen > Apps > Standard-Apps > Zugpost.

Entfernen: Einstellungen > Apps. Daten: `%LOCALAPPDATA%\Zugpost`

### macOS

`Zugpost-0.19.0-macOS-AppleSilicon.dmg` öffnen und Zugpost in den Ordner „Programme“ ziehen. Die Datei läuft auf Macs mit Apple-Chip (M1 und neuer), nicht auf Intel-Macs. Zugpost ist nicht bei Apple beglaubigt. Beim ersten Start blockiert macOS deshalb: Systemeinstellungen > Datenschutz & Sicherheit, dort „Dennoch öffnen“.

Entfernen: Zugpost aus „Programme“ löschen. Daten: `~/Library/Application Support/Zugpost`

### Unterschiede

| | CachyOS | Windows | macOS |
| --- | --- | --- | --- |
| Passwörter | KWallet, GNOME-Schlüsselbund | Anmeldeinformationsverwaltung | Schlüsselbund |
| Rechtschreibung | hunspell | in Windows eingebaut | in macOS eingebaut |
| Vorlesen | espeak-ng | in Windows eingebaut | in macOS eingebaut |
| PGP | gnupg | Gpg4win nötig | GPG Suite oder `brew install gnupg` |
| .pst-Import | libpst | nicht möglich | `brew install libpst` |

Auf dem Mac gilt ⌘ statt Strg. Abweichend sind ⇧⌘U für Gelesen/ungelesen und ⌥⌘1 bis 9 für QuickSteps.

**Umstieg von einer älteren Version:** einfach darüber installieren, nichts vorher entfernen. Zugpost bitte vorher schließen, wenn du von 0.4 kommst. Zugpost ergänzt die vorhandene Datenbank beim ersten Start. Erstelle vorher eine Sicherung (Einstellungen > Daten).

**Umzug auf einen anderen Rechner:** auf dem alten Rechner eine Sicherung erstellen und auf dem neuen zurückspielen. Das geht auch zwischen Windows, macOS und Linux. Passwörter musst du neu eingeben. Nutze danach nur einen der beiden Stände weiter: Die Rechner gleichen sich nicht untereinander ab, nur über deine Mailserver und Google.

Erst ansehen, ohne Konto und ohne deine Daten anzufassen: `zugpost --demo`

## Konto einrichten

Beim ersten Start fragt Zugpost nach Name, Adresse und Passwort und füllt die Server für viele Anbieter selbst aus.

| Anbieter | Was du brauchst |
| --- | --- |
| GMX, WEB.DE | IMAP im Webpostfach einschalten |
| Gmail | App-Passwort (Google-Konto, Bestätigung in zwei Schritten muss an sein) |
| iCloud | app-spezifisches Passwort |
| Outlook.com, live.de, Microsoft 365 | eigene Client-ID, siehe unten |
| andere | IMAP- und SMTP-Server des Anbieters |

Behalte dein bisheriges Programm parallel, bis du Zugpost einige Zeit geprüft hast. IMAP-Nachrichten bleiben auf dem Server; Löschen und Verschieben wirkt aber auch dort.

### Google

Datei > Konto hinzufügen > Google. Es gibt zwei Wege:

- **Über Google anmelden** (ab 0.14, PC): Der Assistent führt dich einmalig durch die Einrichtung eines eigenen kostenlosen Google-Projekts. Danach meldest du dich nur noch im Browser an, auf Wunsch gleich mit Kalender. Hast du die Zugangsdatei schon für den Kalender eingerichtet, entfällt das. Google warnt beim Anmelden vor einer nicht geprüften App: Das ist deine eigene.
- **Mit App-Passwort:** Bestätigung in zwei Schritten einschalten, unter https://myaccount.google.com/apppasswords ein App-Passwort erstellen und in Zugpost eintragen.

Ein vorhandenes Konto umstellen: Einstellungen > Konten > Bearbeiten, bei „Anmeldung“ auf „Über Google anmelden“ wechseln.

Zum Archivieren legt Zugpost in Gmail das Label „Archive“ an.

### Microsoft-Konten (outlook.de, live.de, Hotmail, Microsoft 365)

**Ab 0.14 führt dich der Assistent durch alle Schritte:** Datei > Konto hinzufügen, dann „Microsoft privat“ oder „Microsoft 365 Firma oder Schule“. Für die Firma schreibt er dir eine fertige Mail an die IT. Hier stehen dieselben Schritte zum Nachlesen.

Microsoft erlaubt keine Anmeldung per Passwort oder App-Passwort. Ein Programm muss bei Microsoft registriert sein, und Zugpost hat keine zentrale Registrierung. Du legst sie einmal selbst an; sie gilt für alle deine Microsoft-Konten.

**Vorher bedenken:** Seit 2024 geht das bei privaten Konten nur noch mit einem eigenen Azure-Verzeichnis. Dafür verlangt Microsoft beim Anlegen des kostenlosen Azure-Kontos üblicherweise eine Kreditkarte. Wer das nicht möchte, nutzt für diese Konten besser Thunderbird oder Evolution.

1. Auf outlook.com je Konto: Einstellungen > E-Mail > Weiterleitung und IMAP, dort IMAP einschalten.
2. Kostenloses Azure-Konto anlegen: https://azure.microsoft.com/free
3. https://entra.microsoft.com öffnen, „App-Registrierungen“, „Neue Registrierung“.
4. Kontotyp: Organisationen und persönliche Microsoft-Konten. Keine Umleitungsadresse.
5. Unter „Authentifizierung“ öffentliche Clientflüsse zulassen.
6. Unter „API-Berechtigungen“ delegiert hinzufügen: IMAP.AccessAsUser.All, SMTP.Send, offline_access.
7. Die Anwendungs-ID (Client) in Zugpost eintragen und dem angezeigten Code folgen. Beim zweiten Konto ist die ID schon ausgefüllt.

Meldest du mehrere Konten an, nimm für jedes ein privates Browserfenster, sonst wird leicht das falsche verbunden. Die Menüs können bei Microsoft anders heißen. Dieser Weg ist gebaut, aber noch nicht mit einem echten Microsoft-Konto getestet.

#### Firmenkonto bei Microsoft 365: was die IT einrichtet

Du brauchst dafür kein eigenes Azure-Konto. Die IT deiner Firma trägt Zugpost einmal ein und gibt dir die Client-ID:

1. Microsoft Entra > App-Registrierungen > Neue Registrierung, Name „Zugpost“, nur Konten in diesem Organisationsverzeichnis, keine Umleitungsadresse.
2. Authentifizierung: „Öffentliche Clientflüsse zulassen“ auf Ja (Anmeldung mit Gerätecode).
3. API-Berechtigungen, delegiert: IMAP.AccessAsUser.All, SMTP.Send, offline_access. Danach Administratorzustimmung erteilen.
4. IMAP und „Authentifiziertes SMTP“ für dein Postfach einschalten, IMAP auch für das freigegebene Postfach.
5. Für das freigegebene Postfach dir persönlich „Vollzugriff“ und „Senden als“ geben.

Verbietet eine Regel für bedingten Zugriff den Gerätecode, muss die IT entscheiden, ob sie eine Ausnahme macht. Ein Client-Geheimnis braucht Zugpost nicht, und es sieht nur Postfächer, auf die du selbst Zugriff hast.

### Freigegebenes Postfach öffnen (Shared Mailbox)

Ein Postfach wie info@ oder support@, das mehrere Personen gemeinsam nutzen. Richte zuerst dein eigenes Konto ein, dann: Datei > Freigegebenes Postfach öffnen, oder Einstellungen > Konten > Freigegebenes Postfach.

| Mailserver | So öffnet Zugpost das Postfach | Voraussetzung |
| --- | --- | --- |
| Microsoft 365 | mit deiner Microsoft-Anmeldung | „Vollzugriff“ und „Senden als“, dir persönlich gegeben; IMAP und SMTP für die Postfächer eingeschaltet; die Client-ID ist in der Firma zugelassen |
| Exchange im eigenen Haus | mit deinem Passwort, Anmeldename\Alias | „Vollzugriff“ und „Senden als“, IMAP eingeschaltet |
| Dovecot, Cyrus und andere mit IMAP-Freigaben | als Ordner in deinem Konto; „Freigegebene Postfächer suchen“ zeigt alle | Postfach für dich freigegeben |

- Das Postfach steht als eigener Eintrag in der Ordnerliste. Antworten gehen von selbst unter seiner Adresse hinaus, beim Schreiben wählst du es unter „Von“.
- Lesen, Verschieben und Löschen wirkt für alle, die das Postfach nutzen.
- Gesendetes landet im Ordner „Gesendet“ des Postfachs. Microsoft 365 legt oft zusätzlich eine Kopie in deinen eigenen Ordner.
- „Im Auftrag von“ gibt es für Server, auf denen du nicht „Senden als“ darfst. Ob der Server das annimmt, zeigt nur ein Versuch.
- Abwesenheitsantworten und automatisches Archivieren lassen freigegebene Postfächer aus.
- Fehlt dem Postfach ein Papierkorb, landet Gelöschtes in deinem eigenen.
- Nicht möglich: private Konten (outlook.com, live.de), Delegierung bei Google, Kalender des freigegebenen Postfachs.

Geprüft gegen nachgebaute Server, noch nicht mit einem echten Firmen-Postfach.

### Google Kalender lesen und bearbeiten

Google verlangt dafür eine eigene Anmeldung über den Browser; das App-Passwort gilt nur für E-Mail. Du brauchst einmalig eine eigene Client-Datei von Google. In Zugpost: Kalender > … > Google-Kalender verbinden. Dort sind die Seiten verlinkt.

1. **Projekt:** Bei Google Cloud anmelden, ein Projekt anlegen (Name egal), die „Google Calendar API“ einschalten.
2. **Anmeldung einrichten:** App-Name „Zugpost“, deine Adresse als Kontakt, Zielgruppe „Extern“. Danach unter „Zielgruppe“ auf „App veröffentlichen“. Eine Prüfung durch Google musst du nicht beantragen.
3. **Client:** „Client erstellen“, Typ „Desktop-App“, die JSON-Datei herunterladen.
4. In Zugpost „Datei wählen und verbinden“ und im Browser anmelden. Google warnt vor einer nicht geprüften App. Das ist deine eigene: „Erweitert“, dann fortfahren. **Beide Häkchen** für den Kalender setzen.

Lässt sich die App nicht veröffentlichen, trage dich unter „Zielgruppe“ als Testnutzer ein. Dann musst du dich alle 7 Tage neu anmelden; deine Änderungen bleiben dabei gespeichert.

Die heruntergeladene JSON-Datei kannst du danach löschen. Zugpost legt die Zugangsdaten im Schlüsselbund ab. Teile die Datei mit niemandem.

**So läuft der Abgleich**

- Eigene Änderungen gehen nach etwa 2 Sekunden zu Google, Änderungen von dort kommen alle 2 Minuten oder mit F9.
- Links unten im Kalender siehst du, ob alles übertragen ist. Offline Geändertes wird später nachgeholt.
- Ändern beide Seiten verschiedene Angaben, werden sie zusammengeführt. Bei derselben Angabe zeigt Zugpost einen Konflikt, und du entscheidest.
- Serien: einzelne Termine, „ab hier“ und ganze Serie.
- Einladungen und Absagen verschickt Google selbst.
- Nur lesbar sind fremde Kalender ohne Schreibrecht, fremde Einladungen (Zusagen geht per Rechtsklick) sowie besondere Einträge wie Geburtstage oder Fokuszeiten.
- Zusätzliche Erinnerungen per Popup, Termine mit mehreren Wiederholungsregeln und Google-Aufgaben kann Zugpost nicht bearbeiten.

Sichere deinen Google-Kalender vor dem ersten Verbinden: calendar.google.com > Einstellungen > Importieren und exportieren > Exportieren.

### Outlook-Kalender ansehen

Nur zum Lesen: outlook.com > Kalendereinstellungen > Freigegebene Kalender > Kalender veröffentlichen > ICS-Link. In Zugpost über „Internetkalender abonnieren“ einfügen. Wer den Link kennt, kann deine Termine lesen.

## Aus Outlook übernehmen

- Nachrichten: in Outlook als `.pst` exportieren, in Zugpost Einstellungen > Daten > Outlook-Datei importieren (braucht `libpst`)
- Kontakte: in Outlook als CSV exportieren, in Zugpost Kontakte > Importieren
- Kalender: in Outlook als `.ics` speichern, in Zugpost Kalender > … > Importieren

## Aus Evolution übernehmen

- Mails: Einstellungen > Daten > Maildir-Ordner importieren (`~/.local/share/evolution/mail/local`)
- Kalender: in Evolution als `.ics` speichern, in Zugpost unter Kalender > … > Importieren
- Kontakte: in Evolution als vCard speichern, in Zugpost unter Kontakte > Importieren

## Neu in 0.17: KI-Widerspruch und mehr in der Android-App

**„Keine KI gewünscht“:** Zugpost sucht den Satz selbst, bevor etwas an eine KI geht. Es zählt nur neu geschriebener Text. Zitate, Sätze aus eigenen Signaturen und Anleitungen wie „schreiben Sie bitte …“ gelten nicht als Widerspruch. Wer widerspricht, steht unter Einstellungen > KI-Assistent > Wünschen keine KI und bleibt dauerhaft außen vor, auch als Zitat in fremden Mails und beim Sortieren. Für Firmenmails sollte der Datenschutz der Firma prüfen, ob der Hinweis ausreicht.

**Android:** Updates sucht die App beim Start, höchstens alle sechs Stunden. Für „Über Google anmelden“ brauchst du dieselbe Zugangsdatei wie am PC. KI-Assistent und Sortieren bitte nur auf einem Gerät einschalten. In der App arbeitet der KI-Assistent mit Claude, eine lokale KI gibt es nur am PC. Newsletter und bekannte Absender sortiert die App auch ohne KI.

## Neu in 0.16: Sicherheit und POP3 (PC)

**Signierte Updates:** Zu jeder Version gehört eine Datei `…-Signatur.json` mit den Prüfsummen aller Dateien, unterschrieben mit einem Ed25519-Schlüssel. Der öffentliche Teil steht in `zugpost/update.py`, der geheime liegt als `UPDATE_SIGNKEY` bei GitHub. Fehlt die Unterschrift oder passt sie nicht, wird nichts installiert.

**S/MIME:** Einstellungen > Verschlüsselung > eigenes Zertifikat importieren (.p12 oder .pfx). Danach erscheinen im Schreibfenster „Signieren“ und „Verschlüsseln“. Zertifikate anderer merkt sich Zugpost aus gültig signierten Mails. Verschlüsseln geht mit RSA-Zertifikaten. Der Betreff bleibt lesbar, ein Rückruf von Zertifikaten wird nicht geprüft, und die Suche findet keinen verschlüsselten Text.

**POP3:** Beim Hinzufügen eines Kontos unter „Abruf“ wählen. POP3 holt nur den Posteingang, Ordner und Lesestatus gleichen sich nicht mit anderen Geräten ab. Zugpost löscht auf dem Server nur, was es selbst abgeholt hat, und nur, wenn du es so einstellst.

## Neu in 0.13: Sortier-Assistent und Updates (PC)

**Einmal aufräumen:** Start > Verschieben > Sortieren > Postfach sortieren. Wähle das Konto und klicke auf „Vorschläge machen“. Du kannst Ordner umbenennen, zusammenlegen, Absender umhängen oder abwählen. Erst „Einsortieren“ legt neue Ordner im Postfach an und verschiebt die Mails.

- Vorhandene Ordner haben Vorrang. Ein neuer wird erst ab 5 passenden Mails vorgeschlagen.
- Ungelesene, gekennzeichnete, angeheftete und zurückgestellte Mails sowie Mails mit offener Aufgabe bleiben im Posteingang.
- Die KI sieht nur Absender, Adresse, Anzahl und bis zu vier Betreffzeilen, nie den Text. Verschlüsselte und als vertraulich gekennzeichnete Mails lässt sie aus. Sie arbeitet nur in Konten, die unter KI-Assistent angehakt sind. Ohne KI schlägt Zugpost Ordner vor, in denen schon Mails desselben Absenders liegen.
- Rückgängig: Sortieren > Letzte Sortierung rückgängig machen. Angelegte Ordner bleiben dabei bestehen. Gelöscht wird nie etwas.

**Neue Mails:** Einstellungen > Sortieren. Für jeden Ordner gilt „Nachfragen“, „Automatisch“ oder „Nichts tun“. Beim Nachfragen steht der Vorschlag über der geöffneten Mail. Automatisch verschoben wird erst, wenn du die Mail gelesen hast; das lässt sich umstellen. Verschiebst du Mails von Hand, merkt sich Zugpost den Absender. Ab dem zweiten Mal darf er automatisch einsortiert werden, wenn der Ordner dafür freigegeben ist.

**Updates:** Hilfe > Auf Updates prüfen. Zugpost lädt die Datei, vergleicht die Prüfsumme und installiert sie. Unter Linux fragt das System nach deinem Passwort, auf dem Mac ziehst du Zugpost selbst in „Programme“. Ab 0.15 sieht Zugpost bei jedem Start nach und zeigt eine neue Version mit ihren Änderungen an. „Überspringen“ verschiebt sie bis zum nächsten Start. Abschalten kannst du das per Häkchen im Fenster oder unter Einstellungen > Allgemein. Dabei erfährt GitHub deine Internetadresse, sonst nichts. Alle Änderungen stehen unter Hilfe > Neuigkeiten.

## Neu in 0.12: KI-Assistent (PC)

Der KI-Assistent prüft neue Mails, in denen du persönlich angesprochen bist, schätzt die Wichtigkeit ein und schlägt Aufgaben vor. Er ist ab Werk aus. Einschalten: Einstellungen > KI-Assistent.

- **Wann wird geprüft?** Die Mail geht nur an dich, oder dein Name steht im neu geschriebenen Text. Newsletter, Einladungen, Junk und verschlüsselte Mails gehen nie an die KI. Automatische Mails prüft sie nur, wenn sie nach Termin, Buchung oder Rechnung klingen. Mit lokaler KI ist das eingeschaltet, mit Claude aus, ändern unter „Feinheiten“. Als privat oder vertraulich gekennzeichnete Mails auch nicht, das lässt sich ändern.
- **Welche Konten?** Nur die, die du anhakst. Bei Firmenmails muss die Firma zugestimmt haben.
- **Termine:** Schlägt jemand ein Treffen mit festem Tag vor, bietet Zugpost einen Termin an. Er öffnet sich ausgefüllt und wird erst mit dem Speichern eingetragen, nie von allein.
- **Ältere Mails prüfen:** Ansicht „KI-Vorschläge“ > „Mails jetzt prüfen“, wahlweise 3, 7, 30 oder 90 Tage zurück, höchstens 200 Mails auf einmal. In der App über den Blitz unter „Aufgaben“, höchstens 40.
- **Vorschläge** stehen über der Mail, unter „KI-Vorschläge“ im Ordnerbereich und oben bei den Aufgaben. Auf Wunsch legt Zugpost die Aufgaben automatisch an. Stehst du nur in Kopie, bleibt es beim Vorschlag.
- **Claude:** braucht einen API-Schlüssel von platform.claude.com mit eigenem Guthaben, ein Claude-Abo gilt dafür nicht. Übertragen werden Absendername, Betreff, Datum, Text, ein Stück der zitierten Nachricht, Namen der Anhänge, dein Name und Titel offener Aufgaben aus derselben Unterhaltung. Die Monatsgrenze steht auf 2 USD.
- **Lokale KI:** „KI auf diesem PC einrichten“ prüft Grafikkarte, Arbeitsspeicher und freien Platz, schlägt ein Modell vor, lädt nach deiner Zustimmung Ollama und das Modell und misst das Tempo. Unter Windows und macOS kommt Ollama direkt vom Hersteller und wird gegen fest hinterlegte Prüfsummen verglichen, unter CachyOS installiert es pacman. Es startet bei Bedarf, ist nur von diesem Rechner aus erreichbar und endet mit Zugpost. Ein vorhandenes Ollama im eigenen Netz trägst du unter „Andere Adresse“ ein. Deine Mails gehen nicht ins Internet.
- Die KI kann nichts senden, löschen oder verschieben. Sie kann sich irren, wichtige Mails also weiter selbst lesen.

## Schnellaktionen in der Mailliste (0.12, PC)

Fährst du mit der Maus über eine Mail, erscheinen neben dem Datum vier Symbole: gelesen oder ungelesen, kennzeichnen, anheften, löschen. Die geöffnete Mail bleibt dabei geöffnet. Löschen macht Strg+Z rückgängig, außer im Papierkorb. Abschalten: Einstellungen > Ansicht.

Im Ordnerbereich wird der Ordner unter der Maus hervorgehoben. Ein Hinweis nennt die Zahl der Mails, der Knopf mit den drei Punkten öffnet das Ordnermenü.

## Behoben in 0.11.1

- Mails mit eigenem Dunkel-Stil (zum Beispiel von Audible) zeigten im dunklen Design weiße Schrift auf weißem Grund. Betrifft PC und Android.

## Neu in 0.11 (nur Android)

- **App-Sperre** mit Fingerabdruck, Gesicht oder Geräte-PIN. Gilt nur auf diesem Gerät und kommt nicht in die Sicherung.
- **Kontoleiste** im Ordnermenü, Unterordner stehen unter ihrem Ordner und lassen sich einklappen.
- **Kalender:** Monat mit Titeln und durchgehenden Balken, Wochenleiste über der Tagesansicht, Zeitzone je Termin.
- **Einstellungen:** Suche und neun Akzentfarben.
- **Microsoft-Konten vorbereitet:** Der Knopf ist ausgegraut, bis unter Einstellungen > Konten > Konto hinzufügen > Microsoft-Konto eine Client-ID steht. Es ist dieselbe Registrierung wie am PC (Gerätecode, keine Umleitungsadresse). Noch nicht mit einem echten Microsoft-Konto getestet.

## Neu in 0.10: Zugpost für Android

Eine App für Handy und Tablet (Android 8 oder neuer, 64 Bit). Am Tablet im Querformat sieht sie aus wie am PC, mit Menüband, Ordnern, Liste und Lesebereich. Am Handy gibt es eine kompakte Ansicht mit Wischen.

- **Installieren:** APK auf dem Gerät öffnen und die Installation aus dieser Quelle erlauben. Updates installierst du einfach darüber.
- **Vom PC umziehen:** am PC eine Sicherung erstellen, aufs Gerät kopieren und unter Einstellungen > Sicherung zurückspielen. Verschlüsselte Sicherungen gehen auch. Nur die Passwörter trägst du neu ein.
- **Kalender:** Zugpost zeigt und bearbeitet die Kalender des Geräts, zum Beispiel Google. Eine Google-Cloud-Einrichtung brauchst du dort nicht. An diese Termine erinnert die Kalender-App des Geräts.
- **Sofort neue Mails:** Dafür hält ein Dienst die Verbindung offen, und Android zeigt eine stille Benachrichtigung. Alternativ alle 15 oder 60 Minuten.
- **Passwörter** verschlüsselt der Schlüsselspeicher von Android.
- **Post scannen:** Knopf über „Schreiben“ oder Kurzbefehl am App-Symbol. Aufnahme mit dem Scanner der Google-Play-Dienste, Texterkennung auf dem Gerät. Der Brief liegt danach als Nachricht mit PDF und Text im Ordner „Post“ des gewählten Kontos, also auf dessen Mailserver. Zugpost am PC prüft ihn mit der KI, wenn sie für das Konto eingeschaltet ist.
- **Nicht dabei:** PGP, S/MIME, PST-Import, Google-Kalender über die Cloud-Schnittstelle, automatische Sicherung.
- Regeln und automatische Antworten nur auf einem Gerät einschalten, sonst laufen sie doppelt.

## Neu in 0.9: Sicherungen mit Passwort

Beim ersten Start fragt Zugpost, ob Sicherungen verschlüsselt werden sollen, und erklärt Wirkung und Grenzen. Später geht es unter Einstellungen > Daten.

- **Wirkung:** Neue Sicherungen (Endung `.zugpost`) öffnet nur dein Passwort, auch die automatischen. Verfahren: scrypt für das Passwort, AES-256-GCM für den Inhalt. Beschädigte, veränderte oder abgeschnittene Dateien lehnt Zugpost ab. Jede verschlüsselte Sicherung wird nach dem Anlegen einmal ganz gelesen und geprüft.
- **Schützt** Sicherungen auf USB-Sticks, externen Festplatten und in Cloud-Ordnern.
- **Schützt nicht** die Nachrichten auf dem Rechner selbst. Dafür die Festplatte verschlüsseln: BitLocker, LUKS oder FileVault.
- **Passwort vergessen heißt Sicherung verloren.** Es lässt sich nicht zurücksetzen.
- Im Schlüsselbund liegt nur der daraus berechnete Schlüssel, damit die automatische Sicherung nicht nachfragen muss. Fehlt er, sichert Zugpost nicht heimlich unverschlüsselt, sondern meldet sich.
- Alte Sicherungen (`.tar.gz`) lassen sich weiter zurückspielen. Selbst angelegte unverschlüsselte Dateien löscht Zugpost nie, das musst du selbst tun.

## Neu in 0.8

- Freigegebene Postfächer (Shared Mailboxes) öffnen, beantworten und gemeinsam nutzen, Anleitung unter „Konto einrichten“

## Neu in 0.7: Signatur-Gestalter

Einstellungen > Signaturen > Gestalten, oder im Schreibfenster unter Signatur > Signatur gestalten.

- Fünf Vorlagen für privat und Firma, mit Logo oder rundem Foto, Akzentfarbe, Schrift, Grußformel, Kleingedrucktem, Profil-Links und einer Reihe weiterer Bilder mit Link
- Live-Vorschau, je Konto getrennt für neue Nachrichten und Antworten wählbar
- **Aus Zwischenablage:** übernimmt eine fertige Signatur, die du auf einer Webseite oder in Outlook kopiert hast. Bilder aus dem Internet lädt Zugpost nur nach Rückfrage und bettet sie fest ein.
- **Signatur kopieren:** für Outlook oder andere Programme
- Mehrere Standorte oder Rollen: Signatur duplizieren und anpassen

Bilder in der Signatur gehen mit jeder Nachricht mit. Der Gestalter zeigt, wie groß das ist.

## Neu in 0.6

- **Neue Nachrichten sofort:** Zugpost hält je Konto eine Verbindung zum Posteingang offen, und der Server meldet Neues direkt (IMAP IDLE). Andere Ordner werden weiter im eingestellten Abstand abgerufen. Den Zustand zeigt Senden/Empfangen > Status, ausschalten geht unter Einstellungen > Allgemein.
- **Automatische Sicherung:** wöchentlich, die letzten drei Stände bleiben. Zeitplan, Anzahl und Ordner stehen unter Einstellungen > Daten. Voreingestellt ist ein Ordner neben den Zugpost-Daten; gegen einen Festplattenausfall hilft nur ein anderes Laufwerk. Die Sicherungen sind nicht verschlüsselt.
- **Bilder im Text:** einfügen über das Menüband oder aus der Zwischenablage. Große Bilder werden auf 1600 Pixel verkleinert, Größe und Beschreibung änderst du per Rechtsklick. In voller Größe sendest du ein Bild als Anhang.
- **Tabellen** beim Schreiben: Größe aufziehen, mit Tab zur nächsten Zelle, Zeilen und Spalten per Rechtsklick.
- **Vorschau** für PDF, Bilder und Textdateien: Klick auf den Anhang, zurück mit Esc.

## Neu in 0.5

- **Menüband** mit eigenen Symbolen für E-Mail, Kalender, Kontakte, Aufgaben, Notizen und das Schreibfenster. Doppelklick auf einen Reiter klappt es ein. Anpassen unter Einstellungen > Menüband, zurück zur schmalen Leiste unter Einstellungen > Ansicht > Bedienung.
- **Kontoeinrichtung:** Google Mail, Outlook.com, GMX, WEB.DE, T-Online und iCloud werden beim Eintippen der Adresse erkannt, die Server trägt Zugpost selbst ein. Für eigene Adressen bei Google Workspace wählst du unter „Anbieter“ Google Mail.
- **Aktualisierung unter Windows:** Das neue Installationsprogramm beendet ein laufendes Zugpost und ersetzt die alte Version. Deine Daten bleiben.

## Neu in 0.3: Funktionen aus dem klassischen Outlook

| Bereich | Neu |
| --- | --- |
| Nachrichten | QuickSteps mit Tastenkürzel, Aufräumen von Unterhaltungen, Nachverfolgung mit Fälligkeit und Erinnerung, Antwort mit Besprechung, als Anlage weiterleiten, Kopieren, Speichern als PDF, HTML oder Text, Vorlesen, Lesemodus |
| Schreiben | Rechtschreibprüfung, mehrere Signaturen, Zitierweise wählbar, Adressbuch, Vertraulichkeit, Ablaufdatum, andere Antwortadresse, Übermittlungsbestätigung, Vorgaben für neue Nachrichten |
| Senden und Empfangen | Nur senden, alles abbrechen, Status, nicht sofort senden, automatische Antworten bei Abwesenheit |
| Ordner | verschieben, kopieren, Eigenschaften, Postfachgröße, Archivieren alter Nachrichten von Hand oder automatisch, Suchordner bearbeiten, RSS-Feeds |
| Ansicht | anpassbare Symbolleiste, Gruppen für jede Sortierung, 3 Vorschauzeilen, mehr Spalten, Aufgabenleiste, Ansicht zurücksetzen |
| Suche | Suchbereich, Treffer hervorgehoben, Papierkorb einbeziehen |
| Kalender | Planungsansicht, Feiertage je Bundesland und Österreich, andere Zeit vorschlagen, Termine früher beenden, dritte Zeitzone, Link für Online-Besprechungen, Einladungen automatisch beantworten |
| Kontakte, Aufgaben | CSV-Import, Prüfung auf doppelte Kontakte, Sortierung, Erinnerung an fällige Aufgaben, Farben, Aufgabe per E-Mail |

Gut zu wissen:

- Automatische Antworten, Regeln und automatisches Archivieren arbeiten nur, solange Zugpost läuft.
- Fälligkeiten, Kategorien und QuickSteps liegen nur auf diesem Rechner. Die Kennzeichnung selbst steht auch auf dem Server.
- Aufräumen und Archivieren verschieben Nachrichten auch auf dem Server.

**Bewusst weggelassen:** Teams, OneNote, Viva, Copilot, OneDrive, LinkedIn und COM-Add-Ins, weil sie zu Microsoft-Programmen gehören. Exchange-Funktionen wie Abstimmungen, Rückruf, Raumsuche und fremde Postfächer, weil sie einen Exchange-Server brauchen. Übersetzen, weil dafür dein Text an einen fremden Dienst ginge. Außerdem Posteingang mit Relevanz, Formulare, Barrierefreiheitsprüfung, andere Kalendersysteme und Sonderzeichen-Kodierungen.

## Was drin ist

**E-Mail:** mehrere Konten, gemeinsamer Posteingang, Offline-Kopie, Unterhaltungen, Regeln, Suchordner, Suchsprache (`von:ana hat:anhang ist:ungelesen vor:24.12.2026`), Kategorien, Kennzeichnen, Anheften, Zurückstellen, Aufräumen, Ignorieren, Blockieren, Favoriten, Ordnerfarben, Vorlagen, Signaturen, geplantes Senden, Senden rückgängig, Lesebestätigung, Wichtigkeit, PGP signieren und verschlüsseln, Drucken, `.eml`- und `.mbox`-Export.

**Ansicht:** Lesebereich rechts, unten oder aus, Zeilenabstand, 0 bis 3 Vorschauzeilen, Liste oder Spalten, Schriftgröße, hell und dunkel.

**Kalender:** Tag, 3 Tage, Arbeitswoche, Woche, Monat, Liste, mehrere Kalender, Serien mit Ausnahmen, Erinnerungen, Verschieben mit der Maus, Einladungen senden und beantworten, Konflikthinweis, Internetkalender, Geburtstage, Kalenderwochen, zweite Zeitzone, `.ics`-Import und -Export.

**Dazu:** Kontakte mit Listen und vCard, Aufgaben, Notizen, Sicherung und Wiederherstellung.

## Was fehlt

- Abgleich des Kalenders mit Nextcloud, iCloud oder Outlook und Abgleich von Kontakten. Mit Google Kalender geht es.
- LDAP, Seriendruck, Kalender freigegebener Postfächer
- Regeln laufen nur, während Zugpost offen ist, nicht auf dem Server.
- Microsoft-eigene Dienste wie Teams, Copilot, Exchange-Raumsuche oder Nachrichtenrückruf

## Sicherheit

- Passwörter liegen im Schlüsselbund des Systems, nie in der Datenbank.
- Nachrichten liegen unverschlüsselt im Datenordner, nur für dein Benutzerkonto lesbar. Verschlüssele deshalb die Festplatte.
- Sicherungen lassen sich mit einem Passwort verschlüsseln.
- Updates werden nur mit gültiger Unterschrift des Herausgebers installiert.
- Vor Links, die woanders hinführen als angezeigt, und vor riskanten Anhängen warnt Zugpost.
- Entschlüsselte Mails laden nie etwas aus dem Netz nach.
- Externe Bilder sind blockiert, Skripte in Mails abgeschaltet, Server-Zertifikate werden immer geprüft.

## Tastatur

Strg+1 bis 5 Bereiche · Strg+N Neu · Strg+R Antworten · Strg+Umschalt+R Allen antworten · Strg+Umschalt+F Weiterleiten · Strg+Eingabe Senden · Entf Löschen · Rücktaste Archivieren · Strg+Z Rückgängig · Strg+Q Gelesen/ungelesen · Strg+G Kennzeichnen · Strg+E Suchen · F9 Abrufen · F7 Rechtschreibung · Strg+Umschalt+1 bis 9 QuickSteps. Die ganze Liste steht unter Einstellungen > Hilfe.

## Tests

`python -m unittest discover tests`. Die Server- und Oberflächentests brauchen zusätzlich `pymap` und `aiosmtpd`.

Lizenz: GPL-3.0-or-later
