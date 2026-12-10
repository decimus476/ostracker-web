# SPDX-License-Identifier: GPL-3.0-or-later
"""The activity log: what the server did, newest last (the last LINES lines, in memory).

OS Tracker's backend reports by printing (a source's HTTP error and the retry...), as the
command line does. In the server, `Tee` takes the place of sys.stdout: every whole line goes to
the activity log and still to the container's log. The web UI's own news (downloads queued and
finished, files checked) is added with `ActivityLog.add`, and also written to OS Tracker's own
log in the collection (ostracker.log), so it's still there after a restart.

Started from emutracker-web's activity.py; each line here also has a tone (the page's color).
"""

from __future__ import annotations

import re
import threading
import time
from collections import deque
from dataclasses import dataclass

from ostracker import tracker as T

LINES = 1000


@dataclass
class Line:
    when: str          # HH:MM
    text: str
    tone: str = ""     # "" / ok / warn / bad (the CSS class)


class ActivityLog:
    def __init__(self, clock=time.time):
        self.clock = clock
        self.lock = threading.Lock()
        self.lines = deque(maxlen=LINES)
        self.version = 0                  # goes up with every line (the live page watches it)

    def add(self, text: str, tone: str = "", log: bool = True):
        """A line (or several). `log`: also into ostracker.log (once a download has set it up)."""
        stamp = time.strftime("%H:%M", time.localtime(self.clock()))
        with self.lock:
            for line in str(text).splitlines():
                if line.strip():
                    self.lines.append(Line(stamp, line.strip(), tone))
            self.version += 1
        if log:
            (T.LOG.error if tone == "bad" else T.LOG.warning if tone == "warn" else T.LOG.info)(text)

    def last(self, n=300):
        """The newest n lines, newest first."""
        with self.lock:
            return list(self.lines)[-n:][::-1]


# The web server's own request lines ('INFO:     1.2.3.4:5678 - "GET / HTTP/1.1" 200 OK') stay in
# the container's log only: every page and poll would fill the activity log.
WEB_REQUEST = re.compile(r'\s*INFO:\s+\S+ - "[A-Z]+ ')


class Tee:
    """sys.stdout for the server: whole lines from any thread go to the activity log, and
    everything still goes to the real output (the container's log)."""

    def __init__(self, log: ActivityLog, real):
        self.log, self.real, self.local = log, real, threading.local()
        self.encoding = getattr(real, "encoding", "utf-8")

    def write(self, text):
        buf = getattr(self.local, "buf", "") + text
        *lines, rest = buf.split("\n")
        self.local.buf = rest
        for line in lines:
            if line.strip() and not WEB_REQUEST.match(line):
                self.log.add(line, "warn" if "->" in line else "", log=False)
        try:
            self.real.write(text)
        except Exception:
            pass
        return len(text)

    def flush(self):
        try:
            self.real.flush()
        except Exception:
            pass

    def isatty(self):
        return False
