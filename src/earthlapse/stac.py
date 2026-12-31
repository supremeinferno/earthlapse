"""Find Sentinel-2 passes in Earth Search, or on the Planetary Computer if Earth Search is down."""

from __future__ import annotations

import calendar
import http.client
import json
import statistics
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import TypeVar

import numpy as np

from .cache import Cache, make_key
from .place import USER_AGENT

SEARCH_URL = "https://earth-search.aws.element84.com/v1/search"
PLANETARY_URL = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
PLANETARY_ASSETS = {"visual": "visual", "scl": "SCL", "red": "B04", "green": "B03", "blue": "B02", "nir": "B08"}

# ESA's consistent reprocessing of the whole archive ("collection 1") comes first. The older collection
# fills the gaps collection 1 still has (around Mumbai: all of 2017 and parts of 2022).
COLLECTIONS = ("sentinel-2-c1-l2a", "sentinel-2-l2a")

# The files we read from each pass: the first two always, the bands only when they're needed.
KEEP_ASSETS = ("visual", "scl", "red", "green", "blue", "nir")

# Everything else a pass lists. Earth Search's "include" doesn't trim the assets, but "exclude"
# does: so each of these is excluded by name, and so are the details of the six we keep. An answer
# then takes about 2 KB per pass instead of 14 to 18 KB.
_BANDS = ("aot", "blue", "coastal", "green", "nir", "nir08", "nir09", "red", "rededge1", "rededge2", "rededge3")
_BANDS += ("scl", "swir16", "swir22", "visual", "wvp")
_OTHER_ASSETS = ("cloud", "snow", "preview", "thumbnail", "granule_metadata", "product_metadata", "tileinfo_metadata")
_ASSET_DETAILS = ("eo:bands", "raster:bands", "proj:shape", "proj:transform", "proj:epsg", "proj:code", "proj:bbox")
_ASSET_DETAILS += ("proj:centroid", "proj:geometry", "file:checksum", "file:size", "file:header_size", "gsd", "roles")
_ASSET_DETAILS += ("title", "type", "description")

SCENE_FIELDS = {
    "include": [
        "id",
        "collection",
        "geometry",
        "properties.datetime",
        "properties.eo:cloud_cover",
        "properties.grid:code",
        *(f"assets.{name}.href" for name in KEEP_ASSETS),
    ],
    "exclude": [
        "links",
        "bbox",
        *(f"assets.{name}" for name in (*_BANDS, *_OTHER_ASSETS) if name not in KEEP_ASSETS),
        *(f"assets.{name}-jp2" for name in _BANDS),  # the older collection's JPEG 2000 copies
        *(f"assets.{name}.{detail}" for name in KEEP_ASSETS for detail in _ASSET_DETAILS),
    ],
}

PLANETARY_FIELDS = {
    "include": [
        "id", "geometry", "properties.datetime", "properties.eo:cloud_cover", "properties.s2:mgrs_tile",
        *(f"assets.{name}.href" for name in PLANETARY_ASSETS.values()),
    ],
}

# Every pass over the box comes back, page by page: a year over a few tiles is a few hundred.
PAGE_SIZE = 500
MAX_PAGES = 20  # a backstop; the answers come clearest first, so it would keep the clearest

# Where each pass reaches inside the box is recorded on a grid of this many points per side.
FOOTPRINT_SAMPLES = 24

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

T = TypeVar("T")


@dataclass
class Catalogue:
    """One choice per run, shared by the month search and the whole batch of years."""

    planetary: bool = False

    def search(self, ask: Callable[[bool], T], log: Callable[[str], None]) -> T:
        if self.planetary:
            return ask(True)
        try:
            return ask(False)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            if isinstance(error, urllib.error.HTTPError) and not temporary_status(error.code):
                raise
        self.planetary = True
        log("Earth Search didn't answer. Using the Planetary Computer for all years.")
        return ask(True)


def temporary_status(status: int) -> bool:
    return status == 429 or 500 <= status < 600


def catalogue_key(planetary: bool, *parts: object) -> str:
    """Leave existing Earth Search downloads where they are."""
    return make_key("planetary", *parts) if planetary else make_key(*parts)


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
    red: str = ""  # red band (B04, 10 m), with green and blue for ground too bright for `visual`
    blue: str = ""  # blue band (B02, 10 m), likewise
    footprint: str = ""  # which points of the box the pass reaches, see `footprint`; "" if unknown
    planetary: bool = False

    @property
    def promise(self) -> float:
        """How useful this pass probably is, before reading any pixels: coverage times clear sky.

        Coverage matters as much as cloud. In a dry season every pass says 0% cloud, and passes
        of a neighbouring tile that only grazes our area would otherwise crowd out the right one.
        """
        return self.coverage * (1.0 - self.cloud / 100.0)


def _check_answer(answer: dict, scenes: bool) -> None:
    """An unreadable page is worth a retry, an empty list of passes is an answer."""
    if not isinstance(answer, dict) or not isinstance(answer.get("features"), list):
        raise ValueError("not a search answer")
    links = answer.get("links") or []
    if not isinstance(links, list) or not all(isinstance(link, dict) for link in links):
        raise ValueError("bad page links")
    for feature in answer["features"]:
        if not isinstance(feature, dict) or not isinstance(feature.get("properties"), dict):
            raise ValueError("not a satellite pass")
        props = feature["properties"]
        date.fromisoformat(str(props.get("datetime", ""))[:10])
        float(props.get("eo:cloud_cover", 100.0))
        if scenes and (not isinstance(feature.get("id"), str) or not isinstance(feature.get("assets"), dict)):
            raise ValueError("missing pass id or files")


def _post(body: dict, retries: int = 3, *, planetary: bool = False) -> dict:
    data = json.dumps(body).encode()
    for attempt in range(retries):
        request = urllib.request.Request(
            PLANETARY_URL if planetary else SEARCH_URL,
            data=data, headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        )
        try:
            # A short timeout: a stalled connection is cheaper to retry than to wait out.
            with urllib.request.urlopen(request, timeout=30) as response:
                answer = json.load(response)
            _check_answer(answer, "bbox" in body)
            return answer
        except (OSError, http.client.HTTPException, ValueError, TypeError) as error:
            if isinstance(error, urllib.error.HTTPError) and not temporary_status(error.code):
                raise  # asking a different catalogue won't correct a bad question
            if attempt == retries - 1:
                if isinstance(error, (urllib.error.URLError, TimeoutError, ConnectionError)):
                    raise
                raise ConnectionError(
                    "the satellite image catalogue's answer couldn't be read (a Wi-Fi sign-in page can cause that)"
                ) from error
            time.sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


def _tile_from_id(scene_id: str) -> str:
    # S2B_T43QBA_20240428T054131_L2A (collection 1) or S2A_43QCB_20240317_0_L2A (older)
    parts = scene_id.split("_")
    part = parts[-2] if "_MSIL2A_" in scene_id else parts[1]
    return part[1:] if part.startswith("T") else part


def _version(scene_id: str) -> int:
    """Rank reprocessed copies by production time or Earth Search's ..._0_L2A, ..._1_L2A."""
    parts = scene_id.split("_")
    if "_MSIL2A_" in scene_id:  # Planetary Computer: the last part is when the file was made
        made = parts[-1].replace("T", "")
        return int(made) if made.isdigit() else 0
    return int(parts[3]) if len(parts) >= 5 and parts[3].isdigit() else 0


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
    """Which points lie inside a polygon ring: count how many of its edges a ray to the east crosses."""
    inside = np.zeros(lon.shape, bool)
    xj, yj = ring[-1][0], ring[-1][1]
    with np.errstate(divide="ignore", invalid="ignore"):  # flat edges divide by zero, but never cross
        for point in ring:
            xi, yi = point[0], point[1]
            inside ^= ((yi > lat) != (yj > lat)) & (lon < (xj - xi) * (lat - yi) / (yj - yi) + xi)
            xj, yj = xi, yi
    return inside


def _inside_points(polygons: list, bbox: tuple[float, float, float, float], samples: int) -> np.ndarray:
    """Which points of a samples x samples grid over the box lie inside the polygons, holes left
    out: rows from the south, columns from the west."""
    west, south, east, north = bbox
    lat = south + (np.arange(samples) + 0.5) * (north - south) / samples
    lon = west + (np.arange(samples) + 0.5) * (east - west) / samples
    lat, lon = np.meshgrid(lat, lon, indexing="ij")
    inside = np.zeros(lat.shape, bool)
    for polygon in polygons:
        part = _inside_ring(lon, lat, polygon[0])
        for hole in polygon[1:]:
            part &= ~_inside_ring(lon, lat, hole)
        inside |= part
    return inside


def footprint(geometry: dict | None, bbox: tuple[float, float, float, float], samples: int = FOOTPRINT_SAMPLES) -> str:
    """Which points of a grid over the box lie inside a footprint: "1" or "0" for each, row by row
    from the south-west corner. "" if the footprint is unknown."""
    polygons = _polygons(geometry)
    if polygons is None:
        return ""
    return "".join(np.where(_inside_points(polygons, bbox, samples).ravel(), "1", "0"))


def coverage(geometry: dict | None, bbox: tuple[float, float, float, float], samples: int = 12) -> float:
    """Share of the box inside a footprint polygon, from a grid of sample points. 1.0 if unknown."""
    polygons = _polygons(geometry)
    if polygons is None:
        return 1.0
    return int(_inside_points(polygons, bbox, samples).sum()) / samples**2


def scene_from_feature(
    feature: dict, collection: str = "", bbox: tuple[float, float, float, float] | None = None, *, planetary: bool = False
) -> Scene | None:
    assets = feature.get("assets") or {}

    def href(name: str) -> str:
        asset = assets.get(PLANETARY_ASSETS[name] if planetary else name) or {}
        url = asset.get("href") or ""
        # Keep only the permanent URLs. A signed URL may expire before the next run.
        return url.partition("?")[0] if planetary else url

    visual, scl = href("visual"), href("scl")
    if not (visual.startswith("https://") and scl.startswith("https://")):
        return None  # e.g. requester-pays s3:// copies, which need a paid AWS account
    bands = {name: href(name) for name in ("red", "green", "blue", "nir")}
    props = feature.get("properties") or {}
    tile = (props.get("grid:code") or "").removeprefix("MGRS-") or props.get("s2:mgrs_tile") or _tile_from_id(feature["id"])
    return Scene(
        planetary=planetary,
        id=feature["id"],
        collection=feature.get("collection") or collection,
        date=props["datetime"][:10],
        tile=tile,
        cloud=float(props.get("eo:cloud_cover", 100.0)),
        visual=visual,
        scl=scl,
        coverage=coverage(feature.get("geometry"), bbox) if bbox else 1.0,
        **{name: url if url.startswith("https://") else "" for name, url in bands.items()},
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


def _search_all(body: dict, *, planetary: bool = False) -> list[dict]:
    """Every pass a search matches, following the catalogue's "next" links page by page."""
    features: list[dict] = []
    for _ in range(MAX_PAGES):
        page = _post(body, planetary=planetary)
        batch = page.get("features") or []
        features += batch
        matched = page.get("numberMatched")
        following = next((link for link in page.get("links") or [] if link.get("rel") == "next"), None)
        if not batch or following is None or not isinstance(following.get("body"), dict):
            break
        if isinstance(matched, int) and len(features) >= matched:
            break  # Earth Search still offers a "next" page after the last one: an empty one
        body = {**body, **following["body"]} if following.get("merge") else following["body"]
    return features


def find_scenes(
    bbox: tuple[float, float, float, float],
    start: date,
    end: date,
    cache: Cache,
    max_cloud: float = 80.0,
    *,
    planetary: bool = False,
) -> list[Scene]:
    """The passes over the box between two dates that have under `max_cloud`% cloud over their whole
    tile, from both collections, most promising first.

    A pass cloudier than that is left out even if its cloud missed the box, so this is not every pass.
    """
    collections = ("sentinel-2-l2a",) if planetary else COLLECTIONS
    key = catalogue_key(planetary, "scenes-v6", bbox, start, end, max_cloud, collections)
    # New passes may still arrive until 30 days after the end: until then, ask again after 6 hours. A list
    # from before that day can lack the last passes however old it is, so only a later one is kept for good.
    settled_days = (date.today() - end - timedelta(days=30)).days
    cached = cache.get_json("scenes", key, max_age_s=max(6 * 3600, settled_days * 86400))
    if cached is not None:
        return [Scene(**s) for s in cached]
    found: list[Scene] = []
    for collection in collections:
        body = {
            "collections": [collection],
            "bbox": list(bbox),
            "datetime": f"{start.isoformat()}T00:00:00Z/{end.isoformat()}T23:59:59Z",
            "query": {"eo:cloud_cover": {"lt": max_cloud}},
            "sortby": [{"field": "properties.eo:cloud_cover", "direction": "asc"}],
            "limit": PAGE_SIZE,
            "fields": PLANETARY_FIELDS if planetary else SCENE_FIELDS,
        }
        for feature in _search_all(body, planetary=planetary):
            scene = scene_from_feature(feature, collection, bbox, planetary=planetary)
            if scene and scene.coverage > 0:
                found.append(scene)
    scenes = dedupe(found)
    records = [asdict(s) for s in scenes]
    if not planetary:  # older versions read this same key and don't know the new field
        for record in records:
            del record["planetary"]
    cache.put_json("scenes", key, records)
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
    if text.isdecimal() and 1 <= int(text) <= 12:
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


def clearest_months(
    lat: float, lon: float, year: int, cache: Cache, span: int = 3, *, planetary: bool = False
) -> tuple[int, int]:
    """Pick the clearest `span` months in a row, from one year of passes over the centre of the area.

    Each month is judged by the median of the cloud cover (over the whole tile, as the catalogue
    reports it) of that year's passes over the centre point; a month with no passes counts as fully
    cloudy. The run with the least cloud wins, and never crosses New Year. Far from the equator only
    the snow-free season is considered, see `allowed_months`.
    """
    key = catalogue_key(planetary, "months-v2", round(lat, 3), round(lon, 3), year, span)
    cached = cache.get_json("months", key)
    if cached:
        return int(cached[0]), int(cached[1])
    body = {
        "collections": ["sentinel-2-l2a" if planetary else COLLECTIONS[0]],
        "intersects": {"type": "Point", "coordinates": [lon, lat]},
        "datetime": f"{year}-01-01T00:00:00Z/{year}-12-31T23:59:59Z",
        "limit": PAGE_SIZE,
        "fields": {"include": ["properties.datetime", "properties.eo:cloud_cover"], "exclude": ["assets", "links", "geometry", "bbox"]},
    }
    by_month: dict[int, list[float]] = {}
    # Every page: a place far north is passed over daily, and a year there can run past one page.
    for feature in _search_all(body, planetary=planetary):
        props = feature.get("properties") or {}
        by_month.setdefault(int(props["datetime"][5:7]), []).append(float(props.get("eo:cloud_cover", 100.0)))
    monthly = {month: statistics.median(values) for month, values in by_month.items()}
    window = best_window(monthly, span, allowed_months(lat))
    cache.put_json("months", key, list(window))
    return window
