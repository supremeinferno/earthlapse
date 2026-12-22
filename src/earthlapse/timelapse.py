"""Put it together: an area and a range of years in, one cloud-free picture per year out."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np
from rasterio.enums import Resampling
from rasterio.errors import RasterioError

from .cache import Cache, make_key
from .composite import SCL_RES_M, VISUAL_RES_M, Composite, choose_passes, ground_mask, median_composite, read_on_grid
from .grid import Grid
from .place import Area
from .stac import Scene, find_scenes, period

# How many passes per year we check the cloud map of: the clearest by the tile-wide cloud %.
CANDIDATES_PER_YEAR = 16


class Progress:
    """How far a build has got, readable from another thread while it runs (the MCP server
    passes it on to the agent). Each stage counts its own steps: years, cloud maps, pictures."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.stage, self.done, self.total = "starting", 0, 0

    def begin(self, stage: str, total: int) -> None:
        with self._lock:
            self.stage, self.done, self.total = stage, 0, total

    def step(self) -> None:
        with self._lock:
            self.done += 1

    def snapshot(self) -> tuple[str, int, int]:
        with self._lock:
            return self.stage, self.done, self.total


def _counted(work: Callable, progress: Progress | None) -> Callable:
    """`work`, plus one step of progress each time it finishes."""

    def run(item):
        try:
            return work(item)
        finally:
            if progress is not None:
                progress.step()

    return run


@dataclass
class YearFrame:
    year: int
    composite: Composite | None = None
    dates: list[str] = field(default_factory=list)
    note: str = ""


def _read(scene: Scene, asset: str, grid: Grid, cache: Cache) -> np.ndarray | None:
    """One pass's cloud map ("scl") or picture ("visual") on our grid, from the cache if we have it."""
    key = make_key(asset, "v1", scene.id, grid.signature())
    array = cache.get_array(asset, key)
    if array is not None:
        return array
    if asset == "scl":
        href, res, resampling, bands = scene.scl, SCL_RES_M, Resampling.nearest, 1
    else:
        href, res, resampling, bands = scene.visual, VISUAL_RES_M, Resampling.bilinear, [1, 2, 3]
    try:
        array = read_on_grid(href, grid, res, resampling, bands)
    except RasterioError:
        return None  # a missing, broken or unreachable file: skip this pass, the others carry the year
    cache.put_array(asset, key, array)
    return array


def build_years(
    area: Area,
    grid: Grid,
    years: list[int],
    months: tuple[int, int],
    cache: Cache,
    log: Callable[[str], None],
    max_passes: int = 6,
    workers: int = 16,
    progress: Progress | None = None,
) -> list[YearFrame]:
    frames = {year: YearFrame(year) for year in years}
    grow = max(1, round(SCL_RES_M / grid.resolution))  # grow cloud masks by about 20 m

    with ThreadPoolExecutor(max_workers=workers) as pool:
        # 1. Which passes exist? One catalogue question per year (it's quick, and cached).
        started = time.time()
        if progress is not None:
            progress.begin("searching the catalogue", len(years))
        search = _counted(lambda y: find_scenes(area.bbox, *period(y, months), cache)[:CANDIDATES_PER_YEAR], progress)
        found = dict(zip(years, pool.map(search, years)))
        log(f"  found {sum(map(len, found.values()))} candidate passes ({time.time() - started:.0f}s)")

        # 2. Read every candidate's cloud map (small) to see how much of our area it shows clearly.
        started = time.time()
        jobs = [(year, scene) for year in years for scene in found[year]]
        if progress is not None:
            progress.begin("checking cloud maps", len(jobs))
        maps = list(pool.map(_counted(lambda job: _read(job[1], "scl", grid, cache), progress), jobs))
        log(f"  checked their cloud maps ({time.time() - started:.0f}s)")
        candidates: dict[int, list[tuple[Scene, np.ndarray]]] = {year: [] for year in years}
        for (year, scene), scl in zip(jobs, maps):
            if scl is not None:
                candidates[year].append((scene, ground_mask(scl, grow)))

        # 3. Choose the passes each year needs, then read only their pictures (the big downloads).
        chosen: dict[int, list[tuple[Scene, np.ndarray]]] = {}
        for year in years:
            options = candidates[year]
            picks = choose_passes([mask for _, mask in options], max_passes=max_passes)
            chosen[year] = [options[i] for i in picks]
        started = time.time()
        picture_jobs = [(year, scene, mask) for year in years for scene, mask in chosen[year]]
        if progress is not None:
            progress.begin("downloading pictures", len(picture_jobs))
        pictures = list(pool.map(_counted(lambda job: _read(job[1], "visual", grid, cache), progress), picture_jobs))
        log(f"  read {len(picture_jobs)} pictures ({time.time() - started:.0f}s)")

    # 4. One median picture per year.
    by_year: dict[int, list[tuple[Scene, np.ndarray, np.ndarray]]] = {year: [] for year in years}
    for (year, scene, mask), picture in zip(picture_jobs, pictures):
        if picture is not None:
            by_year[year].append((scene, mask, picture))
    for year in years:
        frame = frames[year]
        views = by_year[year]
        if not views:
            frame.note = "no Sentinel-2 passes found" if not found[year] else "no clear view in any pass"
            continue
        frame.composite = median_composite([p for _, _, p in views], [m for _, m, _ in views])
        frame.dates = sorted(scene.date for scene, _, _ in views)
        if frame.composite.empty > 0.5:
            frame.note = "mostly outside the satellite's coverage"
            frame.composite = None
    return [frames[year] for year in years]
