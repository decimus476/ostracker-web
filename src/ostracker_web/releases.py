# SPDX-License-Identifier: GPL-3.0-or-later
"""Release checks: what the newest releases of the followed systems are, and which of their files
the collection still needs. In the background, a few at a time.

A check is OS Tracker's own `plan()` (what `ostracker explain` prints): it asks each followed
channel's source for its releases, keeps the files of the followed editions and CPU types, and
compares them with the manifest. Its result is turned into plain data (`summary`) and kept in
<config>/web/releases.json, so the Catalogue has something to show right after a restart.

A result older than FRESH seconds is checked again when the Catalogue is shown.
"""

from __future__ import annotations

import copy
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from ostracker import tracker as T

from .settings import write_safely

FRESH = 6 * 3600          # a check older than this is done again
WORKERS = 4               # checks at once


def check_text(asset):
    """What protects a file: "checksum file + signature", "MD5 only"... (as `explain` says it)."""
    weak = asset.digest.split(":", 1)[0] if asset.digest else (
        "md5" if re.search(r"md5", asset.checksums.rsplit("/", 1)[-1], re.I) else "")
    text = "MD5 only" if weak == "md5" else "SHA-1 only" if weak == "sha1" else "checksum"
    signed = bool(asset.signature or (asset.checksums and asset.signs == "inline"))
    return text + (" + signature" if signed else ", no signature")


def summary(p, entry, today=None) -> dict:
    """A plan as plain data (for the page and releases.json)."""
    lines = []
    for r, wanted in p.releases:
        need = {a.name for a in T.todo(p, r, wanted)}
        end = T.end_of_life(entry, r.line, r.version) if r.channel == "stable" else None
        lines.append({
            "line": r.line, "channel": r.channel, "version": r.version, "date": r.date,
            "url": r.url, "notes": r.notes, "end": end,
            "files": [{"name": a.name, "size": a.size, "edition": a.edition, "cpu": a.cpu,
                       "need": a.name in need, "check": check_text(a)} for a in wanted]})
    return {"lines": lines,
            "waiting": [{"line": r.line, "channel": r.channel, "version": r.version, "due": due}
                        for r, due in p.waiting],
            "ended": list(p.ended),
            "errors": [[channel, msg] for channel, msg in p.errors],
            "newest": p.newest,                     # the release Newest follows ("" = none)
            "newest_waiting": [[line, list(missing)] for line, missing in p.newest_waiting]}


class Checker:
    def __init__(self, backend, path, clock=time.time, workers=WORKERS):
        self.backend, self.path, self.clock = backend, path, clock
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(workers, thread_name_prefix="check")
        self.running = set()            # ids being checked now
        self.futures = []
        self.results = self._load()     # id -> {"checked": time, "follow": choices, "summary": {...}}
        self.version = 0                # goes up with every result (the page refreshes on it)

    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save(self):
        with self.lock:
            text = json.dumps(self.results, indent=1, sort_keys=True)
        write_safely(self.path, text + "\n")

    # -- reading --
    def result(self, eid, follow=None):
        """The last check of a system, or None. A check made for other follow choices (another
        edition or channel chosen since) doesn't count."""
        with self.lock:
            r = self.results.get(eid)
        if r is None or (follow is not None and r.get("follow") != follow):
            return None
        return r

    def busy(self, eid=None) -> bool:
        with self.lock:
            return bool(self.running) if eid is None else eid in self.running

    def record(self, eid, follow, result, available=None):
        """Keep a check's result (a download's plan counts as one: it looked at the sources).
        `available`: every supported release line, followed or not (for the Follow page's tick
        boxes); kept from the last check that found them when not given."""
        with self.lock:
            old = self.results.get(eid) or {}
            if available is None and follow.get("lines") is None:
                available = [l["line"] for l in result["lines"]] or None
            self.results[eid] = {"checked": self.clock(), "follow": follow, "summary": result,
                                 "available": available if available is not None else old.get("available")}
            self.version += 1
        self._save()

    # -- checking --
    def check(self, eid):
        """Check one system in the background (nothing if it's being checked already)."""
        with self.lock:
            if eid in self.running:
                return
            self.running.add(eid)
            self.version += 1
            self.futures = [f for f in self.futures if not f.done()]
            self.futures.append(self.pool.submit(self._check, eid))

    def check_now(self, eid):
        """Check one system and wait for it (the downloads use this). Returns its result."""
        with self.lock:
            self.running.add(eid)
        self._check(eid)
        return self.result(eid)

    def _available(self, eid, entry, settings, follow):
        """Every supported release line of a system that follows some of them only (a second
        look at the sources, as if it followed them all), or None."""
        if follow.get("lines") is None:
            return None
        every = copy.deepcopy(settings)
        every["follow"][eid] = {**follow, "lines": None}
        try:
            p = T.plan(eid, entry, every, self.backend.root, today=date.fromtimestamp(self.clock()))
        except Exception:
            return None
        return [r.line for r, _ in p.releases if r.channel == "stable"] or None

    def preview(self, eid):
        """Check a system as it would be followed now (its own choices, or the defaults for one
        not followed yet), and wait: the Follow page asks, to list its release lines before you
        save. Returns its result, or None for a system that isn't in the list."""
        entry = self.backend.entries.get(eid)
        if entry is None:
            return None
        settings = self.backend.os_settings()
        follow = settings["follow"].get(eid) or {"channels": [T.first_channel(entry)],
                                                 "editions": [T.main_edition(entry)], "lines": None}
        settings["follow"][eid] = follow
        try:
            p = T.plan(eid, entry, settings, self.backend.root, today=date.fromtimestamp(self.clock()))
            result = summary(p, entry)
        except Exception as e:
            result = {"lines": [], "waiting": [], "ended": [], "errors": [["all", f"{type(e).__name__}: {e}"]]}
        self.record(eid, follow, result)
        return self.result(eid)

    def check_stale(self, eids=None):
        """Check the followed systems (or those named) whose last check is old or missing."""
        settings = self.backend.os_settings()
        followed = self.backend.followed(settings)
        for eid in (followed if eids is None else [e for e in eids if e in followed]):
            r = self.result(eid, followed[eid])
            if r is None or self.clock() - r.get("checked", 0) > FRESH:
                self.check(eid)

    def check_all(self):
        for eid in self.backend.followed():
            self.check(eid)

    def wait(self, timeout=30):
        """Until every check started so far has finished (for the tests)."""
        with self.lock:
            futures = list(self.futures)
        for f in futures:
            f.result(timeout)

    def _check(self, eid):
        try:
            settings = self.backend.os_settings()
            entry = self.backend.entries.get(eid)
            follow = settings["follow"].get(eid)
            if entry is None or follow is None:
                return
            try:
                p = T.plan(eid, entry, settings, self.backend.root, today=date.fromtimestamp(self.clock()))
                result = summary(p, entry)
            except Exception as e:           # plan() reports the sources' problems itself
                result = {"lines": [], "waiting": [], "ended": [], "errors": [["all", f"{type(e).__name__}: {e}"]]}
            self.record(eid, follow, result, self._available(eid, entry, settings, follow))
        finally:
            with self.lock:
                self.running.discard(eid)
                self.version += 1
