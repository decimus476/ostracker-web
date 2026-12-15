# SPDX-License-Identifier: GPL-3.0-or-later
"""The Follow page (build step 4): what it shows, and what Save writes to OS Tracker's
settings.json (shared with the command line). Unfollow from the Catalogue. Offline."""

import _env  # noqa: F401  (first: paths and throwaway folders)

import unittest

from ostracker import tracker as T
from test_catalogue import ORIGIN, Case


def form(**extra):
    """A Follow form as the page sends it when nothing was changed: Debian (stable) followed."""
    data = {"kind": "linux", "cpu": ["x86-64"], "keep_default": "0", "keep_ended": "on",
            "follow": ["debian"], "ch:debian": ["stable"], "ed:debian": ["netinst"],
            "ch:fedora": ["stable"], "ch:memtest": ["stable"], "ch:freebsd": ["stable"]}
    data.update(extra)
    return data


class FollowTest(Case):
    def setUp(self):
        super().setUp()
        self.follow("debian")
        self.source.publish("debian", "13.3.0", "13")
        self.source.publish("debian", "12.13.0", "12")
        self.app_, self.client = self.app()
        self.checked(self.app_)

    def save(self, **extra):
        return self.client.post("/follow", data=form(**extra), headers=ORIGIN)

    def test_the_page(self):
        text = self.client.get("/follow").text
        self.assertIn("Following 1 of 4 systems", text)
        self.assertIn('data-follow-tab="linux" aria-current="true">Linux <span class="m count">1 / 2</span>', text)
        self.assertIn('data-follow-tab="bsd">BSD <span class="m count">0 / 1</span>', text)
        self.assertIn('data-follow-tab="tools">Tools <span class="m count">0 / 1</span>', text)
        self.assertIn('name="follow" value="debian" aria-label="Follow Debian" checked', text)
        self.assertIn('name="follow" value="fedora" aria-label="Follow Fedora">', text)     # not followed
        # a column for each channel the tab's systems have; "none" where one hasn't it
        self.assertIn('<th scope="col">Stable</th><th scope="col">Rolling</th><th scope="col">Editions</th>'
                      '<th scope="col">Releases</th><th scope="col">Mirrors</th><th scope="col">Keep</th>', text)
        self.assertIn('name="ch:debian" value="rolling" aria-label="Rolling channel of Debian">', text)
        self.assertIn('checked disabled aria-label="Stable: the only channel of Fedora"', text)
        self.assertIn('<input type="hidden" name="ch:fedora" value="stable">', text)
        self.assertIn('<span class="chip">Net install</span> <span class="edit">+1</span>', text)
        self.assertIn('<th scope="col">Releases</th>', text)
        self.assertIn('<input type="hidden" name="lines:debian" value="some">', text)    # tick boxes
        self.assertNotIn("Pick lines", text)
        self.assertIn("Keep releases past end of life", text)
        self.assertNotIn('name="keep_default"', text)                 # no default: each system's own
        self.assertIn('name="keeprow:fedora"', text)                  # not followed: a count too
        self.assertIn('name="line:debian" value="13" checked', text)
        self.assertIn('name="keeprow:debian"', text)
        self.assertIn('name="keep:debian/13"', text)
        self.assertIn("NEW 13.3.0", text)
        self.assertIn('<option value="0" selected>None (newest only)</option>', text)    # a new setup
        self.assertIn('name="keep_ended" checked', text)
        self.assertIn('data-follow-panel="linux" hidden', self.client.get("/follow?kind=bsd").text)
        tools = self.client.get("/follow?kind=tools").text
        self.assertIn('data-follow-tab="tools" aria-current="true"', tools)
        self.assertIn('value="memtest"', tools)

    def test_lines_looked_up_before_following(self):
        # Fedora isn't followed, so it hasn't been checked: its lines aren't known yet, and with
        # end-of-life dates following it means every supported line (not just the newest)
        self.source.publish("fedora", "13.1", "13")
        self.source.publish("fedora", "12.4", "12")
        text = self.client.get("/follow").text
        self.assertIn('data-lines-look="/follow/lines/fedora">Show releases</button>', text)
        cell = self.client.get("/follow/lines/fedora").text
        self.assertTrue(cell.strip().startswith('<td data-label="Releases">'))
        self.assertIn('<input type="hidden" name="lines:fedora" value="some">', cell)
        # offered, none ticked: you tick the ones you want
        self.assertIn('name="line:fedora" value="13">', cell)
        self.assertIn('name="line:fedora" value="12">', cell)
        self.assertNotIn("fedora", T.load_settings()["follow"])        # looking doesn't follow it
        self.assertNotIn("data-newest-clears", cell)                    # not followed: nothing to clear
        self.assertIn('name="line:fedora" value="newest">', cell)       # Newest offered, not ticked
        self.assertIn('name="line:fedora" value="12"', self.client.get("/follow").text)   # kept
        self.assertEqual(self.client.get("/follow/lines/nope").status_code, 404)
        r = self.save(follow=["debian", "fedora"], **{"lines:fedora": "some"})
        self.assertEqual(r.status_code, 400)                          # none ticked: asks for one
        self.assertIn("Tick at least one release of Fedora", r.text)
        self.save(follow=["debian", "fedora"], **{"lines:fedora": "some", "line:fedora": ["13"]})
        self.assertEqual(T.load_settings()["follow"]["fedora"]["lines"], ["13"])

    def test_a_row_keep_is_the_systems(self):
        s = T.load_settings()
        s["keep"]["debian/13"] = 5                                    # a line's own, from before
        T.save_settings(s)
        self.save(**{"keeprow:debian": "2", "keep:debian/13": "5", "keep:debian/12": "0"})
        self.assertEqual(T.load_settings()["keep"], {"debian": 2})   # new releases get it too
        text = self.client.get("/follow").text
        self.assertIn('<option value="2" selected>2 old versions</option>', text)
        self.save(**{"keeprow:debian": "mixed", "keep:debian/13": "1", "keep:debian/12": "all"})
        self.assertEqual(T.load_settings()["keep"], {"debian": 2, "debian/13": 1, "debian/12": None})
        self.assertIn('<option value="mixed" selected>Per release</option>', self.client.get("/follow").text)
        self.save(**{"keeprow:debian": "0", "keep:debian/13": "1", "keep:debian/12": "all"})
        self.assertEqual(T.load_settings()["keep"], {"debian": 0})

    def test_only_ticked_releases(self):
        # tick boxes follow exactly what's ticked; the others are still offered after a check
        self.save(**{"lines:debian": "some", "line:debian": ["13"]})
        self.assertEqual(T.load_settings()["follow"]["debian"]["lines"], ["13"])
        self.app_.state.checker.wait()
        text = self.client.get("/follow").text
        self.assertIn('name="line:debian" value="13" checked', text)
        self.assertIn('name="line:debian" value="12">', text)         # offered, not ticked
        r = self.save(**{"lines:debian": "some", "line:debian": [], "ch:debian": ["stable"]})
        self.assertEqual(r.status_code, 400)
        self.assertIn("Tick at least one release of Debian", r.text)

    # Newest: the newest ready release, moving on by itself (OS Tracker 0.5.0, issue #1)

    def debian_row(self):
        from ostracker_web import follow as F
        return F.row(self.app_.state.backend, self.app_.state.checker, "debian")

    def test_newest_box(self):
        text = self.client.get("/follow").text
        box = text.index('name="line:debian" value="newest"')
        self.assertLess(box, text.index('name="line:debian" value="13"'))
        self.assertNotIn('name="line:debian" value="newest" checked', text)
        self.save(**{"lines:debian": "some", "line:debian": ["newest"]})
        self.assertEqual(T.load_settings()["follow"]["debian"]["lines"], ["newest"])
        self.app_.state.checker.wait()
        text = self.client.get("/follow").text
        self.assertIn('name="line:debian" value="newest" checked', text)
        self.assertIn("following 13", text)
        self.assertIn('name="line:debian" value="12">', text)          # offered, not ticked
        self.assertNotIn('name="keep:debian/newest"', text)

    def test_newest_waits_on_the_page(self):
        self.follow("debian", editions=("netinst", "dvd"))
        s = T.load_settings()
        s["follow"]["debian"]["lines"] = ["newest"]
        T.save_settings(s)
        self.source.releases[("debian", "stable")] = [
            r for r in self.source.releases[("debian", "stable")] if r.line == "12"]
        self.source.publish("debian", "13.3.0", "13", files=("netinst",))
        self.on_disk("debian", "12", "12.13.0", [("debian-12.13.0-amd64-netinst.iso", "netinst"),
                                                 ("debian-12.13.0-amd64-DVD.iso", "dvd")])
        self.checked(self.app_)
        self.assertEqual(self.debian_row().newest_text, "following 12, 13 waiting for dvd (x86-64)")

    def test_newest_and_releases(self):
        self.save(**{"lines:debian": "some", "line:debian": ["newest", "12"]})
        self.assertEqual(T.load_settings()["follow"]["debian"]["lines"], ["newest", "12"])
        self.app_.state.checker.wait()
        text = self.client.get("/follow").text
        self.assertIn('name="line:debian" value="newest" checked', text)
        self.assertIn('name="line:debian" value="12" checked', text)
        self.assertIn('name="line:debian" value="13">', text)
        self.assertNotIn('<span class="m">newest</span>', text)       # not a release box of its own

    def test_newest_saved_elsewhere(self):
        # with the command line, and not checked since: the box is ticked all the same
        s = T.load_settings()
        s["follow"]["debian"]["lines"] = ["newest"]
        T.save_settings(s)
        text = self.client.get("/follow").text
        self.assertIn('name="line:debian" value="newest" checked', text)
        self.assertEqual(text.count('name="line:debian" value="newest"'), 1)
        self.assertIn('data-newest-box', text)
        self.assertNotIn('<span class="m">newest</span>', text)
        self.assertNotIn('name="keep:debian/newest"', text)

    def test_row_text_with_newest(self):
        self.save(**{"lines:debian": "some", "line:debian": ["newest", "12"]})
        self.app_.state.checker.wait()
        row = self.debian_row()
        self.assertTrue(row.newest)
        self.assertEqual(row.lines_text, "Newest (13), 12")
        self.assertEqual([l.line for l in row.numbered], ["13", "12"])

    def test_all_ticked_row_is_marked(self):
        text = self.client.get("/follow").text
        self.assertIn('data-newest-clears', text)                     # Debian follows every release
        self.assertTrue(self.debian_row().all_ticked)
        self.save(**{"lines:debian": "some", "line:debian": ["13"]})
        self.app_.state.checker.wait()
        self.assertNotIn('data-newest-clears', self.client.get("/follow").text)

    def test_save(self):
        r = self.save(**{"follow": ["debian", "fedora"], "ed:fedora": ["netinst", "dvd"],
                         "ch:debian": ["stable", "rolling"], "lines:debian": "some", "line:debian": ["13"],
                         "keep:debian/13": "3", "keep:debian/12": "all", "cpu": ["x86-64", "arm64"],
                         "keep_default": "all"})
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/follow?kind=linux&saved=1"))
        s = T.load_settings()
        self.assertEqual(s["follow"]["debian"], {"channels": ["stable", "rolling"], "editions": ["netinst"],
                                                 "lines": ["13"]})
        self.assertEqual(s["follow"]["fedora"], {"channels": ["stable"], "editions": ["netinst", "dvd"],
                                                 "lines": None})
        self.assertEqual(s["keep"], {"debian/13": 3, "debian/12": None})
        self.assertEqual((s["cpu"], s["keep_default"], s["keep_ended"]), (["x86-64", "arm64"], None, True))
        self.assertIn("Saved.", self.client.get("/follow?saved=1").text)
        self.app_.state.checker.wait()                       # what changed is checked again
        self.assertIn(("fedora", "stable"), self.source.calls)

    def test_unticked_is_unfollowed_and_keep_counts_stay(self):
        s = T.load_settings()
        s["keep"]["debian/13"] = 2
        T.save_settings(s)
        self.save(follow=[], **{"keep:debian/13": "2"})
        s = T.load_settings()
        self.assertEqual(s["follow"], {})
        self.assertEqual(s["keep"], {"debian/13": 2})

    def test_defaults_when_nothing_ticked(self):
        self.save(follow=["debian", "fedora"], **{"ch:fedora": [], "ed:fedora": ["nonsense"]})
        self.assertEqual(T.load_settings()["follow"]["fedora"],
                         {"channels": ["stable"], "editions": ["netinst"], "lines": None})

    def test_default_editions_stay_unwritten(self):
        s = T.load_settings()
        del s["follow"]["debian"]["editions"]                # a record from before editions
        T.save_settings(s)
        self.assertEqual(self.save().status_code, 303)
        self.assertNotIn("editions", T.load_settings()["follow"]["debian"])

    def test_no_tick_boxes_without_end_of_life_dates(self):
        # without dates a release line can be just the version: ticking it would stop there
        entries = dict(self.app_.state.backend.entries)
        entries["debian"] = {k: v for k, v in entries["debian"].items() if k != "eol"}
        self.app_.state.backend.entries = entries
        text = self.client.get("/follow").text
        self.assertNotIn('name="line:debian"', text)
        self.assertNotIn('name="lines:debian"', text)
        self.save()
        self.assertIsNone(T.load_settings()["follow"]["debian"]["lines"])

    def test_keep_of_a_system_not_followed(self):
        # written only when its menu changed (it shows what it keeps now)
        self.save(**{"keeprow:fedora": "0", "keep:nothere/1": "3", "keeprow:nothere": "3"})
        self.assertEqual(T.load_settings()["keep"], {})
        self.save(**{"keeprow:fedora": "3"})
        self.assertEqual(T.load_settings()["keep"], {"fedora": 3})

    def test_keep_ended_off(self):
        self.save(keep_ended="")
        self.assertIs(T.load_settings()["keep_ended"], False)

    def test_a_cpu_type_is_needed(self):
        r = self.save(cpu=[])
        self.assertEqual(r.status_code, 400)
        self.assertIn("Choose at least one CPU type", r.text)
        self.assertEqual(T.load_settings()["cpu"], ["x86-64"])

    def test_other_settings_are_kept(self):
        s = T.load_settings()
        s["frequency"]["debian"] = "weekly"
        s["follow"]["debian"]["extra"] = "kept"            # something a newer version wrote
        T.save_settings(s)
        self.save()
        s = T.load_settings()
        self.assertEqual(s["frequency"], {"debian": "weekly"})
        self.assertEqual(s["follow"]["debian"]["extra"], "kept")
        self.assertEqual(s["root"], str(self.settings.data_dir))

    def test_needs_origin(self):
        self.assertEqual(self.client.post("/follow", data=form()).status_code, 403)
        self.assertEqual(self.client.post("/unfollow/debian").status_code, 403)

    def test_unfollow_from_the_catalogue(self):
        self.assertIn('action="/unfollow/debian"', self.client.get("/?id=debian").text)
        r = self.client.post("/unfollow/debian", headers=ORIGIN)
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/?kind=linux"))
        self.assertEqual(T.load_settings()["follow"], {})
        self.assertEqual(self.client.post("/unfollow/debian", headers=ORIGIN).status_code, 404)
        self.assertIn("Choose what to follow", self.client.get("/").text)      # the welcome


class LabelTest(unittest.TestCase):
    def test_keep_labels(self):
        from ostracker_web.follow import keep_label
        self.assertEqual([keep_label(x) for x in (None, "all", 0, "0", 3)],
                         ["Every old version", "Every old version", "None (newest only)",
                          "None (newest only)", "3 old versions"])


if __name__ == "__main__":
    unittest.main()
