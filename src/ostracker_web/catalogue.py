# SPDX-License-Identifier: GPL-3.0-or-later
"""The Catalogue page: the followed systems of one tab (Linux, BSD, Tools, Appliances) on the
left, the chosen one on the right (its release lines, then the files of one line), or with "Show
all" every system of a section one after another; "New since your last visit" on top.

Everything is worked out here from three things: OS Tracker's settings (what you follow), the
last release check of each system (releases.Checker) and what's in its folder (the manifest).
The template only shows it.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from urllib.parse import urlencode, urlsplit

from ostracker import tracker as T

from .backend import tab_of
from .jobs import check_label

CHANNEL_NAMES = {"stable": "Stable", "testing": "Testing", "rolling": "Rolling"}
CPU_NAMES = {"x86-64": "x86-64", "arm64": "ARM64", "riscv64": "RISC-V", "other": "other"}


def human(n) -> str:
    """A size in readable form ("754 MB"), "" when unknown."""
    if not n:
        return ""
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB", "MB") else f"{n:.1f} {unit}"
        n /= 1000
    return ""


def when(ts, clock=time.time) -> str:
    """"04:00 today", "yesterday 04:00", or "2026-12-01 04:00" (this server's time zone)."""
    if not ts:
        return ""
    t, now = time.localtime(ts), time.localtime(clock())
    hm = time.strftime("%H:%M", t)
    days = (time.mktime(now[:3] + (0, 0, 0, 0, 0, -1)) - time.mktime(t[:3] + (0, 0, 0, 0, 0, -1))) // 86400
    if days == 0:
        return f"{hm} today"
    if days == 1:
        return f"yesterday {hm}"
    return time.strftime("%Y-%m-%d %H:%M", t)


def fingerprint(entry) -> str:
    """The first signing key's fingerprint, shortened as people quote it: "DF9B 9C49 EAA9 2984"."""
    keys = entry.get("keys") or {}
    fps = keys.get("fingerprints") or []
    if not fps:
        return ""
    fp = fps[0].replace(" ", "").upper()[:16]
    return " ".join(fp[i:i + 4] for i in range(0, len(fp), 4))


def host(url) -> str:
    h = urlsplit(url or "").hostname or ""
    return h[4:] if h.startswith("www.") else h


@dataclass
class Tag:
    text: str
    tone: str = "muted"            # muted / accent / ok / warn / bad (the CSS class)


@dataclass
class Row:
    """A system in the list on the left."""
    eid: str
    name: str
    label: str = ""                # the newest version, or "Checking..."
    tone: str = "muted"            # accent when there's something to download, bad on a problem
    selected: bool = False


@dataclass
class LineRow:
    line: str
    latest: str = ""
    released: str = ""
    end: str = ""                  # supported to (YYYY-MM-DD), for stable lines that have a date
    on_disk: str = ""
    archive: str = ""
    keep: str = ""
    keep_tone: str = ""
    tag: Tag = None
    selected: bool = False
    href: str = ""


@dataclass
class FileRow:
    name: str
    kind: str
    size: str
    check: str
    tone: str = "muted"
    title: str = ""
    alongside: bool = False


@dataclass
class Detail:
    eid: str
    name: str
    home: str
    home_host: str
    key: str
    channels: list = field(default_factory=list)    # [(name, href, active)]
    lines: list = field(default_factory=list)       # [LineRow]
    files_title: str = ""
    files: list = field(default_factory=list)       # [FileRow]
    editions: str = ""
    errors: list = field(default_factory=list)      # [text]
    checked: str = ""
    checking: bool = False
    never_checked: bool = False
    notes_href: str = ""           # only when there are notes or a release page to show
    show_released: bool = False    # a column only when some line has a date (most sources give none)
    show_end: bool = False
    channel: str = ""
    line: str = ""
    job: object = None             # its download job while one is queued, running, waiting or paused
    stored: int = 0                # files on disk now (every line), for Show all's one-line summary
    stored_check: str = ""         # their checks in a few words, and its tone
    mirror: str = ""               # the mirror in use (host), for the Mirrors button; "" without mirrors
    unverified: bool = False       # NOT VERIFIED (SteamOS): no published checksum
    stored_tone: str = "muted"
    href: str = ""                 # the system on its own


FILE_STATES = {"queued": "Queued", "downloading": "Downloading {pct}%", "verifying": "Checking…",
               "paused": "Paused at {pct}%", "removed": "Left out of this update"}


def _link(**q) -> str:
    return "/?" + urlencode({k: v for k, v in q.items() if v})


def _newest(result) -> str:
    lines = (result or {}).get("summary", {}).get("lines", [])
    stable = [l for l in lines if l["channel"] == "stable"]
    return (stable or lines or [{}])[0].get("version", "")


def _has_new(result) -> bool:
    """Something for Update to do: a file to download, or a line to retire (end of life)."""
    s = (result or {}).get("summary", {})
    return any(f["need"] for l in s.get("lines", []) for f in l["files"]) or bool(s.get("ended"))


def to_update(backend, checker):
    """What Update all would do: [(id, name, [(version, file name, size)], known)] for the
    followed systems with something new, and those not checked yet (known=False)."""
    out = []
    for eid, follow in sorted(backend.followed().items(), key=lambda x: backend.entries[x[0]]["name"].lower()):
        r = checker.result(eid, follow)
        if r is not None and not _has_new(r):
            continue
        files = [(l["version"], f["name"], f["size"]) for l in (r or {}).get("summary", {}).get("lines", [])
                 for f in l["files"] if f["need"]]
        out.append((eid, backend.entries[eid]["name"], files, r is not None))
    return out


def keep_text(settings, eid, line, ended=False, archived=False):
    """The Keep column: (text, tone), by OS Tracker's rules (its keep_count): the line's own
    count, else for a line that has ended (nothing current, only its archive) everything while
    keep_ended is on, else the default. "Not set" (amber) when nobody chose and old versions
    pile up: a settings file from before OS Tracker 0.3.0 has no default."""
    n = T.keep_count(settings, eid, line, ended)
    chosen = (f"{eid}/{line}" in settings["keep"] or eid in settings["keep"]
              or settings.get("keep_default") is not None)
    if n is None:
        if ended and settings.get("keep_ended", True) and f"{eid}/{line}" not in settings["keep"]:
            return "Kept (ended)", ""
        return ("Keep all", "") if chosen else (("Not set", "warn") if archived else ("", ""))
    return ("Keep none" if n == 0 else f"Keep {n}"), ""


def whats_new(backend, checker, prefs, followed):
    """("New since your last visit" items [(text, tone)], whether there's anything to mark).
    The first visit records what there is without calling it new, and so does a newly followed
    system: only a version that changed after that counts."""
    seen = prefs.seen()
    first = seen is None
    seen = dict(seen or {})
    now, items = {}, []
    for eid, follow in followed.items():
        r = checker.result(eid, follow)
        if r is None:
            continue
        name = backend.entries[eid]["name"]
        s = r["summary"]
        for l in s["lines"]:
            key = f"{eid}/{l['line']}"
            now[key] = l["version"]
            if not first and key in seen and seen[key] != l["version"]:
                items.append((f"{name} {l['version']}", "accent"))
        for line in s["ended"]:
            key = f"{eid}/{line}"
            now[key] = "end of life"
            if not first and key in seen and seen[key] != "end of life":
                items.append((f"{name} {line} reached its end of life", "warn"))
    added = {k: v for k, v in now.items() if k not in seen}
    if first or added:
        prefs.save(seen={**seen, **added})
    return items, now


def mark_seen(backend, checker, prefs):
    _, now = whats_new(backend, checker, prefs, backend.followed())
    prefs.save(seen={**(prefs.seen() or {}), **now})


def context(backend, checker, prefs, downloads, kind="", eid="", channel="", line="", clock=time.time,
            show="") -> dict:
    """`kind` is a tab (backend.tabs()); `show` a section whose systems are all shown at once."""
    settings = backend.os_settings()
    followed = backend.followed(settings)
    entries = backend.entries
    tabs = backend.tabs()
    if eid in followed:
        kind, show = tab_of(entries[eid]), ""
    if kind not in dict(tabs):
        kind = next((k for k, _ in tabs if any(tab_of(entries[e]) == k for e in followed)),
                    tabs[0][0] if tabs else "linux")
    tab_rows = [(k, name, sum(tab_of(entries[e]) == k for e in followed), k == kind) for k, name in tabs]

    mine = sorted((e for e in followed if tab_of(entries[e]) == kind), key=lambda e: entries[e]["name"].lower())
    shown = [e for e in mine if entries[e]["section"] == show]
    if shown:
        eid = ""
    elif eid not in mine:
        show = ""
        eid = mine[0] if mine else ""
    sections = []
    for section, sname in T.SECTIONS.items():
        rows = []
        for e in mine:
            if entries[e]["section"] != section:
                continue
            r = checker.result(e, followed[e])
            row = Row(e, entries[e]["name"], selected=e == eid)
            if r is None:
                row.label = "checking" if checker.busy(e) else ""
            elif r["summary"]["errors"] and not r["summary"]["lines"]:
                row.label, row.tone = "PROBLEM", "bad"
            else:
                row.label = _newest(r)
                if _has_new(r):
                    row.label, row.tone = f"{row.label} NEW", "accent"
            rows.append(row)
        if rows:
            sections.append(dict(id=section, name=sname, rows=rows, all_on=bool(shown) and section == show,
                                 all_href=_link(kind=kind, all=section)))

    many = [detail(backend, checker, settings, e, clock=clock, downloads=downloads) for e in shown]
    released, end = any(d.show_released for d in many), any(d.show_end for d in many)
    for d in many:                                   # no line is picked when they're all shown
        for r in d.lines:
            r.selected = False
        d.show_released, d.show_end = released, end  # the same columns in every table, to line up
    items, _ = whats_new(backend, checker, prefs, followed)
    checked = [r["checked"] for e in followed if (r := checker.result(e, followed[e]))]
    return dict(kind=kind, tabs=tab_rows, sections=sections, followed=bool(followed),
                detail=detail(backend, checker, settings, eid, channel, line, clock, downloads) if eid else None,
                many=many,
                many_title=T.SECTIONS.get(show, ""), many_tab=dict(tabs).get(kind, ""),
                news=items, checked=when(min(checked), clock) if checked else "",
                checking=checker.busy(), collection_missing=backend.collection_missing(),
                updates=sum(_has_new(checker.result(e, followed[e])) for e in followed))


def detail(backend, checker, settings, eid, channel="", line="", clock=time.time, downloads=None) -> Detail:
    entry = backend.entries[eid]
    follow = settings["follow"][eid]
    result = checker.result(eid, follow)
    s = (result or {}).get("summary") or {"lines": [], "waiting": [], "ended": [], "errors": []}
    disk = backend.on_disk(eid, settings)
    d = Detail(eid, entry["name"], entry.get("home", ""), host(entry.get("home")), fingerprint(entry),
               checked=when(result["checked"], clock) if result else "", checking=checker.busy(eid),
               never_checked=result is None)
    followed_channels = [c for c in T.CHANNELS if c in (follow.get("channels") or [T.first_channel(entry)])]
    channel = channel if channel in followed_channels else followed_channels[0]
    d.channel = channel
    d.href = _link(id=eid)
    if T.entry_mirrors(entry):
        d.mirror = T.in_use(eid, entry, settings)[0] or "not chosen yet"
    d.unverified = "unverified" in entry
    d.job = downloads.active_for(eid) if downloads else None
    going = {f.name: f for f in d.job.files.values()} if d.job else {}
    if len(followed_channels) > 1:
        d.channels = [(CHANNEL_NAMES[c], _link(id=eid, channel=c), c == channel) for c in followed_channels]
    d.errors = [msg if ch == "all" else f"{CHANNEL_NAMES.get(ch, ch)}: {msg}"
                for ch, msg in s["errors"] if ch in (channel, "all")]
    eds = {ed["id"]: ed["name"] for ed in entry["editions"]}
    d.editions = ", ".join(eds[e] for e in follow.get("editions") or [T.main_edition(entry)] if e in eds)

    # the release lines of this channel: from the check, then lines that are only on disk
    found = [l for l in s["lines"] if l["channel"] == channel]
    waiting = {w["line"]: w for w in s["waiting"] if w["channel"] == channel}
    names = [l["line"] for l in found] + [w for w in waiting if w not in {l["line"] for l in found}]
    for ln, dl in disk.items():
        if ln not in names and (dl.channel == channel or (not dl.channel and ln[:1].isdigit() and channel == "stable")):
            names.append(ln)
    if line not in names:
        line = names[0] if names else ""
    d.line = line
    for ln in names:
        l = next((x for x in found if x["line"] == ln), None)
        w = waiting.get(ln)
        dl = disk.get(ln)
        row = LineRow(ln, selected=ln == line, href=_link(id=eid, channel=channel, line=ln))
        if l:
            row.latest, row.released, row.end = l["version"], l["date"], l.get("end") or ""
        elif w:
            row.latest = w["version"]
        if dl:
            row.on_disk = dl.version
            if dl.archived:
                row.archive = f"{dl.archived} · {human(dl.archived_bytes)}"
        row.keep, row.keep_tone = keep_text(settings, eid, ln, ended=bool(dl) and dl.ended,
                                            archived=bool(dl and dl.archived))
        if ln in s["ended"]:
            row.tag = Tag("END OF LIFE", "warn")
        elif l and any(f["need"] for f in l["files"]):
            row.tag = Tag("UPDATE", "accent")
        elif w:
            row.tag = Tag(f"NEXT ON {w['due']}", "muted")
        elif l:
            row.tag = Tag("UP TO DATE", "ok")
        d.lines.append(row)
    d.show_released = any(r.released for r in d.lines)
    d.show_end = any(r.end for r in d.lines)

    # the files of the chosen line
    l = next((x for x in found if x["line"] == line), None)
    dl = disk.get(line)
    if l:
        cpus = sorted({f["cpu"] for f in l["files"]}, key=lambda c: list(CPU_NAMES).index(c) if c in CPU_NAMES else 9)
        d.files_title = f"{l['version']} files" + (f" · {', '.join(CPU_NAMES.get(c, c) for c in cpus)}" if cpus else "")
        if l["notes"] or l["url"]:
            d.notes_href = f"/notes/{eid}?" + urlencode({"line": line})
        for f in l["files"]:
            rec = (dl.files if dl else {}).get(f"{line}/{f['name']}")
            row = FileRow(f["name"], eds.get(f["edition"], f["edition"]), human(f["size"]), "", title=f["check"])
            g = going.get(f["name"])
            if g is not None and g.state in FILE_STATES:
                row.check, row.tone = FILE_STATES[g.state].format(pct=g.percent), "accent"
            elif f["need"] or rec is None:
                row.check, row.tone = "Not downloaded yet", "accent"
            else:
                row.check, row.tone, why = check_label(rec.get("signature"))
                row.title = why or row.title
            d.files.append(row)
    elif dl and dl.files:
        d.files_title = f"{dl.version} files (on disk)"
        for rp, rec in sorted(dl.files.items()):
            d.files.append(FileRow(rp.split("/", 1)[-1], eds.get(rec.get("edition", ""), rec.get("edition", "")),
                                   "", "On disk", "muted"))
    if dl and dl.sidecars:
        d.files.append(FileRow(", ".join(sorted(dl.sidecars)), "Alongside", "", "Saved", "ok", alongside=True))
    _stored(d, disk)
    return d


def _stored(d, disk):
    """Show all's one line about a system's files: how many are on disk, and their checks."""
    recs = [rec for dl in disk.values() for rec in dl.files.values()]
    d.stored = len(recs)
    if not recs:
        return
    labels = [check_label(rec.get("signature"))[:2] for rec in recs]
    if len(set(labels)) == 1:
        d.stored_check, d.stored_tone = labels[0]
    else:
        n = sum(tone != "ok" for _, tone in labels)
        d.stored_check = f"SHA256 OK · {n} of {len(recs)} without a signature check"
        d.stored_tone = "warn"
