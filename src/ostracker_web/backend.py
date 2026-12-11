# SPDX-License-Identifier: GPL-3.0-or-later
"""OS Tracker's backend as the web UI uses it: the list of systems, the settings (what you
follow: OS Tracker's own settings.json, shared with the command line), and what's in the
collection.

OS Tracker (`ostracker.tracker`, imported as T) keeps its settings in settings.json in its
settings folder (XDG_CONFIG_HOME/ostracker: /config/ostracker in the image). Nothing here writes
to the collection (/data): it only reads manifests and folders.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path

from ostracker import tracker as T


OWN_TABS = ("tools", "appliances")       # sections with a tab of their own, whatever their kind


def tab_of(entry) -> str:
    """The tab a system is listed in: "tools" / "appliances", else its kind ("linux", "bsd"...).
    Only how the pages group systems: their folders are still by kind."""
    return entry["section"] if entry["section"] in OWN_TABS else entry["kind"]


@dataclass
class LineOnDisk:
    """One release line's folder: what the manifest says and what its _archive holds."""
    line: str
    version: str = ""              # the version whose files are there now
    channel: str = ""
    downloaded: str = ""           # YYYY-MM-DD
    files: dict = field(default_factory=dict)       # path in the entry folder -> manifest record
    sidecars: dict = field(default_factory=dict)    # checksum file / signature name -> version
    archived: int = 0              # old versions in its _archive
    archived_bytes: int = 0
    recorded: bool = True          # in manifest.json (False: only its _archive is left)

    @property
    def ended(self):
        """Nothing of it is current any more, only its archive (OS Tracker's rule: it reached
        its end of life, or stopped being followed)."""
        return not self.recorded and self.archived > 0


class Backend:
    """The list and the settings. `settings` is ostracker_web.settings.Settings; `entries`
    replaces OS Tracker's list (the tests give their own)."""

    def __init__(self, settings, entries=None):
        self.settings = settings
        self.lock = threading.Lock()
        if entries is None:
            entries, problems = T.load()
            for msg in problems:
                print(f"OS Tracker's list: {msg}: left out", flush=True)
        self.entries = entries
        self.token_source = T.load_github_token()
        self.use_data_folder()

    # -- the settings (OS Tracker's settings.json) --
    def os_settings(self) -> dict:
        """settings.json as it is now (read fresh each time: the command line may change it)."""
        return T.load_settings()

    def use_data_folder(self):
        """The collection is always /data (OSTRACKER_DATA) here: the main download folder setting
        says so, as the command-line image's entrypoint does, so `docker exec ... ostracker` works
        on the same folder."""
        with self.lock:
            s = T.load_settings()
            if s.get("root") != str(self.settings.data_dir):
                s["root"] = str(self.settings.data_dir)
                T.save_settings(s)

    @property
    def root(self) -> Path:
        return Path(self.settings.data_dir)

    def collection_missing(self) -> bool:
        return not self.root.is_dir()

    def followed(self, settings=None) -> dict:
        """{id: follow choices} for the followed systems that are in the list."""
        s = settings or self.os_settings()
        return {eid: f for eid, f in s["follow"].items() if eid in self.entries}

    def kinds(self):
        """[(kind, name)] that have systems in the list, in OS Tracker's order."""
        present = {e["kind"] for e in self.entries.values()}
        return [(k, name) for k, name in T.KINDS.items() if k in present]

    def tabs(self):
        """[(tab, name)] for the Catalogue's and the Follow page's tabs: a kind's distributions
        (Linux, BSD...), then Tools and Appliances of every kind. Only tabs with systems."""
        present = {tab_of(e) for e in self.entries.values()}
        return ([(k, name) for k, name in T.KINDS.items() if k in present]
                + [(s, T.SECTIONS[s]) for s in OWN_TABS if s in present])

    # -- the collection --
    def folder(self, eid, settings=None) -> Path:
        return T.entry_folder(self.root, settings or self.os_settings(), eid, self.entries[eid])

    def on_disk(self, eid, settings=None) -> dict:
        """{line: LineOnDisk} for a system's folder ({} when nothing is downloaded)."""
        folder = self.folder(eid, settings)
        manifest = T.load_manifest(folder)
        out = {}
        for line in manifest:
            st = T.channel_state(manifest, line)
            d = LineOnDisk(line, st.get("version", ""), st.get("channel", ""), st.get("downloaded", ""),
                           st["files"], dict(st.get("sidecars") or {}))
            out[line] = d
        # lines with old versions but nothing current (retired at end of life) count too
        if folder.is_dir():
            for sub in sorted(p for p in folder.iterdir() if p.is_dir() and not p.name.startswith(".")):
                arch = sub / T.ARCHIVE
                versions = T.archived_versions(arch)
                if versions:
                    d = out.setdefault(sub.name, LineOnDisk(sub.name, recorded=False))
                    d.archived = len(versions)
                    d.archived_bytes = sum(T.path_size(v) for v in versions)
        return out
