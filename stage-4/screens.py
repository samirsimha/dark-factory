"""The browser screens: static files from ui/, and which requests get them."""
import os

from aiohttp import web

UI_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui")
UI_TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}
_SCREENS = ("/", "/contested", "/signup", "/login")


def _load():
    files = {}
    for name in os.listdir(UI_DIR):
        kind = UI_TYPES.get(os.path.splitext(name)[1])
        if kind:
            with open(os.path.join(UI_DIR, name), "rb") as fh:
                files[name] = (fh.read(), kind)
    return files


UI = _load()


def ui_file(name):
    body, kind = UI[name]
    return web.Response(body=body, content_type=kind, charset="utf-8", headers={
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


def is_screen(path):
    if path in _SCREENS:
        return True
    # a dossier's history and values are API only: JSON whatever Accept says
    return (path.startswith("/dossiers/") and len(path) > 10
            and path[10:].partition("/")[2] not in ("history", "values"))


def answer(request):
    """The UI response for a GET that asks for the browser, else None."""
    path = request.rel_url.path
    if path.startswith("/ui/") and path[4:] in UI:
        return ui_file(path[4:])
    if is_screen(path) and any("text/html" in a.lower() for a in request.headers.getall("Accept", [])):
        return ui_file("index.html")
    return None


@web.middleware
async def shared_route_headers(request, handler):
    """HTML and JSON share the dossier URL: neither may be served from a cache for the other."""
    response = await handler(request)
    if request.method in ("GET", "HEAD") and is_screen(request.rel_url.path):
        response.headers["Vary"] = "Accept"
        response.headers["Cache-Control"] = "no-store"
    return response
