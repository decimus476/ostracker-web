# OS Tracker web roadmap

The plan agreed on December 10, 2026. Tick items off as they land, and keep this file up to date
when a decision changes. Every session working on ostracker-web should read it (CLAUDE.md links
here).

## What it is

OS Tracker in the browser, for a Docker / Podman container on a home server or NAS (Unraid
first). It downloads operating system images from their official sources, checks their checksums
and signatures, and keeps an archive of old versions, like OS Tracker's command line. It
collects the files; it installs nothing.

- **Its own project:** this repository, its own version numbers (from 0.1.0), issues and
  releases. License GPL-3.0-or-later, like OS Tracker. It is OS Tracker's 0.5.0 milestone (OS
  Tracker's roadmap: "Web app"; 0.4.0 until OS Tracker 0.4.0 brought settings it needed).
- **Built on OS Tracker's image:** `FROM ghcr.io/decimus476/ostracker:<version>`, pinned. The
  backend (the fetchers, `process.plan` / `run`, the checksum and signature checks, `verify`,
  `trim`, `delete`, the list of systems) comes from that image and is used as it is. Dependabot
  opens a pull request when a new OS Tracker image is released; CI tests it before it's merged.
- **Image:** `ghcr.io/decimus476/ostracker-web`, x86-64 and ARM64. The command line stays inside
  it (`docker exec ... python3 /app/ostracker.py ...`).
- **Started from emutracker-web's frame** (sign-in, the checks every request passes, the
  settings, the image, CI); its download queue and schedule are the models for steps 3 and 6.
  Nothing is shared at run time: the copies are adapted here.
- **Scope:** OS Tracker's: an archival tool only.

## Who it's for

One owner on their home network. Several browser tabs at once are fine; there are no separate
accounts. Reaching it from outside the home is left to the owner's VPN or reverse proxy.

## Decisions

- **Server:** Python 3.12 (the image's), FastAPI + Uvicorn, Jinja2 templates, the same pinned
  packages as emutracker-web.
- **Page:** plain HTML and CSS with **htmx** (bundled in `static/js`, pinned; no CDN, no build
  step, no Node). Live progress with Server-Sent Events. Nothing is loaded from other websites:
  the fonts are served by the container (IBM Plex Sans and Mono, JetBrains Mono; OFL, Latin
  letters, in `static/fonts`).
- **Port:** 8356 by default (`OSTRACKER_WEB_PORT`). Plain HTTP inside the container; HTTPS
  through a reverse proxy at its own address (a port or a subdomain). No sub-path for now.
- **Sign-in:** as emutracker-web: user name and password from the container settings
  (`OSTRACKER_WEB_USER`, default `admin`, and `OSTRACKER_WEB_PASSWORD`, required unless
  `OSTRACKER_WEB_AUTH=off`). "Remember me" for 30 days; sessions kept on the server; cookies
  HttpOnly, SameSite=Lax, Secure over HTTPS. After 5 wrong tries from one address it waits 1
  minute, then 15. `OSTRACKER_WEB_TRUSTED_PROXIES` names a reverse proxy whose X-Forwarded-For is
  believed. The password is changed in the container's settings (no page for it).
- **Settings, shared with the command line:** what you follow (systems, channels, editions,
  lines), CPU types, keep counts, folders and rolling-build frequency are OS Tracker's own
  `settings.json` (`/config/ostracker/settings.json`), the file the command line in the same
  container reads and writes (OS Tracker's settings module was written for this). The web UI's
  own choices (theme, schedule) are in `/config/web/webui.json`, its sessions in
  `/config/web/sessions.json`.
- **The collection:** `/data` (`linux/`, `bsd/`...), `/config` for settings, the GitHub token
  file and the cache. Files are written as `PUID` / `PGID`. Work that changes the collection
  runs inside OS Tracker's `COLLECTION_LOCK`, so the web UI, a scheduled command-line container
  and `docker exec` never work on it at once.
- **Schedule:** built in (no cron). Daily at a set time in the container's `TZ`; a run does
  what Update all does. Trim after each run: a setting.
- **Tests:** standard `unittest` with FastAPI's test client, offline, a few seconds. Downloads
  are faked (a local web server, as OS Tracker's own tests do).

## Design

Approved on December 10, 2026: the design canvas https://claude.ai/artifact/K48h1bFrwkbfLVRiyMYSnU
(Catalogue, Follow, Files, Downloads, Settings, Sign in, and three phone screens), built on OS
Tracker's chosen "Catalogue" design (its roadmap: "App design").

- **Two themes**, switched in the top bar on every page and in Settings > Appearance, saved for
  every browser:
  - **Catalogue dark** (the default): dark gray, IBM Plex Sans with IBM Plex Mono for versions,
    file names and checksums, a soft blue accent, thin ruled tables, small outlined status tags.
  - **Terminal:** JetBrains Mono throughout, green accent, all text lowercase except file
    names, checksum file names, key fingerprints and setting names, which keep their real case.
  - No light theme, no "match my device" (decided when approving the mock-ups).
- **Top bar:** OS Tracker, the pages Catalogue / Follow / Files / Downloads (with how many are
  going) / Settings, the theme switch, "Signed in as" and Sign out. On phones the pages move to
  a tab bar at the bottom.
- **Catalogue:** tabs with counts: each kind's distributions (Linux, BSD, later Windows, macOS,
  Mobile), then **Tools** and **Appliances** of every kind (tabs of their own since December 11,
  2026; their folders are still by kind, see OS Tracker's roadmap), "Checked ... /
  next run ...", **Check all**, **Update all (n)**; a "New since your last visit" strip (new
  releases, lines that reached their end of life; **Mark as seen**). The followed systems on
  the left, in sections, each starting with **Show all** (every system of the section one after
  another, with space between them: name, buttons, release lines and a line about its files),
  then each system's version or NEW; the chosen system on the right: its source and signing key, a Stable / Rolling
  switch, **Files**, **Notes**, **Unfollow**, **Update**; its release lines (line, latest,
  released, on disk, archive, keep, status) and the latest files with their checks. The current
  download along the bottom. On phones the list and the system are separate screens, and tables
  become stacked rows.
- **Follow** (the "Ledger" layout since December 11, 2026): a **Defaults** strip (CPU types,
  keep releases past their end of life; no default keep count since December 11: each system
  has its own, OS Tracker's per-system count), the tabs with "followed / all", a
  filter and Show (everything / followed / not followed), then one table per tab with a column
  for each choice: follow tick, system (with NEW / PROBLEM tags), a tick column per channel the
  tab's systems have ("none" where a system hasn't it), editions as chips (a click lists them
  all), Releases as tick boxes (only the ticked ones are followed; a new release is a new box,
  never followed by itself; a system not checked yet looks them up when Follow is ticked), a
  Keep menu (the system's count, which its new releases get too, or Per release) and size each run. Rows with unsaved changes are marked and
  named in the save bar (Undo / Save). CPU types stay under Defaults: OS Tracker has no
  per-system CPU types; that would be an OS Tracker feature first. **Newest** (December 11,
  2026, issue #1, OS Tracker 0.5.0): a box before the releases; ticking it on a row that
  followed every release unticks the others once.
- **Files** is **a page of its own** (decided when approving the mock-ups): every file in the
  collection in one list, grouped by system (folder, count, size, **Delete all**), each file
  with version, size, date downloaded, check and **Delete**; tags for older versions, rolling
  builds and what the next trim removes; systems no longer followed stay, marked so. **Verify
  all**, **Trim now** (with what it frees), the last verify's result; filter, All / Current /
  Older / Not followed, sort by system, size or age. Long groups fold behind "Show N more".
- **Downloads:** the queue with progress, Pause / Resume / Cancel per file and for all, and the
  activity log (also kept in `ostracker.log` in the collection).
- **Settings:** cards of equal height in each row: Schedule (time, trim after each run, Run
  now), Disk space (current / older / free, Trim now), Signature checks
  (which checkers the image has), Folders (each kind's folder), GitHub token, Appearance,
  Account (who is signed in; the password is the container's), About (versions, release notes).
- **Sign in:** a small card: user name, password, Remember me; a line saying where the user
  name and password are set. No theme switch there (it would let anyone change a setting).
- Not wanted: Emu Tracker's look; glassy, gradient-heavy interfaces; logos.

## Later (not in 0.1.0)

Notifications (Apprise / ntfy), a base-path setting, more than one user, sign-in through an
identity provider. A light theme if someone asks for it.

## Next: 0.3.0 (with OS Tracker 0.6.0; the image moves to `ostracker:0.6.0` once it's out)

- [x] **Release tick boxes start unticked** (asked for on December 11, 2026; done December
      15): a system not followed yet has none ticked, Newest included (and ticking Newest there
      unticks nothing); saving it with none ticked asks for one.
      OS Tracker's `follow` without `--line` asks too (its 0.6.0).
- [x] **Mirrors** (December 15, 2026, OS Tracker 0.6.0, its issue #3): Settings has the mode
      (Official, the default; Region with its continent; GeoIP; Time zone; Manual: `mirror_mode`,
      `mirror_region`) and the minimum download speed (`mirror_min_speed`, with your recent
      speed and advice); the Follow page's Mirrors pop-up (`/mirrors/<id>`, a
      `<dialog>` filled by app.js, a page of its own without JavaScript) lists a system's mirrors
      by continent, your region first, fastest first, with their countries, and saves your pick
      (`mirror`); speeds are measured in the background (`mirrorpage.Speeds`, when the pop-up
      opens and they're older than a day, or Check again). The Catalogue's Mirrors button shows
      the mirror in use. Pages never go online for the location.
- [x] **SteamOS, NOT VERIFIED** (December 15, 2026): its tag on the Follow and Catalogue pages,
      a confirmation when ticking it (the answer goes with the form as `unverified_ok`; saving
      refuses a new NOT VERIFIED follow without it), and Official download (`/official/<id>`).

## Work, in order

- [x] **0.2.0: Newest** (issue #1): the Newest box on the Follow page and what it follows beside
      it, the one-time untick, the image built on OS Tracker 0.5.0.

- [x] **0.1.0** (released December 11, 2026), in steps on `main`, each tested and committed on its own.
  - [x] **1. Skeleton:** FastAPI app, sign-in (sessions, remember me, lock-out, origin check,
        trusted proxies), the top bar with the two themes and the phone tab bar, the bundled
        fonts, Dockerfile on `ostracker:0.2.0`, entrypoint (PUID / PGID, password required),
        CI (tests, then the image built and smoke-tested; `:dev` from every push to main),
        Dependabot.
  - [x] **2. Catalogue (read-only):** the list of systems and what you follow (from
        `settings.json`), release checks in the background, what's on disk, the release lines,
        the files and their checks, Notes, New since your last visit. Update buttons grayed
        out until step 3. Found on the way: OS Tracker's sources give no release notes and,
        except Arch, no release dates, so the Released column and the Notes button appear only
        when there's something to show; a "Supported to" column shows the end-of-life dates.
  - [x] **3. Downloads:** the queue (OS Tracker's `process.run` in the collection lock), live
        progress, pause / resume / cancel, Update / Update all (asks first), the activity log.
        A job updates one system as `ostracker update <id>` does (two at once, one per
        system); a queued file can be removed; Cancel asks first. The Catalogue's command-line
        hint names the server's user (`docker exec -u PUID:PGID`), so settings.json stays
        the server's. Noticed: when a download stops (pause, cancel, failure), OS Tracker's
        `run()` still saves that release's checksum files beside the old images (its command
        line does the same). Fixed in OS Tracker 0.6.0 (December 15, 2026): checksum files are
        saved only with an image they cover.
  - [x] **4. Follow:** channels, editions, lines, CPU types, keep counts, saved to
        `settings.json`. One form for every kind (tabs, a filter, a save bar with a count of
        unsaved changes, Undo); what changed is checked again after Save; Unfollow on the
        Catalogue. Needed OS Tracker 0.3.0 first (the Dockerfile was then on
        `ostracker:0.3.0`): the default keep count for every line (`keep_default`, 0 on a new
        setup) and whether a line past its end of life keeps its last files (`keep_ended`),
        both set here under "For everything". The Catalogue's Keep column reads them through
        OS Tracker's `keep_count`.
        December 11: each system's own keep count (`keep["ubuntu"]`, its new release lines
        get it too) replaced the default on this page and on Settings, and releases became
        tick boxes followed only when ticked. The per-system count and `follow`'s release
        choices are OS Tracker 0.4.0's: the Dockerfile is on `ostracker:0.4.0` since
        December 11, 2026.
  - [x] **5. Files:** the whole collection, verify, trim, delete (OS Tracker's `verify`,
        `trim`, `delete`). Verify all runs in the background (its progress live, the last
        result kept in `/config/web/verify.json`); Trim now and Delete ask first, and wait
        while this server downloads (the collection lock is shared inside one program, so it
        doesn't keep them apart). The Catalogue's Files opens the page for that system.
        Found on the way: OS Tracker archives a release's checksum lists and signatures
        beside its images without saying which files they are, and its `stored_files` lists
        them as files of their own; the page knows them by name (`SHA256SUMS`, `.sig`...),
        shows them with their version and deletes them with its last image. Worth a record in
        OS Tracker some day.
  - [x] **6. Settings:** schedule, disk space, signature checks, folders, GitHub token,
        appearance, account, about. The schedule (adapted from emutracker-web's) runs in the
        container's `TZ`: a run checks everything followed, queues what's new as Update all
        does, then trims if chosen (after its downloads; not while one is paused). Run now
        starts one at once. Schedule and theme share one save bar (the default keep count was there until December 11); the
        token and a kind's folder have forms of their own (a folder move works as `ostracker
        folder --kind K PATH --move/--leave` and waits while anything downloads or verifies).
        The disk bar is one bar (the collection's share of the drive): the mock-up's two
        coloured parts need inline widths, which the Content-Security-Policy forbids. Release
        notes link to GitHub's releases page for now.
  - [x] **7. Release:** README, compose.yaml, the Unraid template in `unraid-templates`, tried
        on the maintainer's server; version 0.1.0.
    - [x] README (with screenshots in `docs/screenshots`), compose.yaml, the template
          `templates/ostracker-web.xml` (its screenshots in `screenshots/ostracker-web`).
          Moving over from OS Tracker's command-line container: point Config at its folder (the
          settings are in the same place, `/config/ostracker/settings.json`).
    - [x] Catalogue and Follow redesigned after three other layouts were compared (December 11,
          2026): Tools and Appliances as tabs, Show all in each section of the Catalogue, the
          Follow page as one table with a column per choice ("Ledger").
    - [x] Tried on the maintainer's Unraid server (the template with Repository `:dev` until
          0.1.0 exists).
    - [x] Version 0.1.0: `__version__`, `scripts/changelog.py release 0.1.0`, commit, tag
          `v0.1.0` (the workflow publishes `:0.1.0`, `:latest` and the GitHub release).
