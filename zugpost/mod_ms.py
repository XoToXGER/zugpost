"""Modul „Microsoft“: Outlook-Kalender in beide Richtungen abgleichen. Die E-Mail von Microsoft-Konten gehört zum Kern."""
from . import msgraph


class MS:
    def __init__(self, host):
        self.h, self.s = host, host.s

    def calendars(self):
        """Konten, deren Kalender abgeglichen werden: [(Konto, Klasse)]"""
        return [(a, msgraph.Sync) for a in msgraph.accounts(self.s)]

    def cal_sources(self, main):
        return [("Outlook-Kalender verbinden …", lambda: self.manage(main))]

    def cal_manage(self, main, acc):
        """Verwaltet dieses Modul das Konto? Dann das Fenster dazu"""
        return [lambda: self.manage(main)] if acc.endswith(msgraph.MARK) else []

    def manage(self, main):
        from .ui_ms import OutlookDialog
        OutlookDialog(main).exec(); main.cal.load_cals(); main.cal.refresh(); main.cal.show_state()
