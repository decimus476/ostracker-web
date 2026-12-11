# SPDX-License-Identifier: GPL-3.0-or-later
"""The Catalogue: release checks (OS Tracker's plan() with a pretend source), the list of followed
systems, the release lines and files, New since your last visit, Notes. Offline."""

import _env  # noqa: F401  (first: paths and throwaway folders)

import json
import os
import time
import unittest
from datetime import datetime
from unittest import mock

from fastapi.testclient import TestClient

from ostracker import tracker as T
from ostracker_web import catalogue, releases
from ostracker_web.app import create_app
from ostracker_web.settings import Settings

ORIGIN = {"Origin": "http://testserver"}
NOW = datetime(2026, 12, 10, 12, 0).timestamp()


def entry(name, kind="linux", section="distributions", channels=("stable",)):
    return {"name": name, "kind": kind, "section": section, "home": f"https://www.{name.lower()}.org/",
            "eol": {"13": "2030-06-30", "12": "2027-06-10"},
            "keys": {"file": "x.asc", "fingerprints": ["DF9B9C49EAA9298432589D76DA87E80D6294BE9B"]},
            "cpu": {"x86-64": "amd64"},
            "editions": [{"id": "netinst", "name": "Net install", "kind": "netinst", "match": "netinst", "main": True},
                         {"id": "dvd", "name": "Full DVD", "kind": "dvd", "match": "DVD"}],
            "channels": {c: {"source": "fake"} for c in channels}}


ENTRIES = {"debian": entry("Debian", channels=("stable", "rolling")), "fedora": entry("Fedora"),
           "memtest": entry("memtest86+", section="tools"), "freebsd": entry("FreeBSD", kind="bsd")}


class Source:
    """A pretend source: {(id, channel): [Release]}; an Exception value is raised."""

    def __init__(self):
        self.releases, self.calls = {}, []

    def __call__(self, eid, e, channel, spec, want):
        self.calls.append((eid, channel))
        found = self.releases.get((eid, channel), [])
        if isinstance(found, Exception):
            raise found
        return [r for r in found if want.supported(r.line, r.version)]

    def publish(self, eid, version, line, channel="stable", notes="", files=("netinst", "DVD")):
        assets = [T.Asset(f"{eid}-{version}-amd64-{f}.iso", f"https://example.org/{f}", 754_000_000,
                          digest="sha256:" + "ab" * 32, edition="netinst" if f == "netinst" else "dvd",
                          cpu="x86-64", checksums="https://example.org/SHA256SUMS",
                          signature="https://example.org/SHA256SUMS.sign") for f in files]
        r = T.Release(version, f"{eid}-{version}", assets, notes=notes, date="2026-11-14", line=line, channel=channel)
        self.releases.setdefault((eid, channel), []).append(r)
        return r


class Case(unittest.TestCase):
    def setUp(self):
        folder = _env.temp_dir()
        self.settings = Settings(user="admin", password="", auth=False,
                                 data_dir=folder / "data", config_dir=folder / "config")
        self.settings.data_dir.mkdir()
        self.source = Source()
        for p in (mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(folder / "xdg"),
                                               "XDG_CACHE_HOME": str(folder / "cache")}),
                  mock.patch.dict(T.FETCHERS, {"fake": self.source})):
            p.start()
            self.addCleanup(p.stop)
        self.clock = lambda: NOW

    def app(self):
        app = create_app(self.settings, clock=self.clock, entries=ENTRIES)
        self.addCleanup(app.state.checker.pool.shutdown)
        return app, TestClient(app, follow_redirects=False)

    def follow(self, eid, channels=("stable",), editions=("netinst",)):
        s = T.load_settings()
        s["follow"][eid] = {"channels": list(channels), "editions": list(editions), "lines": None}
        T.save_settings(s)

    def on_disk(self, eid, line, version, files, kind="linux", signature="ok", archived=()):
        folder = self.settings.data_dir / kind / eid
        (folder / line).mkdir(parents=True, exist_ok=True)
        recs = {}
        for name, edition in files:
            (folder / line / name).write_bytes(b"iso")
            recs[f"{line}/{name}"] = {"version": version, "key": f"{eid}-{version}", "sha256": "ab" * 32,
                                      "edition": edition, "cpu": "x86-64", "signature": signature, "sig": ""}
        manifest = T.load_manifest(folder)
        manifest[line] = {"channel": "stable", "version": version, "files": recs,
                          "sidecars": {"SHA256SUMS": version, "SHA256SUMS.sign": version}}
        (folder / "manifest.json").write_text(json.dumps(manifest))
        for v in archived:
            (folder / line / "_archive" / v).mkdir(parents=True)
            (folder / line / "_archive" / v / f"{eid}-{v}.iso").write_bytes(b"x" * 1000)

    def checked(self, app):
        app.state.checker.check_all()
        app.state.checker.wait()


class StartTest(Case):
    def test_data_folder_becomes_the_download_folder(self):
        self.app()
        self.assertEqual(T.load_settings()["root"], str(self.settings.data_dir))

    def test_nothing_followed(self):
        _, client = self.app()
        r = client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("You don't follow any systems yet", r.text)
        self.assertIn("follow debian", r.text)
        self.assertEqual(self.source.calls, [])

    def test_kinds_are_the_lists(self):
        _, client = self.app()
        text = client.get("/").text
        self.assertIn('href="/?kind=linux"', text)
        self.assertIn('href="/?kind=bsd"', text)
        self.assertNotIn("kind=windows", text)          # no Windows systems in the list (yet)

    def test_collection_missing(self):
        _, client = self.app()
        self.settings.data_dir.rmdir()
        self.assertIn("The collection folder isn't there", client.get("/").text)


class CheckTest(Case):
    def test_showing_the_page_checks_in_the_background(self):
        self.follow("debian")
        self.source.publish("debian", "13.3.0", "13")
        app, client = self.app()
        client.get("/")
        app.state.checker.wait()
        self.assertEqual(self.source.calls, [("debian", "stable")])
        r = app.state.checker.result("debian")
        line, = r["summary"]["lines"]
        self.assertEqual((line["version"], line["end"]), ("13.3.0", "2030-06-30"))
        self.assertEqual([(f["name"], f["need"]) for f in line["files"]],
                         [("debian-13.3.0-amd64-netinst.iso", True)])     # the followed edition only
        self.assertEqual(line["files"][0]["check"], "checksum + signature")
        # fresh: not checked again; after FRESH seconds it is
        client.get("/")
        app.state.checker.wait()
        self.assertEqual(len(self.source.calls), 1)
        app.state.checker.clock = lambda: NOW + releases.FRESH + 1
        client.get("/")
        app.state.checker.wait()
        self.assertEqual(len(self.source.calls), 2)

    def test_results_survive_a_restart(self):
        self.follow("debian")
        self.source.publish("debian", "13.3.0", "13")
        app, _ = self.app()
        self.checked(app)
        app2, client2 = self.app()
        self.assertIn("13.3.0", client2.get("/?id=debian").text)
        app2.state.checker.wait()
        self.assertEqual(len(self.source.calls), 1)

    def test_other_choices_mean_a_new_check(self):
        self.follow("debian")
        self.source.publish("debian", "13.3.0", "13")
        app, client = self.app()
        self.checked(app)
        self.follow("debian", editions=("netinst", "dvd"))      # e.g. with the command line
        self.assertIsNone(app.state.checker.result("debian", T.load_settings()["follow"]["debian"]))
        client.get("/")
        app.state.checker.wait()
        self.assertEqual(len(self.source.calls), 2)

    def test_problem_and_retry(self):
        self.follow("fedora")
        self.source.releases[("fedora", "stable")] = RuntimeError("the mirror answered 503")
        app, client = self.app()
        self.checked(app)
        text = client.get("/?id=fedora").text
        self.assertIn("PROBLEM", text)
        self.assertIn("Couldn't check: Stable: the mirror answered 503", text)
        self.source.releases[("fedora", "stable")] = []
        self.source.publish("fedora", "43", "43")
        r = client.post("/check/fedora", headers={**ORIGIN, "Referer": "http://testserver/?id=fedora"})
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/?id=fedora"))
        app.state.checker.wait()
        self.assertNotIn("PROBLEM", client.get("/?id=fedora").text)
        self.assertEqual(client.post("/check/nothere", headers=ORIGIN).status_code, 404)

    def test_check_all_and_refreshing(self):
        self.follow("debian")
        self.follow("fedora")
        app, client = self.app()
        r = client.post("/check", headers=ORIGIN)
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/"))
        app.state.checker.wait()
        self.assertEqual(sorted(self.source.calls), [("debian", "stable"), ("fedora", "stable")])
        # while checks run the page reloads its middle part every few seconds
        app.state.checker.running.add("debian")
        text = client.get("/").text
        self.assertIn('hx-trigger="every 3s"', text)
        part = client.get("/?id=debian", headers={"HX-Request": "true"}).text
        self.assertIn('id="catalogue"', part)
        self.assertNotIn("<html", part)
        app.state.checker.running.clear()
        self.assertNotIn("every 3s", client.get("/").text)


class PageTest(Case):
    def setUp(self):
        super().setUp()
        self.follow("debian", channels=("stable", "rolling"))
        self.follow("fedora")
        self.follow("memtest")
        self.follow("freebsd")
        self.source.publish("debian", "13.3.0", "13", notes="**Fixed** things <script>alert(1)</script>")
        self.source.publish("debian", "12.13.0", "12")
        self.source.publish("debian", "20261207", "rolling", channel="rolling")
        self.source.publish("fedora", "43", "43")
        self.source.publish("memtest", "8.00", "8")
        self.source.publish("freebsd", "15.1", "15")
        self.on_disk("debian", "13", "13.2.0", [("debian-13.2.0-amd64-netinst.iso", "netinst")], archived=("13.1.0", "13.0.0"))
        self.on_disk("debian", "12", "12.13.0", [("debian-12.13.0-amd64-netinst.iso", "netinst")])
        self.on_disk("fedora", "43", "43", [("fedora-43-amd64-netinst.iso", "netinst")], signature="not checked: install sqv")
        self.app_, self.client = self.app()
        self.checked(self.app_)

    def test_the_list(self):
        text = self.client.get("/").text
        # Linux by default; sections; Debian first (alphabetical) and chosen
        self.assertIn('<a href="/?kind=linux" aria-current="page">Linux <span class="m count">2</span>', text)
        self.assertIn('<a href="/?kind=tools">Tools <span class="m count">1</span>', text)   # a tab of its own
        self.assertIn("Distributions", text)
        self.assertNotIn("memtest86+", text)
        self.assertIn('href="/?kind=linux&amp;all=distributions"><span>Show all</span><span class="m">2</span>', text)
        self.assertLess(text.index(">Debian<"), text.index(">Fedora<"))
        self.assertIn('<span class="m accent">13.3.0 NEW</span>', text)       # something to download
        self.assertIn('<span class="m muted">43</span>', text)                  # up to date
        self.assertNotIn("FreeBSD", text)                                       # BSD has its own tab
        self.assertIn("Update all (3)", text)                                  # memtest86+: nothing on disk yet
        self.assertIn("FreeBSD", self.client.get("/?kind=bsd").text)
        self.assertIn('aria-current="page">BSD', self.client.get("/?id=freebsd").text)
        tools = self.client.get("/?kind=tools").text
        self.assertIn(">memtest86+<", tools)
        self.assertIn('href="/?kind=tools&amp;all=tools"', tools)
        self.assertIn('aria-current="page">Tools', self.client.get("/?id=memtest").text)

    def test_show_all(self):
        text = self.client.get("/?kind=linux&all=distributions").text
        self.assertIn('class="li all on" href="/?kind=linux&amp;all=distributions" aria-current="true"', text)
        self.assertIn("All 2 you follow in Linux, one after another", text)
        self.assertIn("<h2>Debian</h2>", text)
        self.assertIn("<h2>Fedora</h2>", text)
        self.assertLess(text.index("<h2>Debian</h2>"), text.index("<h2>Fedora</h2>"))
        self.assertNotIn('class="li on"', text)                   # no single system picked
        # the same columns in each table, so they line up: Fedora's 43 has no end date, Debian's do
        self.assertEqual(text.count('<th scope="col" class="c-date">Supported to</th>'), 2)
        self.assertIn('<span class="none" title="None">-</span>', text)  # an empty field shows a dash
        self.assertEqual(text.count('<th scope="col" class="c-date">Released</th>'), 2)
        self.assertNotIn("files · x86-64", text)                  # each system in one line, not its files
        self.assertIn('2 files on disk</span><span>Net install</span><span class="m ok">SHA256 OK · SIG OK</span>', text)
        self.assertIn('<span class="m warn">SHA256 OK · SIG NOT CHECKED</span>', text)       # Fedora's
        self.assertIn('href="/?id=fedora">Show its files', text)
        self.assertIn('class="catalogue picked"', text)           # a phone shows the list part
        self.assertIn("<h2>memtest86+</h2>", self.client.get("/?kind=tools&all=tools").text)
        # a section with nothing followed in it: the first system, as before
        self.assertIn('class="li on" href="/?id=debian"', self.client.get("/?kind=linux&all=appliances").text)

    def test_release_lines(self):
        text = self.client.get("/?id=debian").text
        self.assertIn("debian.org", text)
        self.assertIn("DF9B 9C49 EAA9 2984", text)
        rows = catalogue.detail(self.app_.state.backend, self.app_.state.checker, T.load_settings(), "debian")
        got = [(l.line, l.latest, l.end, l.on_disk, l.archive, l.keep, l.tag.text) for l in rows.lines]
        self.assertEqual(got, [("13", "13.3.0", "2030-06-30", "13.2.0", "2 · 2 KB", "Keep none", "UPDATE"),
                               ("12", "12.13.0", "2027-06-10", "12.13.0", "", "Keep none", "UP TO DATE")])
        self.assertTrue(rows.show_released and rows.show_end)
        self.assertIn("Supported to", text)
        self.assertIn('href="/notes/debian?line=13">Notes', text)          # it has notes
        self.assertEqual([c[0] for c in rows.channels], ["Stable", "Rolling"])
        rolling = catalogue.detail(self.app_.state.backend, self.app_.state.checker, T.load_settings(), "debian",
                                   channel="rolling")
        self.assertEqual([(l.line, l.latest) for l in rolling.lines], [("rolling", "20261207")])

    def test_keep_from_settings_before_0_3_0(self):
        s = T.load_settings()
        s["keep_default"] = None                      # an older settings file: nothing chosen
        T.save_settings(s)
        d = catalogue.detail(self.app_.state.backend, self.app_.state.checker, T.load_settings(), "debian")
        self.assertEqual([(l.line, l.keep, l.keep_tone) for l in d.lines],
                         [("13", "Not set", "warn"), ("12", "", "")])          # only 13 has old versions
        s["keep"]["debian/13"] = None
        T.save_settings(s)
        d = catalogue.detail(self.app_.state.backend, self.app_.state.checker, T.load_settings(), "debian")
        self.assertEqual(d.lines[0].keep, "Keep all")

    def test_a_stopped_download_is_not_an_ended_line(self):
        # a download that stopped leaves the release's checksum file and a record without files
        # (OS Tracker's run()); the line hasn't ended, it has nothing on disk yet
        folder = self.settings.data_dir / "linux" / "debian"
        manifest = T.load_manifest(folder)
        manifest["14"] = {"files": {}, "sidecars": {"SHA256SUMS": "14.0.0"}, "checked": "2026-12-10"}
        (folder / "manifest.json").write_text(json.dumps(manifest))
        on_disk = self.app_.state.backend.on_disk("debian")
        self.assertFalse(on_disk["14"].ended)
        self.assertFalse(on_disk["13"].ended)
        self.assertEqual(catalogue.keep_text(T.load_settings(), "debian", "14", on_disk["14"].ended),
                         ("Keep none", ""))

    def test_keep_count_shown(self):
        s = T.load_settings()
        s["keep"]["debian/13"] = 3
        T.save_settings(s)
        self.assertIn("Keep 3", self.client.get("/?id=debian").text)

    def test_files_and_checks(self):
        d = catalogue.detail(self.app_.state.backend, self.app_.state.checker, T.load_settings(), "debian")
        self.assertEqual(d.files_title, "13.3.0 files · x86-64")
        self.assertEqual([(f.name, f.kind, f.check) for f in d.files],
                         [("debian-13.3.0-amd64-netinst.iso", "Net install", "Not downloaded yet"),
                          ("SHA256SUMS, SHA256SUMS.sign", "Alongside", "Saved")])
        d = catalogue.detail(self.app_.state.backend, self.app_.state.checker, T.load_settings(), "debian", line="12")
        self.assertEqual(d.files[0].check, "SHA256 OK · SIG OK")
        d = catalogue.detail(self.app_.state.backend, self.app_.state.checker, T.load_settings(), "fedora")
        self.assertEqual((d.files[0].check, d.files[0].tone, d.files[0].title),
                         ("SHA256 OK · SIG NOT CHECKED", "warn", "not checked: install sqv"))

    def test_notes(self):
        r = self.client.get("/notes/debian?line=13")
        self.assertEqual(r.status_code, 200)
        self.assertIn("<strong>Fixed</strong>", r.text)
        self.assertNotIn("<script>alert", r.text)                 # the notes' HTML is made harmless
        r = self.client.get("/notes/fedora?line=43")
        self.assertIn("publishes no release notes", r.text)
        # no notes and no release page: no Notes button (most of OS Tracker's sources give neither)
        self.assertNotIn(">Notes<", self.client.get("/?id=fedora").text)
        self.assertEqual(self.client.get("/notes/nothere").status_code, 404)

    def test_phone_views(self):
        self.assertNotIn('class="catalogue picked"', self.client.get("/").text)    # the list
        self.assertIn('class="catalogue picked"', self.client.get("/?id=debian").text)   # one system

    def test_new_since_last_visit(self):
        text = self.client.get("/").text            # the first visit: nothing is "new" yet
        self.assertNotIn("New since your last visit", text)
        self.source.releases[("debian", "stable")] = []
        self.source.publish("debian", "13.4.0", "13")
        self.source.publish("debian", "12.13.0", "12")
        self.checked(self.app_)
        text = self.client.get("/").text
        self.assertIn("New since your last visit", text)
        self.assertIn("Debian 13.4.0", text)
        r = self.client.post("/seen", headers={**ORIGIN, "Referer": "http://testserver/?kind=linux"})
        self.assertEqual(r.headers["location"], "/?kind=linux")
        self.assertNotIn("New since your last visit", self.client.get("/").text)

    def test_redirect_stays_on_this_site(self):
        for ref in ("http://testserver//evil.example/", "http://testserver/\\evil.example"):
            r = self.client.post("/seen", headers={**ORIGIN, "Referer": ref})
            self.assertEqual(r.headers["location"], "/", ref)


class HelpersTest(unittest.TestCase):
    def test_human(self):
        self.assertEqual([catalogue.human(n) for n in (0, 999, 754_000_000, 3_900_000_000)],
                         ["", "999 B", "754 MB", "3.9 GB"])

    def test_when(self):
        now = datetime(2026, 12, 10, 12, 0).timestamp()
        clock = lambda: now      # noqa: E731
        self.assertEqual(catalogue.when(datetime(2026, 12, 10, 4, 0).timestamp(), clock), "04:00 today")
        self.assertEqual(catalogue.when(datetime(2026, 12, 9, 4, 0).timestamp(), clock), "yesterday 04:00")
        self.assertEqual(catalogue.when(datetime(2026, 12, 1, 4, 5).timestamp(), clock), "2026-12-01 04:05")
        self.assertEqual(catalogue.when(0, clock), "")


if __name__ == "__main__":
    unittest.main()
