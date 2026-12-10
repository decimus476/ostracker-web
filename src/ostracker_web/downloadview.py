# SPDX-License-Identifier: GPL-3.0-or-later
"""The Downloads page (and the current download along the Catalogue's bottom), worked out as
plain data from the queue (jobs.Downloads); the templates only show it."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from .catalogue import human

STOPPABLE = ("queued", "running", "waiting")


@dataclass
class Row:
    """A row of the queue: one file of a job, or the job itself while it has no files yet."""
    job: int
    system: str
    name: str = ""                 # the file ("" for a job's own row)
    text: str = ""                 # progress, or what it's doing
    percent: int = -1              # the bar (-1: none)
    tone: str = "accent"           # the bar's color: accent, or muted when paused
    actions: list = field(default_factory=list)   # [(label, url, style)]: POSTs, or "ask" = a link


def _eta(seconds) -> str:
    if seconds < 90:
        return "under a minute left" if seconds < 60 else "1 min left"
    minutes = int(seconds // 60)
    if minutes < 90:
        return f"{minutes} min left"
    return f"{minutes // 60} h {minutes % 60} min left"


def progress_text(f, now=None) -> str:
    """"1.2 / 3.9 GB · 38 MB/s · 1 min left"."""
    text = human(f.done) or "0 B"
    if f.size:
        text = f"{human(f.done)} / {human(f.size)}" if f.done else f"0 / {human(f.size)}"
    speed = f.speed(now)
    if speed:
        text += f" · {human(speed)}/s"
        if f.size and f.size > f.done:
            text += " · " + _eta((f.size - f.done) / speed)
    return text


def rows(downloads):
    """The queue's rows, in order."""
    out, now = [], time.monotonic()
    for j in downloads.active():
        base = f"/jobs/{j.id}"
        stop = [("Pause", f"{base}/pause", ""), ("Cancel", f"{base}/cancel", "ask")]
        if j.stopping:
            stop = []
        files = [f for f in j.files.values() if f.state != "done"]
        if j.state == "paused":
            stop = [("Resume", f"{base}/resume", ""), ("Cancel", f"{base}/cancel", "ask")]
        if not files:
            text = {"queued": "Queued", "waiting": j.detail, "paused": "Paused"}.get(j.state) or j.detail or j.state_label
            out.append(Row(j.id, j.name, "", j.stopping and j.state_label or text, -1, actions=stop))
            continue
        first = True
        for f in files:
            row = Row(j.id, j.name, f.name)
            if f.state == "removed":
                continue
            if f.state in ("downloading", "verifying"):
                row.text = "Checking the checksum…" if f.state == "verifying" else progress_text(f, now)
                if j.stopping:
                    row.text += f" · {j.state_label}"
                row.percent, row.actions = f.percent, stop
            elif j.state == "paused" or f.state == "paused":
                row.text = (f"Paused at {human(f.done)} / {human(f.size)} · the part is kept" if f.done and f.size
                            else "Paused")
                row.percent, row.tone = (f.percent if f.done else -1), "muted"
                row.actions = stop if first else [("Remove", f"{base}/remove", "")]
            elif j.state == "waiting":
                row.text = "Waiting: the command line is working on the collection"
                row.actions = stop if first else [("Remove", f"{base}/remove", "")]
            elif first and j.state == "running" and not j.current:
                row.text = j.state_label if j.stopping else (j.detail or "Starting")    # checking the source...
                row.actions = stop
            else:
                row.text = "Queued" + (f" · {human(f.size)}" if f.size else "")
                row.actions = [("Remove", f"{base}/remove", "")]
            first = False
            out.append(row)
    return out


@dataclass
class Finished:
    job: int
    system: str
    state: str
    tone: str
    detail: str
    retry: bool


def finished(downloads):
    """The finished jobs, newest first."""
    out = []
    for j in reversed(downloads.listing()):
        if j.active:
            continue
        got = sum(f.state == "done" for f in j.files.values())
        detail = j.detail or (f"{got} file{'' if got == 1 else 's'} downloaded" if got else "")
        tone = {"done": "ok", "up to date": "ok", "failed": "bad"}.get(j.state, "muted")
        out.append(Finished(j.id, j.name, j.state_label, tone, detail, j.state in ("failed", "cancelled")))
    return out


def count(downloads) -> int:
    """For the top bar: files still to download (a job without files yet counts as one)."""
    n = 0
    for j in downloads.active():
        left = [f for f in j.files.values() if f.state not in ("done", "removed")]
        n += len(left) if j.files else 1
    return n


def footer(downloads):
    """The current download along the Catalogue's bottom: (file name, percent, text, job id)
    or None when nothing downloads."""
    jobs = downloads.active()
    for j in jobs:
        f = j.current
        if f is not None:
            queued = count(downloads) - 1
            text = progress_text(f) + (f" · {queued} queued" if queued > 0 else "")
            return f.name, f.percent, text, j.id
    if jobs:
        j = jobs[0]
        return "", -1, j.state_label if j.state != "running" else (j.detail or "Starting"), j.id
    return None


def context(downloads, activity):
    text, left = downloads.summary()
    return dict(rows=rows(downloads), finished=finished(downloads), lines=activity.last(),
                summary=text + (f" · {human(left)} left" if left else ""), going=bool(downloads.active()),
                busy=downloads.busy_since is not None, count=count(downloads), footer=footer(downloads))
