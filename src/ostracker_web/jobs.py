# SPDX-License-Identifier: GPL-3.0-or-later
"""Downloads: the queue of download jobs, their live progress, pause / resume / cancel.

A job updates one followed system, as `ostracker update <id>` does: OS Tracker's `plan()`
(a fresh look at the sources: what's new for each followed channel and line), then `run()`
(the downloads, their checksum and signature checks, the archive, the keep counts, lines
that reached their end of life). `run()` holds the collection lock, so the command line in
the same container (or a scheduled one) never works on the collection at the same time: a
job that finds it taken waits ("waiting") and tries again every BUSY_RETRY seconds.

WORKERS jobs run at once, one per system at a time. The files a job will download are known
once its plan is made; each is a row on the Downloads page. Stopping works through the
progress object `run()` reports to (as in emutracker-web, whose jobs.py this started from):

- Pause: the next block of data raises DownloadInterrupted. OS Tracker keeps the partial file
  (<name>.part and .part.json), and Resume (a new run) carries on from there.
- Cancel: raises JobCancelled instead, and OS Tracker deletes the partial file.
- Remove (one file that hasn't started): raises FileRemoved when its turn comes, so it isn't
  downloaded. Its release line stays at the old version in the manifest, as after a failed
  file, so the Catalogue still offers it.
The files after a stopped one stop the same way, as soon as they start.
"""

from __future__ import annotations

import itertools
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from ostracker import tracker as T

from . import releases

WORKERS = 2                      # jobs at once
KEEP_FINISHED = 50               # finished jobs listed (the oldest go first)
BUSY_RETRY = 30                  # seconds between tries while the command line has the collection
ACTIVE = ("queued", "running", "paused", "waiting")
STATES = {"queued": "Queued", "running": "Downloading", "done": "Done", "up to date": "Up to date",
          "failed": "Failed", "paused": "Paused", "cancelled": "Cancelled", "waiting": "Waiting"}
WAITING = ("Waiting: OS Tracker's command line is working on the collection. "
           "It starts when that has finished.")
STOPPED = ("paused", "cancelled", "removed")     # why a file didn't finish, when it was you


class JobCancelled(Exception):
    """Raised inside a download when you press Cancel (the partial file is deleted)."""


class FileRemoved(Exception):
    """Raised when a file you removed from the queue comes up (it isn't downloaded)."""


def check_label(signature: str):
    """(text, tone, title) for a downloaded file's check, from its manifest record's
    "signature": "ok", "none" or "not checked: <why>". The checksum always passed (OS Tracker
    keeps no file whose checksum doesn't match)."""
    sig = signature or ""
    if sig == "ok":
        return "SHA256 OK · SIG OK", "ok", ""
    if sig.startswith(T.NOT_CHECKED):
        return "SHA256 OK · SIG NOT CHECKED", "warn", sig
    return "SHA256 OK", "ok", ""


@dataclass
class FileRec:
    """One file of a job: a row on the Downloads page."""
    name: str
    line: str
    version: str
    size: int = 0                  # as the source announced it (0 = not known)
    part: str = ""                 # where its partial download is kept
    state: str = "queued"          # queued / downloading / verifying / done / failed / removed / paused / cancelled
    done: int = 0
    already: int = 0               # bytes there from an earlier try (resumed)
    started: float = 0.0          # time.monotonic() when this try started
    message: str = ""              # why it failed, or its check once done
    tone: str = ""

    @property
    def total(self):
        return self.size

    @property
    def percent(self):
        return min(100, self.done * 100 // self.size) if self.size else 0

    def speed(self, now=None):
        """Bytes a second in this try (0 until there's something to go on)."""
        spent = (now or time.monotonic()) - self.started
        got = self.done - self.already
        return got / spent if self.started and spent > 1 and got > 0 else 0


@dataclass
class Job:
    id: int
    eid: str
    name: str
    label: str                     # "Update", "Update all" (what started it)
    skip: set = field(default_factory=set)       # file names removed from the queue
    state: str = "queued"
    detail: str = ""
    files: dict = field(default_factory=dict)    # name -> FileRec, in download order
    stopping: str = ""                           # "pause" / "cancel" asked, not done yet
    queued_at: float = 0.0

    @property
    def active(self):
        return self.state in ACTIVE

    @property
    def state_label(self):
        if self.stopping:
            return "Pausing…" if self.stopping == "pause" else "Cancelling…"
        return STATES.get(self.state, self.state.capitalize())

    @property
    def current(self):
        """The file being downloaded now, or None."""
        return next((f for f in self.files.values() if f.state in ("downloading", "verifying")), None)


class Downloads:
    def __init__(self, backend, checker, activity, clock=time.time, workers=WORKERS):
        self.backend, self.checker, self.activity, self.clock = backend, checker, activity, clock
        self.pool = ThreadPoolExecutor(workers, thread_name_prefix="job")
        self.lock = threading.RLock()
        self.entry_locks = {}
        self.ids = itertools.count(1)
        self.jobs = {}                   # job id -> Job, oldest first
        self.flags = {}                  # job id -> "pause" / "cancel"
        self.futures = []
        self.version = 0                 # goes up with every change (the live page watches it)
        self.log_ready = False
        self.busy_since = None           # when a job last found the collection busy (None: not now)
        self.retry_after = BUSY_RETRY

    # -- reading --
    def changed(self):
        with self.lock:
            self.version += 1

    def listing(self):
        """The jobs, oldest first (the queue's order)."""
        with self.lock:
            return list(self.jobs.values())

    def get(self, job_id):
        with self.lock:
            return self.jobs.get(job_id)

    def active(self):
        with self.lock:
            return [j for j in self.jobs.values() if j.active]

    def active_for(self, eid):
        """The system's job that is queued, downloading, waiting or paused, or None."""
        with self.lock:
            return next((j for j in self.jobs.values() if j.eid == eid and j.active), None)

    def downloading(self):
        """{file name: FileRec} of the files being downloaded or waiting in an active job."""
        with self.lock:
            return {f.name: f for j in self.jobs.values() if j.active for f in j.files.values()}

    def wait(self, timeout=30):
        """Until every job queued so far has finished (for the tests)."""
        while True:
            with self.lock:
                futures = [f for f in self.futures if not f.done()]
            if not futures:
                return
            for f in futures:
                f.result(timeout)

    # -- the queue --
    def enqueue(self, eid, label, skip=()):
        """Queue an update of one system. A system already in the queue isn't queued twice
        (a paused one carries on). Returns its Job."""
        with self.lock:
            job = self.active_for(eid)
            if job is not None:
                if job.state == "paused":
                    self.resume(job.id)
                return job
            entry = self.backend.entries[eid]
            job = Job(next(self.ids), eid, entry["name"], label, set(skip), queued_at=self.clock())
            self.jobs[job.id] = job
            self._forget_old()
            self._submit(job.id)
        self.activity.add(f"{job.name}: queued ({label})", log=False)
        return job

    def _submit(self, job_id):
        with self.lock:
            self.futures = [f for f in self.futures if not f.done()]
            self.futures.append(self.pool.submit(self._job, job_id))
            self.version += 1

    def _forget_old(self):
        done = [j.id for j in self.jobs.values() if not j.active]
        for job_id in done[:max(0, len(done) - KEEP_FINISHED)]:
            self.jobs.pop(job_id, None)

    def stop(self, job_id, how):
        """Pause or cancel a job: a running download stops at its next block of data; cancel
        of a paused job deletes what it had downloaded."""
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None or not job.active:
                return False
            if job.state == "paused":
                if how == "cancel":
                    self.discard_partial(job)
                    self._finish(job, "cancelled", "")
                return True
            if job.state == "waiting":              # between tries: nothing is running to stop
                self._finish(job, "paused" if how == "pause" else "cancelled", "")
                if how == "cancel":
                    self.discard_partial(job)
                self._settle_busy()
                return True
            self.flags[job_id] = how
            job.stopping = how
            self.version += 1
        return True

    def stop_all(self, how):
        for job in self.active():
            if how == "cancel" or job.state != "paused":
                self.stop(job.id, how)

    def remove_file(self, job_id, name):
        """Leave one file out of a job (one that hasn't started; a started one stops)."""
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None or not job.active or name not in job.files:
                return False
            job.skip.add(name)
            rec = job.files[name]
            if rec.state in ("queued", "paused"):
                rec.state = "removed"
                if job.state == "paused":       # its partial download isn't wanted any more
                    _unlink_part(rec.part)
            self.version += 1
        if not any(f.state != "removed" for f in job.files.values()) and job.state in ("queued", "paused"):
            self.stop(job_id, "cancel")
        return True

    def resume(self, job_id):
        """Carry on with a paused job, or try a failed or cancelled one again: the same row,
        started again (a partial download carries on from where it stopped)."""
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None or job.state not in ("paused", "failed", "cancelled"):
                return None
            if self.active_for(job.eid) not in (None, job):
                return None
            job.state, job.detail, job.stopping = "queued", "", ""
            for f in job.files.values():
                if f.state not in ("done", "removed"):
                    f.state = "queued"
            self.jobs.pop(job_id)
            self.jobs[job_id] = job           # to the end of the queue
            self._submit(job_id)
        return job

    def clear_finished(self):
        with self.lock:
            for job_id in [j.id for j in self.jobs.values() if not j.active]:
                self.jobs.pop(job_id, None)
            self.version += 1

    def discard_partial(self, job):
        """Delete the partial downloads a stopped job left behind."""
        for f in job.files.values():
            if f.state != "done":
                _unlink_part(f.part)

    def _set(self, job, state, detail=""):
        with self.lock:
            job.state, job.detail = state, detail
            self.version += 1

    def _finish(self, job, state, detail=""):
        """A job stops: done, up to date, failed, paused or cancelled."""
        with self.lock:
            job.state, job.detail, job.stopping = state, detail, ""
            for f in job.files.values():
                if f.state in ("queued", "downloading", "verifying"):
                    f.state = state if state in ("paused", "cancelled") else "failed"
            self.version += 1
        if state in ("paused", "cancelled"):
            self.activity.add(f"{job.name}: {state}", log=False)
        elif state == "failed":
            self.activity.add(f"{job.name}: failed" + (f": {detail}" if detail else ""), "bad")

    def _settle_busy(self):
        """No job waits for the collection any more: the banner goes."""
        with self.lock:
            if not any(j.state == "waiting" for j in self.jobs.values()):
                self.busy_since = None
                self.version += 1

    def _today(self):
        return date.fromtimestamp(self.clock())

    def _prepare(self, root):
        """Before the first download: OS Tracker's log in the collection (ostracker.log)."""
        if not self.log_ready:
            T.setup_log(Path(root))
            self.log_ready = True

    # -- one job --
    def _job(self, job_id):
        job = self.get(job_id)
        if job is None:
            return
        with self.lock:
            lock = self.entry_locks.setdefault(job.eid, threading.Lock())
        with lock:
            if job.state in ("paused", "cancelled"):            # stopped while it waited its turn
                return
            flag = self.flags.pop(job_id, None)
            if flag:
                self._finish(job, "paused" if flag == "pause" else "cancelled")
                self._settle_busy()
                return
            was_waiting = job.state == "waiting"
            self._set(job, "running", "Checking for the newest release")
            status, err, busy = "failed", "", False
            try:
                status, err = self._update(job, was_waiting)
            except T.FolderBusy:
                busy = True
            except Exception as e:
                err = str(e) if isinstance(e, RuntimeError) else f"{type(e).__name__}: {e}"
            flag = self.flags.pop(job_id, None)
            if busy and not flag:                     # wait, and try again later
                with self.lock:
                    job.state, job.detail = "waiting", WAITING
                    for f in job.files.values():
                        if f.state != "removed":
                            f.state = "queued"
                    if self.busy_since is None:
                        self.busy_since = self.clock()
                    self.version += 1
                if not was_waiting:
                    self.activity.add(f"{job.name}: waiting, OS Tracker's command line is working "
                                      f"on the collection", "warn", log=False)
                timer = threading.Timer(self.retry_after, self._try_again, (job_id,))
                timer.daemon = True
                timer.start()
                return
            if flag:                                  # stopped by you, not the source's fault
                status, err = ("paused" if flag == "pause" else "cancelled"), ""
                if flag == "cancel":
                    self.discard_partial(job)
            self._finish(job, status, err)
            self._settle_busy()

    def _try_again(self, job_id):
        """A waiting job's next try (from a timer)."""
        job = self.get(job_id)
        if job is not None and job.state == "waiting":
            self._submit(job_id)

    def _update(self, job, was_waiting):
        """Plan and run one system's update. Returns (state, detail)."""
        if self.backend.collection_missing():
            raise RuntimeError("the collection folder (/data) isn't there")
        settings = self.backend.os_settings()
        entry = self.backend.entries.get(job.eid)
        follow = settings["follow"].get(job.eid)
        if entry is None or follow is None:
            raise RuntimeError("it isn't followed any more")
        root = self.backend.root
        p = T.plan(job.eid, entry, settings, root, today=self._today())
        problems = [f"couldn't check {ch}: {msg}" if ch != "all" else msg for ch, msg in p.errors]
        for msg in problems:
            self.activity.add(f"{job.name}: {msg}", "bad")
        with self.lock:
            for r, wanted in p.releases:
                for a in T.todo(p, r, wanted):
                    old = job.files.get(a.name)
                    rec = FileRec(a.name, r.line, a.version or r.version, a.size,
                                  str(p.folder / r.line / (T.safe_name(a.name) + ".part")))
                    if old is not None and old.state in ("done", "removed"):
                        rec.state = old.state
                    if a.name in job.skip:
                        rec.state = "removed"
                    job.files[a.name] = rec
            job.detail = "Checking the checksum files and their signatures"
            self.version += 1
        self._prepare(root)
        if was_waiting:
            self.activity.add(f"{job.name}: the collection is free again; starting", log=False)
        outcomes = T.run(p, settings, root, progress_cls=self.progress_class(job), today=self._today())
        self._settle_busy()
        got = self._report(job, p, outcomes)
        self.checker.record(job.eid, follow, releases.summary(p, entry))
        failed = [f for f in job.files.values() if f.state == "failed"]
        if failed or problems:
            what = problems + [f"{f.name}: {f.message}" for f in failed]
            return "failed", what[0] + (f" (and {len(what) - 1} more)" if len(what) > 1 else "")
        return ("done" if got else "up to date"), ""

    def _report(self, job, p, outcomes):
        """What happened, into the files' rows and the activity log. Returns how many files
        were downloaded."""
        got = 0
        flag = self.flags.get(job.id)
        for o in outcomes:
            state = p.manifest.get(o.line, {}).get("files", {})
            for name, _size in o.downloaded:
                got += 1
                text, tone, _ = check_label(state.get(f"{o.line}/{name}", {}).get("signature"))
                with self.lock:
                    rec = job.files.get(name)
                    if rec is not None:
                        rec.state, rec.message, rec.tone = "done", text, tone
                self.activity.add(f"{job.name} {o.version}: {name} {text}", tone, log=False)
            for name, msg in o.failed:
                with self.lock:
                    rec = job.files.get(name)
                    if name in job.skip or msg in STOPPED or flag:
                        if rec is not None:
                            rec.state = "removed" if name in job.skip else (
                                "paused" if flag == "pause" else "cancelled")
                        continue
                    if rec is not None:
                        rec.state, rec.message, rec.tone = "failed", msg, "bad"
                self.activity.add(f"{job.name} {o.version}: {name}: {msg}", "bad", log=False)
            if o.archived:
                n = len(o.archived)
                self.activity.add(f"{job.name} {o.line}: moved {n} older file{'' if n == 1 else 's'} "
                                  f"to the archive", log=False)
            if o.note and o.note != "up to date" and not o.note.startswith("no keep count"):
                tone = "warn" if o.note.startswith(("end of life", "MD5", "SHA-1")) else ""
                self.activity.add(f"{job.name} {o.line}: {o.note}", tone, log=False)
        with self.lock:
            self.version += 1
        if got and not flag:
            self.activity.add(f"{job.name}: done, {got} file{'' if got == 1 else 's'} downloaded", "ok")
        elif not flag and not any(o.failed for o in outcomes):
            self.activity.add(f"{job.name}: up to date", log=False)
        return got

    # -- what OS Tracker's run() reports to (adapted from emutracker-web's progress_class) --
    def progress_class(self, job):
        """A drop-in for OS Tracker's Progress that reports to the job's rows, and stops a
        download when the job is paused or cancelled, or the file was removed."""
        downloads = self

        def check(name):
            flag = downloads.flags.get(job.id)
            if flag == "pause":
                raise T.DownloadInterrupted("paused")
            if flag == "cancel":
                raise JobCancelled("cancelled")
            if name in job.skip:
                raise FileRemoved("removed")

        class WebProgress:
            def __init__(self, planned_sizes):
                self.names, self.last = {}, {}

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def start(self, key, name, total, already=0):
                self.names[key] = name
                check(name)
                with downloads.lock:
                    rec = job.files.get(name)
                    if rec is None:
                        rec = job.files[name] = FileRec(name, "", "", total or 0, key)
                    rec.part, rec.size = key, total or rec.size
                    rec.done = rec.already = already
                    rec.started, rec.state = time.monotonic(), "downloading"
                    self.last[key] = 0.0
                    downloads.version += 1

            def update(self, key, nbytes):
                check(self.names.get(key))
                with downloads.lock:
                    rec = job.files.get(self.names.get(key))
                    if rec is None:
                        return
                    rec.done += nbytes
                    now = time.monotonic()
                    if now - self.last.get(key, 0.0) >= 0.25:
                        self.last[key] = now
                        downloads.version += 1

            def status(self, key, text):           # "verifying..."
                with downloads.lock:
                    rec = job.files.get(self.names.get(key))
                    if rec is not None:
                        rec.state = "verifying"
                    downloads.version += 1

            def finish(self, key, ok=True):
                with downloads.lock:
                    rec = job.files.get(self.names.get(key))
                    if rec is not None:
                        if ok:                           # its checksum matched
                            rec.done = rec.size or rec.done
                            rec.state, rec.tone = "done", "ok"
                        else:
                            rec.state = "queued"         # _report says what happened
                    downloads.version += 1

            def print_above(self, text):
                print(text.strip())
        return WebProgress

    # -- for the page --
    def summary(self):
        """(text, bytes left) for the line under the Downloads heading: ("Update all, started
        20:14 · 2 of 5 files done", 5_100_000_000); ("", 0) when nothing is going on."""
        jobs = self.active()
        if not jobs:
            return "", 0
        files = [f for j in jobs for f in j.files.values() if f.state != "removed"]
        done = sum(f.state == "done" for f in files)
        left = sum(max(0, f.size - f.done) for f in files if f.state != "done")
        first = min(jobs, key=lambda j: j.queued_at)
        labels = {j.label for j in jobs}
        start = time.strftime("%H:%M", time.localtime(first.queued_at))
        text = f"{labels.pop() if len(labels) == 1 else 'Updates'}, started {start}"
        if files:
            text += f" · {done} of {len(files)} file{'' if len(files) == 1 else 's'} done"
        return text, left


def _unlink_part(part):
    if not part:
        return
    for path in (Path(part), Path(part + ".json")):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
