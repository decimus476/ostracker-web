# OS Tracker web

OS Tracker in the browser, for a home server or NAS (Unraid, Synology, TrueNAS, any Docker or
Podman host). It downloads operating system images from their official sources, checks their
checksums and signatures, and keeps an archive of old versions. It runs in a container and you
use it from any browser on your network, phones included.

It is built on [OS Tracker](https://github.com/decimus476/ostracker), which does the work: this
project is its web page.

**Status:** being built (see [docs/roadmap.md](docs/roadmap.md)). Nothing is released yet.

## Running it (once released)

```sh
docker run -d --name ostracker-web -p 8356:8356 \
    -v /path/to/your/collection:/data -v /path/to/config:/config \
    -e OSTRACKER_WEB_PASSWORD=choose-a-password -e PUID=1000 -e PGID=1000 -e TZ=Europe/London \
    ghcr.io/decimus476/ostracker-web
```

then open `http://<server>:8356` and sign in as `admin`. [docker/compose.yaml](docker/compose.yaml)
does the same with Docker Compose.

| Setting | |
|---|---|
| `OSTRACKER_WEB_PASSWORD` | **required**: the password to sign in with |
| `OSTRACKER_WEB_USER` | the user name to sign in with (default `admin`) |
| `OSTRACKER_WEB_PORT` | the port inside the container (default 8356) |
| `OSTRACKER_WEB_TRUSTED_PROXIES` | your reverse proxy's address or range, so wrong passwords are counted per visitor |
| `OSTRACKER_WEB_AUTH` | `off` turns sign-in off. Only if everything that reaches the port goes through something else that asks for a password. |
| `OSTRACKER_GITHUB_TOKEN` | optional: only two systems come from GitHub |
| `PUID`, `PGID`, `UMASK` | the user, group and permissions files are written with |
| `TZ` | your time zone, for the daily schedule |

## License

GPL-3.0-or-later. The fonts in `src/ostracker_web/static/fonts` (IBM Plex, JetBrains Mono) are
under the SIL Open Font License; their license texts are beside them.
