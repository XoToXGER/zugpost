"""Erster Aufruf aus Java: Umgebung setzen, bevor der Kern geladen wird."""
import os, time


def start(home, cache, tz, bridge):
    os.environ.update(ZUGPOST_HOME=home, ZUGPOST_ANDROID="1", TZ=tz, HOME=home); hasattr(time, "tzset") and time.tzset(); os.makedirs(home, exist_ok=True)
    from . import api
    api.start(bridge, cache); return api
