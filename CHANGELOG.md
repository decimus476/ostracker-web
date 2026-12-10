# Changelog

What's new in each version of ostracker-web (OS Tracker in the browser).

## Unreleased

- The first version is being built: sign-in, the page's frame and its two themes (Catalogue
  dark and Terminal), and the Docker image.
- The Catalogue: the systems you follow, their newest releases (checked in the background every
  6 hours, or with Check all), each release line with what's on disk, its archive and how long
  it's supported, the files with their checksum and signature checks, and New since your last
  visit.
- Downloads: Update on a system, or Update all (which says what it will download first). The
  Downloads page shows each file's progress, speed and time left, with Pause, Resume, Cancel
  and Remove, and an activity log (also kept in ostracker.log in the collection). The current
  download shows along the bottom of the Catalogue, and the top bar counts what's left.
- Follow: choose the systems you follow, their channels, editions and release lines, the CPU
  types, and how many old versions to keep (for everything, or per line), all saved to the
  same settings as OS Tracker's command line. Unfollow is also on the Catalogue.
- Files: everything in the collection, grouped by system (followed or not), with each file's
  version, size, date and last check. Verify all checks every file against its recorded
  checksum; Trim now removes the old versions past their keep counts (it says what it frees
  first); Delete removes a file or all of a system's (and can unfollow it too). Filter by
  name, show current or older files, sort by size or age.
