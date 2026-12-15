# SPDX-License-Identifier: GPL-3.0-or-later
"""The Follow page: what you follow and how, read from and saved to OS Tracker's settings.json
(the same file `ostracker follow` / `keep` / `cpu` change).

    settings["cpu"]            CPU types, for everything
    settings["keep_default"]   old versions a line keeps without a count of its own (None = all)
    settings["keep_ended"]     a line past its end of life keeps its last release
    settings["follow"][id]     {"channels": [...], "editions": [...], "lines": None | [...]}
    settings["keep"]["id"]       a system's keep count (None = every old version), new releases too
    settings["keep"]["id/line"]  a release line's own count (the row's "Per release")

The page is one form for every system of every tab (Linux, BSD, Tools, Appliances), a table
with a column for each choice; `save` reads it back. A system whose follow box isn't ticked is
unfollowed (its files stay, and so do its keep counts). Releases are tick boxes, and only the
ticked ones are followed (a new release isn't followed until you tick it), unless Newest is
ticked: then the newest ready release is followed as well, and the next one once it's out
(OS Tracker's "newest" in lines). A row's Keep menu is
the system's count (keep_default, which the page doesn't show, only fills it in at first);
"Per release" leaves each release line to the select under it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ostracker import tracker as T

from . import mirrorpage
from .backend import tab_of
from .catalogue import CHANNEL_NAMES, CPU_NAMES, Tag, _has_new, _newest, human

SHOWN_EDITIONS = 4           # editions shown before "+N more"
MIXED = "mixed"              # a row's Keep menu when its lines keep different counts
KEEP_CHOICES = ["0", "1", "2", "3", "5", "10", "all"]


def keep_label(n) -> str:
    """For the keep selects: "None (newest only)", "1 old version", "Every old version"."""
    if n in (None, "all"):
        return "Every old version"
    n = int(n)
    return "None (newest only)" if n == 0 else f"{n} old version{'' if n == 1 else 's'}"


def _count(value):
    """A keep select's value as a count for settings.json: None (all), a number, or False."""
    if value == "all":
        return None
    return int(value) if value.isdigit() else False


def keep_value(n) -> str:
    return "all" if n is None else str(n)


@dataclass
class Line:
    line: str
    followed: bool                 # ticked when choosing lines
    keep: str                      # "all" or a number: its own count, else the system's
    rolling: bool = False          # a channel's own line (rolling, testing): always followed


@dataclass
class Row:
    eid: str
    name: str
    section: str
    followed: bool
    channels: list = field(default_factory=list)    # [(id, name, ticked)]
    editions: list = field(default_factory=list)    # [(id, name, ticked)]
    main_edition: str = ""
    lines_all: bool = True
    lines: list = field(default_factory=list)       # [Line]
    lines_text: str = ""
    size: str = ""
    status: Tag = None
    cells: list = field(default_factory=list)       # [(channel, name, offered, ticked)], one per column
    keep: str = "0"                # the Keep menu: "all", a number, or MIXED
    lookup: bool = False           # its release lines aren't known yet: the page can look them up
    mirrors: bool = False          # it has official mirrors: the Mirrors button
    unverified: str = ""           # NOT VERIFIED (SteamOS): the confirmation asked when following it
    choose: bool = True            # releases are tick boxes (only with end-of-life dates, see rows())
    newest: bool = False           # Newest is ticked
    newest_text: str = ""          # "following 14", "...13 waiting for dvd (x86-64)"; "" before a check
    all_ticked: bool = False       # it follows every release (lines: null): ticking Newest unticks them

    @property
    def chips(self):
        """The ticked editions' names (the main edition when none is chosen)."""
        return [name for _, name, on in self.editions if on] or [self.main_edition]

    @property
    def numbered(self):
        """The release tick boxes."""
        return [l for l in self.lines if not l.rolling] if self.choose else []

    @property
    def shown(self):
        """Editions shown at once: the ticked ones first, then the rest up to SHOWN_EDITIONS."""
        ticked = [e for e in self.editions if e[2]]
        rest = [e for e in self.editions if not e[2]]
        n = max(SHOWN_EDITIONS, len(ticked))
        return (ticked + rest)[:n]

    @property
    def more(self):
        shown = {e[0] for e in self.shown}
        return [e for e in self.editions if e[0] not in shown]


def _known_lines(backend, eid, follow, result):
    """Release lines worth listing for a system: from its last check, what's on disk, and what
    it follows now. Newest first (numbered lines), then channel lines."""
    found = set()
    for l in (result or {}).get("summary", {}).get("lines", []):
        found.add(l["line"])
    for w in (result or {}).get("summary", {}).get("waiting", []):
        found.add(w["line"])
    found |= set((result or {}).get("available") or [])      # every supported release, ticked or not
    found |= set(backend.on_disk(eid))
    found |= set((follow or {}).get("lines") or [])
    found.discard(T.NEWEST)                                   # Newest has a box of its own

    def order(line):
        nums = [int(x) for x in line.replace("-", ".").split(".") if x.isdigit()]
        return (line in T.CHANNELS, [-n for n in nums], line)
    return sorted(found, key=order)


def _newest_text(summary):
    """What Newest does now, from a check: "following 14", "following 13, 14 waiting for dvd
    (x86-64)", or "nothing ready yet"."""
    picked = summary.get("newest") or ""
    waiting = "; ".join(f"{line} waiting for {', '.join(missing)}"
                        for line, missing in summary.get("newest_waiting") or [])
    if summary.get("errors") and not picked:
        return ""
    text = f"following {picked}" if picked else "nothing ready yet"
    return f"{text}, {waiting}" if waiting else text


def _status(result, followed):
    if not followed:
        return Tag("Not followed", "muted")
    if result is None:
        return Tag("Not checked yet", "muted")
    s = result["summary"]
    if s["errors"] and not s["lines"]:
        return Tag("PROBLEM", "bad")
    if _has_new(result):
        return Tag(f"NEW {_newest(result)}".strip(), "accent")
    return Tag("Up to date", "muted")


def columns(backend, tab):
    """The channel columns of a tab: the channels its systems have, in OS Tracker's order."""
    have = {c for e in backend.entries.values() if tab_of(e) == tab for c in e["channels"]}
    return [(c, CHANNEL_NAMES.get(c, c)) for c in T.CHANNELS if c in have]


def rows(backend, checker, settings, tab):
    """The rows of one tab, in its sections."""
    out = []
    cols = columns(backend, tab)
    for eid, e in sorted(backend.entries.items(), key=lambda x: x[1]["name"].lower()):
        if tab_of(e) != tab:
            continue
        follow = settings["follow"].get(eid)
        # a system not followed shows its last check whatever it was made for (a look-up made
        # for its lines before following it, or the choices it was followed with before)
        result = checker.result(eid, follow) if follow else checker.result(eid)
        channels = [c for c in T.CHANNELS if c in e["channels"]]
        chosen = set((follow or {}).get("channels") or [T.first_channel(e)])
        editions = set((follow or {}).get("editions") or [T.main_edition(e)])
        row = Row(eid, e["name"], e["section"], follow is not None,
                  [(c, CHANNEL_NAMES.get(c, c), c in chosen) for c in channels],
                  [(ed["id"], ed["name"], ed["id"] in editions) for ed in e["editions"]],
                  next(ed["name"] for ed in e["editions"] if ed["id"] == T.main_edition(e)))
        row.mirrors = bool(T.entry_mirrors(e))
        row.unverified = mirrorpage.unverified_note(e)
        lines = (follow or {}).get("lines")
        row.lines_all = lines is None
        # ticking Newest unticks "every release" once: only on a row that follows every release
        row.all_ticked = follow is not None and lines is None
        row.newest = T.NEWEST in (lines or [])
        # Tick boxes only with end-of-life dates (Ubuntu 24.04, Debian 13): without them a
        # "release line" is often just the version (Tails 7.3), and ticking it would stop the
        # system at that version. Those follow their newest release (as OS Tracker's follow does).
        row.choose = bool(e.get("eol")) and "stable" in e["channels"]
        own = keep_value(settings["keep"][eid] if eid in settings["keep"] else settings.get("keep_default"))
        for ln in _known_lines(backend, eid, follow, result):
            key = f"{eid}/{ln}"
            keep = keep_value(settings["keep"][key]) if key in settings["keep"] else own
            # a system not followed yet has none ticked: you tick the releases you want
            ticked = follow is not None and (lines is None or ln in lines)
            row.lines.append(Line(ln, ticked, keep, ln in T.CHANNELS))
        keeps = {l.keep for l in row.lines}
        row.keep = keeps.pop() if len(keeps) == 1 else (MIXED if keeps else own)
        row.cells = [(c, name, c in e["channels"], c in chosen) for c, name in cols]
        numbered = row.numbered
        # with end-of-life dates OS Tracker follows every supported line, which only a check knows
        row.lookup = not numbered and result is None and "stable" in chosen and bool(e.get("eol"))
        if row.lookup:
            row.lines_text = "Not looked up yet"
        elif not numbered:
            row.lines_text = "Newest" if "stable" in chosen else "Rolling"
        else:
            ticked = [l.line for l in numbered if l.followed]
            if row.newest:
                picked = (result or {}).get("summary", {}).get("newest") or ""
                ticked = [f"Newest ({picked})" if picked else "Newest"] + [ln for ln in ticked if ln != picked]
            row.lines_text = ", ".join(ticked) or "None"
        if row.newest and result is not None:
            row.newest_text = _newest_text(result["summary"])
        if result is not None:
            total = sum(f["size"] or 0 for l in result["summary"]["lines"] for f in l["files"])
            row.size = human(total)
        row.status = _status(result, follow is not None)
        out.append(row)
    sections = []
    for section, sname in T.SECTIONS.items():
        mine = [r for r in out if r.section == section]
        if mine:
            sections.append((sname, mine))
    return sections


def row(backend, checker, eid):
    """One system's row (the Follow page's Lines cell after a look-up), or None."""
    e = backend.entries.get(eid)
    if e is None:
        return None
    settings = backend.os_settings()
    return next(r for _, rs in rows(backend, checker, settings, tab_of(e)) for r in rs if r.eid == eid)


def context(backend, checker, kind=""):
    """`kind` is the tab shown first (backend.tabs())."""
    settings = backend.os_settings()
    tabs = backend.tabs()
    if kind not in dict(tabs):
        kind = tabs[0][0] if tabs else "linux"
    panels = [(k, name, rows(backend, checker, settings, k)) for k, name in tabs]
    cols = {k: columns(backend, k) for k, _ in tabs}
    counts = {k: (sum(r.followed for _, rs in secs for r in rs), sum(len(rs) for _, rs in secs))
              for k, _, secs in panels}
    choices = list(KEEP_CHOICES)
    chosen = {r.keep for _, _, secs in panels for _, rs in secs for r in rs} | \
        {l.keep for _, _, secs in panels for _, rs in secs for r in rs for l in r.lines}
    for c in sorted(chosen - set(choices) - {MIXED}, key=int):     # a count chosen elsewhere (4...)
        choices.insert(-1, c)
    return dict(kind=kind, panels=panels, counts=counts, columns=cols,
                followed=sum(f for f, _ in counts.values()), total=len(backend.entries),
                cpus=[(c, CPU_NAMES.get(c, c), c in settings["cpu"]) for c in T.CPU_TYPES],
                line_choices=[(c, keep_label(c)) for c in choices],
                keep_ended=settings.get("keep_ended", True))


class FormError(ValueError):
    pass


def save(backend, form):
    """Read the Follow form back into settings.json. Returns the ids whose choices changed
    (they're checked again). `form` is a starlette FormData (getlist for repeated fields)."""
    settings = backend.os_settings()
    before = {eid: dict(f) for eid, f in settings["follow"].items()}
    cpu_before = list(settings["cpu"])
    cpu = [c for c in T.CPU_TYPES if c in form.getlist("cpu")]
    if not cpu:
        raise FormError("Choose at least one CPU type.")
    settings["cpu"] = cpu
    kd = form.get("keep_default", "")
    if kd == "all":
        settings["keep_default"] = None
    elif kd.isdigit():
        settings["keep_default"] = int(kd)
    settings["keep_ended"] = form.get("keep_ended") == "on"

    ticked = set(form.getlist("follow"))
    accepted = set(form.getlist("unverified_ok"))
    for eid in sorted(ticked - set(settings["follow"])):
        e = backend.entries.get(eid)
        if e and "unverified" in e and eid not in accepted:
            raise FormError(f"{e['name']} is NOT VERIFIED (no published checksum): confirm when you tick it to follow it.")
    for eid, e in backend.entries.items():
        if eid not in ticked:
            settings["follow"].pop(eid, None)
            continue
        channels = [c for c in T.CHANNELS if c in e["channels"] and c in form.getlist(f"ch:{eid}")]
        if not channels:
            channels = [T.first_channel(e)]
        known = {ed["id"] for ed in e["editions"]}
        editions = [ed for ed in form.getlist(f"ed:{eid}") if ed in known]
        if not editions:
            editions = [T.main_edition(e)]
        old = settings["follow"].get(eid) or {}
        if form.get(f"lines:{eid}") == "some":      # the row's release tick boxes
            lines = [ln for ln in form.getlist(f"line:{eid}") if ln and len(ln) <= 40]
            if not lines and channels == ["stable"]:
                raise FormError(f"Tick at least one release of {e['name']}, or stop following it.")
        elif form.get(f"lines:{eid}") == "all":
            lines = None
        else:                                       # no releases on the form: as it was
            lines = old.get("lines")
        rec = {**old, "channels": channels, "editions": editions, "lines": lines}
        if old and "editions" not in old and editions == [T.main_edition(e)]:
            del rec["editions"]                     # an older record left at its default: unchanged
        settings["follow"][eid] = rec

    # Keep: a row's menu is the system's count, and its release lines' own counts go (a system
    # not followed is only written when its menu changed); "Per release" sets each line's own
    for eid in backend.entries:
        row = form.get(f"keeprow:{eid}")
        if row is None or row == MIXED:
            continue
        n = _count(row)
        was = settings["keep"][eid] if eid in settings["keep"] else settings.get("keep_default")
        if n is False or (eid not in ticked and n == was):
            continue
        settings["keep"][eid] = n
        for key in [k for k in settings["keep"] if k.startswith(eid + "/")]:
            del settings["keep"][key]
    prefix = "keep:"
    for name in form.keys():
        if not name.startswith(prefix):
            continue
        key = name[len(prefix):]
        eid = key.split("/", 1)[0]
        if eid not in backend.entries or "/" not in key or form.get(f"keeprow:{eid}", MIXED) != MIXED:
            continue
        n = _count(form.get(name))
        if n is not False:
            settings["keep"][key] = n
    T.save_settings(settings)
    if cpu != cpu_before:                       # other files for every system
        return list(settings["follow"])
    return [eid for eid, f in settings["follow"].items() if before.get(eid) != f]


def unfollow(backend, eid):
    """Stop following one system (its files and keep counts stay)."""
    settings = backend.os_settings()
    if settings["follow"].pop(eid, None) is not None:
        T.save_settings(settings)
