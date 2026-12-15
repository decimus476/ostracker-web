# SPDX-License-Identifier: GPL-3.0-or-later
"""The Settings page (build step 6): the save bar (schedule, theme), the schedule
itself (when a run is due, what it does), the GitHub token, a kind's folder. Offline: OS
Tracker's real plan() and run() with the fake download of test_downloads."""

import _env  # noqa: F401  (first: paths and throwaway folders)

import json
import os
import unittest
from datetime import datetime, timezone
from unittest import mock

from ostracker import tracker as T
from ostracker_web import schedule, settingspage
from test_catalogue import ORIGIN
from test_downloads import DownloadCase


def utc(*args):
    return datetime(*args, tzinfo=timezone.utc).timestamp()


def form(**extra):
    data = {"time": "04:00", "theme": "catalogue-dark"}
    data.update(extra)
    return data


class SettingsCase(DownloadCase):
    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ, {"TZ": "UTC"})
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(T, "check_github_token", lambda: (True, "GitHub accepted it: 5,000 checks an hour"))
        p.start()
        self.addCleanup(p.stop)
        self.app_, self.client = self.app()

    def save(self, **extra):
        return self.client.post("/settings", data=form(**extra), headers=ORIGIN)

    def webui(self):
        return json.loads((self.settings.web_dir / "webui.json").read_text())


class PageTest(SettingsCase):
    def test_the_page(self):
        text = self.client.get("/settings").text
        for h in ("Schedule", "Disk space", "Signature checks", "Folders", "GitHub token", "Appearance",
                  "Account", "About"):
            self.assertIn(f">{h}</h2>", text)
        self.assertIn("No runs scheduled.", text)
        self.assertNotIn('name="keep_default"', text)        # keep counts are each system's (Follow)
        self.assertIn('value="catalogue-dark" form="settings-form" checked', text)
        for name in ("sqv", "gpg", "signify", "openssl"):
            self.assertIn(f'<th scope="row" class="m raw">{name}</th>', text)
        self.assertIn('<td class="m raw small path">/data/linux</td>', text)
        self.assertIn("Sign-in is off", text)
        self.assertIn("github.com/settings/personal-access-tokens/new", text)
        self.assertIn("ostracker-web ", text)


class SaveTest(SettingsCase):
    def test_save(self):
        r = self.save(schedule_on="on", time="05:30", trim="on", theme="terminal")
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/settings?saved=settings"))
        self.assertEqual(self.webui()["schedule"], {"on": True, "time": "05:30", "trim": True})
        self.assertEqual(self.webui()["theme"], "terminal")
        self.assertEqual(T.load_settings()["keep_default"], 0)        # left as it was
        self.assertIn("armed", self.app_.state.schedule.state())
        self.assertIn("Schedule: every day at 05:30, then trim old versions",
                      " ".join(l.text for l in self.app_.state.activity.last()))
        text = self.client.get("/settings?saved=settings").text
        self.assertIn("Saved.", text)
        self.assertIn("Next run:", text)
        self.assertIn('class="theme-terminal"', text)

    def test_refused(self):
        for bad in ({"time": "25:00"}, {"time": ""}, {"theme": "light"}):
            r = self.save(**bad)
            self.assertEqual(r.status_code, 400, bad)
            self.assertIn("Nothing was saved", r.text)
        self.assertFalse((self.settings.web_dir / "webui.json").exists())

    def test_mirrors(self):
        text = self.client.get("/settings").text
        self.assertIn(">Mirrors</h2>", text)
        self.assertIn('name="mirror_mode" value="official" form="settings-form" checked', text)   # the default
        self.assertIn('placeholder="off"', text)
        self.assertEqual(self.save(mirror_mode="region", mirror_region="NA", mirror_min_speed="2").status_code, 303)
        s = T.load_settings()
        self.assertEqual((s["mirror_mode"], s["mirror_region"], s["mirror_min_speed"]), ("region", "NA", 2.0))
        text = self.client.get("/settings").text
        self.assertIn('<option value="NA" selected>North America</option>', text)
        self.assertIn('value="2"', text)
        T.record_download_speed(12_300_000)
        self.assertIn("about <span class=\"m\">12.3 MB/s</span>", self.client.get("/settings").text)
        self.save(mirror_mode="manual", mirror_min_speed="")
        self.assertIsNone(T.load_settings()["mirror_min_speed"])
        for off in ("0", "0.0", "00"):                                          # 0, any spelling: off
            self.save(mirror_min_speed="2")
            self.assertEqual(self.save(mirror_mode="manual", mirror_min_speed=off).status_code, 303, off)
            self.assertIsNone(T.load_settings()["mirror_min_speed"], off)
        for bad in ({"mirror_mode": "nearest"}, {"mirror_mode": "region", "mirror_region": "XX"},
                    {"mirror_mode": "manual", "mirror_min_speed": "fast"},
                    {"mirror_mode": "manual", "mirror_min_speed": "-1"},
                    {"mirror_mode": "manual", "mirror_min_speed": "nan"}):
            self.assertEqual(self.save(**bad).status_code, 400, bad)
        self.assertEqual(T.load_settings()["mirror_mode"], "manual")              # nothing saved

    def test_needs_origin(self):
        for url in ("/settings", "/settings/run", "/settings/token", "/settings/token/remove",
                    "/settings/folder/linux"):
            self.assertEqual(self.client.post(url, data=form()).status_code, 403, url)


class WhenTest(SettingsCase):
    def sched(self, now):
        s = self.app_.state.schedule
        s.clock = lambda: now
        return s

    def test_due_and_next(self):
        self.app_.state.prefs.save(schedule={"on": True, "time": "04:00", "trim": False})
        s = self.sched(utc(2026, 12, 10, 3, 0))
        s.armed()                                                       # switched on at 03:00
        self.assertFalse(s.due())
        self.assertEqual(s.next_run(), utc(2026, 12, 10, 4, 0))
        s = self.sched(utc(2026, 12, 10, 4, 10))
        self.assertTrue(s.due())
        s._note(last_run=utc(2026, 12, 10, 4, 10))                      # it ran
        self.assertFalse(s.due())
        self.assertEqual(s.next_run(), utc(2026, 12, 11, 4, 0))
        self.assertFalse(self.sched(utc(2026, 12, 11, 5, 30)).due())    # missed by over an hour

    def test_switched_on_after_the_time(self):
        self.app_.state.prefs.save(schedule={"on": True, "time": "04:00", "trim": False})
        s = self.sched(utc(2026, 12, 10, 4, 30))
        s.armed()
        self.assertFalse(s.due())                                       # not at once
        self.assertEqual(s.next_run(), utc(2026, 12, 11, 4, 0))

    def test_off(self):
        s = self.sched(utc(2026, 12, 10, 4, 10))
        self.assertFalse(s.due())
        self.assertIsNone(s.next_run())

    def test_time_zone(self):
        self.app_.state.prefs.save(schedule={"on": True, "time": "04:00", "trim": False})
        with mock.patch.dict(os.environ, {"TZ": "Europe/Berlin"}):
            self.assertEqual(self.sched(utc(2026, 12, 10, 1, 0)).next_run(), utc(2026, 12, 10, 3, 0))
        with mock.patch.dict(os.environ, {"TZ": "Nowhere/Special"}):
            self.assertEqual(schedule.zone()[1], "UTC")


class RunTest(SettingsCase):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(schedule, "TICK", 0)
        p.start()
        self.addCleanup(p.stop)

    def test_a_run_updates_and_trims(self):
        self.follow("debian")
        self.publish("debian", "13.2.0", "13")
        s = T.load_settings()
        s["keep_default"] = None
        T.save_settings(s)
        sched = self.app_.state.schedule
        self.assertTrue(sched.run_now(wait=True))
        self.wait()
        line = self.folder("debian") / "13"
        self.assertTrue((line / "debian-13.2.0-amd64-netinst.iso").exists())
        log = " ".join(l.text for l in self.app_.state.activity.last())
        self.assertIn("Run now: 1 system to update", log)
        self.assertEqual(sched.state()["last_result"], "1 system to update")
        # the next release, keep none, trim after the run
        self.source.releases.clear()
        self.publish("debian", "13.3.0", "13")
        self.app_.state.prefs.save(schedule={"on": True, "time": "04:00", "trim": True})
        s = T.load_settings()
        s["keep_default"] = 0
        T.save_settings(s)
        self.assertTrue(sched.run_now(wait=True))
        self.assertTrue((line / "debian-13.3.0-amd64-netinst.iso").exists())
        self.assertFalse((line / "_archive" / "13.2.0").exists())
        # the download itself kept none (OS Tracker's run), so the trim after it found nothing left
        self.assertEqual(sched.state()["last_result"], "1 system to update; no old versions to remove")

    def test_nothing_new(self):
        self.follow("debian")
        self.publish("debian", "13.2.0", "13")
        sched = self.app_.state.schedule
        sched.run_now(wait=True)
        self.wait()
        sched.run_now(wait=True)
        self.assertEqual(sched.state()["last_result"], "nothing new")

    def test_run_now_button(self):
        r = self.post(self.client, "/settings/run", referer="http://testserver/settings")
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/downloads"))
        self.app_.state.schedule.thread.join(10)

    def test_trim_waits_for_a_paused_download(self):
        sched = self.app_.state.schedule
        with mock.patch.object(self.downloads, "active", lambda: [mock.Mock(state="paused")]):
            self.assertEqual(sched._trim("Test"), "not trimmed (a download is paused)")


class TokenTest(SettingsCase):
    TOKEN = "github_pat_" + "A1b2" * 10

    def test_save_test_remove(self):
        r = self.client.post("/settings/token", data={"token": f"  {self.TOKEN}  "}, headers=ORIGIN)
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/settings?saved=token#token"))
        self.assertIn(self.TOKEN, T.token_file().read_text())
        text = self.client.get("/settings?saved=token").text
        self.assertIn("Token saved.", text)
        self.assertIn("GitHub accepted it: 5,000 checks an hour.", text)
        self.assertNotIn(self.TOKEN, text)                         # never shown again
        self.client.post("/settings/token/remove", headers=ORIGIN)
        self.assertNotIn(self.TOKEN, T.token_file().read_text())
        self.assertIn("Token removed.", self.client.get("/settings?saved=token-removed").text)

    def test_not_a_token(self):
        for bad in ("", "short", "has spaces in it 1234567890", "x" * 300):
            r = self.client.post("/settings/token", data={"token": bad}, headers=ORIGIN)
            self.assertEqual(r.status_code, 400, bad)
        self.assertIn("look like a GitHub token", r.text)

    def test_from_the_container(self):
        with mock.patch.dict(os.environ, {T.TOKEN_ENV: self.TOKEN}):
            self.assertIn("set in the container's settings", self.client.get("/settings").text)
            self.assertEqual(self.client.post("/settings/token", data={"token": self.TOKEN},
                                              headers=ORIGIN).status_code, 409)
            self.assertEqual(self.client.post("/settings/token/remove", headers=ORIGIN).status_code, 409)


class FolderTest(SettingsCase):
    def setUp(self):
        super().setUp()
        self.follow("debian")
        self.publish("debian", "13.2.0", "13")
        self.post(self.client, "/update/debian")
        self.wait()
        self.elsewhere = self.settings.data_dir / "elsewhere" / "linux"
        self.elsewhere.parent.mkdir()

    def change(self, **data):
        return self.client.post("/settings/folder/linux", data=data, headers=ORIGIN)

    def test_move_and_back(self):
        self.assertIn("holding 1 system folder", self.client.get("/settings/folder/linux").text)
        r = self.change(path=str(self.elsewhere), move="move")
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/settings?saved=folder#folders"))
        self.assertTrue((self.elsewhere / "debian" / "13" / "debian-13.2.0-amd64-netinst.iso").exists())
        self.assertFalse((self.settings.data_dir / "linux" / "debian").exists())
        self.assertEqual(T.load_settings()["folders"], {"linux": str(self.elsewhere)})
        self.assertIn("/data/elsewhere/linux", self.client.get("/settings").text)
        self.assertIn("Back to", self.client.get("/settings/folder/linux").text)
        self.change(default="1", move="move")
        self.assertTrue((self.settings.data_dir / "linux" / "debian").exists())
        self.assertEqual(T.load_settings()["folders"], {})

    def test_leave(self):
        self.change(path=str(self.elsewhere), move="leave")
        self.assertTrue((self.settings.data_dir / "linux" / "debian").exists())
        self.assertEqual(T.load_settings()["folders"], {"linux": str(self.elsewhere)})

    def test_refused(self):
        for path in ("relative/folder", str(self.settings.data_dir), str(self.settings.data_dir / "linux"),
                     str(self.settings.data_dir / "linux" / "inside"), "/nowhere-at-all/linux"):
            r = self.change(path=path, move="move")
            self.assertEqual(r.status_code, 400, path)
        self.assertEqual(self.change(path="", move="move").status_code, 400)
        self.assertEqual(self.client.get("/settings/folder/nothing").status_code, 404)
        with mock.patch.object(self.downloads, "active", lambda: [mock.Mock(state="running", files={})]):
            self.assertEqual(self.change(path=str(self.elsewhere), move="move").status_code, 409)
        self.assertFalse(T.load_settings().get("folders"))


class LabelTest(unittest.TestCase):
    def test_disk_parts(self):
        self.assertEqual(settingspage._parts(10, 20, 100), (10, 20))
        self.assertEqual(settingspage._parts(90, 30, 100), (90, 10))
        self.assertEqual(settingspage._parts(1, 1, 0), (0, 0))


if __name__ == "__main__":
    unittest.main()
