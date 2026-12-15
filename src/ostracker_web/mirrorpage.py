# SPDX-License-Identifier: GPL-3.0-or-later
"""The Mirrors pop-up (Follow and Catalogue pages) as plain data, its speed checks and picks.

    Speeds          every mirror of a system timed in the background (OS Tracker's
                    measure_speeds, kept in its cache), one system at a time per request
    context(...)    the pop-up: the mode, what's in use, the official server, the mirrors grouped
                    by continent (yours first), each fastest first, with its country
    pick(...)       your pick for a system (OS Tracker's settings.json "mirror"), used in manual mode
    official(...)   a NOT VERIFIED system's official download address (SteamOS)
"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone

from ostracker import tracker as T

MODE_NAMES = {"official": "Official", "geoip": "GeoIP", "timezone": "Time zone", "region": "Region",
              "manual": "Manual"}
MODE_SAYS = {"official": "Official: images come from each project's own address.",
             "geoip": "GeoIP chooses automatically: the fastest mirror near you.",
             "timezone": "Time zone chooses automatically: the fastest mirror near you.",
             "region": "Region chooses automatically: the fastest mirror in your region."}
STALE = 24 * 3600            # speeds older than this are measured again when the pop-up opens


class FormError(ValueError):
    pass


class Speeds:
    """Background speed checks: {eid: thread}; errors kept until the next check."""

    def __init__(self, backend, activity=None):
        self.backend, self.activity = backend, activity
        self.lock = threading.Lock()
        self.running: dict[str, threading.Thread] = {}
        self.errors: dict[str, str] = {}

    def measuring(self, eid) -> bool:
        with self.lock:
            t = self.running.get(eid)
            return bool(t and t.is_alive())

    def start(self, eid) -> bool:
        """Measure a system's mirrors now, unless that's already going on."""
        e = self.backend.entries.get(eid)
        if not e or not T.entry_mirrors(e):
            return False
        with self.lock:
            t = self.running.get(eid)
            if t and t.is_alive():
                return False
            self.errors.pop(eid, None)
            t = threading.Thread(target=self._run, args=(eid, e), daemon=True, name=f"mirrors-{eid}")
            self.running[eid] = t
        t.start()
        return True

    def _run(self, eid, e):
        try:
            url = T.probe_link(eid, e, self.backend.os_settings())
            T.measure_speeds(eid, e, url)
        except Exception as err:          # shown in the pop-up; the next check tries again
            with self.lock:
                self.errors[eid] = str(err)

    def stale(self, eid) -> bool:
        when = T.saved_speeds(eid).get("when")
        try:
            return time.time() - datetime.fromisoformat(when).timestamp() > STALE
        except (TypeError, ValueError):
            return True

    def wait(self, eid, timeout=30):      # for the tests
        with self.lock:
            t = self.running.get(eid)
        if t:
            t.join(timeout)


def _ms(t):
    return "no answer" if t is None else f"{t * 1000:.0f} ms"


def context(backend, speeds, eid, start=True):
    """The pop-up for one system, or None if it has no mirrors."""
    e = backend.entries.get(eid)
    if not e or not T.entry_mirrors(e):
        return None
    settings = backend.os_settings()
    if start and (speeds.stale(eid) and not speeds.measuring(eid) and eid not in speeds.errors):
        speeds.start(eid)
    saved = T.saved_speeds(eid)
    times = saved.get("times") or {}
    mode = T.mirror_mode(settings)
    host, how = T.in_use(eid, e, settings)
    groups = [(continent, [(h, country, _ms(t) if times else "", t is not None or not times) for h, country, t in rows])
              for continent, rows in T.mirror_groups(e, settings, times)]
    place = T.find_location(settings, online=False)
    when = saved.get("when", "")
    if when:
        when = datetime.fromisoformat(when).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return dict(eid=eid, name=e["name"], mode=mode, mode_name=MODE_NAMES[mode], manual=mode == "manual",
                mode_says=MODE_SAYS.get(mode, ""),
                in_use=host, how=how, pick=T.mirror_pick(settings, eid),
                official=T.official_label(e), official_time=_ms(times.get(T.OFFICIAL)) if times else "",
                groups=groups, count=len(T.entry_mirrors(e)), measuring=speeds.measuring(eid),
                error=speeds.errors.get(eid, ""), when=when, file=saved.get("file", ""),
                region=T.CONTINENTS.get(T.continent_of(place[3]), "") if place else "")


def pick(backend, eid, value):
    """Save your pick for a system (manual mode uses it): a mirror's host or "official"."""
    e = backend.entries.get(eid)
    if not e or not T.entry_mirrors(e):
        raise FormError("That system has no mirrors.")
    if value != T.OFFICIAL and not T.mirror_base(e, value):
        raise FormError(f"{e['name']} has no mirror {value}.")
    settings = backend.os_settings()
    settings.setdefault("mirror", {})[eid] = value
    T.save_settings(settings)
    return e["name"]


def official(backend, eid):
    """A NOT VERIFIED system's official download address and page, or None."""
    e = backend.entries.get(eid)
    if not e or "unverified" not in e:
        return None
    return dict(eid=eid, name=e["name"], **e["unverified"])


def unverified_note(e):
    """The confirmation text for following a NOT VERIFIED system, or ""."""
    if "unverified" not in e:
        return ""
    return (f"{e['name']} is NOT VERIFIED: {e['unverified']['why']} Follow it anyway?")
