# SPDX-License-Identifier: GPL-3.0-or-later
# ostracker-web: OS Tracker in the browser, for servers and NAS boxes (Unraid, Synology,
# TrueNAS, any Docker or Podman host). After emutracker-web's docker/Dockerfile.
#
#   docker build -f docker/Dockerfile -t ostracker-web .
#
# Built on OS Tracker's own image (its backend, the list of systems, the signature checkers),
# pinned to a release; Dependabot proposes newer ones.
# Folders:  /data    the collection (linux/, bsd/...)
#           /config  settings (ostracker/settings.json, shared with the command line), the
#                    GitHub token file and the cache; the web UI's own files in web/
FROM ghcr.io/decimus476/ostracker:0.5.0

COPY requirements.txt /web/requirements.txt
RUN pip install --no-cache-dir --root-user-action=ignore -r /web/requirements.txt

COPY src/ /web/src/
# Not OS Tracker's /app: Python looks in the current folder first, and /app/ostracker.py
# (its launch file) would hide the ostracker package in /app/src.
WORKDIR /web
COPY docker/entrypoint.sh /usr/local/bin/web-entrypoint.sh
RUN chmod 755 /usr/local/bin/web-entrypoint.sh

ENV PYTHONPATH=/app/src:/web/src \
    OSTRACKER_WEB_PORT=8356 OSTRACKER_WEB_USER=admin \
    OSTRACKER_DATA=/data OSTRACKER_CONFIG=/config
EXPOSE 8356

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python3 -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('OSTRACKER_WEB_PORT', '8356') + '/healthz', timeout=4)"

LABEL org.opencontainers.image.title="OS Tracker web" \
      org.opencontainers.image.description="OS Tracker in the browser: downloads operating system images from their official sources, checks their checksums and signatures, and keeps an archive of old versions" \
      org.opencontainers.image.source="https://github.com/decimus476/ostracker-web" \
      org.opencontainers.image.licenses="GPL-3.0-or-later"

ENTRYPOINT ["/usr/local/bin/web-entrypoint.sh"]
