"""Module: Teile von Zugpost, die sich abschalten lassen. Der Kern kennt nur die Anschlussstellen (each), nie das Modul selbst.

Ein Modul ist eine Klasse in einer eigenen Datei und bekommt diesen Verteiler. Es bietet nur die Anschlussstellen an, die es braucht:
  fetched(konto, neue)     nach dem Abruf, im Hintergrund          due()                    regelmäßig und nach neuen Mails
  window(main)             das Fenster ist da                      close()                  Modul wird abgeschaltet
  halt()                   Zugpost wird beendet                    pages(dialog)            [(Name, Funktion)] für die Einstellungen
  list_head(main)          Leiste über der Nachrichtenliste        list_shown(key, suche)   andere Ansicht gewählt
  reader(main, mail)       [(Name, Leiste)] über der Nachricht     favorites()              [(Text, Schlüssel, Symbol, Anzahl)]
  filters()                [(Bedingung, Text)] im Filter           color(wert)              Farbe des Zeichens in der Liste
  moved(mail, von, nach)   Nachricht wurde verschoben              notice(konto, text)      Signatur, ergänzt
  tasks_head(main)         Leiste über den Aufgaben                tasks_shown()            Aufgaben neu gezeichnet
  commands(ort, main, sel) Befehle fürs Menüband                   mail_menu(main)          [(Symbol, Text, Funktion)] im Kontextmenü
  people_changed()         Kontakt hier geändert                  close() löst auch, was window() verbunden hat
  calendars()              [(Konto, Klasse)] zum Abgleichen       cal_sources(main)        [(Text, Funktion)] unter „Kalender hinzufügen“
  cal_manage(main, konto)  [Funktion] zum Verwalten des Kontos    covers(mail)             [(Art, Nummer)] schon über der Nachricht gezeigt
Ausgeschaltete Module werden nicht geladen; ihre Daten bleiben erhalten."""
import importlib, traceback
from collections import namedtuple

Info = namedtuple("Info", "key name text file cls")
ALL = (Info("ki", "KI und Sortieren", "Schlägt Aufgaben und Termine aus Mails vor und hilft beim Einsortieren in Ordner. Auch eingeschaltet arbeitet die KI erst, wenn du sie unter „KI-Assistent“ einrichtest.", "mod_ki", "KI"),
       Info("ms", "Microsoft", "Gleicht deine Outlook-Kalender und -Kontakte in beide Richtungen ab. Eingerichtet wird das im Kalender über „Outlook verbinden“. Für E-Mail von Microsoft-Konten brauchst du dieses Modul nicht.", "mod_ms", "MS"))


class Host:
    def __init__(self, store, engine):
        self.s, self.engine, self.main, self.live, self.errors = store, engine, None, {}, {}
        for i in ALL:
            self.on(i.key) and self.load(i)

    def on(self, key):
        return self.s.get("mods", {}).get(key, True)

    def load(self, i):
        try:
            m = self.live[i.key] = getattr(importlib.import_module("." + i.file, __package__), i.cls)(self); self.errors.pop(i.key, None)
            self.main and hasattr(m, "window") and m.window(self.main)
        except Exception as e:  # ein defektes Modul darf Zugpost nicht am Start hindern
            traceback.print_exc(); self.live.pop(i.key, None); self.errors[i.key] = str(e) or type(e).__name__

    def attach(self, main):
        self.main = main; self.each("window", main)

    def set(self, key, on):
        d = self.s.get("mods", {}); d[key] = bool(on); self.s.set("mods", d); i = next(x for x in ALL if x.key == key)
        if on and key not in self.live:
            self.load(i)
        elif not on and key in self.live:
            m = self.live.pop(key); hasattr(m, "close") and m.close()
        self.main and self.main.modules_changed()

    def each(self, hook, *a):
        """Anschlussstelle bei allen eingeschalteten Modulen aufrufen, Antworten als Liste"""
        return [f(*a) for m in list(self.live.values()) if (f := getattr(m, hook, None))]

    def join(self, hook, *a):
        """Wie each, aber für Anschlussstellen, die selbst Listen liefern"""
        return [x for r in self.each(hook, *a) for x in r or ()]
