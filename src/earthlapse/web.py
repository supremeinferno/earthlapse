"""earthlapse in the browser: `earthlapse web` opens a page that runs on this computer.

The page asks for a place, shows how the download is going, and then every year of the finished
timelapse, with the saved file to download. It listens on 127.0.0.1 by default
and turns away requests that another website sent through the visitor's browser.

The same page, with a globe to pick places from, is the project's website. There it reads `places.json`
and picture files made earlier (see site/build.py) in place of this server's answers, so `place_data`
writes both. What a visitor searches for there is made in their browser, by site/search/worker.js.
"""

from __future__ import annotations

import errno
import io
import ipaddress
import json
import os
import re
import secrets
import sys
import threading
import urllib.error
import urllib.parse
import webbrowser
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
from PIL import Image

from . import __version__
from .cache import Cache
from .pipeline import (
    FORMATS,
    PLANETARY_SOURCE,
    WASHED_OUT,
    NothingToShow,
    Plan,
    Result,
    make_plan,
    make_timelapse,
    output_folder,
    percent_done,
    slugify,
    stage_text,
)
from .place import PlaceNotFound, PlaceSearchFailed
from .render import resize
from .stac import month_label
from .timelapse import Progress

PORT = 8765  # tried first, so the address stays the same from one day to the next
PICTURE_WIDTH = 1200  # the widest picture the page shows
KEPT = 12  # finished timelapses whose pictures stay in memory, 1 to 3 MB each
MAX_REQUEST = 10_000  # bytes; the form sends about 200
MAX_READ = 1_000_000  # read this much even of a request that gets refused: see `do_POST`

PAGE = Path(__file__).parent / "page"
PAGE_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/page.css": ("page.css", "text/css; charset=utf-8"),
    "/page.js": ("page.js", "text/javascript; charset=utf-8"),
    "/theme.js": ("theme.js", "text/javascript; charset=utf-8"),
}
FILE_TYPES = {".mp4": "video/mp4", ".gif": "image/gif", ".webp": "image/webp"}
FILE_WIDTHS = {".mp4": 1080}  # what social media shows videos at; the others keep the command line's 720
POINT = re.compile(r"\s*-?\d+(\.\d+)?\s*,\s*-?\d+(\.\d+)?\s*")  # "18.99, 73.07" typed as the place

# The pipeline's messages name command-line flags; the page has fields for these.
_FIELD_NAMES = {
    " (use --size to change)": " (choose a size to change that)",
    "--from": "the first year",
    "--to": "the last year",
    "--center LAT,LON": "a point (latitude, longitude)",
    "--center": "the point",
    "--months": "the months",
    "--size": "the size",
    "The same command again": "Making it again",
}


def for_page(text: str) -> str:
    for flag, name in _FIELD_NAMES.items():
        text = text.replace(flag, name)
    return text[:1].upper() + text[1:]


def picture_bytes(rgb: np.ndarray, width: int = PICTURE_WIDTH, quality: int = 85) -> bytes:
    """One year's picture for the page, never wider than it really is."""
    buffer = io.BytesIO()
    Image.fromarray(resize(rgb, min(width, rgb.shape[1]))).save(buffer, "WEBP", quality=quality, method=4)
    return buffer.getvalue()


def place_data(result: Result, picture_url: Callable[[int], str]) -> dict:
    """What the page needs to show a finished timelapse, here and on the website."""
    plan, area = result.plan, result.plan.area
    lat, lon = area.center
    height, width = result.pictures[0].shape[:2]
    years = [
        {
            "year": frame.year,
            "picture": picture_url(frame.year),
            "passes": int(frame.composite.passes),
            "cloudy": round(float(frame.composite.filled), 3),  # share only ever seen through cloud
            "unfinished": plan.unfinished(frame.year),
        }
        for frame in result.frames
        if frame.composite is not None
    ]
    notes = [for_page(note) for note in plan.notes if not note.startswith("Found ")]
    if plan.catalogue.planetary:
        notes.append(PLANETARY_SOURCE)
    if result.washed_out:
        notes.append(for_page(WASHED_OUT))
    return {
        "title": area.label,
        "matched": area.found or None,
        "center": [round(lat, 5), round(lon, 5)],
        "size_km": [round(side, 2) for side in result.box_km()],
        "pixel_m": float(plan.grid.resolution),
        "shape": [int(width), int(height)],
        "months": month_label(plan.months),
        "years": years,
        "skipped": [{"year": f.year, "why": f.note} for f in result.frames if f.composite is None],
        "notes": notes,
        "credit": result.credit,
    }


def file_name(plan: Plan, ext: str) -> Path:
    """The same place is easily made again here for other months or another size, so both go in the name."""
    side = plan.grid.width * plan.grid.resolution / 1000
    months = month_label(plan.months).lower().replace("–", "-")
    return output_folder() / f"{slugify(plan.area.label)}_{plan.years[0]}-{plan.years[-1]}_{months}_{round(side, 1):g}km{ext}"


def explain(error: BaseException, place: str) -> str:
    """What went wrong, for someone looking at the page."""
    if isinstance(error, PlaceNotFound):
        return (
            f"OpenStreetMap has no place called “{place}”. Add the city or country, or type the point "
            "as latitude, longitude, for example 18.99, 73.07."
        )
    if isinstance(error, PlaceSearchFailed):
        setting = f" Or {error.server_advice()}." if error.other_server else ""
        return f"{error} Type the point as latitude, longitude instead, for example 18.99, 73.07: that needs no search.{setting}"
    if isinstance(error, NothingToShow):
        return "No year had a usable picture of this place. Try other months, or a later first year."
    if isinstance(error, ValueError):
        return for_page(str(error)).rstrip(".") + "."
    if isinstance(error, (urllib.error.URLError, TimeoutError, ConnectionError)):
        return (
            "Couldn't reach the satellite pictures or OpenStreetMap. Check the internet connection, then try "
            "again: what has been downloaded is kept."
        )
    return f"Something went wrong: {type(error).__name__}: {error}"


@dataclass
class Order:
    """What the form asked for, checked."""

    place: str
    title: str | None  # printed on the pictures of a point; a name brings its own
    center: str | None
    size: str
    first: int
    last: int | None
    months: str
    ext: str

    @classmethod
    def read(cls, form: object) -> Order:
        if not isinstance(form, dict):
            raise ValueError("the request isn't a form")
        texts = {}
        for name, default in (("place", ""), ("title", ""), ("size", "auto"), ("months", "auto"), ("format", "mp4")):
            value = form.get(name) or default
            if not isinstance(value, str) or len(value) > 200:
                raise ValueError(f"can't read {name}")
            texts[name] = value.strip()
        years = {}
        for name in ("from", "to"):
            value = form.get(name)
            if value is not None and (isinstance(value, bool) or not isinstance(value, int)):
                raise ValueError(f"can't read the year in “{name}”")
            years[name] = value
        if not texts["place"]:
            raise ValueError("type the name of a place first")
        ext = f".{texts['format']}"
        if ext not in FORMATS:
            raise ValueError("the file can be an MP4, a GIF or a WebP")
        point = texts["place"].replace(" ", "") if POINT.fullmatch(texts["place"]) else None
        return cls(texts["place"], texts["title"] or None, point, texts["size"], years["from"] or 2017, years["to"], texts["months"], ext)


@dataclass
class Job:
    order: Order
    id: str = field(default_factory=lambda: secrets.token_urlsafe(9))
    progress: Progress = field(default_factory=Progress)
    plan: Plan | None = None
    data: dict | None = None  # the finished timelapse, as the page wants it
    pictures: dict[int, bytes] = field(default_factory=dict)
    path: Path | None = None
    future: Future | None = None

    def build(self, log: Callable[[str], None], claim: Callable[[Path, tuple], Path]) -> None:
        order, cache = self.order, Cache()
        self.progress.begin("finding the place", 1)
        named = order.title if order.center else order.place
        self.plan = make_plan(named, order.center, None, order.size, order.first, order.last, order.months, cache, log)
        result = make_timelapse(
            self.plan,
            cache,
            log,
            out=claim(file_name(self.plan, order.ext), (self.plan.grid.signature(), *self.plan.years, *self.plan.months)),
            width=FILE_WIDTHS.get(order.ext, 720),
            progress=self.progress,
        )
        self.pictures = {year: picture_bytes(rgb) for year, rgb in zip(result.shown, result.pictures)}
        self.path = result.path
        self.data = {
            "id": self.id,
            **place_data(result, lambda year: f"pictures/{self.id}/{year}.webp"),
            "file": {
                "url": f"files/{self.id}",
                "name": result.path.name,
                "folder": str(result.path.parent),
                "megabytes": round(result.size_bytes / 1e6, 1),
            },
        }

    def state(self) -> dict:
        found = self.plan.area if self.plan else None
        about = {"id": self.id, "asked": self.order.place, "matched": (found.found or None) if found else None}
        if self.future is None or not self.future.done():
            if self.future is None or not self.future.running():
                return {**about, "status": "queued", "percent": 0, "stage": "waiting for the one before it"}
            return {**about, "status": "running", "percent": round(percent_done(self.progress)), "stage": stage_text(self.progress)}
        error = self.future.exception()
        if error is not None:
            return {**about, "status": "failed", "error": explain(error, self.order.place)}
        return {**about, "status": "done", "percent": 100, "place": self.data}


def _log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows this setting would let a second copy share the first one's port.
    allow_reuse_address = os.name != "nt"

    def __init__(self, port: int, log: Callable[[str], None] = _log, *,
                 host: str = "127.0.0.1", allowed_host: str | None = None) -> None:
        bind = ipaddress.IPv4Address(host)
        if not bind.is_loopback and not allowed_host:
            raise ValueError("set --allowed-host to the name or address you will use in your browser")
        if allowed_host is not None:
            labels = allowed_host.split(".")
            if len(allowed_host) > 253 or not all(
                re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label) for label in labels
            ):
                raise ValueError("--allowed-host needs a host name or IPv4 address without a scheme or port")
        super().__init__((str(bind), port), Handler)
        self._name = (allowed_host or str(bind)).lower()
        self._local = bind.is_loopback and allowed_host is None
        self.log = log
        self.jobs: dict[str, Job] = {}
        self._files: dict[Path, tuple] = {}  # which timelapse each file written since the start holds
        self._lock = threading.Lock()
        # One build at a time. Each already downloads in parallel; two at once would only compete.
        self._builder = ThreadPoolExecutor(max_workers=1, thread_name_prefix="earthlapse-build")

    @property
    def address(self) -> str:
        return f"http://{self._name}:{self.server_port}/"

    @property
    def names(self) -> set[str]:
        """What this server is called in a request that really comes from its own page."""
        hosts = {self._name, "localhost"} if self._local else {self._name}
        names = {f"{name}:{self.server_port}" for name in hosts}
        return names | hosts if self.server_port == 80 else names

    def start(self, order: Order) -> Job:
        job = Job(order)
        with self._lock:
            finished = [key for key, old in self.jobs.items() if old.future and old.future.done()]
            for key in finished[: max(0, len(finished) - KEPT + 1)]:
                del self.jobs[key]  # its file stays in the output folder
            self.jobs[job.id] = job
            job.future = self._builder.submit(job.build, self.log, self._claim)
        return job

    def _claim(self, path: Path, holds: tuple) -> Path:
        """`path`, or with a number added if an earlier timelapse of this session is in it: its
        Download button must keep giving that one. Called by the one builder thread only."""
        free, number = path, 2
        while self._files.get(free, holds) != holds:
            free, number = path.with_stem(f"{path.stem}-{number}"), number + 1
        self._files[free] = holds
        return free

    def handle_error(self, request: object, client_address: object) -> None:
        """A reload or a cancelled download drops the connection halfway; that is no error of ours."""
        if not isinstance(sys.exception(), ConnectionError):
            super().handle_error(request, client_address)

    def finished(self) -> list[dict]:
        with self._lock:
            return [job.data for job in self.jobs.values() if job.data and job.future and job.future.done()]

    def busy(self) -> bool:
        with self._lock:
            return any(job.future and not job.future.done() for job in self.jobs.values())


class Handler(BaseHTTPRequestHandler):
    server: Server
    server_version = f"earthlapse/{__version__}"
    sys_version = ""
    timeout = 60  # seconds, for a connection that sends nothing

    def log_message(self, format: str, *args: object) -> None:
        """One line per request would bury the build's messages."""

    def _send(self, status: int, body: bytes, kind: str, headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cache-Control", "no-store")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, data: object) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _from_here(self) -> bool:
        """Did this computer's own page send the request? A website that points its own name at
        127.0.0.1 gives itself away in Host, and one that posts here from its page in Origin."""
        origin = self.headers.get("Origin")
        ours = self.headers.get("Host", "").lower() in self.server.names
        if ours and (origin is None or origin.lower() in {f"http://{name}" for name in self.server.names}):
            return True
        self._json(403, {"error": "Use the address printed by earthlapse web."})
        return False

    def do_GET(self) -> None:
        if not self._from_here():
            return
        path = urllib.parse.urlsplit(self.path).path
        if path in PAGE_FILES:
            name, kind = PAGE_FILES[path]
            return self._send(200, (PAGE / name).read_bytes(), kind)
        if path == "/places.json":
            return self._json(200, {"app": True, "version": __version__, "places": self.server.finished()})
        parts = path.strip("/").split("/")
        job = self.server.jobs.get(parts[1]) if len(parts) > 1 else None
        if job and parts[0] == "timelapses" and len(parts) == 2:
            return self._json(200, job.state())
        if job and parts[0] == "files" and len(parts) == 2 and job.path and job.path.is_file():
            # Only the path this job wrote is ever read: nothing in the address names a file.
            name = urllib.parse.quote(job.path.name)
            return self._send(
                200, job.path.read_bytes(), FILE_TYPES[job.path.suffix.lower()], {"Content-Disposition": f"attachment; filename={name}"}
            )
        if job and parts[0] == "pictures" and len(parts) == 3:
            picture = job.pictures.get(int(parts[2][:4])) if re.fullmatch(r"\d{4}\.webp", parts[2]) else None
            if picture:
                return self._send(200, picture, "image/webp")
        return self._json(404, {"error": "Nothing here. earthlapse may have been restarted since: make the timelapse again."})

    do_HEAD = do_GET

    def do_POST(self) -> None:
        # Read first, even what gets refused: closing with unread data can cut the answer off on Windows.
        length = self.headers.get("Content-Length", "")
        body = self.rfile.read(min(int(length), MAX_READ)) if re.fullmatch(r"[0-9]{1,18}", length) else b""
        if not self._from_here():
            return
        if self.path != "/timelapses":
            return self._json(404, {"error": "Nothing here."})
        # A form on another website can't send this type without the browser asking us first.
        if self.headers.get_content_type() != "application/json":
            return self._json(415, {"error": "Send JSON."})
        if len(body) > MAX_REQUEST:
            return self._json(413, {"error": "That's too long."})
        try:
            order = Order.read(json.loads(body))
        except ValueError as error:  # bad JSON is one too
            return self._json(400, {"error": for_page(str(error)).rstrip(".") + "."})
        return self._json(202, self.server.start(order).state())


def serve(port: int | None = None, browser: bool = True, *,
          host: str = "127.0.0.1", allowed_host: str | None = None) -> int:
    try:
        try:
            server = Server(PORT if port is None else port, host=host, allowed_host=allowed_host)
        except OSError as error:
            # Windows can reserve the default port without a listener.
            if port is not None or error.errno not in (errno.EADDRINUSE, errno.EACCES):
                raise
            server = Server(0, host=host, allowed_host=allowed_host)
    except ValueError as error:
        print(f"earthlapse: {error}", file=sys.stderr)
        return 2
    except (OSError, OverflowError) as error:  # taken, not allowed, or no port number at all
        print(f"earthlapse: can't use port {PORT if port is None else port} on {host}: {getattr(error, 'strerror', None) or error}", file=sys.stderr)
        return 2
    _log(f"earthlapse is running at {server.address}")
    _log(f"Timelapses are saved in {output_folder()}. Press Ctrl+C here to stop.")
    if browser:
        threading.Thread(target=webbrowser.open, args=(server.address,), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    server.server_close()
    _log("Stopped.")
    if server.busy():
        # Python would wait here for every download under way. They are safe to drop: the cache
        # only ever holds whole files, and the next run carries on from it.
        sys.stderr.flush()
        os._exit(0)
    return 0
