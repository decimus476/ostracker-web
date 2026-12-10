#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Starts the web UI as the user PUID:PGID (so the files on your share belong to you, not root).
# The web UI itself refuses to start without OSTRACKER_WEB_PASSWORD (unless
# OSTRACKER_WEB_AUTH=off) and says why.
set -eu

umask "${UMASK:-022}"
if [ "$(id -u)" = 0 ] && [ "${PUID:-1000}" != 0 ]; then
    mkdir -p /config/web
    chown "$PUID:$PGID" /config /config/web /data 2>/dev/null || true
    exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups python3 -m ostracker_web "$@"
fi
exec python3 -m ostracker_web "$@"            # already started as a plain user (or as root by choice)
