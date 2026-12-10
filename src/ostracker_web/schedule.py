# SPDX-License-Identifier: GPL-3.0-or-later
"""The built-in schedule (build step 6): once a day at a set time, in the container's time zone
(TZ), a run does what Update all does (checks everything you follow again, then queues the
systems with something new) and, if chosen, trims old versions once the downloads are done.
No cron: a thread looks every TICK seconds whether a run is due. Adapted from emutracker-web's
schedule.py.

The settings are webui.json's "schedule": {"on": bool, "time": "HH:MM", "trim": bool}.
What happened is kept in /config/web/schedule.json: when the schedule was last changed
("armed": a run is only due after that, so switching it on at 04:30 for 04:00 doesn't start
one at once), the last run and what it did.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
import threading
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ostracker import tracker as T

from . import catalogue, filespage
from .settings import write_safely

log = logging.getLogger("ostracker_web")

TICK = 30                      # seconds between looks at the clock
CATCH_UP = 3600                # a run missed by up to this long (server restarting) still starts
CHECK_WAIT = 1800              # how long a run waits for its release checks
TRIM_WAIT = 6 * 3600           # a scheduled trim waits this long at most for the run's downloads
DEFAULTS = {"on": False, "time": "04:00", "trim": False}
TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def zone():
    """The container's time zone (TZ), or UTC: (zone, name to show, from TZ?)."""
    name = os.environ.get("TZ", "").strip().lstrip(":")
    if name:
        try:
            return ZoneInfo(name), name, True
        except (ZoneInfoNotFoundError, ValueError):
            log.warning("TZ=%s isn't a time zone this server knows: using UTC", name)
    return dt.timezone.utc, "UTC", False


def choices(data) -> dict:
    """webui.json's schedule, checked, over the defaults."""
    s = dict(DEFAULTS)
    saved = data.get("schedule") if isinstance(data, dict) else None
    if isinstance(saved, dict):
        for key in ("on", "trim"):
            if isinstance(saved.get(key), bool):
                s[key] = saved[key]
        if isinstance(saved.get("time"), str) and TIME.fullmatch(saved["time"]):
            s["time"] = saved["time"]
    return s


class Schedule:
    def __init__(self, backend, checker, downloads, activity, prefs, clock=time.time):
        self.backend, self.checker, self.downloads, self.activity = backend, checker, downloads, activity
        self.prefs, self.clock = prefs, clock
        self.lock = threading.Lock()
        self.running = False
        self.thread = None
        self.path = backend.settings.web_dir / "schedule.json"

    # -- what happened --
    def state(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _note(self, **changes):
        with self.lock:
            data = self.state()
            data.update(changes)
            write_safely(self.path, json.dumps(data, indent=2) + "\n")

    def armed(self):
        """The schedule was changed (Settings saved with a different schedule)."""
        self._note(armed=self.clock())

    # -- when --
    def settings(self):
        return choices(self.prefs.read())

    def _moment(self, now, days=0):
        """Today's (or a later day's) set time, as a timestamp."""
        tz = zone()[0]
        hh, mm = map(int, self.settings()["time"].split(":"))
        day = dt.datetime.fromtimestamp(now, tz).date() + dt.timedelta(days=days)
        return dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz).timestamp()

    def due(self, now=None) -> bool:
        now = self.clock() if now is None else now
        if not self.settings()["on"]:
            return False
        moment = self._moment(now)
        state = self.state()
        since = max(float(state.get("armed") or 0), float(state.get("last_run") or 0))
        return moment <= now < moment + CATCH_UP and moment > since

    def next_run(self, now=None):
        """When the next run starts (a timestamp), or None when the schedule is off."""
        now = self.clock() if now is None else now
        if not self.settings()["on"]:
            return None
        moment = self._moment(now)
        return moment if now < moment or self.due(now) else self._moment(now, 1)

    # -- the work --
    def start_loop(self):
        threading.Thread(target=self._loop, name="schedule", daemon=True).start()

    def _loop(self):
        while True:
            try:
                if self.due():
                    self.run_now("Scheduled run")
            except Exception:                      # never stops the schedule
                log.exception("scheduled run")
            time.sleep(TICK)

    def run_now(self, why="Run now", wait=False):
        """Start a run (in the background, unless wait). False if one is going on."""
        with self.lock:
            if self.running:
                return False
            self.running = True
        self._note(last_run=self.clock())
        self.thread = threading.Thread(target=self._run, args=(why,), name="scheduled-run", daemon=True)
        self.thread.start()
        if wait:
            self.thread.join()
        return True

    def _run(self, why):
        try:
            followed = list(self.backend.followed())
            self.activity.add(f"{why}: checking the {len(followed)} system{'' if len(followed) == 1 else 's'} you follow")
            for eid in followed:
                self.checker.check(eid)
            try:
                self.checker.wait(CHECK_WAIT)
            except Exception:                      # a check that's still going is left to finish
                pass
            todo = catalogue.to_update(self.backend, self.checker)
            for eid, *_ in todo:
                self.downloads.enqueue(eid, why)
            n = len(todo)
            self.activity.add(f"{why}: {n} system{'' if n == 1 else 's'} to update" if n else
                              f"{why}: everything is up to date")
            result = f"{n} system{'' if n == 1 else 's'} to update" if n else "nothing new"
            if self.settings()["trim"]:
                result += "; " + self._trim(why)
            self._note(last_result=result)
        finally:
            with self.lock:
                self.running = False

    def _idle(self, seconds):
        """Wait until nothing is queued or downloading (a paused download isn't waited for)."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if not any(j.state != "paused" for j in self.downloads.active()):
                return True
            time.sleep(5 if TICK >= 5 else 0.05)
        return False

    def _trim(self, why):
        """Trim after the run's downloads (they move old versions into the archives first)."""
        if not self._idle(TRIM_WAIT):
            self.activity.add(f"{why}: downloads are still going on, so old versions weren't trimmed today")
            return "not trimmed (still downloading)"
        if self.downloads.active():
            self.activity.add(f"{why}: a download is paused, so old versions weren't trimmed today")
            return "not trimmed (a download is paused)"
        try:
            gone = filespage.trim(self.backend)
        except T.FolderBusy:
            self.activity.add(f"{why}: OS Tracker's command line was working on the collection; "
                              "old versions weren't trimmed")
            return "not trimmed (the command line was busy)"
        except OSError as e:
            self.activity.add(f"{why}: trimming stopped: {e}", tone="warn")
            return "trimming stopped"
        size = sum(g[3] for g in gone)
        text = (f"removed {len(gone)} old version{'' if len(gone) == 1 else 's'}, {catalogue.human(size)} freed"
                if gone else "no old versions to remove")
        self.activity.add(f"{why}: trim: {text}")
        return text
