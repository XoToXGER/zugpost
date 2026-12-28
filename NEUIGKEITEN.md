## 0.20.0 (28.12.2026)

### Neu

- Mails hängen jetzt sichtbar an dem, was daraus entstanden ist: Im Termin und in der Aufgabe steht eine Zeile mit Absender und Betreff, ein Klick öffnet die Mail. Über der Mail steht, welcher Termin oder welche Aufgabe daraus wurde. Das bleibt auch nach dem Verschieben so. Löschst du eine solche Mail, weist Zugpost dich darauf hin.
- Android: neue Texterkennung beim Scannen von Post. Sie liest genauer, hält Spalten und Tabellen auseinander und schlägt einen Titel aus Absender und Betreff vor. Alles läuft auf dem Gerät. Die App ist dadurch größer, rund 75 MB.
- KI-Assistent und Sortieren lassen sich unter Einstellungen > Module ganz abschalten. Deine Daten bleiben dabei erhalten.

### Geändert

- Zugpost am PC braucht weniger Arbeitsspeicher und startet schneller, vor allem bei großen Postfächern. Auch der Download ist kleiner.
- Beim Verschieben von Mails mit der Maus hängt nur noch ein kleines Etikett mit Anzahl und Ziel am Zeiger statt der ganzen blauen Zeilen.

## 0.19.0 (27.12.2026)

### Neu

- Android: Post scannen. Brief fotografieren, Zugpost liest den Text auf dem Gerät und legt ihn als PDF im Ordner „Post“ ab. Der PC macht daraus Vorschläge für Aufgaben und Termine.
- „Post scannen“ gibt es auch als Kurzbefehl: lange auf das App-Symbol drücken.
- Automatische Mails, die nach Termin, Buchung oder Rechnung klingen, prüft die lokale KI jetzt mit. Mit Claude schaltest du das selbst ein. Newsletter und Werbung bleiben außen vor.

### Behoben

- Terminvorschläge übernehmen die Uhrzeit auch dann, wenn sie in einem anderen Satz steht als der Tag. Erfundene Uhrzeiten fallen weg.

## 0.18.1 (27.12.2026)

### Neu

- Die KI erkennt jetzt auch Termine. Ein Klick öffnet den ausgefüllten Termin, eingetragen wird er erst, wenn du speicherst. Aufgabe und Termin lassen sich gegeneinander tauschen.
- „KI-Vorschläge“: Mit „Mails jetzt prüfen“ sieht die KI auch ältere und schon einsortierte Mails durch. Danach steht da, was gefunden wurde und was nicht an die KI ging. In der App: Aufgaben > Blitz.
- KI auf diesem PC: Tempo und Grafikkarte stehen dauerhaft in den Einstellungen, dazu ein Knopf „Aktualisieren“ für Ollama und das Modell.

### Geändert

- Sortieren: Die KI soll Mails seltener in Ordner legen, die nur ähnlich klingen, und Bestellungen von Reisen und Buchungen unterscheiden.
- Android: Der KI-Assistent arbeitet nur noch mit Claude. Die lokale KI gibt es am PC. War sie in der App eingestellt, ist der KI-Assistent dort jetzt aus.

## 0.18.0 (27.12.2026)

### Neu

- KI auf diesem PC einrichten: Zugpost prüft Grafikkarte und Speicher, schlägt ein passendes Modell vor, lädt alles und misst das Tempo (Einstellungen > KI-Assistent). Deine Mails bleiben dabei auf deinem Rechner. Für Windows, CachyOS und macOS.
- Sortieren mit lokaler KI ist schneller: Eindeutige Newsletter erkennt Zugpost ohne KI, die Anfragen sind kürzer, und Modelle wie gemma4 oder qwen3.5 denken nicht mehr lange nach.
- Newsletter sortiert Zugpost jetzt auch ganz ohne KI.
- Der Sortier-Assistent nennt den Grund, wenn es keine Vorschläge gibt.

## 0.17.1 (27.12.2026)

### Behoben

- Sortieren ist wieder so schnell wie in 0.16. Die neue Prüfung auf „keine KI gewünscht“ hatte es ausgebremst.

## 0.17.0 (27.12.2026)

### Neu

- „Keine KI gewünscht“: Schreibt das jemand in seine Mail, geht nichts von ihm an die KI, auch künftig nicht. Geprüft wird nur auf deinem Gerät, zitierte Signaturen zählen nicht.
- Bei eingeschaltetem KI-Assistenten steht unter deinen Mails automatisch ein Hinweis für Empfänger. Text und Häkchen: Einstellungen > KI-Assistent.
- KI auf Wunsch nur bei Absendern, denen du schon geschrieben hast.
- Android: Updates in der App, mit geprüfter Signatur.
- Android: Über Google anmelden, ohne App-Passwort.
- Android: KI-Assistent mit Aufgabenvorschlägen und Sortier-Assistent.
- Android: „Beitreten“ für Teams, Zoom, Google Meet und Webex, dazu die Warnung vor irreführenden Links.
- Die Android-App trägt jetzt dieselbe Versionsnummer wie das PC-Programm.

### Behoben

- Android: Offene Aufgaben zeigten eine Null im Kreis.
- Android: Alle Sicherheitskorrekturen aus 0.16 gelten jetzt auch in der App.
- Android: Mails mit S/MIME wurden als PGP bezeichnet.

## 0.16.0 (27.12.2026)

### Neu

- Signierte Updates: Zugpost installiert nur noch Dateien, die vom Herausgeber unterschrieben sind.
- S/MIME: Mails mit Zertifikat unterschreiben, prüfen, ver- und entschlüsseln (Einstellungen > Verschlüsselung).
- POP3: beim Hinzufügen eines Kontos wählbar. Nachrichten bleiben auf dem Server, solange du nichts anderes einstellst.
- „Beitreten“ für Teams, Zoom, Google Meet und Webex: in Terminen, Einladungen und Erinnerungen.
- Warnung bei Links, die woanders hinführen, als im Text steht.
- Das Häkchen „Beim Start nicht mehr nach Updates suchen“ erscheint auch, wenn du selbst nach Updates suchst.

### Behoben

- Sicherheit: Absichtlich kaputte Mails konnten Zugpost einfrieren oder den Speicher füllen und so den Abruf aufhalten.
- Sicherheit: Bei signierten Mails konnte ein angehängter, nicht unterschriebener Text als geprüft erscheinen.
- Sicherheit: Mails konnten beim Öffnen heimlich Verbindung zu fremden Servern aufnehmen, trotz blockierter Bilder.
- Sicherheit: Beim Drucken, bei „Als PDF speichern“ und in Kurzhinweisen konnten Mails auf Dateien und Netzlaufwerke zugreifen.
- Sicherheit: Entschlüsselte Mails laden nie Bilder aus dem Netz nach. Darüber hätte ihr Inhalt nach außen gelangen können.
- Lange Dateinamen von Anhängen verbargen ihre Endung. Gewarnt wird jetzt auch bei Office-Dateien mit Makros und weiteren riskanten Arten.
- Beim Senden signierter Mails konnten lange Kopfzeilen neu umbrochen und die Signatur dadurch ungültig werden.
- Formulare in Mails verschwanden mitsamt ihrem Text.

## 0.15.0 (27.12.2026)

### Neu

- Zugpost sieht beim Starten nach, ob es eine neue Version gibt. Du kannst sie herunterladen oder überspringen, dann erinnert dich Zugpost beim nächsten Start. Per Häkchen lässt sich der Hinweis abschalten.
- Das Update-Fenster zeigt die Änderungen aller Versionen seit deiner, getrennt nach „Neu“ und „Behoben“.
- Alle Änderungen zum Nachlesen: Hilfe > Neuigkeiten.

## 0.14.0 (27.12.2026)

### Neu

- Assistent beim Anlegen von Konten: führt Schritt für Schritt durch Google, Microsoft privat und Microsoft 365 in der Firma, mit Links, Kopierknöpfen und einer fertigen Mail an die IT.
- Gmail ohne App-Passwort mit „Über Google anmelden“, auf Wunsch gleich mit Kalender. Vorhandene Konten lassen sich umstellen (Einstellungen > Konten).

## 0.13.0 (27.12.2026)

### Neu

- Sortier-Assistent: Start > Verschieben > Sortieren. Er schlägt passende Ordner vor, legt neue erst nach deiner Bestätigung an und lässt sich rückgängig machen.
- Neue Mails einsortieren: je Ordner automatisch, mit Nachfrage oder gar nicht (Einstellungen > Sortieren).
- Updates direkt im Programm: Hilfe > Auf Updates prüfen.

## 0.12.0 (27.12.2026)

### Neu

- KI-Assistent: erkennt Mails, in denen du persönlich um etwas gebeten wirst, und schlägt Aufgaben vor. Mit Claude oder einer eigenen KI über Ollama, anfangs ausgeschaltet.
- Schnellaktionen neben dem Datum, wenn du mit der Maus über eine Mail fährst.
- Der Ordner unter der Maus wird hervorgehoben.

## 0.11.1 (25.12.2026)

### Behoben

- Mails, die ein dunkles Design mitbringen, zeigten weiße Schrift auf weißem Grund.
- Beim Verschieben von Terminen mit der Maus ging die Anzeige manchmal verloren.
