# SPDX-License-Identifier: GPL-3.0-or-later
"""The Files page (build step 5): the whole collection, Verify all, Trim now, Delete. A real
collection made by OS Tracker's plan() and run() with the fake download of test_downloads
(no network): Debian 13.3.0 current, 13.2.0 in the archive."""

import _env  # noqa: F401  (first: paths and throwaway folders)

import unittest
from types import SimpleNamespace
from unittest import mock

from ostracker import tracker as T
from ostracker_web import filespage
from test_downloads import DownloadCase

NEW, OLD = "debian-13.3.0-amd64-netinst.iso", "debian-13.2.0-amd64-netinst.iso"
OLD_PATH = f"13/_archive/13.2.0/{OLD}"


class FilesCase(DownloadCase):
    def setUp(self):
        super().setUp()
        s = T.load_settings()
        s["keep_default"] = None                     # keep every old version (trim tests lower it)
        T.save_settings(s)
        self.follow("debian")
        self.publish("debian", "13.2.0", "13")
        self.app_, self.client = self.app()
        self.post(self.client, "/update/debian")
        self.wait()
        self.source.releases.clear()
        self.publish("debian", "13.3.0", "13")
        self.post(self.client, "/update/debian")
        self.wait()
        self.line = self.folder("debian") / "13"
        self.assertTrue((self.line / "_archive" / "13.2.0" / OLD).exists())

    def page(self, url="/files"):
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        return r.text

    def keep(self, n):
        s = T.load_settings()
        s["keep_default"] = n
        T.save_settings(s)


class PageTest(FilesCase):
    def test_the_list(self):
        text = self.page()
        self.assertIn("2 files from 1 system", text)
        self.assertIn("/data/linux/debian", text)
        self.assertIn(NEW, text)
        self.assertIn(f'<span class="tag muted">OLDER</span> <span class="m raw">{OLD}</span>', text)
        self.assertNotIn("SHA256SUMS", text)                     # archived with 13.2.0: not a row
        self.assertIn("Not verified", text)
        self.assertIn('href="/files/delete?id=debian&amp;all=1"', text)
        self.assertNotIn("NOT FOLLOWED", text)
        self.assertIn('disabled title="Every release line is within its keep count">Trim now', text)
        self.assertIn('href="/files?id=debian"', self.page("/?id=debian"))     # the Catalogue's Files

    def test_not_followed_stays(self):
        self.post(self.client, "/unfollow/debian")
        self.assertIn("NOT FOLLOWED", self.page())
        self.assertIn(OLD, self.page("/files?show=unfollowed"))

    def test_filter_show_sort(self):
        self.assertNotIn(NEW, self.page("/files?q=13.2"))
        self.assertIn(OLD, self.page("/files?q=13.2"))
        self.assertIn(NEW, self.page("/files?q=debian"))                     # the system's name: all
        self.assertNotIn(OLD, self.page("/files?show=current"))
        self.assertNotIn(NEW, self.page("/files?show=older"))
        self.assertIn("No files match.", self.page("/files?q=nothing-like-it"))
        self.assertIn("No files match.", self.page("/files?id=fedora"))
        text = self.page("/files?sort=age")
        self.assertLess(text.index(OLD), text.index(NEW))
        self.assertEqual(filespage.link({"q": "a b", "show": "all", "sort": "size", "id": ""}, open="x"),
                         "/files?q=a+b&sort=size&open=x")

    def test_long_groups_fold(self):
        with mock.patch.object(filespage, "FOLD", 0):
            self.assertIn("Show 2 more", self.page())
            self.assertIn(NEW, self.page("/files?open=debian"))
            self.assertNotIn("Show 2 more", self.page("/files?open=debian"))

    def test_nothing_downloaded(self):
        self.post(self.client, "/files/delete", {"id": "debian", "all": "1"})
        self.assertIn("Nothing has been downloaded yet", self.page())


class TrimTest(FilesCase):
    def test_trim_now(self):
        self.keep(0)
        text = self.page()
        self.assertIn(f'<span class="tag warn">TRIM</span> <span class="m raw">{OLD}</span>', text)
        self.assertIn('href="/files/trim">Trim now (frees', text)
        ask = self.page("/files/trim")
        self.assertIn("1 old version", ask)
        self.assertIn("13.2.0", ask)
        self.assertTrue((self.line / "_archive" / "13.2.0").exists())        # asking changes nothing
        r = self.post(self.client, "/files/trim", referer="http://testserver/files/trim")
        self.assertEqual(r.status_code, 303)
        self.assertTrue(r.headers["location"].startswith("/files?done=trim&n=1&freed="))
        self.assertFalse((self.line / "_archive" / "13.2.0").exists())
        self.assertTrue((self.line / NEW).exists())
        self.assertIn("Trimmed: removed 1 old version", self.page(r.headers["location"]))
        self.assertIn("Trim now: removed 1 old version", " ".join(l.text for l in self.app_.state.activity.last()))

    def test_nothing_to_trim(self):
        self.assertIn("nothing to remove", self.page("/files/trim"))

    def test_not_while_downloading(self):
        self.keep(0)
        with mock.patch.object(self.downloads, "active", lambda: [SimpleNamespace(eid="fedora", files={})]):
            self.assertIn("Trim waits until it has finished", self.page("/files/trim"))
            r = self.post(self.client, "/files/trim")
        self.assertEqual(r.status_code, 409)
        self.assertTrue((self.line / "_archive" / "13.2.0").exists())

    def test_command_line_busy(self):
        self.keep(0)

        def busy(root):
            raise T.FolderBusy()
        with mock.patch.object(T.COLLECTION_LOCK, "hold", busy):
            r = self.post(self.client, "/files/trim")
        self.assertEqual(r.status_code, 409)
        self.assertIn("command line is working on the collection", r.text)


class DeleteTest(FilesCase):
    def test_delete_one_file(self):
        ask = self.page(f"/files/delete?id=debian&path={OLD_PATH}")
        self.assertIn(OLD, ask)
        self.assertTrue((self.line / "_archive" / "13.2.0" / OLD).exists())   # asking changes nothing
        r = self.post(self.client, "/files/delete", {"id": "debian", "path": OLD_PATH, "back": "/files?q=deb&done=trim"})
        self.assertEqual(r.status_code, 303)
        self.assertTrue(r.headers["location"].startswith("/files?q=deb&done=delete&n=1&freed="))
        self.assertFalse((self.line / "_archive" / "13.2.0").exists())     # its checksum files went too
        self.assertTrue((self.line / NEW).exists())
        self.assertIn("Deleted 1 file", self.page(r.headers["location"]))
        self.assertEqual(self.post(self.client, "/files/delete", {"id": "debian", "path": OLD_PATH}).status_code, 404)

    def test_a_current_file_says_it_comes_back(self):
        self.assertIn("the next update downloads it again", self.page(f"/files/delete?id=debian&path=13/{NEW}"))

    def test_only_listed_files(self):
        for path in ("../../../etc/passwd", "/etc/passwd", "13/manifest.json", "manifest.json", ""):
            self.assertEqual(self.post(self.client, "/files/delete", {"id": "debian", "path": path}).status_code,
                             404, path)
        self.assertEqual(self.client.get("/files/delete?id=nothere&path=x").status_code, 404)
        self.assertTrue((self.folder("debian") / "manifest.json").exists())

    def test_delete_all_and_unfollow(self):
        ask = self.page("/files/delete?id=debian&all=1")
        self.assertIn("All 2 files of Debian", ask)
        self.assertIn("Delete and unfollow", ask)
        self.post(self.client, "/files/delete", {"id": "debian", "all": "1", "unfollow": "1"})
        self.assertFalse((self.line / NEW).exists())
        self.assertFalse((self.line / "_archive").exists())
        self.assertNotIn("debian", T.load_settings()["follow"])
        self.assertIn("deleted 2 files", " ".join(l.text for l in self.app_.state.activity.last()))

    def test_not_while_that_system_downloads(self):
        with mock.patch.object(self.downloads, "active_for", lambda eid: object()):
            self.assertIn("Debian is downloading", self.page(f"/files/delete?id=debian&path={OLD_PATH}"))
            r = self.post(self.client, "/files/delete", {"id": "debian", "path": OLD_PATH})
        self.assertEqual(r.status_code, 409)
        self.assertTrue((self.line / "_archive" / "13.2.0" / OLD).exists())

    def test_needs_origin(self):
        for url in ("/files/delete", "/files/trim", "/files/verify"):
            self.assertEqual(self.client.post(url, data={"id": "debian", "all": "1"}).status_code, 403, url)
        self.assertTrue((self.line / NEW).exists())


class VerifyTest(FilesCase):
    def verify(self):
        self.post(self.client, "/files/verify", referer="http://testserver/files")
        self.app_.state.verifier.wait()

    def test_verify_all(self):
        self.verify()
        text = self.page()
        self.assertIn("Last verify: 2 files OK", text)                     # not the archived SHA256SUMS
        self.assertNotIn("Not verified", text)
        (self.line / NEW).write_bytes(b"something else")
        (self.line / "_archive" / "13.2.0" / OLD).unlink()
        self.verify()
        text = self.page()
        self.assertIn("Last verify: 0 files OK", text)
        self.assertIn(f'FAILED: <span class="m raw">{NEW}</span>', text)
        self.assertIn("Verify all: 0 files OK, 2 failed", " ".join(l.text for l in self.app_.state.activity.last()))
        # kept for the next start
        v = filespage.Verifier(self.app_.state.backend, self.settings.web_dir / "verify.json",
                               self.app_.state.activity)
        self.assertEqual(v.summary()["problems"][0], ("debian", f"13/{NEW}", "FAILED"))

    def test_running(self):
        v = self.app_.state.verifier
        v.progress = (3, "Debian")
        with mock.patch.object(type(v), "running", True):
            text = self.page()
        self.assertIn("Verifying: 3 files checked, now Debian", text)
        self.assertIn("disabled>Verify all", text)


class CompanionTest(unittest.TestCase):
    def test_names(self):
        companions = ["SHA256SUMS", "SHA256SUMS.sign", "SHA512SUMS.gpg", "CHECKSUM", "sha256sums.txt",
                      "b2sums.txt", "Fedora-Workstation-43-1.6-x86_64-CHECKSUM", "archlinux-2026.12.01-x86_64.iso.sig",
                      "alpine-virt-3.23.0-x86_64.iso.sha256", "x.iso.asc", "FreeBSD-15.0-RELEASE-amd64-CHECKSUM.SHA512",
                      "mt86plus_8.00_64.iso.minisig"]
        images = ["debian-13.3.0-amd64-netinst.iso", "Fedora-Workstation-Live-43-1.6.x86_64.iso",
                  "FreeBSD-15.0-RELEASE-amd64-disc1.iso", "archlinux-2026.12.01-x86_64.iso", "mt86plus_8.00_64.iso",
                  "alpine-virt-3.23.0-x86_64.iso", "openSUSE-Tumbleweed-DVD-x86_64-Current.iso", "signal.img.xz"]
        for name in companions:
            self.assertTrue(filespage.COMPANION.search(name), name)
        for name in images:
            self.assertFalse(filespage.COMPANION.search(name), name)


if __name__ == "__main__":
    unittest.main()
