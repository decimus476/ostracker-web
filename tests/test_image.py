# SPDX-License-Identifier: GPL-3.0-or-later
"""The image's Dockerfile and entrypoint (the image itself is built and tried in CI)."""

import _env  # noqa: F401  (first: paths and throwaway folders)

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DOCKERFILE = REPO / "docker" / "Dockerfile"


class ImageTest(unittest.TestCase):
    def test_not_started_in_ostracker_app_folder(self):
        # OS Tracker's image works in /app, beside its launch file ostracker.py; started there,
        # `import ostracker` would find that file instead of the package (emutracker-web found
        # this out in CI on 2026-12-08).
        workdirs = re.findall(r"^WORKDIR\s+(\S+)", DOCKERFILE.read_text(), re.M)
        self.assertTrue(workdirs, "the Dockerfile must set its own WORKDIR")
        self.assertNotEqual(workdirs[-1].rstrip("/"), "/app")

    def test_built_on_a_pinned_ostracker_release(self):
        # CI checks out OS Tracker's source at this version for the tests: it must be X.Y.Z
        m = re.search(r"^FROM ghcr\.io/decimus476/ostracker:(\S+)$", DOCKERFILE.read_text(), re.M)
        self.assertTrue(m and re.fullmatch(r"\d+\.\d+\.\d+", m.group(1)), "FROM must name a release")

    def test_same_port_everywhere(self):
        from ostracker_web.settings import DEFAULT_PORT
        for path in (DOCKERFILE, REPO / "docker" / "compose.yaml"):
            ports = set(re.findall(r"\b(8\d{3})\b", path.read_text()))
            self.assertEqual(ports, {str(DEFAULT_PORT)}, path.name)


if __name__ == "__main__":
    unittest.main()
