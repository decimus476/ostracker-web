# Changelog

What's new in each version of ostracker-web (OS Tracker in the browser).

## 0.3.2 (2026-12-15)

- Built on OS Tracker 0.6.2: an old version that can't be removed (another program, such as
  iVentoy or a VM, still has one of its files open) no longer fails the update or makes it
  download the new one again. It's left for the next run, and Activity says so.

## 0.3.1 (2026-12-15)

- Built on OS Tracker 0.6.1: Pause, Cancel and Remove stop a download at once on systems with
  mirrors, instead of starting it again on another server.
- Follow: a NOT VERIFIED system (SteamOS) can be followed without JavaScript, with a tick box
  that confirms it.
- Settings: a minimum download speed of 0 turns it off however it's written (`0.0`, `00`).

## 0.3.0 (2026-12-15)

- Built on OS Tracker 0.6.0, which adds mirrors, SteamOS, Fedora Silverblue, Bazzite and the
  CachyOS Handheld Edition.
- Follow: a system you haven't followed yet has none of its releases ticked, Newest included;
  tick the ones you want (saving it with none ticked asks for one).
- Mirrors. Settings chooses where images come from: Official (the default: each project's
  own address), Region (the fastest mirror in a region you choose), GeoIP or Time zone (the
  fastest mirror near you) or Manual (you pick per system; without a pick, the official
  server). It also takes a minimum download speed: a download that crawls below it moves to
  the fastest other server, and if none is fast enough it finishes from the fastest one found,
  so it never stops; the page shows your recent download speed and suggests a setting. On the
  Follow page, Mirrors opens a pop-up with a system's mirrors grouped by continent, your region
  first, fastest first, with their countries; speeds are measured in the background, and Check
  again measures them now. On the Catalogue, Mirrors shows the mirror in use. Needs OS Tracker
  0.6.0.
- SteamOS is marked NOT VERIFIED (Valve publishes no checksum): following it asks first, and
  Official download opens a window with Valve's download address.
- A paused, cancelled or failed download no longer leaves the new release's checksum files
  beside the old images (OS Tracker 0.6.0's fix).

## 0.2.1 (2026-12-12)

- Built on OS Tracker 0.5.1: Newest never goes back to an older release. Before, it could
  download a whole older release when the one you have was briefly missing from its mirror, or
  when you added an edition only an older release has; now it stays on the release you have.

## 0.2.0 (2026-12-11)

- Follow: a **Newest** box before each system's releases (issue #1). It follows the newest
  release and moves on to the next one by itself, once the new one has every edition you
  follow, on every CPU type the release you have offered them for. Beside it, after a check:
  which release it follows, or what a newer one is still missing. Releases it moves past keep
  their files (trim or delete them on the Files page), and releases you tick are followed as
  before. On a row that followed every release, ticking Newest unticks the others once.
- Built on OS Tracker 0.5.0, which adds Newest (`ostracker follow <id> --line newest` sets the
  same thing).

## 0.1.0 (2026-12-11)

- The first version: sign-in, the page's frame and its two themes (Catalogue
  dark and Terminal), and the Docker image.
- The Catalogue: the systems you follow, in tabs for Linux, BSD, Tools and Appliances, their
  newest releases (checked in the background every
  6 hours, or with Check all), each release line with what's on disk, its archive and how long
  it's supported, the files with their checksum and signature checks, and New since your last
  visit. Show all, at the top of each section, lists every system of that section one after
  another.
- Downloads: Update on a system, or Update all (which says what it will download first). The
  Downloads page shows each file's progress, speed and time left, with Pause, Resume, Cancel
  and Remove, and an activity log (also kept in ostracker.log in the collection). The current
  download shows along the bottom of the Catalogue, and the top bar counts what's left.
- Follow: one table per tab with a column for each choice: follow, channels, editions,
  releases (tick boxes for systems with end-of-life dates: only the ticked ones are followed,
  and a new release shows up as a box to tick; other systems follow their newest release) and how many old versions each system keeps (or per release), with the CPU types
  above it, a filter, and unsaved changes marked row by row; all saved to the same settings as
  OS Tracker's command line. Unfollow is also on the Catalogue. A system that hasn't been
  checked yet looks up its releases when you tick Follow (or press Show releases).
- Files: everything in the collection, grouped by system (followed or not), with each file's
  version, size, date and last check. Verify all checks every file against its recorded
  checksum; Trim now removes the old versions past their keep counts (it says what it frees
  first); Delete removes a file or all of a system's (and can unfollow it too). Filter by
  name, show current or older files, sort by size or age.
- Settings: a daily run at a time you choose (in the container's time zone, TZ) that checks
  everything you follow and downloads what's new, then trims old versions if you like, and
  Run now. Also the disk space used and free,
  which signature checkers the image has, each kind's folder (moving its files), the GitHub
  token (save, test, remove), the theme, who is signed in, and the versions.
- Set up on Unraid (a template in decimus476/unraid-templates), with Docker Compose or with
  docker run: see the README. Moving over from OS Tracker's own container keeps what you
  follow when this one uses its config folder.
- Fixed: a release line whose download was stopped before any image arrived showed "Kept
  (ended)".
