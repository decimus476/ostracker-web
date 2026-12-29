# SPDX-License-Identifier: GPL-3.0-or-later
"""The Mirrors pop-up (Follow and Catalogue), picks, speed checks in the background, and a NOT
VERIFIED system (SteamOS): its tag, the confirmation when following it, its official address."""

import _env  # noqa: F401  (first: paths and throwaway folders)

import threading
import unittest
from datetime import datetime, timezone
from unittest import mock

from ostracker import tracker as T
from test_catalogue import ENTRIES, ORIGIN, Case

MIRRORS = {"official": "https://cdimage.example.org/cd/", "list": [
    {"url": "https://ftp.example.de/cd/", "country": "DE", "at": [49.6, 11.0]},
    {"url": "https://ftp.example.fr/cd/", "country": "FR", "at": [48.9, 2.3]},
    {"url": "https://mirror.example.jp/cd/", "country": "JP", "at": [35.7, 139.7]}]}
UNVERIFIED = {"page": "https://help.example.org/recovery", "download": "https://images.example.org/latest.img.bz2",
              "why": "No checksum is published."}


class MirrorsTest(Case):
    def setUp(self):
        for p in (mock.patch.dict(ENTRIES["debian"], {"mirrors": MIRRORS}),
                  mock.patch.dict(ENTRIES["fedora"], {"unverified": UNVERIFIED}),
                  mock.patch.object(T, "probe_link", lambda eid, e, s: "https://cdimage.example.org/cd/13/a.iso"),
                  mock.patch.object(T, "find_location", lambda s, fresh=False, online=True: (50.1, 8.7, "test", "DE"))):
            p.start()
            self.addCleanup(p.stop)
        self.measured = threading.Event()
        self.when = datetime.now(timezone.utc)      # recent: old speeds are measured again
        times = {"official": 0.5, "ftp.example.de": 0.3, "ftp.example.fr": 0.1, "mirror.example.jp": None}

        def measure(eid, e, url):
            saved = T._read_mirror_cache("mirror_speeds.json")
            saved[eid] = {"when": self.when.isoformat(timespec="seconds"), "file": "a.iso", "times": times}
            T._write_mirror_cache("mirror_speeds.json", saved)
            self.measured.set()
        p = mock.patch.object(T, "measure_speeds", measure)
        p.start()
        self.addCleanup(p.stop)
        super().setUp()
        self.follow("debian")
        self.source.publish("debian", "13.3.0", "13")
        self.app_, self.client = self.app()

    def test_follow_page_buttons(self):
        text = self.client.get("/follow").text
        self.assertIn('<th scope="col">Mirrors</th>', text)                 # a column of its own
        self.assertIn('<td class="mirrorcell" data-label="Mirrors"><a class="b small" href="/mirrors/debian" '
                      'data-dialog aria-label="Mirrors of Debian">Show mirrors</a></td>', text)
        self.assertNotIn('href="/mirrors/fedora"', text)                    # no mirrors, no button
        self.assertIn('<td class="mirrorcell" data-label="Mirrors"><span class="no">none</span></td>', text)
        self.assertIn('<span class="tag bad" title="No published checksum">NOT VERIFIED</span>', text)
        self.assertIn('href="/official/fedora" data-dialog>Official download</a>', text)
        self.assertIn('data-unverified="Fedora is NOT VERIFIED', text)
        # without JavaScript the confirming is a tick box of its own, sent with the form
        self.assertIn('<noscript><label class="small"><input type="checkbox" name="unverified_ok" value="fedora"', text)

    def test_pop_up_measures_groups_and_picks(self):
        part = self.client.get("/mirrors/debian?part=1").text
        self.assertTrue(part.lstrip().startswith('<div class="mirrors"'))  # the pop-up's part only
        self.app_.state.speeds.wait("debian")                             # opening it measured speeds
        self.assertTrue(self.measured.is_set())
        part = self.client.get("/mirrors/debian?part=1").text
        self.assertIn(f"Speeds from {self.when:%Y-%m-%d %H:%M} UTC", part)
        # Europe first (your region), fastest first; Asia after; official at the top, picked
        self.assertLess(part.index("Europe"), part.index("Asia"))
        self.assertLess(part.index("ftp.example.fr"), part.index("ftp.example.de"))
        self.assertIn("(your region)", part)
        self.assertIn('value="official" checked', part)
        self.assertIn("no answer", part)
        r = self.client.post("/mirrors/debian/pick", data={"mirror": "ftp.example.fr", "part": "1"}, headers=ORIGIN)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(T.load_settings()["mirror"], {"debian": "ftp.example.fr"})
        self.assertIn('value="ftp.example.fr" checked', r.text)
        self.assertIn("Picks here are used in Manual mode", r.text)       # geoip mode: automatic
        r = self.client.post("/mirrors/debian/pick", data={"mirror": "evil.example", "part": "1"}, headers=ORIGIN)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.client.get("/mirrors/fedora").status_code, 404)
        full = self.client.get("/mirrors/debian").text                    # without JavaScript: a page
        self.assertIn("Back to Follow", full)

    def test_check_again(self):
        self.measured.clear()
        r = self.client.post("/mirrors/debian/check", data={"part": "1"}, headers=ORIGIN)
        self.assertEqual(r.status_code, 200)
        self.app_.state.speeds.wait("debian")
        self.assertTrue(self.measured.is_set())

    def test_catalogue_shows_the_mirror_in_use(self):
        s = T.load_settings()
        s.update(mirror_mode="manual", mirror={"debian": "ftp.example.de"})
        T.save_settings(s)
        text = self.client.get("/?id=debian").text
        self.assertIn('href="/mirrors/debian" data-dialog title="In use: ftp.example.de">Mirrors', text)
        part = self.client.get("/mirrors/debian?part=1").text
        self.assertIn('In use: <span class="m raw">ftp.example.de</span>', part)
        self.assertIn("(picked; mirrors: Manual)", part)

    def test_official_download(self):
        part = self.client.get("/official/fedora?part=1").text
        self.assertIn("https://images.example.org/latest.img.bz2", part)
        self.assertIn("NOT VERIFIED", part)
        self.assertEqual(self.client.get("/official/debian").status_code, 404)

    def test_following_unverified_needs_confirming(self):
        from test_follow import form
        r = self.client.post("/follow", data=form(follow=["debian", "fedora"], **{"lines:fedora": "all"}), headers=ORIGIN)
        self.assertEqual(r.status_code, 400)
        self.assertIn("NOT VERIFIED", r.text)
        self.assertNotIn("fedora", T.load_settings()["follow"])
        r = self.client.post("/follow", data=form(follow=["debian", "fedora"], unverified_ok="fedora",
                                                  **{"lines:fedora": "all"}), headers=ORIGIN)
        self.assertEqual(r.status_code, 303)
        self.assertIn("fedora", T.load_settings()["follow"])


if __name__ == "__main__":
    unittest.main()
