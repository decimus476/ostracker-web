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
| `src/ostracker_web/app.py` | `create_app()`: the FastAPI app, the checks every request passes (origin, sign-in, security headers), the pages, the theme switch, `WebPrefs` (`/config/web/webui.json`). |
| `src/ostracker_web/templates/` | Jinja templates: `base.html`, `_page.html` (top bar, phone tab bar), `_themes.html`, one per page. |
| `src/ostracker_web/static/` | `css/app.css` (both themes as CSS variables), `js/htmx.min.js` (pinned), `fonts/` (IBM Plex, JetBrains Mono; OFL). |
| `docker/` | `Dockerfile` (`FROM ghcr.io/decimus476/ostracker:<version>`), `entrypoint.sh` (PUID / PGID), `compose.yaml`. |
| `tests/` | `_env.py` (imported first by every test: paths, throwaway folders), one file per area. |
| `scripts/changelog.py` | Release notes from `CHANGELOG.md` (the workflow uses it). |
| `.github/workflows/build.yml` | Tests, then the image built and smoke-tested; `:dev` from main; a `v*` tag publishes the image and the GitHub release. |

## Running and testing

- Tests (standard `unittest`, offline, a second or two). They need FastAPI and friends; here
  that's done with uv:
  `uv run -q --python 3.12 --with-requirements requirements.txt --with-requirements requirements-dev.txt python -m unittest discover -s tests`
  Later steps import OS Tracker's backend from `../ostracker/src` (or `OSTRACKER_CORE_SRC`).
- Run it by hand: the same `uv run ...` with
  `OSTRACKER_WEB_PASSWORD=test OSTRACKER_DATA=/tmp/x/data OSTRACKER_CONFIG=/tmp/x/config PYTHONPATH=src:../ostracker/src python -m ostracker_web`,
  then open http://localhost:8356. Use throwaway folders.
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
- Explain things plainly; the maintainer isn't a Python specialist. Test before reporting, say
  what was and wasn't tested, and give exact commands to run.
