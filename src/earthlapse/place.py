"""Turn what you typed (a place name, a point, or a box) into an area on the map."""

from __future__ import annotations

import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, replace

from . import __version__
from .cache import Cache, make_key

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
# Its rules (operations.osmfoundation.org/policies/nominatim) give everyone using earthlapse one
# search a second between them, and ask that an app can move to another server without a new
# release. This setting lets each user move; it can't move every copy at once.
SERVER_SETTING = "EARTHLAPSE_NOMINATIM_URL"
SEARCH_TIMEOUT_S = 30
MATCHES = 5  # more than one, since the first isn't always the place that was meant: see _best
CITIES = ("city", "town")  # as its answers call them
# OpenStreetMap's geocoder asks every app to name itself in the User-Agent.
USER_AGENT = f"earthlapse/{__version__} (open-source satellite timelapse tool)"

METRES_PER_DEGREE = 111_320.0
POINT_SIDE_M = 6_000.0  # a place with no outline (a single point) gets a box this wide
MIN_SIDE_M = 4_000.0  # 400 pixels at 10 m: smaller looks blurry, and changes need surroundings for context
MAX_SIDE_M = 25_000.0  # bigger boxes get slow and lose detail; --size can still ask for more
PADDING = 0.15  # breathing room on each side of a place's outline


class PlaceNotFound(Exception):
    pass


class PlaceSearchFailed(Exception):
    """The place search gave no answer. An area given as a center or a box needs no search."""

    def __init__(self, message: str, other_server: bool = False):
        super().__init__(message)
        self.other_server = other_server  # the server came from the setting, not OpenStreetMap's own

    def server_advice(self) -> str:
        if self.other_server:
            return f"check the address in {SERVER_SETTING}"
        return f"name another Nominatim server in {SERVER_SETTING}"


@dataclass(frozen=True)
class Area:
    """A box on the map in longitude/latitude degrees, plus a short name to print on frames."""

    label: str
    west: float
    south: float
    east: float
    north: float
    found: str = ""  # what OpenStreetMap matched for a place name, so a wrong match can be spotted


    @property
    def bbox(self) -> tuple[float, float, float, float]:
        return (self.west, self.south, self.east, self.north)

    @property
    def center(self) -> tuple[float, float]:
        """(latitude, longitude) of the middle of the box."""
        return ((self.south + self.north) / 2, (self.west + self.east) / 2)

    def size_m(self) -> tuple[float, float]:
        """Rough (width, height) in metres."""
        lat = self.center[0]
        width = (self.east - self.west) * METRES_PER_DEGREE * math.cos(math.radians(lat))
        return width, (self.north - self.south) * METRES_PER_DEGREE


def parse_size(text: str) -> float:
    """'8km' -> 8000, '500m' -> 500, '8' -> 8000 (a plain number means kilometres)."""
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?|\.\d+)\s*(km|m)?\s*", text.lower())
    if not match:
        raise ValueError(f"can't read size {text!r}: try 8km or 500m")
    value = float(match.group(1))
    metres = value if match.group(2) == "m" else value * 1000
    if metres <= 0:
        raise ValueError("size must be more than 0")
    return metres


def _numbers(text: str, count: int, what: str) -> list[float]:
    try:
        values = [float(v) for v in text.replace(" ", "").split(",")]
    except ValueError:
        values = []
    if len(values) != count:
        raise ValueError(f"{what} needs {count} numbers separated by commas, got {text!r}")
    return values


def parse_center(text: str) -> tuple[float, float]:
    lat, lon = _numbers(text, 2, "--center LAT,LON")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError(f"--center {text!r} is off the map: latitude first, then longitude")
    return lat, lon


def parse_bbox(text: str) -> tuple[float, float, float, float]:
    west, south, east, north = _numbers(text, 4, "--bbox W,S,E,N")
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError(f"--bbox {text!r} is not west,south,east,north in degrees")
    return west, south, east, north


def square_around(lat: float, lon: float, side_m: float, label: str) -> Area:
    """A square box side_m metres wide, centred on (lat, lon)."""
    half_lat = side_m / 2 / METRES_PER_DEGREE
    half_lon = side_m / 2 / (METRES_PER_DEGREE * max(math.cos(math.radians(lat)), 0.01))
    return Area(label, lon - half_lon, lat - half_lat, lon + half_lon, lat + half_lat)


def fit_side(width_m: float, height_m: float) -> tuple[float, str | None]:
    """How wide a square to draw around a place outline of this size, plus a note if we had to shrink it."""
    longest = max(width_m, height_m)
    if longest < 500:  # basically a point
        return POINT_SIDE_M, None
    side = longest * (1 + 2 * PADDING)
    if side > MAX_SIDE_M:
        note = (
            f"the place is about {longest / 1000:.0f} km across, so this shows the "
            f"{MAX_SIDE_M / 1000:.0f} km around its centre (use --size to change)"
        )
        return MAX_SIDE_M, note
    return max(side, MIN_SIDE_M), None


_turn = threading.Lock()
_last_asked = 0.0


def _wait_turn() -> None:
    """OpenStreetMap's geocoder allows each app one question per second. The MCP server can get
    several calls at once, so every lookup in this process waits its turn here."""
    global _last_asked
    with _turn:
        wait = _last_asked + 1.0 - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_asked = time.monotonic()


def search_url() -> str:
    """OpenStreetMap's own server, unless the setting names another Nominatim server's search address
    (which may carry parameters of its own, such as a key)."""
    return os.environ.get(SERVER_SETTING, "").strip() or NOMINATIM_URL


def _search(query: str) -> list:
    """Ask the place search about one name. Anything but a list of matches is a PlaceSearchFailed,
    except a missing or dropped connection, which stays a plain network problem. Messages never show a
    server address from the setting, since it can hold a key."""
    base = search_url()
    other = base != NOMINATIM_URL
    server = f"The place search in {SERVER_SETTING}" if other else "OpenStreetMap's place search"
    if not base.startswith(("https://", "http://")):
        raise PlaceSearchFailed(f"{SERVER_SETTING} has to be a web address starting with https://.", other)
    base = base.rstrip("?&")
    params = urllib.parse.urlencode({"q": query, "format": "jsonv2", "limit": MATCHES, "accept-language": "en"})
    url = f"{base}{'&' if '?' in base else '?'}{params}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    slow = f"{server} didn't answer within {SEARCH_TIMEOUT_S} seconds."
    try:
        with urllib.request.urlopen(request, timeout=SEARCH_TIMEOUT_S) as response:
            results = json.load(response)
    except urllib.error.HTTPError as error:
        status = f"HTTP {error.code} {error.reason or ''}".strip()
        if error.code in (403, 429) and not other:
            raise PlaceSearchFailed(
                f"{server} turned the request away ({status}). It's a free server, and everyone using "
                "earthlapse shares one small allowance on it."
            ) from error
        verb = "turned the request away" if error.code in (401, 403, 429) else "isn't working right now"
        raise PlaceSearchFailed(f"{server} {verb} ({status}).", other) from error
    except urllib.error.URLError as error:
        if isinstance(error.reason, TimeoutError):
            raise PlaceSearchFailed(slow, other) from error
        raise  # no connection at all
    except TimeoutError as error:
        raise PlaceSearchFailed(slow, other) from error
    except ValueError as error:  # a web page or a message, not JSON
        raise PlaceSearchFailed(f"{server} sent back something that isn't a search answer.", other) from error
    if not isinstance(results, list):
        raise PlaceSearchFailed(f"{server} sent back something that isn't a search answer.", other)
    return results


def _outline(match: dict) -> Area:
    south, north, west, east = (float(v) for v in match["boundingbox"])
    return Area(match.get("name") or match["display_name"].split(",")[0], west, south, east, north)


def _best(matches: list[dict]) -> dict:
    """The first match, unless it is an area too big to show whole and a city or town of the same
    name lies in it: "Patiala" is a district 93 km across before it is a city."""
    first = matches[0]
    area = _outline(first)
    across = max(area.size_m())
    if across * (1 + 2 * PADDING) <= MAX_SIDE_M:
        return first
    for match in matches[1:]:
        if (
            match.get("addresstype") in CITIES
            and match.get("name") == first.get("name")
            and area.south <= float(match["lat"]) <= area.north
            and area.west <= float(match["lon"]) <= area.east
            and max(_outline(match).size_m()) < across
        ):
            return match
    return first


def geocode(query: str, cache: Cache) -> dict:
    """Look a place name up in OpenStreetMap (Nominatim). Answers are cached, so each name is asked once."""
    key = make_key("nominatim-v3", query.strip().lower())
    hit = cache.get_json("geocode", key)
    if hit is not None:
        return hit
    _wait_turn()
    results = _search(query)
    if not results:
        raise PlaceNotFound(f"OpenStreetMap doesn't know {query!r}. Try a fuller name, or --center LAT,LON")
    match = _best(results)
    outline = _outline(match)
    hit = {
        "label": outline.label,
        "display_name": match["display_name"],
        "kind": (match.get("type") or "").replace("_", " "),  # e.g. "aerodrome", "industrial"
        "south": outline.south,
        "north": outline.north,
        "west": outline.west,
        "east": outline.east,
    }
    if match.get("addresstype") in CITIES:
        hit["heart"] = [float(match["lat"]), float(match["lon"])]
    cache.put_json("geocode", key, hit)
    return hit


def resolve_area(
    place: str | None, center: str | None, bbox: str | None, size: str, cache: Cache
) -> tuple[Area, list[str]]:
    """Work out the area from the command line. Returns it with any notes worth printing."""
    side = None if size == "auto" else parse_size(size)
    if bbox:
        west, south, east, north = parse_bbox(bbox)
        return Area(place or "Custom area", west, south, east, north), []
    if center:
        lat, lon = parse_center(center)
        return square_around(lat, lon, side or POINT_SIDE_M, place or f"{lat:.4f}, {lon:.4f}"), []
    if not place:
        raise ValueError("give a place name, --center LAT,LON or --bbox W,S,E,N")

    hit = geocode(place, cache)
    kind = hit.get("kind", "")
    found = hit["display_name"] + (f" ({kind})" if kind and kind != "yes" else "")
    notes = [f"Found {found}"]
    outline = Area(hit["label"], hit["west"], hit["south"], hit["east"], hit["north"])
    lat, lon = outline.center
    fitting, note = fit_side(*outline.size_m())
    if note and "heart" in hit:  # a city too big to show whole: the middle of its outline is often open country
        lat, lon = hit["heart"]
    if side is None:
        side = fitting
        if note:
            notes.append(note)
    return replace(square_around(lat, lon, side, hit["label"]), found=found), notes
