# SPDX-License-Identifier: GPL-3.0-or-later
"""The Settings page (build step 6) as plain data, and what its forms change.

    save(...)        the form with a save bar: the schedule and the theme (webui.json), the
                     default keep count (OS Tracker's settings.json, as the Follow page)
    disk(...)        current / older / free space
    signature_programs()  sqv, gpg, signify, openssl: which the image has
    folders(...)     each kind's folder; change_folder() moves it as `ostracker folder --kind`
    mirrors(...)     how mirrors are chosen (OS Tracker's settings.json `mirror_mode`, as
                     `ostracker mirror mode`); picks per system are on the Follow page
    Token            the GitHub token (OS Tracker's github_token.txt, or the container's
                     OSTRACKER_GITHUB_TOKEN), and GitHub's answer to it
"""

from __future__ import annotations

import re
import shutil
import subprocess
import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from ostracker import __version__ as OSTRACKER_VERSION
from ostracker import tracker as T

from . import __version__, filespage, schedule
from .prefs import THEMES

REPO = "https://github.com/decimus476/ostracker-web"
TOKEN_CHARS = re.compile(r"[A-Za-z0-9_]{20,255}")


class FormError(ValueError):
    pass


def context(backend, prefs, sched):
    return dict(schedule=sched.settings(), theme=prefs.theme(), themes=THEMES)


def save(backend, prefs, form):
    """Read the save bar's form. Returns whether the schedule changed (FormError if a field
    is wrong; nothing is saved then)."""
    when = str(form.get("time", "")).strip()
    if not schedule.TIME.fullmatch(when):
        raise FormError("Give the time as hours and minutes, like 04:00.")
    theme = form.get("theme", "")
    if theme not in dict(THEMES):
        raise FormError("Choose a theme.")
    new = {"on": form.get("schedule_on") == "on", "time": when, "trim": form.get("trim") == "on"}
    os_settings = _read_mirrors(backend, form)
    old = schedule.choices(prefs.read())
    prefs.save(schedule=new, theme=theme)        # keep counts are each system's, on the Follow page
    if os_settings is not None:
        T.save_settings(os_settings)
    return new != old


# -- mirrors --

def mirrors(backend):
    """The Mirrors section: the mode, the region, the minimum speed, where you are (without
    going online) and your recent download speed."""
    settings = backend.os_settings()
    mode = T.mirror_mode(settings)
    place = T.find_location(settings, online=False)
    limit = T.min_speed(settings)
    typical = T.typical_download_speed()
    return dict(mode=mode, place=place, region=T.mirror_region(settings),
                regions=[(k, v) for k, v in T.CONTINENTS.items() if k != "AN"],
                min_speed=f"{limit / 1e6:g}" if limit else "",
                typical=f"{typical / 1e6:.1f}" if typical else "",
                window=T.SLOW_WINDOW, switches=T.SLOW_SWITCHES,
                count=sum(1 for e in backend.entries.values() if T.entry_mirrors(e)))


def _read_mirrors(backend, form):
    """OS Tracker's settings with the Mirrors choices, or None if the form has none (FormError
    if one is wrong)."""
    mode = form.get("mirror_mode")
    if mode is None:
        return None
    if mode not in T.MODES:
        raise FormError("Choose how mirrors are chosen.")
    settings = backend.os_settings()
    if mode == "region":
        region = str(form.get("mirror_region", "")).upper()
        if region not in T.CONTINENTS:
            raise FormError("Choose a region for the mirrors.")
        settings["mirror_region"] = region
    speed = str(form.get("mirror_min_speed", "")).strip()
    try:
        value = float(speed) if speed else 0.0
    except ValueError:
        value = -1
    if value != value or not 0 <= value <= 10_000:          # NaN, below 0, too much
        raise FormError("Give the minimum download speed in MB/s (like 2 or 0.5), or leave it empty.")
    settings["mirror_min_speed"] = value or None             # 0 (any spelling) or empty: off
    settings["mirror_mode"] = mode
    return settings


# -- disk space --

def disk(backend):
    """{"current", "older", "free", "total"} in bytes (free / total of /data's drive, None if
    it isn't there)."""
    current = older = 0
    for _kind, _eid, folder in filespage.systems_on_disk(backend, backend.os_settings()):
        c, o = T.folder_usage(folder)
        current, older = current + c, older + o
    try:
        usage = shutil.disk_usage(backend.root)
        free, total = usage.free, usage.total
    except OSError:
        free = total = None
    return dict(current=current, older=older, free=free, total=total,
                parts=_parts(current, older, total))


def _parts(current, older, total):
    """Percentages for the bar: (current, older), of the drive's size."""
    if not total:
        return (0, 0)
    c = round(100 * current / total)
    o = round(100 * older / total)
    return (min(c, 100), min(o, 100 - min(c, 100)))


# -- signature checks --

@lru_cache(maxsize=1)
def signature_programs():
    """[(name, version or "", found, what it checks)] for the programs OS Tracker checks
    signatures with (found once: the image doesn't change while it runs)."""
    out = []
    for name, what, finder in (("sqv", "OpenPGP signatures (preferred)", lambda: T.find_program("sqv")),
                               ("gpg", "OpenPGP signatures, also old formats sqv refuses", lambda: T.find_program("gpg")),
                               ("signify", "OpenBSD's signatures", T.signify_program),
                               ("openssl", "signatures made with OpenSSL keys", lambda: T.find_program("openssl"))):
        path = finder()
        out.append((name, _version(path) if path else "", bool(path), what))
    return out


def _version(path):
    try:
        r = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=5, env=T.child_env())
    except (OSError, subprocess.SubprocessError):
        return ""
    m = re.search(r"\d+\.\d+(\.\d+)?", (r.stdout or r.stderr).splitlines()[0] if (r.stdout or r.stderr) else "")
    return m.group(0) if m else ""


# -- folders --

@dataclass
class KindFolder:
    kind: str
    name: str
    path: str
    own: bool              # a folder of its own (not <collection>/<kind>)
    systems: int           # system folders in it now
    shown: str = ""        # as the container sees it: /data/linux


def folders(backend):
    settings = backend.os_settings()
    root = backend.root
    out = []
    for kind, name in T.KINDS.items():
        path = T.kind_folder(root, settings, kind)
        out.append(KindFolder(kind, name, str(path), bool((settings.get("folders") or {}).get(kind)),
                              len(T.kind_entries(root, settings, kind)), filespage._shown(root, path)))
    return out


def change_folder(backend, kind, path, move, activity):
    """Move a kind's folder, as `ostracker folder --kind KIND PATH --move/--leave` (path ""
    = back to <collection>/<kind>). Returns the new folder. FormError when the folder can't be
    used; FolderBusy; OSError / FileExistsError while moving."""
    if kind not in T.KINDS:
        raise FormError("No such kind.")
    settings = backend.os_settings()
    root = backend.root.resolve()
    old = T.kind_folder(root, settings, kind).resolve()
    if path:
        if not path.startswith("/") or "\x00" in path or len(path) > 300:
            raise FormError("Give the whole path of a folder in the container, starting with /.")
        new = Path(path).resolve()
    else:
        new = (root / kind).resolve()
    if new == old:
        raise FormError(f"{T.KINDS[kind]} is in {new} already.")
    if new == root or new.is_relative_to(old) or old.is_relative_to(new):
        raise FormError(f"{new} is the collection's own folder, or it and {old} are inside one another: "
                        "choose another folder.")
    if not new.parent.is_dir():
        raise FormError(f"{new.parent} isn't there in the container. A folder outside /data has to be "
                        "a volume in the container's settings first.")
    have = T.kind_entries(root, settings, kind)
    if have and move:
        T.move_kind(root, settings, kind, new, report=lambda text: activity.add(text))
    new.mkdir(parents=True, exist_ok=True)
    own = settings.setdefault("folders", {})
    if new == (root / kind).resolve():
        own.pop(kind, None)
    else:
        own[kind] = str(new)
    T.save_settings(settings)
    activity.add(f"{T.KINDS[kind]}: now in {new}" + (f" ({len(have)} system folders moved)" if have and move else
                                                     " (the folders there before were left)" if have else ""))
    return new


# -- the GitHub token --

class Token:
    """The token OS Tracker uses for GitHub's API, and whether GitHub accepts it (checked in the
    background: result = (ok True / False / None = couldn't tell, message))."""

    def __init__(self):
        self.lock = threading.Lock()
        self.result = None
        self.thread = None

    @staticmethod
    def from_env():
        return bool(__import__("os").environ.get(T.TOKEN_ENV, "").strip())

    @staticmethod
    def saved():
        """There is a token (from the container's settings or the file)."""
        T.load_github_token()
        return bool(T.GITHUB.get("token"))

    @property
    def checking(self):
        return self.thread is not None and self.thread.is_alive()

    def check(self):
        with self.lock:
            if self.checking:
                return
            self.result = None
            if not self.saved():
                return
            self.thread = threading.Thread(target=self._check, name="token", daemon=True)
            self.thread.start()

    def _check(self):
        self.result = T.check_github_token()

    def wait(self, timeout=10):
        t = self.thread
        if t is not None:
            t.join(timeout)

    def save(self, text):
        text = text.strip()
        if not TOKEN_CHARS.fullmatch(text):
            raise FormError("That doesn't look like a GitHub token: paste it again, without spaces.")
        T.save_github_token(text)
        T.load_github_token()
        self.check()

    def remove(self):
        T.save_github_token("")
        T.load_github_token()
        with self.lock:
            self.result = None


def about(backend):
    return dict(version=__version__, ostracker=OSTRACKER_VERSION, systems=len(backend.entries), repo=REPO)
