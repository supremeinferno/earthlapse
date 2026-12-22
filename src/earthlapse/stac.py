"""Find Sentinel-2 passes over an area in Earth Search, a free public catalogue (no account, no key)."""

from __future__ import annotations

import calendar
import json
import statistics
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from datetime import date, timedelta

import numpy as np

from .cache import Cache, make_key
from .place import USER_AGENT

SEARCH_URL = "https://earth-search.aws.element84.com/v1/search"

# ESA's consistent reprocessing of the whole archive ("collection 1") comes first. The older collection
# fills the gaps collection 1 still has (around Mumbai: all of 2017 and parts of 2022).
COLLECTIONS = ("sentinel-2-c1-l2a", "sentinel-2-l2a")

# Ask only for what we use: a full answer is about 18 KB per scene, this is about 1 KB.
SCENE_FIELDS = {
    "include": [
        "id",
        "collection",
        "geometry",
        "properties.datetime",
        "properties.eo:cloud_cover",
        "properties.grid:code",
        "assets.visual.href",
        "assets.scl.href",
        "assets.green.href",
        "assets.nir.href",
    ],
    "exclude": ["links", "bbox"],
}

# Where each pass reaches inside the box is recorded on a grid of this many points per side.
FOOTPRINT_SAMPLES = 24

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


@dataclass(frozen=True)
class Scene:
    """One satellite pass over one 110 km tile."""

    id: str
    collection: str
    date: str  # YYYY-MM-DD
    tile: str  # MGRS tile name, e.g. 43QBA
    cloud: float  # cloud % over the whole tile: only a hint for a small area; the SCL map decides
    visual: str  # true-colour picture (8-bit RGB, 10 m pixels), a cloud-optimised GeoTIFF
    scl: str  # scene classification map (20 m): ground, water, cloud, shadow... for every pixel
    coverage: float = 1.0  # share of our area inside this pass's footprint
    green: str = ""  # green band (B03, 10 m), for measuring water; "" if the catalogue has no https copy
    nir: str = ""  # near-infrared band (B08, 10 m), likewise
    footprint: str = ""  # which points of the box the pass reaches, see `footprint`; "" if unknown

    @property
    def promise(self) -> float:
        """How useful this pass probably is, before reading any pixels: coverage times clear sky.

        Coverage matters as much as cloud. In a dry season every pass says 0% cloud, and passes
        of a neighbouring tile that only grazes our area would otherwise crowd out the right one.
        """
        return self.coverage * (1.0 - self.cloud / 100.0)


def _post(body: dict, retries: int = 3) -> dict:
    data = json.dumps(body).encode()
    for attempt in range(retries):
        request = urllib.request.Request(
            SEARCH_URL, data=data, headers={"Content-Type": "application/json", "User-Agent": USER_AGENT}
        )
        try:
            # A short timeout: a stalled connection is cheaper to retry than to wait out.
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == retries - 1:
                raise
            time.sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


def _tile_from_id(scene_id: str) -> str:
    # S2B_T43QBA_20240428T054131_L2A (collection 1) or S2A_43QCB_20240317_0_L2A (older)
    part = scene_id.split("_")[1]
    return part[1:] if part.startswith("T") else part


def _version(scene_id: str) -> int:
    """The older collection keeps reprocessed copies side by side: ..._0_L2A, ..._1_L2A."""
    parts = scene_id.split("_")
    return int(parts[3]) if len(parts) >= 5 and parts[3].isdigit() else 0


def _inside(lon: float, lat: float, ring: list) -> bool:
    """Is the point inside this polygon ring? (Count how many edges a ray to the east crosses.)"""
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _polygons(geometry: dict | None) -> list | None:
    """A footprint's polygons, each a list of rings (outline first, then holes); None if unknown."""
    if not geometry:
        return None
    if geometry.get("type") == "Polygon":
        return [geometry["coordinates"]]
    if geometry.get("type") == "MultiPolygon":
        return geometry["coordinates"]
    return None


def _inside_ring(lon: np.ndarray, lat: np.ndarray, ring: list) -> np.ndarray:
    """`_inside` for many points at once."""
    inside = np.zeros(lon.shape, bool)
    xj, yj = ring[-1][0], ring[-1][1]
    with np.errstate(divide="ignore", invalid="ignore"):  # flat edges divide by zero, but never cross
        for point in ring:
            xi, yi = point[0], point[1]
            inside ^= ((yi > lat) != (yj > lat)) & (lon < (xj - xi) * (lat - yi) / (yj - yi) + xi)
            xj, yj = xi, yi
    return inside


def footprint(geometry: dict | None, bbox: tuple[float, float, float, float], samples: int = FOOTPRINT_SAMPLES) -> str:
    """Which points of a grid over the box lie inside a footprint: "1" or "0" for each, row by row
    from the south-west corner. "" if the footprint is unknown."""
    polygons = _polygons(geometry)
    if polygons is None:
        return ""
    west, south, east, north = bbox
    steps = (np.arange(samples) + 0.5) / samples
    lat, lon = np.meshgrid(south + steps * (north - south), west + steps * (east - west), indexing="ij")
    inside = np.zeros(lat.shape, bool)
    for polygon in polygons:
        part = _inside_ring(lon, lat, polygon[0])
        for hole in polygon[1:]:
            part &= ~_inside_ring(lon, lat, hole)
        inside |= part
    return "".join(np.where(inside.ravel(), "1", "0"))


def coverage(geometry: dict | None, bbox: tuple[float, float, float, float], samples: int = 12) -> float:
    """Share of the box inside a footprint polygon, from a grid of sample points. 1.0 if unknown."""
    polygons = _polygons(geometry)
    if polygons is None:
        return 1.0
    west, south, east, north = bbox
    hits = 0
    for i in range(samples):
        lat = south + (i + 0.5) * (north - south) / samples
        for j in range(samples):
            lon = west + (j + 0.5) * (east - west) / samples
            if any(_inside(lon, lat, p[0]) and not any(_inside(lon, lat, hole) for hole in p[1:]) for p in polygons):
                hits += 1
    return hits / samples**2


def scene_from_feature(
    feature: dict, collection: str = "", bbox: tuple[float, float, float, float] | None = None
) -> Scene | None:
    assets = feature.get("assets") or {}
    visual = (assets.get("visual") or {}).get("href", "")
    scl = (assets.get("scl") or {}).get("href", "")
    if not (visual.startswith("https://") and scl.startswith("https://")):
        return None  # e.g. requester-pays s3:// copies, which need a paid AWS account
    green, nir = ((assets.get(name) or {}).get("href", "") for name in ("green", "nir"))
    props = feature.get("properties") or {}
    tile = (props.get("grid:code") or "").removeprefix("MGRS-") or _tile_from_id(feature["id"])
    return Scene(
        id=feature["id"],
        collection=feature.get("collection") or collection,
        date=props["datetime"][:10],
        tile=tile,
        cloud=float(props.get("eo:cloud_cover", 100.0)),
        visual=visual,
        scl=scl,
        coverage=coverage(feature.get("geometry"), bbox) if bbox else 1.0,
        green=green if green.startswith("https://") else "",
        nir=nir if nir.startswith("https://") else "",
        footprint=footprint(feature.get("geometry"), bbox) if bbox else "",
    )


def dedupe(scenes: list[Scene]) -> list[Scene]:
    """Keep one scene per tile and day: the newest collection, then the newest reprocessing.
    Returned most promising first."""
    rank = {name: i for i, name in enumerate(COLLECTIONS)}

    def preference(s: Scene) -> tuple[int, int]:
        return (rank.get(s.collection, len(rank)), -_version(s.id))

    best: dict[tuple[str, str], Scene] = {}
    for s in scenes:
        key = (s.tile, s.date)
        if key not in best or preference(s) < preference(best[key]):
            best[key] = s
    return sorted(best.values(), key=lambda s: (-s.promise, s.cloud, s.date, s.id))


def pick_candidates(scenes: list[Scene], count: int, per_part: int) -> list[Scene]:
    """The `count` most promising passes, plus more for any part of the box those leave short.

    The most promising passes are the ones that cover most of the box. On a big box they can all
    come from the one or two tiles that hold most of it, and a strip that only a third tile reaches
    is never looked at: it comes out black. So wherever fewer than `per_part` of the first `count`
    reach, the most promising passes that do reach it are added, until it has `per_part` or there
    are no more. A box the first `count` already cover well gets exactly those.
    """
    picked = list(scenes[:count])
    known = [len(s.footprint) for s in scenes if s.footprint]
    if len(scenes) <= count or not known:
        return picked
    points = max(known)

    def reach(scene: Scene) -> np.ndarray:
        if len(scene.footprint) != points:
            return np.ones(points, bool)  # unknown: assume it reaches everywhere
        return np.frombuffer(scene.footprint.encode(), np.uint8) == ord("1")

    seen = sum(reach(scene).astype(int) for scene in picked)
    for scene in scenes[count:]:
        where = reach(scene)
        if (where & (seen < per_part)).any():
            picked.append(scene)
            seen = seen + where
    return picked


def find_scenes(
    bbox: tuple[float, float, float, float],
    start: date,
    end: date,
    cache: Cache,
    max_cloud: float = 80.0,
    limit: int = 50,
) -> list[Scene]:
    """Passes over the box between two dates, from both collections, most promising first."""
    key = make_key("scenes-v4", bbox, start, end, max_cloud, limit, COLLECTIONS)
    recent = end >= date.today() - timedelta(days=30)  # new passes may still arrive: re-ask after 6 h
    cached = cache.get_json("scenes", key, max_age_s=6 * 3600 if recent else None)
    if cached is not None:
        return [Scene(**s) for s in cached]
    found: list[Scene] = []
    for collection in COLLECTIONS:
        body = {
            "collections": [collection],
            "bbox": list(bbox),
            "datetime": f"{start.isoformat()}T00:00:00Z/{end.isoformat()}T23:59:59Z",
            "query": {"eo:cloud_cover": {"lt": max_cloud}},
            "sortby": [{"field": "properties.eo:cloud_cover", "direction": "asc"}],
            "limit": limit,
            "fields": SCENE_FIELDS,
        }
        for feature in _post(body).get("features", []):
            scene = scene_from_feature(feature, collection, bbox)
            if scene and scene.coverage > 0:
                found.append(scene)
    scenes = dedupe(found)
    cache.put_json("scenes", key, [asdict(s) for s in scenes])
    return scenes


# --- which months of the year to use -------------------------------------------------------------


def parse_months(text: str) -> tuple[int, int] | None:
    """'auto' -> None; '1-3', 'jan-mar', '3' or 'mar' -> (first month, last month)."""
    text = text.strip().lower()
    if text == "auto":
        return None
    parts = text.split("-")
    if len(parts) not in (1, 2):
        raise ValueError(f"can't read months {text!r}: try 1-3 or jan-mar")
    numbers = [_month_number(p) for p in parts]
    first, last = numbers[0], numbers[-1]
    if first > last:
        raise ValueError("months must run forwards inside one year, e.g. 1-3 or 10-12 (not 11-2)")
    return first, last


def _month_number(text: str) -> int:
    text = text.strip()
    if text.isdigit() and 1 <= int(text) <= 12:
        return int(text)
    names = [m.lower() for m in MONTHS]
    if text[:3] in names:
        return names.index(text[:3]) + 1
    raise ValueError(f"can't read month {text!r}")


def month_label(months: tuple[int, int]) -> str:
    first, last = months
    return MONTHS[first - 1] if first == last else f"{MONTHS[first - 1]}–{MONTHS[last - 1]}"


def period(year: int, months: tuple[int, int]) -> tuple[date, date]:
    first, last = months
    return date(year, first, 1), date(year, last, calendar.monthrange(year, last)[1])


def allowed_months(lat: float) -> set[int]:
    """Far from the equator, winter means snow and long shadows that hide changes: skip it."""
    if lat > 35:
        return set(range(4, 11))  # April to October
    if lat < -35:
        return {1, 2, 3, 10, 11, 12}  # October to March
    return set(range(1, 13))


def best_window(monthly_cloud: dict[int, float], span: int = 3, allowed: set[int] | None = None) -> tuple[int, int]:
    """The run of `span` months with the least cloud. Months with no passes count as fully cloudy."""
    allowed = allowed or set(range(1, 13))
    starts = [m for m in range(1, 14 - span) if all(m + i in allowed for i in range(span))]
    if not starts:  # e.g. span longer than the allowed season
        starts = list(range(1, 14 - span))
    best = min(starts, key=lambda m: (sum(monthly_cloud.get(m + i, 100.0) for i in range(span)), m))
    return best, best + span - 1


def clearest_months(lat: float, lon: float, year: int, cache: Cache, span: int = 3) -> tuple[int, int]:
    """Pick the clearest `span` months, from one year of passes over the centre of the area."""
    key = make_key("months-v1", round(lat, 3), round(lon, 3), year, span)
    cached = cache.get_json("months", key)
    if cached:
        return int(cached[0]), int(cached[1])
    body = {
        "collections": [COLLECTIONS[0]],
        "intersects": {"type": "Point", "coordinates": [lon, lat]},
        "datetime": f"{year}-01-01T00:00:00Z/{year}-12-31T23:59:59Z",
        "limit": 500,
        "fields": {"include": ["properties.datetime", "properties.eo:cloud_cover"], "exclude": ["assets", "links", "geometry", "bbox"]},
    }
    by_month: dict[int, list[float]] = {}
    for feature in _post(body).get("features", []):
        props = feature.get("properties") or {}
        by_month.setdefault(int(props["datetime"][5:7]), []).append(float(props.get("eo:cloud_cover", 100.0)))
    monthly = {month: statistics.median(values) for month, values in by_month.items()}
    window = best_window(monthly, span, allowed_months(lat))
    cache.put_json("months", key, list(window))
    return window
