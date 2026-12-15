# CLAUDE.md: notes for working on ostracker-web

ostracker-web is OS Tracker in the browser, for a Docker / Podman container on a home server or
NAS. It downloads operating system images from their official sources, checks their checksums
and signatures, and keeps an archive of old versions. It collects the files; it installs nothing.

**Plan:** `docs/roadmap.md` holds every agreed decision, the approved design and the build steps.
Read it before starting work, and tick items off there as they land.

**OS Tracker** (`decimus476/ostracker`, usually checked out beside this one as `../ostracker`)
is the backend. This project's image is built on its released image and calls its code
(`ostracker.tracker`, imported as `T`) directly; its own CLAUDE.md explains that code. What you
follow is OS Tracker's `settings.json`, shared with the command line. The frame (sign-in,
settings, image, CI) started from **emutracker-web** (`../emutracker-web`); nothing is shared at
run time.

## Layout

| Path | What it is |
|---|---|
| `src/ostracker_web/__init__.py` | `__version__`, the one place the version is set. |
| `src/ostracker_web/__main__.py` | `python3 -m ostracker_web`: checks the settings, starts Uvicorn. |
| `src/ostracker_web/settings.py` | Settings from the environment (`OSTRACKER_WEB_*`, `OSTRACKER_DATA`, `OSTRACKER_CONFIG`) and `write_safely`. |
| `src/ostracker_web/auth.py` | Sign-in: password check, sessions (`/config/web/sessions.json`), the wrong-password lock-out. |
| `src/ostracker_web/app.py` | `create_app()`: the FastAPI app, the checks every request passes (origin, sign-in, security headers), the pages and their routes, the theme switch. |
| `src/ostracker_web/prefs.py` | `WebPrefs`: the web UI's own choices (`/config/web/webui.json`: theme, what was seen for New since your last visit). |
| `src/ostracker_web/backend.py` | `Backend`: OS Tracker's list, its `settings.json` (read fresh each time: the command line may change it; the main folder is always `/data`), what's on disk per release line. |
| `src/ostracker_web/releases.py` | `Checker`: release checks (OS Tracker's `plan()`) in the background, a few at a time, kept in `/config/web/releases.json`; older than 6 hours = checked again. |
| `src/ostracker_web/catalogue.py` | The Catalogue page worked out as plain data (rows, release lines, files, tags, New since your last visit); the templates only show it. |
| `src/ostracker_web/follow.py` | The Follow page: its rows as plain data, and `save()` reading the form back into `settings.json` (`cpu`, `keep_default`, `keep_ended`, `follow`, `keep`; other keys and fields kept; returns what changed, to check again). An older follow record without `editions` stays without it when left at the main edition. Newest (`"newest"` in `lines`, OS Tracker's `T.NEWEST`) is a box of its own (`Row.newest`, `newest_text` from the check's `summary["newest"]`); `_known_lines` leaves it out. |
| `src/ostracker_web/filespage.py` | The Files page: `listing()` (every system folder with files, as plain data: tags OLDER / TRIM / ROLLING, the last verify's result per file), `Verifier` (Verify all in a thread, kept in `/config/web/verify.json`), `trim()` and `delete()` (in the collection lock; the routes refuse them while this server downloads). `COMPANION`: archived checksum lists and signatures, known by name, shown with their version, deleted with its last image. |
| `src/ostracker_web/schedule.py` | `Schedule`: the daily run (webui.json's `schedule`; what happened in `/config/web/schedule.json`, `armed` = when it was last changed), in the container's `TZ`. A run = check everything followed, queue what `catalogue.to_update` finds, trim afterwards if chosen. Adapted from emutracker-web's. |
| `src/ostracker_web/settingspage.py` | The Settings page: `save()` (the save bar: schedule, theme, and the Mirrors mode, OS Tracker's `mirror_mode`), `mirrors()` (that card as plain data, without going online), disk space, the signature programs, kind folders and `change_folder()` (as `ostracker folder --kind`), `Token` (OS Tracker's github_token.txt or `OSTRACKER_GITHUB_TOKEN`; GitHub's answer checked in the background). |
| `src/ostracker_web/mirrorpage.py` | The Mirrors pop-up (`/mirrors/<id>`, Follow and Catalogue) as plain data: `Speeds` (every mirror timed in a background thread, OS Tracker's `measure_speeds`), `context()`, `pick()` (OS Tracker's `mirror`); `official()` for a NOT VERIFIED system's download address (`/official/<id>`). Pop-ups are a `<dialog>` in `_page.html` that app.js fills with `?part=1`; each is also a page without JavaScript. |
| `src/ostracker_web/notes.py` | Release notes as safe HTML (copied from emutracker-web). |
| `src/ostracker_web/jobs.py` | `Downloads`: the download queue. A job = one system's `plan()` + `run()` (OS Tracker's, as `ostracker update <id>`); pause / cancel / remove work through the progress object `run()` reports to. Started from emutracker-web's jobs.py. |
| `src/ostracker_web/downloadview.py` | The Downloads page and the Catalogue's bottom line as plain data (rows, progress text, the count). |
| `src/ostracker_web/activity.py` | The activity log (in memory; the web UI's own lines also go to `ostracker.log`) and `Tee` (OS Tracker's printed lines into it). From emutracker-web. |
| `src/ostracker_web/templates/` | Jinja templates: `base.html`, `_page.html` (top bar, phone tab bar), `_themes.html`, one per page. |
| `src/ostracker_web/static/` | `css/app.css` (both themes as CSS variables), `js/app.js` (live updates from `/events`; no inline scripts or styles: the Content-Security-Policy forbids them, so progress bars are `<progress>`), `js/htmx.min.js` (pinned), `fonts/` (IBM Plex, JetBrains Mono; OFL). |
| `docker/` | `Dockerfile` (`FROM ghcr.io/decimus476/ostracker:<version>`), `entrypoint.sh` (PUID / PGID), `compose.yaml`. |
| `tests/` | `_env.py` (imported first by every test: paths, throwaway folders), one file per area. |
| `flake.nix` | `nix develop`: a shell for running it and the tests from source (NixOS). |
| `scripts/changelog.py` | Release notes from `CHANGELOG.md` (the workflow uses it). |
| `.github/workflows/build.yml` | Tests, then the image built and smoke-tested; `:dev` from main; a `v*` tag publishes the image and the GitHub release. |

## Running and testing

- Tests (standard `unittest`, offline, a second or two). They need FastAPI and friends; here
  that's done with uv:
  `uv run -q --python 3.12 --with-requirements requirements.txt --with-requirements requirements-dev.txt python -m unittest discover -s tests`
  They import OS Tracker's backend from `../ostracker/src` (or `OSTRACKER_CORE_SRC`).
- On NixOS (the maintainer's machine) use the flake instead of uv: `nix develop` gives Python
  with the web app's packages from nixpkgs and sets `PYTHONPATH` to `src` and
  `../ostracker/src`. Tests: `nix develop -c python3 -m unittest discover -s tests`.
  (Nix only sees files git knows about: a new file must be `git add`ed first.)
- Run it by hand: the same `uv run ...` with
  `OSTRACKER_WEB_PASSWORD=test OSTRACKER_DATA=/tmp/x/data OSTRACKER_CONFIG=/tmp/x/config PYTHONPATH=src:../ostracker/src python -m ostracker_web`
  (on NixOS: `nix develop -c env OSTRACKER_WEB_PASSWORD=test OSTRACKER_DATA=/tmp/x/data OSTRACKER_CONFIG=/tmp/x/config python3 -m ostracker_web`),
  then open http://localhost:8356. Use throwaway folders. OS Tracker's command line works on
  the same settings with `XDG_CONFIG_HOME=/tmp/x/config python3 ../ostracker/ostracker.py ...`.
- The image: `docker build -f docker/Dockerfile -t ostracker-web .` (CI builds and tries it).
- CI lint: `actionlint .github/workflows/build.yml`.

## Conventions

- Text in the page and the docs: plain, friendly **American** English (as OS Tracker: "color",
  "license", "gray"). No em dashes or spaced en dashes.
- Nothing is loaded from other websites; every color in `app.css` is a theme variable.
- The Terminal theme lowercases everything; wrap file names, fingerprints and setting names in
  `class="raw"` so they keep their case.
- Files are saved with `write_safely`; work that changes the collection runs inside
  `T.COLLECTION_LOCK.hold(root)`.
- Source files carry `SPDX-License-Identifier: GPL-3.0-or-later`.

## Working with the maintainer

- **Ask before committing or pushing.** Make the change, test it, report, then ask.
- Commit messages: a short summary line, a blank line, then bullet points of what changed and
  why. Commits use the maintainer's GitHub noreply address:
  `git config user.name decimus476 && git config user.email "181378099+decimus476@users.noreply.github.com"`
- Release notes: a line under "## Unreleased" in `CHANGELOG.md` for each change users would notice.
- Releases: set `__version__` in `src/ostracker_web/__init__.py`, run `python3 scripts/changelog.py
  release X.Y.Z` ("## Unreleased" becomes the version), commit "Version X.Y.Z", tag `vX.Y.Z`. The
  workflow checks the tag against `__version__` and the CHANGELOG, then publishes `:X.Y.Z`,
  `:latest` and the GitHub release. The maintainer pushes the tag unless they ask otherwise.
- Screenshots: `docs/screenshots` (README) and, the same files, `screenshots/ostracker-web` in
  decimus476/unraid-templates (`../unraid-templates`, the template `templates/ostracker-web.xml`).
- Logo: `assets/logo.png` (README) and `assets/icon.png` (Unraid template), the same files as in
  `../ostracker/assets`. The page itself shows no logo.
- Explain things plainly; the maintainer isn't a Python specialist. Test before reporting, say
  what was and wasn't tested, and give exact commands to run.
