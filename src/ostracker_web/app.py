# SPDX-License-Identifier: GPL-3.0-or-later
"""The web app: `create_app(settings)` builds it (the tests build it with their own settings
and clock). The frame (checks, sign-in, sign-out) is emutracker-web's app.py, adapted.

Every request passes three checks, in this order:
  1. a change (POST and the like) must come from this site's own pages (Origin / Referer);
  2. without a session only the sign-in page, /healthz and /static are reachable;
  3. every answer gets the security headers (a strict Content-Security-Policy and friends).
"""

import logging
import time
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Form, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from . import __version__, catalogue, notes
from .backend import Backend
from .releases import Checker
from .auth import REMEMBER_SECONDS, TRIES, LockOut, SessionStore, password_ok
from .prefs import THEMES, WebPrefs

HERE = Path(__file__).resolve().parent
COOKIE = "ot_session"
OPEN_PATHS = ("/signin", "/healthz")
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")

CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
       "connect-src 'self'; font-src 'self'; frame-ancestors 'none'; base-uri 'self'; "
       "form-action 'self'; object-src 'none'")
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}

# The pages in the top bar (and the phone's tab bar): (address, title)
PAGES = [("/", "Catalogue"), ("/follow", "Follow"), ("/files", "Files"),
         ("/downloads", "Downloads"), ("/settings", "Settings")]

log = logging.getLogger("ostracker_web")


def is_https(request: Request) -> bool:
    """HTTPS here or at the reverse proxy in front (which says so in X-Forwarded-Proto)."""
    proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return request.url.scheme == "https" or proto == "https"


def same_origin(request: Request) -> bool:
    """A change must come from one of this site's pages: the browser's Origin (or, failing
    that, Referer) must name the address the page was reached at. Pages on other sites can
    make a browser send a form here, but can't fake these headers."""
    source = request.headers.get("origin") or request.headers.get("referer")
    if not source or source == "null":
        return False
    host = urlsplit(source).netloc.lower()
    allowed = {request.headers.get("host", "").lower()}
    # A reverse proxy may pass the address it was reached at here instead of in Host.
    for fwd in request.headers.get("x-forwarded-host", "").split(","):
        if fwd.strip():
            allowed.add(fwd.strip().lower())
    return bool(host) and host in allowed


def client_addr(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _duration(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} second{'' if seconds == 1 else 's'}"
    minutes = (seconds + 59) // 60
    return f"{minutes} minute{'' if minutes == 1 else 's'}"


def create_app(settings, clock=time.time, background=False, entries=None) -> FastAPI:
    """background: start the work a real server does by itself (release checks of what you
    follow). The tests leave it off and start what they need; `entries` replaces OS Tracker's
    list for them."""
    app = FastAPI(title="OS Tracker", version=__version__, docs_url=None, redoc_url=None,
                  openapi_url=None)
    sessions = SessionStore(settings.web_dir / "sessions.json", clock, settings.user,
                            settings.password if settings.auth else "")
    lockout = LockOut(clock)
    prefs = WebPrefs(settings.web_dir / "webui.json")
    templates = Jinja2Templates(directory=str(HERE / "templates"))
    backend = Backend(settings, entries)
    checker = Checker(backend, settings.web_dir / "releases.json", clock)
    app.state.settings, app.state.sessions, app.state.lockout, app.state.prefs = \
        settings, sessions, lockout, prefs
    app.state.backend, app.state.checker = backend, checker
    if background:
        checker.check_stale()

    def current_user(request: Request) -> str | None:
        if not settings.auth:
            return settings.user
        return sessions.user_for(request.cookies.get(COOKIE))

    def page(request: Request, name: str, status: int = 200, **context) -> Response:
        context.setdefault("user", current_user(request))
        context.setdefault("active", "")
        context.update(theme=prefs.theme(), themes=THEMES, version=__version__,
                       auth=settings.auth, pages=PAGES)
        return templates.TemplateResponse(request, name, context, status_code=status)

    @app.middleware("http")
    async def checks(request: Request, call_next):
        path = request.url.path
        if request.method not in SAFE_METHODS and not same_origin(request):
            response = PlainTextResponse(
                "This change didn't come from OS Tracker's own page, so it was refused.",
                status_code=403)
        elif (settings.auth and not path.startswith("/static/") and path not in OPEN_PATHS
              and current_user(request) is None):
            if request.headers.get("hx-request"):
                # htmx follows this header with a full page load
                response = Response(status_code=401, headers={"HX-Redirect": "/signin"})
            elif request.method in SAFE_METHODS:
                response = RedirectResponse("/signin", status_code=303)
            else:
                response = PlainTextResponse("Please sign in again.", status_code=401)
        else:
            response = await call_next(request)
        for k, v in SECURITY_HEADERS.items():
            response.headers.setdefault(k, v)
        if not path.startswith("/static/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.get("/healthz")
    def healthz():
        return JSONResponse({"status": "ok", "version": __version__})

    @app.get("/signin")
    def signin_page(request: Request):
        if not settings.auth or current_user(request):
            return RedirectResponse("/", status_code=303)
        return page(request, "signin.html", username="")

    @app.post("/signin")
    def signin(request: Request, username: str = Form(""), password: str = Form(""),
               remember: str = Form("")):
        if not settings.auth:
            return RedirectResponse("/", status_code=303)
        addr = client_addr(request)
        wait = lockout.wait_for(addr)
        if wait:
            return page(request, "signin.html", status=429, username=username,
                        error=f"Too many wrong tries. Try again in {_duration(wait)}.")
        if not password_ok(settings, username, password):
            locked = lockout.failed(addr)
            if locked:
                log.warning("Sign-in locked for %s after %d wrong tries from %s",
                            _duration(locked), TRIES, addr)
                return page(request, "signin.html", status=429, username=username,
                            error=f"Too many wrong tries. Try again in {_duration(locked)}.")
            return page(request, "signin.html", status=401, username=username,
                        error="Wrong user name or password.")
        lockout.succeeded(addr)
        remember_me = remember in ("on", "1", "true", "yes")
        token = sessions.create(settings.user, remember_me)
        response = RedirectResponse("/", status_code=303)
        response.set_cookie(COOKIE, token, httponly=True, samesite="lax", path="/",
                            secure=is_https(request),
                            max_age=REMEMBER_SECONDS if remember_me else None)
        return response

    @app.post("/signout")
    def signout(request: Request):
        sessions.end(request.cookies.get(COOKIE))
        response = RedirectResponse("/signin", status_code=303)
        response.delete_cookie(COOKIE, path="/", httponly=True, samesite="lax",
                               secure=is_https(request))
        return response

    @app.post("/theme")
    def set_theme(request: Request, theme: str = Form(""), back: str = Form("/")):
        """The top bar's theme switch: saved for every browser (one owner, one look)."""
        if theme not in dict(THEMES):
            return PlainTextResponse("No such theme.", status_code=400)
        prefs.save(theme=theme)
        # only back to a page of this site
        back = back if back.startswith("/") and not back.startswith(("//", "/\\")) else "/"
        return RedirectResponse(back, status_code=303)

    # -- the Catalogue --
    @app.get("/")
    def show_catalogue(request: Request, kind: str = "", id: str = "", channel: str = "", line: str = ""):
        checker.check_stale()                 # old or missing results: checked in the background
        ctx = catalogue.context(backend, checker, prefs, kind[:20], id[:60], channel[:20], line[:40], clock)
        if request.headers.get("hx-request"):     # the page refreshing itself while checks run
            return templates.TemplateResponse(request, "_catalogue.html", dict(ctx, picked=bool(id)))
        return page(request, "catalogue.html", title="Catalogue", active="/", picked=bool(id), **ctx)

    def back_to(request: Request, fallback="/"):
        """The page a button was pressed on (its address in Referer), else `fallback`."""
        ref = urlsplit(request.headers.get("referer", ""))
        if ref.path.startswith("/") and not ref.path.startswith(("//", "/\\")):
            return ref.path + (f"?{ref.query}" if ref.query else "")
        return fallback

    @app.post("/check")
    def check_all(request: Request):
        checker.check_all()
        return RedirectResponse(back_to(request), status_code=303)

    @app.post("/check/{eid}")
    def check_one(request: Request, eid: str):
        if eid not in backend.followed():
            return PlainTextResponse("You don't follow that system.", status_code=404)
        checker.check(eid)
        return RedirectResponse(back_to(request), status_code=303)

    @app.post("/seen")
    def seen(request: Request):
        catalogue.mark_seen(backend, checker, prefs)
        return RedirectResponse(back_to(request), status_code=303)

    @app.get("/notes/{eid}")
    def show_notes(request: Request, eid: str, line: str = ""):
        follow = backend.followed().get(eid)
        r = checker.result(eid, follow) if follow else None
        if r is None:
            return PlainTextResponse("No release information for that system yet.", status_code=404)
        entry = backend.entries[eid]
        lines = r["summary"]["lines"]
        l = next((x for x in lines if x["line"] == line), lines[0] if lines else None)
        if l is None:
            return PlainTextResponse("No release information for that system yet.", status_code=404)
        return page(request, "notes.html", title=f"{entry['name']} {l['version']}", active="/",
                    entry=entry, eid=eid, release=l, notes=notes.render(l["notes"]) if l["notes"] else "",
                    back=catalogue._link(id=eid, channel=l["channel"], line=l["line"]))

    # -- the other pages (filled in by the later build steps) --
    def placeholder(path, title, step):
        def route(request: Request):
            return page(request, "placeholder.html", title=title, active=path, step=step)
        route.__name__ = f"page_{title.lower()}"
        app.get(path)(route)

    for path, title, step in (("/follow", "Follow", 4), ("/files", "Files", 5),
                              ("/downloads", "Downloads", 3), ("/settings", "Settings", 6)):
        placeholder(path, title, step)

    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")
    # Outermost: behind a trusted reverse proxy, the real visitor's address (X-Forwarded-For)
    # and the scheme (X-Forwarded-Proto) count, so the lock-out counts each visitor on their own
    app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=settings.trusted_proxies)
    return app
