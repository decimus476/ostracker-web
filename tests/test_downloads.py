# SPDX-License-Identifier: GPL-3.0-or-later
"""Downloads (build step 3): Update, Update all, pause / resume / cancel, removing a file, the
collection lock, the live updates and the activity log. OS Tracker's real plan() and run()
with a pretend source and a fake download that writes small files (no network)."""

import _env  # noqa: F401  (first: paths and throwaway folders)

import hashlib
import json
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from ostracker import tracker as T
from ostracker_web import jobs as jobs_mod
from test_catalogue import ORIGIN, Case

DATA = b"operating system " * 200


class FakeDownload:
    """Stands in for OS Tracker's download_part: writes DATA to <name>.part in small steps,
    reporting progress like the real one (so pause and cancel stop it). `hold` makes it wait
    between steps until set; `fail` makes it fail."""

    def __init__(self):
        self.hold = threading.Event()
        self.hold.set()
        self.started = threading.Event()
        self.fail = None
        self.calls = []

    def __call__(self, asset, dest_dir, progress):
        self.calls.append(asset.name)
        part = Path(dest_dir) / (asset.name + ".part")
        key = str(part)
        have = part.stat().st_size if part.exists() else 0
        progress.start(key, asset.name, len(DATA), already=have)
        try:
            with open(part, "ab") as f:
                for i in range(have, len(DATA), 400):
                    self.started.set()
                    self.hold.wait(10)
                    f.write(DATA[i:i + 400])
                    f.flush()
                    progress.update(key, len(DATA[i:i + 400]))    # raises when paused / cancelled
            if self.fail:
                raise RuntimeError(self.fail)
        except T.DownloadInterrupted:
            progress.finish(key, ok=False)
            raise                                   # the part is kept
        except BaseException:
            progress.finish(key, ok=False)
            part.unlink(missing_ok=True)
            raise
        progress.finish(key)
        return part, hashlib.sha256(DATA).hexdigest()


class DownloadCase(Case):
    def setUp(self):
        super().setUp()
        self.fake = FakeDownload()
        sums = lambda url: (f"{'ab' * 32}  x.iso\n".encode() if url.endswith("SHA256SUMS") else b"signature")
        for p in (mock.patch.object(T, "download_part", self.fake),
                  mock.patch.object(T, "fetch_small", sums),
                  mock.patch.object(T, "verify_signature", lambda path, sig, entry: "ok")):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.close_logs)

    @staticmethod
    def close_logs():
        for h in list(T.LOG.handlers):
            if hasattr(h, "baseFilename"):
                T.LOG.removeHandler(h)
                h.close()

    def app(self):
        app, client = super().app()
        self.addCleanup(app.state.downloads.pool.shutdown)
        self.downloads = app.state.downloads
        return app, client

    def publish(self, eid, version, line, files=("netinst",), channel="stable"):
        r = self.source.publish(eid, version, line, channel=channel, files=files)
        for a in r.assets:
            a.size = len(DATA)
        return r

    def folder(self, eid, kind="linux"):
        return self.settings.data_dir / kind / eid

    def wait(self):
        self.downloads.wait()

    def until(self, test, seconds=5):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if test():
                return True
            time.sleep(0.02)
        self.fail("timed out")

    def job(self, eid="debian"):
        return next(j for j in reversed(self.downloads.listing()) if j.eid == eid)

    def post(self, client, url, data=None, referer="http://testserver/downloads"):
        return client.post(url, data=data, headers={**ORIGIN, "Referer": referer})


class UpdateTest(DownloadCase):
    def test_update_one_system(self):
        self.follow("debian")
        self.publish("debian", "13.3.0", "13")
        app, client = self.app()
        self.checked(app)
        self.assertIn('action="/update/debian"', client.get("/?id=debian").text)
        r = self.post(client, "/update/debian", referer="http://testserver/?id=debian")
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/?id=debian"))
        self.wait()
        iso = self.folder("debian") / "13" / "debian-13.3.0-amd64-netinst.iso"
        self.assertEqual(iso.read_bytes(), DATA)
        self.assertFalse(iso.with_name(iso.name + ".part").exists())
        rec = T.load_manifest(self.folder("debian"))["13"]
        self.assertEqual((rec["version"], rec["files"]["13/" + iso.name]["signature"]), ("13.3.0", "ok"))
        self.assertTrue((self.folder("debian") / "13" / "SHA256SUMS").exists())    # saved alongside
        job = self.job()
        self.assertEqual((job.state, job.label), ("done", "Update"))
        # the Catalogue knows at once, without asking the source again
        calls = len(self.source.calls)
        text = client.get("/?id=debian").text
        self.assertIn("SHA256 OK · SIG OK", text)
        self.assertIn("UP TO DATE", text)
        self.assertEqual(len(self.source.calls), calls)
        # the activity log, and OS Tracker's log in the collection
        log = " ".join(l.text for l in app.state.activity.last())
        self.assertIn("Debian 13.3.0: debian-13.3.0-amd64-netinst.iso SHA256 OK · SIG OK", log)
        self.assertIn("Debian: done, 1 file downloaded", log)
        self.assertIn("Debian: done, 1 file downloaded", (self.settings.data_dir / "ostracker.log").read_text())

    def test_new_version_moves_the_old_one_to_the_archive(self):
        self.follow("debian")
        self.publish("debian", "13.2.0", "13")
        app, client = self.app()
        self.post(client, "/update/debian")
        self.wait()
        self.source.releases.clear()
        self.publish("debian", "13.3.0", "13")
        self.post(client, "/update/debian")
        self.wait()
        line = self.folder("debian") / "13"
        self.assertTrue((line / "debian-13.3.0-amd64-netinst.iso").exists())
        # a new setup keeps no old versions: archived, then removed
        self.assertFalse((line / "_archive" / "13.2.0").exists())
        log = " ".join(l.text for l in app.state.activity.last())
        self.assertIn("Debian 13: moved", log)
        self.assertIn("removed old version(s) 13.2.0 (keeping no old versions)", log)
        # keeping them
        s = T.load_settings()
        s["keep_default"] = None
        T.save_settings(s)
        self.source.releases.clear()
        self.publish("debian", "13.4.0", "13")
        self.post(client, "/update/debian")
        self.wait()
        self.assertTrue((line / "_archive" / "13.3.0" / "debian-13.3.0-amd64-netinst.iso").exists())

    def test_nothing_new(self):
        self.follow("debian")
        self.publish("debian", "13.3.0", "13")
        app, client = self.app()
        self.post(client, "/update/debian")
        self.wait()
        self.post(client, "/update/debian")
        self.wait()
        self.assertEqual(self.job().state, "up to date")
        self.assertEqual(len(self.fake.calls), 1)

    def test_refused(self):
        _, client = self.app()
        self.assertEqual(self.post(client, "/update/debian").status_code, 404)      # not followed
        self.follow("debian")
        self.assertEqual(client.post("/update/debian").status_code, 403)           # not from our page
        self.assertEqual(self.post(client, "/jobs/99/pause").status_code, 404)

    def test_one_job_per_system(self):
        self.follow("debian")
        self.publish("debian", "13.3.0", "13")
        _, client = self.app()
        self.fake.hold.clear()
        self.post(client, "/update/debian")
        self.post(client, "/update/debian")
        self.assertEqual(len(self.downloads.listing()), 1)
        self.fake.hold.set()
        self.wait()

    def test_source_problem(self):
        self.follow("fedora")
        self.source.releases[("fedora", "stable")] = RuntimeError("the mirror answered 503")
        app, client = self.app()
        self.post(client, "/update/fedora")
        self.wait()
        job = self.job("fedora")
        self.assertEqual(job.state, "failed")
        self.assertIn("the mirror answered 503", job.detail)
        text = client.get("/downloads").text
        self.assertIn("Try again", text)
        self.assertIn("the mirror answered 503", text)

    def test_failed_download_and_try_again(self):
        self.follow("debian")
        self.publish("debian", "13.3.0", "13")
        app, client = self.app()
        self.fake.fail = "SHA256 checksum mismatch"
        self.post(client, "/update/debian")
        self.wait()
        job = self.job()
        self.assertEqual(job.state, "failed")
        self.assertIn("SHA256 checksum mismatch", job.detail)
        self.assertNotIn("version", T.load_manifest(self.folder("debian")).get("13", {}))
        self.fake.fail = None
        self.post(client, f"/jobs/{job.id}/resume")
        self.wait()
        self.assertEqual(self.job().state, "done")
        self.assertEqual(len(self.downloads.listing()), 1)        # the same row, tried again


class UpdateAllTest(DownloadCase):
    def setUp(self):
        super().setUp()
        for eid in ("debian", "fedora", "memtest"):
            self.follow(eid)
        self.publish("debian", "13.3.0", "13")
        self.publish("fedora", "43", "43")
        self.publish("memtest", "8.00", "8")

    def test_asks_first(self):
        app, client = self.app()
        self.post(client, "/update/memtest")          # memtest86+ is up to date
        self.wait()
        self.checked(app)
        page = client.get("/")
        self.assertIn('href="/update-all">Update all (2)', page.text)
        text = client.get("/update-all").text
        self.assertIn("Update all?", text)
        self.assertIn("2 files, 7 KB, from 2 systems", text)
        self.assertIn("debian-13.3.0-amd64-netinst.iso", text)
        self.assertIn("fedora-43-amd64-netinst.iso", text)
        self.assertNotIn("memtest-8.00", text)
        self.assertEqual(len(self.fake.calls), 1)       # asking downloads nothing
        r = self.post(client, "/update-all", referer="http://testserver/update-all")
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/downloads"))
        self.wait()
        self.assertEqual(sorted(self.fake.calls)[:2], ["debian-13.3.0-amd64-netinst.iso", "fedora-43-amd64-netinst.iso"])
        self.assertEqual({j.label for j in self.downloads.listing() if j.eid != "memtest"}, {"Update all"})
        self.assertIn("Nothing to update", client.get("/update-all").text)

    def test_not_checked_yet_counts(self):
        _, client = self.app()
        text = client.get("/update-all").text
        self.assertIn("Not checked yet", text)
        self.assertIn("3 systems", text)


class StopTest(DownloadCase):
    def setUp(self):
        super().setUp()
        self.follow("debian")
        self.publish("debian", "13.3.0", "13")
        self.app_, self.client = self.app()
        self.part = self.folder("debian") / "13" / "debian-13.3.0-amd64-netinst.iso.part"

    def start_held(self):
        self.fake.hold.clear()
        self.post(self.client, "/update/debian")
        self.fake.started.wait(5)
        self.until(lambda: self.job().current is not None)
        return self.job()

    def test_pause_and_resume(self):
        job = self.start_held()
        text = self.client.get("/downloads").text
        self.assertIn("debian-13.3.0-amd64-netinst.iso", text)
        self.assertIn(f'action="/jobs/{job.id}/pause"', text)
        self.post(self.client, f"/jobs/{job.id}/pause")
        self.fake.hold.set()
        self.wait()
        self.assertEqual(job.state, "paused")
        self.assertTrue(self.part.exists())                       # the part is kept
        text = self.client.get("/downloads").text
        self.assertIn("Paused", text)
        self.assertIn(f'action="/jobs/{job.id}/resume"', text)
        self.post(self.client, f"/jobs/{job.id}/resume")
        self.wait()
        self.assertEqual(job.state, "done")
        iso = self.folder("debian") / "13" / "debian-13.3.0-amd64-netinst.iso"
        self.assertEqual(iso.read_bytes(), DATA)                 # carried on, not doubled

    def test_cancel_asks_then_deletes_the_partial_file(self):
        job = self.start_held()
        r = self.client.get(f"/jobs/{job.id}/cancel", headers={"Referer": "http://testserver/downloads"})
        self.assertIn("Nothing has been downloaded yet", r.text)
        self.assertIn("Pause instead", r.text)
        self.post(self.client, f"/jobs/{job.id}/cancel", {"back": "/downloads"})
        self.fake.hold.set()
        self.wait()
        self.assertEqual(job.state, "cancelled")
        self.assertFalse(self.part.exists())
        self.assertFalse(Path(str(self.part) + ".json").exists())

    def test_cancel_a_paused_download(self):
        job = self.start_held()
        self.post(self.client, f"/jobs/{job.id}/pause")
        self.fake.hold.set()
        self.wait()
        self.assertTrue(self.part.exists())
        self.post(self.client, f"/jobs/{job.id}/cancel")
        self.assertEqual(job.state, "cancelled")
        self.assertFalse(self.part.exists())

    def test_pause_all_and_cancel_all(self):
        job = self.start_held()
        self.post(self.client, "/jobs/pause-all")
        self.fake.hold.set()
        self.wait()
        self.assertEqual(job.state, "paused")
        self.assertIn("Cancel every download", self.client.get("/jobs/cancel-all").text)
        r = self.post(self.client, "/jobs/cancel-all", {"back": "/"})
        self.assertEqual(r.headers["location"], "/")
        self.assertEqual(job.state, "cancelled")

    def test_pause_instead_goes_back_to_the_page(self):
        job = self.start_held()
        r = self.post(self.client, f"/jobs/{job.id}/pause", referer=f"http://testserver/jobs/{job.id}/cancel")
        self.assertEqual(r.headers["location"], "/downloads")       # not back to the question
        self.fake.hold.set()
        self.wait()

    def test_catalogue_while_downloading(self):
        self.start_held()
        # the release lines come from a check, which the page starts and doesn't wait for:
        # check first, so the page has them (otherwise a race the check sometimes loses)
        self.app_.state.checker.check_stale()
        self.app_.state.checker.wait()
        text = self.client.get("/?id=debian").text
        self.assertIn("Downloading", text)
        self.assertIn("Updating…", text)
        self.assertIn('<footer class="current" id="footer">', text)
        self.assertIn('max="100"', text)                               # the bar along the bottom
        self.assertIn('data-jobs-count>1<', text)                      # the top bar's count
        self.fake.hold.set()
        self.wait()
        self.assertNotIn("Updating…", self.client.get("/?id=debian").text)


class RemoveTest(DownloadCase):
    def test_remove_a_queued_file(self):
        self.follow("debian", editions=("netinst", "dvd"))
        self.publish("debian", "13.3.0", "13", files=("netinst", "DVD"))
        _, client = self.app()
        self.fake.hold.clear()
        self.post(client, "/update/debian")
        self.fake.started.wait(5)
        job = self.job()
        self.until(lambda: len(job.files) == 2)
        first, second = list(job.files)
        text = client.get("/downloads").text
        self.assertIn("Remove", text)
        self.post(client, f"/jobs/{job.id}/remove", {"name": second})
        self.fake.hold.set()
        self.wait()
        self.assertTrue((self.folder("debian") / "13" / first).exists())
        self.assertFalse((self.folder("debian") / "13" / second).exists())
        self.assertFalse((self.folder("debian") / "13" / (second + ".part")).exists())
        self.assertEqual(job.files[second].state, "removed")
        self.assertEqual(job.state, "done")
        # the line isn't marked as the new version: the Catalogue still offers the removed file
        self.assertNotIn("version", T.load_manifest(self.folder("debian"))["13"])
        self.assertIn("Not downloaded yet", client.get("/?id=debian").text)


class BusyTest(DownloadCase):
    def test_waits_while_the_command_line_has_the_collection(self):
        self.follow("debian")
        self.publish("debian", "13.3.0", "13")
        app, client = self.app()
        self.downloads.retry_after = 0.2
        real, tries = T.COLLECTION_LOCK.hold, []

        def hold(root):
            tries.append(root)
            if len(tries) == 1:
                raise T.FolderBusy()
            return real(root)
        with mock.patch.object(T.COLLECTION_LOCK, "hold", hold):
            self.post(client, "/update/debian")
            self.until(lambda: self.job().state == "waiting")
            self.assertIn("command line is working on the collection", client.get("/downloads").text)
            self.until(lambda: self.job().state == "done")
        self.assertIsNone(self.downloads.busy_since)


class LiveTest(DownloadCase):
    def test_events(self):
        self.follow("debian")
        self.publish("debian", "13.3.0", "13")
        app, client = self.app()
        app.state.live_seconds = 0.2
        app.state.activity.add("hello <b>there</b>", log=False)
        with client.stream("GET", "/events") as r:
            self.assertEqual(r.headers["content-type"].split(";")[0], "text/event-stream")
            body = "".join(r.iter_text())
        events = [block for block in body.split("\n\n") if block.startswith("event:")]
        names = [e.split("\n")[0][7:] for e in events]
        self.assertEqual(names, ["jobs", "activity"])
        activity = json.loads(events[1].split("data: ", 1)[1])
        self.assertIn("hello &lt;b&gt;there&lt;/b&gt;", activity["html"])      # escaped
        self.assertIn('src="/static/js/app.js"', client.get("/").text)

    def test_downloads_page(self):
        _, client = self.app()
        text = client.get("/downloads").text
        self.assertIn("Nothing is downloading.", text)
        self.assertIn("Nothing is queued.", text)
        self.assertIn('id="activity"', text)

    def test_command_line_hint_names_the_user(self):
        _, client = self.app()
        text = client.get("/").text
        self.assertIn("/app/ostracker.py follow debian", text)


class LabelTest(unittest.TestCase):
    def test_check_label(self):
        self.assertEqual(jobs_mod.check_label("ok")[:2], ("SHA256 OK · SIG OK", "ok"))
        self.assertEqual(jobs_mod.check_label("not checked: install sqv"),
                         ("SHA256 OK · SIG NOT CHECKED", "warn", "not checked: install sqv"))
        self.assertEqual(jobs_mod.check_label("none")[0], "SHA256 OK")


if __name__ == "__main__":
    unittest.main()
