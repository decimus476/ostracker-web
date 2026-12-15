# SPDX-License-Identifier: GPL-3.0-or-later
"""The web app: `create_app(settings)` builds it (the tests build it with their own settings
and clock). The frame (checks, sign-in, sign-out) is emutracker-web's app.py, adapted.

Every request passes three checks, in this order:
  1. a change (POST and the like) must come from this site's own pages (Origin / Referer);
  2. without a session only the sign-in page, /healthz and /static are reachable;
  3. every answer gets the security headers (a strict Content-Security-Policy and friends).
"""

import asyncio
import json
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

from fastapi import FastAPI, Form, Request
from fastapi.responses import (JSONResponse, PlainTextResponse, RedirectResponse, Response,
                               StreamingResponse)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from ostracker import tracker as T
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from . import __version__, catalogue, downloadview, filespage, follow, mirrorpage, notes, schedule, settingspage
from .activity import ActivityLog, Tee
from .backend import Backend, tab_of
from .jobs import Downloads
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
LIVE_SECONDS = 600          # an /events connection lasts this long, then the browser reconnects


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
    activity = ActivityLog(clock)
    downloads = Downloads(backend, checker, activity, clock)
    speeds = mirrorpage.Speeds(backend)
    verifier = filespage.Verifier(backend, settings.web_dir / "verify.json", activity, clock)
    sched = schedule.Schedule(backend, checker, downloads, activity, prefs, clock)
    token = settingspage.Token()
    app.state.speeds = speeds
    app.state.settings, app.state.sessions, app.state.lockout, app.state.prefs = \
        settings, sessions, lockout, prefs
    app.state.backend, app.state.checker = backend, checker
    app.state.activity, app.state.downloads, app.state.verifier = activity, downloads, verifier
    app.state.schedule, app.state.token = sched, token
    app.state.live_seconds = LIVE_SECONDS
    templates.env.globals["human"] = catalogue.human
    templates.env.globals["files_link"] = filespage.link
    if background:
        # what OS Tracker prints (a source's error and the retry...) also goes to the activity log
        sys.stdout = Tee(activity, sys.__stdout__)
        activity.add(f"ostracker-web {__version__} started", log=False)
        checker.check_stale()
        sched.start_loop()
        token.check()                         # is the token still working? (Settings shows it)

    def current_user(request: Request) -> str | None:
        if not settings.auth:
            return settings.user
        return sessions.user_for(request.cookies.get(COOKIE))

    def page(request: Request, name: str, status: int = 200, **context) -> Response:
        context.setdefault("user", current_user(request))
        context.setdefault("active", "")
        context.update(theme=prefs.theme(), themes=THEMES, version=__version__,
                       auth=settings.auth, pages=PAGES, jobs_count=downloadview.count(downloads))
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
        return RedirectResponse(_local(back, "/"), status_code=303)

    # -- the Catalogue --
    @app.get("/")
    def show_catalogue(request: Request, kind: str = "", id: str = "", channel: str = "", line: str = "",
                       all: str = ""):
        checker.check_stale()                 # old or missing results: checked in the background
        ctx = catalogue.context(backend, checker, prefs, downloads, kind[:20], id[:60], channel[:20],
                                line[:40], clock, show=all[:20])
        ctx.update(picked=bool(id) or bool(ctx["many"]), footer=downloadview.footer(downloads), exec_hint=exec_hint())
        if request.headers.get("hx-request"):     # the page refreshing itself (checks, downloads)
            return templates.TemplateResponse(request, "_catalogue.html", ctx)
        return page(request, "catalogue.html", title="Catalogue", active="/", **ctx)

    def exec_hint():
        """How to run OS Tracker's command line in here as the user the server runs as (so the
        settings file stays this server's)."""
        user = f"-u {os.getuid()}:{os.getgid()} " if hasattr(os, "getuid") and os.getuid() else ""
        return f"docker exec {user}ostracker-web python3 /app/ostracker.py"

    def back_to(request: Request, fallback="/"):
        """The page a button was pressed on (its address in Referer), else `fallback`."""
        ref = urlsplit(request.headers.get("referer", ""))
        if ref.path.startswith(("/jobs/", "/update-all", "/files/")):      # a question: not back to it
            return fallback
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

    def followed_or_404(eid):
        return None if eid in backend.followed() else PlainTextResponse(
            "You don't follow that system.", status_code=404)

    # -- the Mirrors pop-up (Follow and Catalogue) and a NOT VERIFIED system's official address --
    def mirrors_view(request: Request, eid: str, part: bool, error: str = "", status: int = 200):
        ctx = mirrorpage.context(backend, speeds, eid)
        if ctx is None:
            return PlainTextResponse("That system has no mirrors.", status_code=404)
        ctx.update(error_text=error, back=back_to(request))
        if part:
            return templates.TemplateResponse(request, "_mirrors.html", {"m": ctx}, status_code=status)
        return page(request, "mirrors.html", status=status, title=f"{ctx['name']} mirrors", active="/follow", m=ctx)

    @app.get("/mirrors/{eid}")
    def show_mirrors(request: Request, eid: str, part: str = ""):
        return mirrors_view(request, eid, part == "1")

    @app.post("/mirrors/{eid}/check")
    async def check_mirrors(request: Request, eid: str):
        form = await request.form()
        speeds.start(eid)
        if form.get("part") == "1":
            return mirrors_view(request, eid, True)
        return RedirectResponse(f"/mirrors/{eid}", status_code=303)

    @app.post("/mirrors/{eid}/pick")
    async def pick_mirror(request: Request, eid: str):
        form = await request.form()
        part = form.get("part") == "1"
        try:
            name = mirrorpage.pick(backend, eid, str(form.get("mirror", ""))[:200])
        except mirrorpage.FormError as e:
            return mirrors_view(request, eid, part, error=str(e), status=400)
        activity.add(f"{name}: mirror picked: {form.get('mirror')}", log=False)
        if part:
            return mirrors_view(request, eid, True)
        return RedirectResponse(f"/mirrors/{eid}", status_code=303)

    @app.get("/official/{eid}")
    def show_official(request: Request, eid: str, part: str = ""):
        ctx = mirrorpage.official(backend, eid)
        if ctx is None:
            return PlainTextResponse("No such system.", status_code=404)
        if part == "1":
            return templates.TemplateResponse(request, "_official.html", {"o": ctx})
        return page(request, "official.html", title=f"{ctx['name']}: official download", active="/follow", o=ctx)

    # -- the Follow page --
    @app.get("/follow")
    def show_follow(request: Request, kind: str = "", saved: str = ""):
        return page(request, "follow.html", title="Follow", active="/follow", saved=saved,
                    error="", **follow.context(backend, checker, kind[:20]))

    @app.get("/follow/lines/{eid}")
    def follow_lines(request: Request, eid: str):
        """A row's Lines cell, after checking the system's releases (for one not checked yet)."""
        if eid not in backend.entries:
            return PlainTextResponse("No such system.", status_code=404)
        checker.preview(eid)
        return templates.TemplateResponse(request, "_follow_lines.html", {"r": follow.row(backend, checker, eid)})

    @app.post("/follow")
    async def save_follow(request: Request):
        form = await request.form()
        kind = str(form.get("kind", ""))[:20]
        try:
            changed = follow.save(backend, form)
        except follow.FormError as e:
            return page(request, "follow.html", status=400, title="Follow", active="/follow",
                        saved="", error=str(e), **follow.context(backend, checker, kind))
        for eid in changed:                    # new choices: their release checks start now
            checker.check(eid)
        if changed:
            activity.add(f"Follow: saved ({len(changed)} system{'' if len(changed) == 1 else 's'} to check)",
                         log=False)
        return RedirectResponse(f"/follow?kind={kind}&saved=1" if kind else "/follow?saved=1", status_code=303)

    @app.post("/unfollow/{eid}")
    def unfollow(request: Request, eid: str):
        if (refused := followed_or_404(eid)) is not None:
            return refused
        follow.unfollow(backend, eid)
        activity.add(f"{backend.entries[eid]['name']}: no longer followed (its files stay)", log=False)
        return RedirectResponse(f"/?kind={tab_of(backend.entries[eid])}", status_code=303)

    # -- downloads --

    @app.post("/update/{eid}")
    def update_one(request: Request, eid: str):
        if (refused := followed_or_404(eid)) is not None:
            return refused
        downloads.enqueue(eid, "Update")
        return RedirectResponse(back_to(request), status_code=303)

    @app.get("/update-all")
    def ask_update_all(request: Request):
        """Update all asks first: what it downloads, from which systems, how much."""
        todo = catalogue.to_update(backend, checker)
        files = sum(len(f) for _, _, f, _ in todo)
        size = sum(n for _, _, f, _ in todo for _, _, n in f)
        return page(request, "ask_update.html", title="Update all", active="/", todo=todo,
                    files=files, size=size, back=back_to(request))

    @app.post("/update-all")
    def update_all(request: Request):
        todo = catalogue.to_update(backend, checker)
        for eid, *_ in todo:
            downloads.enqueue(eid, "Update all")
        if todo:
            activity.add(f"Update all: {len(todo)} system{'' if len(todo) == 1 else 's'}", log=False)
        return RedirectResponse("/downloads", status_code=303)

    @app.get("/downloads")
    def show_downloads(request: Request):
        return page(request, "downloads.html", title="Downloads", active="/downloads",
                    **downloadview.context(downloads, activity))

    def job_or_404(job_id):
        job = downloads.get(job_id)
        return (job, None) if job else (None, PlainTextResponse("No such download.", status_code=404))

    @app.post("/jobs/{job_id}/pause")
    def pause_job(request: Request, job_id: int):
        _, refused = job_or_404(job_id)
        if refused:
            return refused
        downloads.stop(job_id, "pause")
        return RedirectResponse(back_to(request, "/downloads"), status_code=303)

    @app.post("/jobs/{job_id}/resume")
    def resume_job(request: Request, job_id: int):
        _, refused = job_or_404(job_id)
        if refused:
            return refused
        downloads.resume(job_id)
        return RedirectResponse(back_to(request, "/downloads"), status_code=303)

    @app.get("/jobs/{job_id}/cancel")
    def ask_cancel(request: Request, job_id: int):
        job, refused = job_or_404(job_id)
        if refused:
            return refused
        if not job.active:
            return RedirectResponse("/downloads", status_code=303)
        got = sum(f.done for f in job.files.values() if f.state != "done")
        return page(request, "ask_cancel.html", title=f"Cancel {job.name}?", active="/downloads",
                    job=job, got=got, back=back_to(request, "/downloads"), all=False)

    @app.post("/jobs/{job_id}/cancel")
    def cancel_job(request: Request, job_id: int, back: str = Form("/downloads")):
        _, refused = job_or_404(job_id)
        if refused:
            return refused
        downloads.stop(job_id, "cancel")
        return RedirectResponse(_local(back, "/downloads"), status_code=303)

    @app.post("/jobs/{job_id}/remove")
    def remove_file(request: Request, job_id: int, name: str = Form("")):
        _, refused = job_or_404(job_id)
        if refused:
            return refused
        downloads.remove_file(job_id, name)
        return RedirectResponse(back_to(request, "/downloads"), status_code=303)

    @app.post("/jobs/pause-all")
    def pause_all(request: Request):
        downloads.stop_all("pause")
        return RedirectResponse(back_to(request, "/downloads"), status_code=303)

    @app.post("/jobs/resume-all")
    def resume_all(request: Request):
        for job in downloads.active():
            if job.state == "paused":
                downloads.resume(job.id)
        return RedirectResponse(back_to(request, "/downloads"), status_code=303)

    @app.get("/jobs/cancel-all")
    def ask_cancel_all(request: Request):
        jobs = downloads.active()
        if not jobs:
            return RedirectResponse("/downloads", status_code=303)
        got = sum(f.done for j in jobs for f in j.files.values() if f.state != "done")
        return page(request, "ask_cancel.html", title="Cancel every download?", active="/downloads",
                    job=None, jobs=jobs, got=got, back=back_to(request, "/downloads"), all=True)

    @app.post("/jobs/cancel-all")
    def cancel_all(request: Request, back: str = Form("/downloads")):
        downloads.stop_all("cancel")
        return RedirectResponse(_local(back, "/downloads"), status_code=303)

    @app.post("/jobs/clear")
    def clear_finished(request: Request):
        downloads.clear_finished()
        return RedirectResponse(back_to(request, "/downloads"), status_code=303)

    # -- the Files page --
    @app.get("/files")
    def show_files(request: Request, q: str = "", show: str = "all", sort: str = "system", id: str = "",
                   open: str = "", done: str = "", n: int = 0, freed: int = 0):
        ctx = filespage.listing(backend, backend.os_settings(), verifier, downloads, q[:100], show[:20],
                                sort[:20], id[:60])
        ctx.update(opened=open[:60], done=done[:20], n=n, freed=freed, error="")
        if request.headers.get("hx-request"):     # the page refreshing itself (verify, downloads)
            return templates.TemplateResponse(request, "_files.html", ctx)
        return page(request, "files.html", title="Files", active="/files", **ctx)

    @app.post("/files/verify")
    def verify_all(request: Request):
        verifier.start()
        return RedirectResponse(back_to(request, "/files"), status_code=303)

    BUSY = ("OS Tracker's command line is working on the collection. Try again when it has finished.")

    @app.get("/files/trim")
    def ask_trim(request: Request):
        settings_now = backend.os_settings()
        todo = sorted(filespage.trim_preview(backend, settings_now).items())
        names = {eid: (backend.entries.get(eid) or {}).get("name", eid) for (eid, _, _), _ in todo}
        return page(request, "ask_files.html", title="Trim now?", active="/files", action="trim",
                    todo=[(names[eid], line, version, size) for (eid, line, version), size in todo],
                    size=sum(n for _, n in todo), going=bool(downloads.active()), back=back_to(request, "/files"))

    @app.post("/files/trim")
    def trim_now(request: Request):
        if downloads.active():
            return page(request, "ask_files.html", status=409, title="Not now", active="/files",
                        error="Trim waits until nothing is downloading: a download may be moving files "
                              "into the archive.", back="/files")
        try:
            gone = filespage.trim(backend)
        except T.FolderBusy:
            return page(request, "ask_files.html", status=409, title="Not now", active="/files", error=BUSY,
                        back="/files")
        size = sum(g[3] for g in gone)
        activity.add(f"Trim now: removed {len(gone)} old version{'' if len(gone) == 1 else 's'}"
                     + (f", freed {catalogue.human(size)}" if size else ""))
        return RedirectResponse(f"/files?done=trim&n={len(gone)}&freed={size}", status_code=303)

    def stored_or_404(eid, path):
        folder = filespage.folder_of(backend, eid)
        if folder is None:
            return None, None, PlainTextResponse("That system has no files.", status_code=404)
        stored = T.stored_files(folder)
        if not path:
            return folder, stored, None
        f = next((f for f in stored.files if f.path == path), None)
        if f is None:
            return folder, stored, PlainTextResponse("No such file.", status_code=404)
        return folder, stored, None

    @app.get("/files/delete")
    def ask_delete(request: Request, id: str = "", path: str = "", all: str = ""):
        folder, stored, refused = stored_or_404(id, "" if all else path)
        if refused is not None:
            return refused
        name = (backend.entries.get(id) or {}).get("name", id)
        if all:
            picked = filespage.shown_files(stored)
        else:
            picked = [f for f in stored.files if f.path == path]
            if not picked:
                return PlainTextResponse("No such file.", status_code=404)
        return page(request, "ask_files.html", title=f"Delete {'every file of ' + name if all else 'a file'}?",
                    active="/files", action="delete", eid=id, sysname=name, path=path, all=bool(all),
                    picked=picked, size=stored.size if all else sum(f.size for f in picked), followed=id in backend.followed(),
                    going=downloads.active_for(id) is not None, back=back_to(request, "/files"))

    @app.post("/files/delete")
    def delete_files(request: Request, id: str = Form(""), path: str = Form(""), all: str = Form(""),
                     unfollow: str = Form(""), back: str = Form("/files")):
        _folder, _stored, refused = stored_or_404(id, "" if all else path)
        if refused is not None:
            return refused
        if not all and not path:
            return PlainTextResponse("No such file.", status_code=404)
        name = (backend.entries.get(id) or {}).get("name", id)
        if downloads.active_for(id) is not None:
            return page(request, "ask_files.html", status=409, title="Not now", active="/files",
                        error=f"{name} is downloading. Cancel its download on the Downloads page first, "
                              "or wait until it has finished.", back="/files")
        try:
            n, size = filespage.delete(backend, id, path, everything=bool(all))
        except T.FolderBusy:
            return page(request, "ask_files.html", status=409, title="Not now", active="/files", error=BUSY,
                        back="/files")
        except FileNotFoundError:
            return PlainTextResponse("No such file.", status_code=404)
        what = f"{n} file{'' if n == 1 else 's'}" if all else path.rsplit("/", 1)[-1]
        activity.add(f"{name}: deleted {what} ({catalogue.human(size) or '0 B'})")
        if unfollow and id in backend.followed():
            follow.unfollow(backend, id)
            activity.add(f"{name}: no longer followed", log=False)
        back = urlsplit(_local(back, "/files"))
        query = [(k, v) for k, v in parse_qsl(back.query) if k not in ("done", "n", "freed")]
        query += [("done", "delete"), ("n", str(n)), ("freed", str(size))]
        return RedirectResponse(f"{back.path}?{urlencode(query)}", status_code=303)

    # -- Settings --
    def when(ts):
        """A time for the page: "today 04:00", "tomorrow 04:00", "2026-12-08 04:00"."""
        if not ts:
            return ""
        tz = schedule.zone()[0]
        t = datetime.fromtimestamp(float(ts), tz)
        today = datetime.fromtimestamp(clock(), tz).date()
        day = {0: "today", 1: "tomorrow", -1: "yesterday"}.get((t.date() - today).days, t.strftime("%Y-%m-%d"))
        return f"{day} {t.strftime('%H:%M')}"

    def settings_page(request, status=200, saved="", error="", token_error="", form=None):
        ctx = settingspage.context(backend, prefs, sched)
        if form is not None:                   # a refused form shows what was sent
            ctx["schedule"] = {"on": form.get("schedule_on") == "on", "time": str(form.get("time", ""))[:5],
                               "trim": form.get("trim") == "on"}
        state = sched.state()
        nxt = sched.next_run()
        _tz, tz_name, tz_set = schedule.zone()
        return page(request, "settings.html", status=status, title="Settings", active="/settings",
                    saved=saved, error=error, token_error=token_error, **ctx,
                    next_run=when(nxt) if nxt else "", running=sched.running,
                    last_run=when(state.get("last_run")), last_result=state.get("last_result", ""),
                    tz_name=tz_name, tz_set=tz_set, disk=settingspage.disk(backend),
                    trims=filespage.trim_preview(backend, backend.os_settings()),
                    programs=settingspage.signature_programs(), folders=settingspage.folders(backend),
                    mirrors=settingspage.mirrors(backend),
                    token_env=token.from_env(), token_saved=token.saved(), token_result=token.result,
                    token_checking=token.checking, token_url=T.token_create_url(), token_env_name=T.TOKEN_ENV,
                    about=settingspage.about(backend), signed_in=current_user(request))

    @app.get("/settings")
    def show_settings(request: Request, saved: str = ""):
        return settings_page(request, saved=saved[:20])

    @app.post("/settings")
    async def save_settings(request: Request):
        form = await request.form()
        try:
            changed = settingspage.save(backend, prefs, form)
        except settingspage.FormError as e:
            return settings_page(request, status=400, error=str(e), form=form)
        if changed:
            sched.armed()
            s = sched.settings()
            activity.add("Schedule: " + (f"every day at {s['time']}" + (", then trim old versions" if s["trim"] else "")
                                         if s["on"] else "off"), log=False)
        return RedirectResponse("/settings?saved=settings", status_code=303)

    @app.post("/settings/run")
    def run_now(request: Request):
        sched.run_now()
        return RedirectResponse("/downloads", status_code=303)

    @app.post("/settings/token")
    def save_token(request: Request, token_text: str = Form("", alias="token")):
        if token.from_env():
            return PlainTextResponse(f"The token is set in the container's settings ({T.TOKEN_ENV}).",
                                     status_code=409)
        try:
            token.save(token_text[:300])
        except settingspage.FormError as e:
            return settings_page(request, status=400, token_error=str(e))
        except OSError as e:
            return settings_page(request, status=500, token_error=f"Couldn't save the token: {e}")
        activity.add("GitHub token saved", log=False)
        token.wait(8)                         # GitHub's answer, usually in a second
        return RedirectResponse("/settings?saved=token#token", status_code=303)

    @app.post("/settings/token/test")
    def test_token(request: Request):
        token.check()
        token.wait(8)
        return RedirectResponse("/settings#token", status_code=303)

    @app.post("/settings/token/remove")
    def remove_token(request: Request):
        if token.from_env():
            return PlainTextResponse(f"The token is set in the container's settings ({T.TOKEN_ENV}).",
                                     status_code=409)
        token.remove()
        activity.add("GitHub token removed", log=False)
        return RedirectResponse("/settings?saved=token-removed#token", status_code=303)

    def folder_or_404(kind):
        return next((f for f in settingspage.folders(backend) if f.kind == kind), None)

    def folder_page(request, f, status=200, error="", path=""):
        return page(request, "folder.html", status=status, title=f"{f.name} folder", active="/settings",
                    folder=f, error=error, path=path, default=str(backend.root / f.kind),
                    busy=bool(downloads.active()) or verifier.running or sched.running)

    @app.get("/settings/folder/{kind}")
    def ask_folder(request: Request, kind: str):
        f = folder_or_404(kind)
        if f is None:
            return PlainTextResponse("No such kind.", status_code=404)
        return folder_page(request, f)

    @app.post("/settings/folder/{kind}")
    def change_folder(request: Request, kind: str, path: str = Form(""), default: str = Form(""),
                      move: str = Form("move")):
        f = folder_or_404(kind)
        if f is None:
            return PlainTextResponse("No such kind.", status_code=404)
        path = "" if default else path.strip()
        if not default and not path:
            return folder_page(request, f, 400, "Give a folder.", path)
        if downloads.active() or verifier.running or sched.running:
            return folder_page(request, f, 409, "Something is downloading or being verified: change the "
                               "folder when it has finished.", path)
        try:
            settingspage.change_folder(backend, kind, path, move == "move", activity)
        except settingspage.FormError as e:
            return folder_page(request, f, 400, str(e), path)
        except T.FolderBusy:
            return folder_page(request, f, 409, BUSY, path)
        except (OSError, FileExistsError) as e:
            return folder_page(request, f, 500, f"Nothing more was moved: {e}", path)
        return RedirectResponse("/settings?saved=folder#folders", status_code=303)

    # -- live updates: the Downloads page, the Catalogue's bottom line, the top bar's count --
    @app.get("/events")
    async def events(request: Request):
        """Server-Sent Events: the queue and the activity log, sent again when they change (at
        most twice a second), and "catalogue" when release results change (a download
        finished). Ends after a while; the browser reconnects at once, which also checks the
        sign-in again."""
        async def stream():
            seen, beat = (-1, -1, checker.version, verifier.version), time.monotonic()
            ends = time.monotonic() + app.state.live_seconds
            yield "retry: 3000\n\n"
            while True:
                now = (downloads.version, activity.version, checker.version, verifier.version)
                if now != seen:
                    ctx = downloadview.context(downloads, activity)
                    if now[0] != seen[0]:
                        yield _sse("jobs", {
                            "html": templates.get_template("_jobs.html").render(ctx),
                            "footer": templates.get_template("_footer.html").render(ctx),
                            "summary": ctx["summary"], "count": ctx["count"], "going": ctx["going"]})
                    if now[1] != seen[1]:
                        yield _sse("activity", {"html": templates.get_template("_activity.html").render(ctx)})
                    if now[2] != seen[2]:
                        yield _sse("catalogue", {})
                    if now[3] != seen[3] or now[2] != seen[2]:
                        yield _sse("files", {})
                    seen, beat = now, time.monotonic()
                elif time.monotonic() - beat > 15:
                    yield ": still here\n\n"
                    beat = time.monotonic()
                if time.monotonic() >= ends or await request.is_disconnected():
                    return
                await asyncio.sleep(0.5)
        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")
    # Outermost: behind a trusted reverse proxy, the real visitor's address (X-Forwarded-For)
    # and the scheme (X-Forwarded-Proto) count, so the lock-out counts each visitor on their own
    app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=settings.trusted_proxies)
    return app


def _local(path: str, fallback: str) -> str:
    """Only a page of this site (a form's "back" field)."""
    return path if path.startswith("/") and not path.startswith(("//", "/\\")) else fallback


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"
