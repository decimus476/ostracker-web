# SPDX-License-Identifier: GPL-3.0-or-later
"""`python3 -m ostracker_web`: check the settings, then serve the page with Uvicorn."""

import os
import sys

from . import __version__
from .settings import SettingsError, from_env


def main() -> int:
    try:
        settings = from_env()
    except SettingsError as e:
        print(f"ostracker-web: {e}", file=sys.stderr)
        return 2
    # OS Tracker keeps its settings and cache in XDG_CONFIG_HOME/ostracker and XDG_CACHE_HOME/
    # ostracker: inside the config folder, as in OS Tracker's own image (set before it's imported)
    os.environ["XDG_CONFIG_HOME"] = str(settings.config_dir)
    os.environ["XDG_CACHE_HOME"] = str(settings.config_dir / "cache")
    import uvicorn

    from .app import create_app

    print(f"ostracker-web {__version__} on port {settings.port}", flush=True)
    uvicorn.run(create_app(settings, background=True), host="0.0.0.0", port=settings.port,
                proxy_headers=False,   # the app does it (create_app), with the trusted proxies
                server_header=False, log_level="info",
                timeout_graceful_shutdown=3)
    return 0


if __name__ == "__main__":
    sys.exit(main())
