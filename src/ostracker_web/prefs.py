# SPDX-License-Identifier: GPL-3.0-or-later
"""The web UI's own choices, in <config>/web/webui.json (what you follow is OS Tracker's
settings.json, shared with the command line):

    {"theme": "catalogue-dark" | "terminal",
     "seen": {"debian/13": "13.3.0", ...}}     the versions "Mark as seen" last saw (Catalogue)
"""

import json
import threading
from pathlib import Path

from .settings import write_safely

# The themes: (name in webui.json, what the switch says). The first is the default.
THEMES = [("catalogue-dark", "Catalogue dark"), ("terminal", "Terminal")]


class WebPrefs:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()

    def read(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def save(self, **changes):
        """Set keys, keeping the others (a temporary file swapped in)."""
        with self.lock:
            data = self.read()
            data.update(changes)
            write_safely(self.path, json.dumps(data, indent=2, sort_keys=True) + "\n")

    def theme(self) -> str:
        t = self.read().get("theme")
        return t if t in dict(THEMES) else THEMES[0][0]

    def seen(self):
        """{"<id>/<line>": version} from the last "Mark as seen", or None before the first visit."""
        s = self.read().get("seen")
        return {k: v for k, v in s.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(s, dict) else None
