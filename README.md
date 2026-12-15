<p align="center">
  <img src="assets/logo.png" width="160" alt="OS Tracker logo: the letters OS with a download arrow, above the word tracker">
</p>

# OS Tracker web

  DISCLAIMER: This tool was created with the assistance of AI. Specifically Claude Code.

> **An archival tool, and only that.** It keeps a verified archive of operating system images
> (the current releases and the versions before them). It doesn't install, flash or set up
> anything.

[OS Tracker](https://github.com/decimus476/ostracker) in the browser, for Docker / Podman on a
home server or NAS (Unraid, Synology, TrueNAS, QNAP, any Linux server). It downloads
installation and live images of operating systems (Linux distributions, BSDs, rescue tools and
appliances) from their **official download servers** as new versions come out, checks every
file against the project's published checksums and signatures, and keeps an archive of older
versions. A normal web page, on your phone too.

![The Catalogue: tabs for Linux, BSD, Tools and Appliances; the systems you follow on the left with Show all; Debian chosen, with its release lines, what's on disk and the checks of its files](docs/screenshots/catalogue.png)

- **Follow** the systems you want: their channels (stable, testing, rolling), editions, release
  lines (or **Newest**, which moves on to each new release by itself) and CPU types (x86-64,
  ARM64, RISC-V).
- **See what's new** in the Catalogue: each release line with the newest version, what's on
  disk, how long it's supported, and the checksum and signature checks of its files.
- **Update** one system or **Update all**, which says what it will download first. Downloads
  show their progress live and can be paused, resumed or cancelled.
- **Old versions** move to an `_archive` folder beside each release line. Keep as many as you
  like, for each system or per release; releases past their end of life keep their last files.
- **Files**: everything in the collection, with **Verify all** (every file against the checksum
  recorded when it was downloaded), **Trim now** and **Delete**.
- **Mirrors**: images come from each project's own address by default. In Settings you can
  have them come from the fastest of the project's official mirrors instead: in a region you
  choose, near you (GeoIP or your time zone), or picked by hand per system (Show mirrors on the
  Follow page, ranked by measured speed). A download that crawls below a speed you set moves to
  another server. Checksum files and signatures always come from the official server.
- **A daily schedule** checks and updates everything you follow, without cron.
- **OS Tracker's command line** is in the same container, sharing the settings.

Images are built for x86-64 and ARM64 (Raspberry Pi 4/5, ARM NAS boxes), with sqv, gpg, signify
and openssl for the signature checks.

## Screenshots

**Follow**: one table per tab, with a column for each choice: follow, channels, editions,
releases (tick the ones you want, or Newest), the system's mirrors and how many old versions to
keep.

![The Follow page: the defaults (CPU types, keep releases past end of life), the Linux, BSD, Tools and Appliances tabs, then a table of systems with follow ticks, channel ticks, editions, releases, keep and size each run](docs/screenshots/follow.png)

**Files**: the whole collection, grouped by system, with Verify all, Trim now and Delete.

![The Files page: the last verify's result, a filter, and each system's files with version, size, date and check](docs/screenshots/files.png)

**Settings**: the schedule, disk space, the signature checkers in the image, folders, where
images come from (mirrors), the GitHub token and the theme.

![The Settings page: Schedule, Disk space, Signature checks, Folders, GitHub token and Appearance cards](docs/screenshots/settings.png)

Two themes, Catalogue dark and Terminal, and a layout for phones.

<p>
  <img src="docs/screenshots/catalogue-terminal.png" width="640" alt="The Catalogue in the Terminal theme: Fedora with a new release to download">
  <img src="docs/screenshots/phone-catalogue.png" width="200" alt="The Catalogue on a phone, with the pages at the bottom">
</p>

## Setting it up

| Folder in the container | What to map there |
|---|---|
| `/data` | your collection: it holds `linux/`, `bsd/`... (made on the first download) |
| `/config` | settings, the GitHub token and the cache (any empty folder, or OS Tracker's own: see [Already using OS Tracker's container?](#already-using-os-trackers-container)) |

| Setting | |
|---|---|
| `OSTRACKER_WEB_PASSWORD` | **required**: the password to sign in with |
| `OSTRACKER_WEB_USER` | the user name to sign in with (default `admin`) |
| `OSTRACKER_GITHUB_TOKEN` | optional: a few systems are checked through GitHub, which allows 60 checks an hour without a token (usually plenty). It can also be added in the page's Settings. |
| `OSTRACKER_WEB_TRUSTED_PROXIES` | only behind a reverse proxy: see [Reverse proxy](#reverse-proxy) |
| `PUID`, `PGID` | the user and group the files are written as (default 1000:1000; Unraid 99:100) |
| `UMASK` | permissions of new files (default 022; Unraid 000) |
| `TZ` | your time zone, e.g. `Europe/London`, for the daily schedule and the mirrors near you in Time zone mode (Unraid sets it for you) |
| `OSTRACKER_WEB_PORT` | the port inside the container (default 8356; usually you change the published port instead) |
| `OSTRACKER_WEB_AUTH` | `off` turns sign-in off. Only if every way to the page goes through something else that asks for a password: anyone who can reach the port itself gets straight in. |

### Unraid

1. Open the Unraid terminal and fetch the template:
   ```sh
   wget -O /boot/config/plugins/dockerMan/templates-user/ostracker-web.xml \
       https://raw.githubusercontent.com/decimus476/unraid-templates/main/templates/ostracker-web.xml
   ```
2. **Docker > Add Container**, choose **ostracker-web** under **Template**.
3. Set **Collection** (e.g. `/mnt/user/isos`) and a **Password**. Apply.
4. Click the container's icon > **WebUI**, or open `http://<server>:8356`, and sign in.

To update: **Docker > Check for Updates**.

### Docker Compose (any host)

Copy [`docker/compose.yaml`](docker/compose.yaml), edit the paths, the password and the IDs,
then:

```sh
docker compose up -d
```

and open `http://<server>:8356`. To update: `docker compose pull && docker compose up -d`.

### Plain `docker run` or Podman

```sh
docker run -d --name ostracker-web -p 8356:8356 \
    -v /path/to/collection:/data -v /path/to/config:/config \
    -e OSTRACKER_WEB_PASSWORD=choose-a-password -e PUID=1000 -e PGID=1000 -e TZ=Europe/London \
    --restart unless-stopped ghcr.io/decimus476/ostracker-web
```

`podman run` takes the same options.

## The first time

1. **Sign in.** After 5 wrong passwords an address has to wait a minute (then 15 minutes).
2. **Follow** (top bar): tick the systems you want, choose their channels, editions and
   releases, the CPU types and how many old versions each system keeps, and **Save**. Only the
   releases you tick are followed: a new release shows up as a box to tick. Tick **Newest** to
   follow the newest release instead: it moves on by itself once a new release has every
   edition you follow, and the one it leaves keeps its files until you trim or delete them.
3. In the **Catalogue**, each system's newest releases are checked in the background. **Update
   all** shows what it will download, then downloads it; **Downloads** shows the progress.
4. **Settings**: switch the **daily schedule** on, and choose whether it trims old versions
   after each run. Under **Mirrors**, choose where images come from (each project's own
   address unless you change it).

## Already using OS Tracker's container?

OS Tracker's command-line container ([its setup](https://github.com/decimus476/ostracker/blob/main/packaging/docker/README.md))
and this one keep their settings in the same place inside `/config`. To keep what you follow:

1. Stop the command-line container (this one has the command line and its own schedule).
2. Map this container's **Config** to the command-line container's folder (on Unraid
   `/mnt/user/appdata/ostracker`) and **Collection** to the same `/data` folder.

Both can also run side by side on the same collection: they take turns through a lock file, and
while the other is working the page says so and its downloads wait.

## The command line

OS Tracker's command line is in the container. The Catalogue shows the exact command for yours
(with your `PUID` and `PGID`, so the files and settings stay yours), for example on Unraid:

```sh
docker exec -u 99:100 ostracker-web python3 /app/ostracker.py --help
docker exec -u 99:100 ostracker-web python3 /app/ostracker.py list
```

It shares the page's settings (`/config/ostracker/settings.json`): something followed there
shows on the page, and the other way round. The page keeps its own choices (theme, schedule)
in `/config/web/`.

## Away from home

OS Tracker web is made for your home network. **To use it while you're away, use a VPN**:
WireGuard or Tailscale (both available on Unraid) let your phone or laptop reach your home
network as if you were there, and nothing is put on the internet.

## Reverse proxy

A reverse proxy gives the page an HTTPS address such as `https://ostracker.example.com`. That's
useful at home too (a local domain, or one only reachable through your VPN). If the proxy is
reachable from the internet, so is the page.

Behind a proxy:

- Give it **an address of its own**: a subdomain such as `ostracker.example.com`, or a port.
  Running under a path (`https://example.com/ostracker/`) isn't supported.
- The proxy must pass on the address you typed (the `Host` header, or `X-Forwarded-Host`):
  otherwise every change is refused. The proxies below do this as they are set up here.
- **Set `OSTRACKER_WEB_TRUSTED_PROXIES`** to the proxy's address as the container sees it, or
  the range of the Docker network they share (e.g. `172.18.0.0/16`; `docker network inspect
  <network>` shows its `Subnet`). Several are separated by commas. Without it, every visitor
  seems to come from the proxy, so someone guessing passwords would lock you out too.
- Over HTTPS the sign-in cookie is marked Secure (the proxy says so in `X-Forwarded-Proto`).
- Downloads and the activity log update live (Server-Sent Events); the page tells nginx not to
  hold them back, so nothing needs changing for that.

### SWAG

Save as `/config/nginx/proxy-confs/ostracker-web.subdomain.conf` in SWAG's folder, with both
containers on the same custom Docker network (e.g. `proxynet` on Unraid), add `ostracker` to
SWAG's `SUBDOMAINS`, and restart SWAG:

```nginx
server {
    listen 443 ssl;
    listen [::]:443 ssl;

    server_name ostracker.*;

    include /config/nginx/ssl.conf;

    client_max_body_size 0;

    location / {
        include /config/nginx/proxy.conf;
        include /config/nginx/resolver.conf;
        set $upstream_app ostracker-web;
        set $upstream_port 8356;
        set $upstream_proto http;
        proxy_pass $upstream_proto://$upstream_app:$upstream_port;
    }
}
```

### Nginx Proxy Manager

**Hosts > Proxy Hosts > Add Proxy Host:**

- **Domain Names**: `ostracker.example.com`
- **Scheme** `http`, **Forward Hostname / IP** `ostracker-web` (on the same Docker network) or
  the server's address, **Forward Port** `8356`
- **SSL** tab: request a certificate, tick **Force SSL**.

### Caddy

```caddy
ostracker.example.com {
    reverse_proxy ostracker-web:8356
}
```

### Traefik

Labels on the container (Compose), with your own entry point and certificate resolver names:

```yaml
    labels:
      - traefik.enable=true
      - traefik.http.routers.ostracker.rule=Host(`ostracker.example.com`)
      - traefik.http.routers.ostracker.entrypoints=websecure
      - traefik.http.routers.ostracker.tls.certresolver=letsencrypt
      - traefik.http.services.ostracker.loadbalancer.server.port=8356
```

## When something's wrong

The page says so when:

- **the collection folder isn't there**: check the `/data` path (and, for files that can't be
  written, the folder's owner: `PUID` / `PGID`);
- **a release couldn't be checked**: the system shows the source's error; it's checked again
  every 6 hours, or with **Check again**;
- **OS Tracker's command line is working on the collection**: downloads wait and start when it
  has finished.

**Downloads** keeps an activity log (also written to `ostracker.log` in the collection), and the
container's log (Unraid: the container's icon > **Logs**) shows what happened.

## License

GPL-3.0-or-later. Fonts (IBM Plex Sans and Mono, JetBrains Mono): SIL Open Font License, texts in
`src/ostracker_web/static/fonts`. htmx: Zero-Clause BSD. markdown-it-py: MIT.
