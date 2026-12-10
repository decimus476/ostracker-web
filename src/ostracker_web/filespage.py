# SPDX-License-Identifier: GPL-3.0-or-later
"""The Files page: every file in the collection, grouped by system, with Verify all, Trim now
and Delete (OS Tracker's `verify`, `trim` and `delete`, as its command line runs them).

    listing(...)        the page as plain data (groups of files, tags, totals); the templates only show it
    Verifier            Verify all in the background; the last result kept in /config/web/verify.json
    trim_preview(...)   what Trim now would remove: {(id, line, version): bytes}
    trim(...)           Trim now, inside the collection lock
    delete(...)         delete one file, or all of a system's, inside the collection lock

The collection lock is shared by everything in this program, so it doesn't keep trim and
delete away from this server's own downloads: the routes refuse them while a download runs
(trim: any; delete: that system's).
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode

from ostracker import tracker as T

from .catalogue import Tag, human
from .settings import write_safely

FOLD = 6                         # files shown per system before "Show N more"
SHOWS = (("all", "All"), ("current", "Current"), ("older", "Older"), ("unfollowed", "Not followed"))
SORTS = (("system", "By system"), ("size", "Largest first"), ("age", "Oldest first"))
# Checksum lists and signatures archived with a version (OS Tracker keeps no record of which
# archived files they are, so they're known by name): shown with their images, not as files of
# their own, and deleted with the version's last image.
COMPANION = re.compile(r"(^|[-_.])(SHA\d*SUMS?|B2SUMS?|CHECKSUMS?|MD5SUMS?)([-_.]|$)|\.(sig|asc|sign|gpg|minisig|sha\d+|md5)$",
                       re.IGNORECASE)
CHECK_TAGS = {"ok": Tag("OK", "ok"), "changed": Tag("FAILED", "bad"), "missing": Tag("MISSING", "bad"),
              "no checksum": Tag("NO CHECKSUM", "muted")}


@dataclass
class FileRow:
    path: str                    # from the system's folder (what delete takes)
    name: str                    # shown: the file name (an archived one with its line folder)
    version: str
    size: int
    when: float                  # the file's time: when it was downloaded
    line: str                    # the release line ("13", "rolling"; "" at the top of the folder)
    older: bool
    tag: Tag | None = None       # OLDER / TRIM / ROLLING...
    check: Tag | None = None     # the last verify's result

    @property
    def date(self):
        return datetime.fromtimestamp(self.when).strftime("%Y-%m-%d") if self.when else ""


@dataclass
class Group:
    eid: str
    name: str
    kind: str
    folder: str                  # shown: /data/linux/debian
    followed: bool
    files: list = field(default_factory=list)    # [FileRow], all of them
    count: int = 0
    size: int = 0
    busy: bool = False           # downloading now: no Delete

    @property
    def oldest(self):
        return min((f.when for f in self.files), default=0)


def _line_of(path):
    """The release line folder a stored file is in: "13" for 13/x.iso and 13/_archive/13.1/x.iso."""
    parts = path.split("/")
    if T.ARCHIVE in parts:
        parts = parts[:parts.index(T.ARCHIVE)]
    else:
        parts = parts[:-1]
    return "/".join(parts)


def _mtime(p):
    try:
        return p.lstat().st_mtime
    except OSError:
        return 0


def _shown(root, folder):
    """/data/linux/debian: the folder as the container sees it."""
    try:
        return "/data/" + folder.relative_to(root).as_posix()
    except ValueError:
        return str(folder)


def systems_on_disk(backend, settings):
    """[(kind, id, folder)] for every system folder with files, followed or not, in the list or not."""
    return T.entry_folders(backend.root, settings)


def trim_preview(backend, settings):
    """What Trim now would remove: {(id, line, version): bytes}."""
    out = {}
    for _kind, eid, folder in systems_on_disk(backend, settings):
        for line, version, size in T.trim_folder(eid, folder, settings, dry_run=True):
            out[(eid, line, version)] = size
    return out


def _group(backend, settings, kind, eid, folder, checks, trimmed):
    entry = backend.entries.get(eid)
    g = Group(eid, entry["name"] if entry else eid, kind, _shown(backend.root, folder),
              eid in settings["follow"])
    stored = T.stored_files(folder)
    for line, files in stored.current:
        for f in files:
            row = FileRow(f.path, f.name.rsplit("/", 1)[-1], f.version, f.size, _mtime(folder / f.path), line, False)
            if line in T.CHANNELS and line != "stable":
                row.tag = Tag(line.upper(), "accent")
            g.files.append(row)
    for version, files in stored.older:
        images = [f for f in files if not COMPANION.search(f.name.rsplit("/", 1)[-1])]
        companions = [f for f in files if f not in images] if images else []
        g.size += sum(f.size for f in companions)
        for f in images or files:
            line = _line_of(f.path)
            row = FileRow(f.path, f.name.rsplit("/", 1)[-1], version, f.size, _mtime(folder / f.path), line, True)
            row.tag = Tag("TRIM", "warn") if (eid, line, version) in trimmed else Tag("OLDER", "muted")
            g.files.append(row)
    for row in g.files:
        state = checks.get(f"{eid}/{row.path}")
        row.check = CHECK_TAGS.get(state) if state else None
    g.count, g.size = len(g.files), g.size + sum(f.size for f in g.files)
    return g


def listing(backend, settings, verifier, downloads, q="", show="all", sort="system", only=""):
    """The page: groups (each with the files to show, after the filter), the totals, what a
    trim frees, the last verify."""
    show = show if show in dict(SHOWS) else "all"
    sort = sort if sort in dict(SORTS) else "system"
    checks = verifier.states()
    trimmed = trim_preview(backend, settings)
    groups, totals = [], {"files": 0, "current": 0, "older": 0}
    busy = {j.eid for j in downloads.active()}
    for kind, eid, folder in systems_on_disk(backend, settings):
        g = _group(backend, settings, kind, eid, folder, checks, trimmed)
        if not g.files:
            continue
        totals["files"] += g.count
        current = sum(f.size for f in g.files if not f.older)
        totals["current"] += current
        totals["older"] += g.size - current          # with the archived checksum files
        g.busy = eid in busy
        groups.append(g)
    systems = len(groups)
    if only:
        groups = [g for g in groups if g.eid == only]
    if show == "unfollowed":
        groups = [g for g in groups if not g.followed]
    needle = q.strip().lower()
    for g in groups:
        rows = g.files
        if show == "current":
            rows = [f for f in rows if not f.older]
        elif show == "older":
            rows = [f for f in rows if f.older]
        if needle and needle not in g.name.lower() and needle not in g.eid:
            rows = [f for f in rows if needle in f.name.lower() or needle in f.version.lower()]
        if sort == "size":
            rows = sorted(rows, key=lambda f: -f.size)
        elif sort == "age":
            rows = sorted(rows, key=lambda f: f.when)
        g.files = rows
    groups = [g for g in groups if g.files]
    if sort == "size":
        groups.sort(key=lambda g: -sum(f.size for f in g.files))
    elif sort == "age":
        groups.sort(key=lambda g: g.oldest)
    else:
        groups.sort(key=lambda g: g.name.lower())
    here = {"q": q, "show": show, "sort": sort, "id": only}
    return dict(here=here, groups=groups, systems=systems, totals=totals, frees=sum(trimmed.values()),
                trims=len(trimmed), fold=FOLD, q=q, show=show, sort=sort, only=only,
                shows=SHOWS, sorts=SORTS, verify=verifier.summary(), root="/data")


def link(here, **change):
    """/files with the page's choices (filter, show, sort, one system, the opened group) and
    `change` applied; defaults are left out."""
    state = {**here, **change}
    defaults = {"q": "", "show": "all", "sort": "system", "id": "", "open": ""}
    query = [(k, v) for k, v in state.items() if k in defaults and v and v != defaults[k]]
    return "/files" + (f"?{urlencode(query)}" if query else "")


# -- Verify all --

class Verifier:
    """Verify all, one at a time, in a thread: each file checked against the checksum recorded
    when it was downloaded (OS Tracker's verify_folder). Reads only, so no lock. The last
    result is kept: {"finished", "counts", "problems": [[id, path, state]], "states"}."""

    def __init__(self, backend, path: Path, activity, clock=time.time):
        self.backend, self.path, self.activity, self.clock = backend, Path(path), activity, clock
        self.lock = threading.Lock()
        self.version = 0
        self.thread = None
        self.progress = None             # (files checked, system name) while running
        try:
            self.last = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(self.last, dict):
                self.last = {}
        except (OSError, ValueError):
            self.last = {}

    @property
    def running(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self):
        with self.lock:
            if self.running:
                return False
            self.progress = (0, "")
            self.thread = threading.Thread(target=self._run, name="verify", daemon=True)
            self.thread.start()
            self.version += 1
        return True

    def wait(self, timeout=30):
        t = self.thread
        if t is not None:
            t.join(timeout)

    def _run(self):
        counts, problems, states, done = {}, [], {}, 0
        self.activity.add("Verify all: started")
        try:
            settings = self.backend.os_settings()
            for _kind, eid, folder in systems_on_disk(self.backend, settings):
                entry = self.backend.entries.get(eid)
                name = entry["name"] if entry else eid

                def each(c, eid=eid, name=name):
                    nonlocal done
                    done += 1
                    if c.state != T.OK or not COMPANION.search(c.path.rsplit("/", 1)[-1]):
                        counts[c.state] = counts.get(c.state, 0) + 1    # an archived SHA256SUMS: not a file shown
                    states[f"{eid}/{c.path}"] = c.state
                    if c.state in (T.CHANGED, T.MISSING):
                        problems.append([eid, c.path, c.state])
                    with self.lock:
                        self.progress = (done, name)
                        self.version += 1
                T.verify_folder(folder, each)
            result = {"finished": self.clock(), "counts": counts, "problems": problems, "states": states}
        except Exception as e:                       # noqa: BLE001  (a folder went away...)
            result = {"finished": self.clock(), "counts": counts, "problems": problems, "states": states,
                      "error": str(e)}
        write_safely(self.path, json.dumps(result))
        bad = len(problems)
        self.activity.add(f"Verify all: {counts.get(T.OK, 0)} file{'' if counts.get(T.OK, 0) == 1 else 's'} OK"
                          + (f", {bad} failed" if bad else "") + (f" ({result['error']})" if "error" in result else ""),
                          tone="warn" if bad or "error" in result else "")
        with self.lock:
            self.last, self.progress = result, None
            self.version += 1

    def states(self):
        return self.last.get("states") or {}

    def summary(self):
        """For the page: running (files checked so far), or the last result."""
        if self.running and self.progress is not None:
            n, name = self.progress
            return dict(running=True, text=f"Verifying: {n} file{'' if n == 1 else 's'} checked"
                        + (f", now {name}" if name else ""))
        if not self.last:
            return None
        counts = self.last.get("counts") or {}
        ok = counts.get(T.OK, 0)
        finished = self.last.get("finished") or 0
        return dict(running=False, ok=ok, unknown=counts.get(T.UNKNOWN, 0),
                    problems=[(eid, path, CHECK_TAGS[state].text if state in CHECK_TAGS else state)
                              for eid, path, state in self.last.get("problems") or []],
                    error=self.last.get("error", ""),
                    when=datetime.fromtimestamp(finished).strftime("%Y-%m-%d %H:%M") if finished else "")


# -- Trim now, Delete --

def trim(backend):
    """Trim now: every system's archives to its keep counts. Returns [(name, line, version, bytes)].
    FolderBusy if the command line is working on the collection."""
    settings = backend.os_settings()
    out = []
    with T.COLLECTION_LOCK.hold(backend.root):
        for _kind, eid, folder in systems_on_disk(backend, settings):
            entry = backend.entries.get(eid)
            for line, version, size in T.trim_folder(eid, folder, settings):
                out.append((entry["name"] if entry else eid, line, version, size))
    return out


def folder_of(backend, eid):
    """A system's folder if it has files there (followed or not), else None."""
    for _kind, e, folder in systems_on_disk(backend, backend.os_settings()):
        if e == eid:
            return folder
    return None


def shown_files(stored):
    """A stored_files listing's files without the archived checksum files and signatures."""
    return [f for f in stored.files if not (f.archived and COMPANION.search(f.path.rsplit("/", 1)[-1]))]


def delete(backend, eid, path="", everything=False):
    """Delete one file (path as stored_files gives it) or all of a system's files. Returns
    (files deleted, bytes). FileNotFoundError when there's no such file; FolderBusy."""
    folder = folder_of(backend, eid)
    if folder is None:
        raise FileNotFoundError(eid)
    if everything:
        gone = T.delete_all(backend.root, folder)
        return len(shown_files(gone)), gone.size
    f = T.delete_file(backend.root, folder, path)
    size = f.size
    if f.archived:                      # the version's last image: its checksum files go too
        version_dir = path.rsplit("/", 1)[0] + "/"
        rest = [g for g in T.stored_files(folder).files if g.path.startswith(version_dir)]
        if rest and all(COMPANION.search(g.path.rsplit("/", 1)[-1]) for g in rest):
            for g in rest:
                size += T.delete_file(backend.root, folder, g.path).size
    return 1, size
