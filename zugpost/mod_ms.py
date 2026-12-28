"""Modul „Microsoft“: Outlook-Kalender und -Kontakte in beide Richtungen abgleichen. Die E-Mail von Microsoft-Konten gehört zum Kern."""
from PySide6.QtCore import QTimer
from . import msgraph


class MS:
    def __init__(self, host):
        self.h, self.s = host, host.s

    def window(self, main):
        main.engine.calendars.connect(self.synced)

    def close(self):
        self.h.main and self.h.main.engine.calendars.disconnect(self.synced)

    def synced(self, *_):
        if msgraph.Sync.people_changed:
            msgraph.Sync.people_changed = False; self.h.main.people.refresh()

    def people_changed(self):
        """Kontakt hier geändert: bald übertragen"""
        if any(msgraph.mspeople.options(self.s, a)["on"] for a in msgraph.accounts(self.s)):
            QTimer.singleShot(3000, self.h.engine.google)

    def calendars(self):
        """Konten, deren Kalender abgeglichen werden: [(Konto, Klasse)]"""
        return [(a, msgraph.Sync) for a in msgraph.accounts(self.s)]

    def cal_sources(self, main):
        return [("Outlook verbinden …", lambda: self.manage(main))]

    def cal_manage(self, main, acc):
        """Verwaltet dieses Modul das Konto? Dann das Fenster dazu"""
        return [lambda: self.manage(main)] if acc.endswith(msgraph.MARK) else []

    def manage(self, main):
        from .ui_ms import OutlookDialog
        OutlookDialog(main).exec(); main.cal.load_cals(); main.cal.refresh(); main.cal.show_state()
