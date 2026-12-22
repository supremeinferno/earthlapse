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
from .composite import (
    SCL_RES_M,
    SNOW,
    VISUAL_RES_M,
    WATER_RES_M,
    Composite,
    Water,
    choose_passes,
    coarsen,
    ground_mask,
    median_composite,
    overlay,
    read_on_grid,
    water_area,
    water_view,
)
from .grid import Grid
from .place import Area
from .stac import Scene, find_scenes, period, pick_candidates

# How many passes per year we check the cloud map of: the most promising (coverage x clear sky)...
CANDIDATES_PER_YEAR = 16
# ...plus, for any part of the area fewer of them reach, passes that do reach it, up to this many.
CANDIDATES_PER_PART = 8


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
    water: Water | None = None  # only when asked for: it costs a second, smaller download per pass


@dataclass
class Pass:
    """What one satellite saw of the area on one day: one tile, or several laid together.

    Neighbouring tiles overlap, and one moment over the overlap is in both. Counted as two passes,
    that moment would be two of three views: a thin cloud the cloud map missed would win the median
    instead of dropping out, and "seen clearly three times" could mean twice the same picture.
    """

    scenes: list[Scene]  # the tiles it takes pixels from, the one laid on top first
    scl: np.ndarray
    mask: np.ndarray

    @property
    def date(self) -> str:
        return self.scenes[0].date


def combine_tiles(maps: list[tuple[Scene, np.ndarray]], grow: int) -> list[Pass]:
    """One `Pass` per satellite and day, from its tiles' cloud maps, in the order the tiles come
    (most promising first). A tile that adds no pixel is left out, so its picture is never read."""
    tiles_by_pass: dict[tuple[str, str], list[tuple[Scene, np.ndarray]]] = {}
    for scene, scl in maps:
        # Both catalogue id styles start with the satellite: S2A, S2B or S2C.
        tiles_by_pass.setdefault((scene.id[:3], scene.date), []).append((scene, scl))
    passes = []
    for tiles in tiles_by_pass.values():
        scl, used = overlay([scl for _, scl in tiles], lambda layer: layer > 0)  # 0 is "no data"
        if used:
            passes.append(Pass([tiles[i][0] for i in used], scl, ground_mask(scl, grow)))
    return passes


def _read(scene: Scene, asset: str, grid: Grid, cache: Cache) -> np.ndarray | None:
    """One pass's cloud map ("scl"), picture ("visual") or green and near-infrared bands ("water")
    on our grid, from the cache if we have it."""
    key = make_key(asset, "v1", scene.id, grid.signature())
    array = cache.get_array(asset, key)
    if array is not None:
        return array
    try:
        if asset == "scl":
            array = read_on_grid(scene.scl, grid, SCL_RES_M, Resampling.nearest, 1)
        elif asset == "visual":
            array = read_on_grid(scene.visual, grid, VISUAL_RES_M, Resampling.bilinear, [1, 2, 3])
        elif scene.green and scene.nir:
            bands = [read_on_grid(href, grid, VISUAL_RES_M, Resampling.average, 1) for href in (scene.green, scene.nir)]
            array = np.stack(bands)
        else:
            return None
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
    water: bool = False,
) -> list[YearFrame]:
    frames = {year: YearFrame(year) for year in years}
    grow = max(1, round(SCL_RES_M / grid.resolution))  # grow cloud masks by about 20 m
    factor = max(1, int(WATER_RES_M // grid.resolution))
    if min(grid.width, grid.height) < factor:
        factor = 1  # a box narrower than one water pixel: measure it on its own pixels
    water_grid = grid.coarser(factor)

    def search(year: int) -> list[Scene]:
        """The passes worth checking this year: see `pick_candidates`."""
        scenes = find_scenes(area.bbox, *period(year, months), cache)
        return pick_candidates(scenes, CANDIDATES_PER_YEAR, CANDIDATES_PER_PART)

    def measure(job: tuple[int, Pass]) -> tuple[np.ndarray, np.ndarray] | None:
        """One chosen pass's water view, on the water grid. Done here, in the worker, so only two
        small masks per pass are kept instead of its bands."""
        _, chosen_pass = job
        tiles = [_read(scene, "water", water_grid, cache) for scene in chosen_pass.scenes]
        tiles = [bands for bands in tiles if bands is not None]
        if not tiles:
            return None
        bands, _ = overlay(tiles, lambda layer: (layer[0] > 0) & (layer[1] > 0))  # both bands from one tile
        return water_view(bands, coarsen(chosen_pass.mask, factor), ~coarsen(chosen_pass.scl != SNOW, factor))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        # 1. Which passes exist? One catalogue question per year (it's quick, and cached).
        started = time.time()
        if progress is not None:
            progress.begin("searching the catalogue", len(years))
        found = dict(zip(years, pool.map(_counted(search, progress), years)))
        log(f"  found {sum(map(len, found.values()))} candidate passes ({time.time() - started:.0f}s)")

        # 2. Read every candidate's cloud map (small) to see how much of our area it shows clearly.
        started = time.time()
        jobs = [(year, scene) for year in years for scene in found[year]]
        if progress is not None:
            progress.begin("checking cloud maps", len(jobs))
        maps = list(pool.map(_counted(lambda job: _read(job[1], "scl", grid, cache), progress), jobs))
        log(f"  checked their cloud maps ({time.time() - started:.0f}s)")
        tile_maps: dict[int, list[tuple[Scene, np.ndarray]]] = {year: [] for year in years}
        for (year, scene), scl in zip(jobs, maps):
            if scl is not None:
                tile_maps[year].append((scene, scl))
        candidates = {year: combine_tiles(tile_maps[year], grow) for year in years}

        # 3. Choose the passes each year needs, then read only their pictures (the big downloads),
        #    and, if asked, the same passes' green and near-infrared bands to measure water.
        chosen: dict[int, list[Pass]] = {}
        for year in years:
            options = candidates[year]
            covered = [option.scl > 0 for option in options]  # 0 is "no data": outside all its tiles
            picks = choose_passes([option.mask for option in options], max_passes=max_passes, covered=covered)
            chosen[year] = [options[i] for i in picks]
        started = time.time()
        picture_jobs = [
            (year, index, scene) for year in years for index, chosen_pass in enumerate(chosen[year]) for scene in chosen_pass.scenes
        ]
        water_jobs = [(year, chosen_pass) for year in years for chosen_pass in chosen[year]] if water else []
        if progress is not None:
            progress.begin("downloading pictures", len(picture_jobs) + len(water_jobs))
        reading = pool.map(_counted(lambda job: _read(job[2], "visual", grid, cache), progress), picture_jobs)
        measuring = pool.map(_counted(measure, progress), water_jobs)  # both start now, side by side
        pictures, water_views = list(reading), list(measuring)
        extra = " and measured water in them" if water else ""
        log(f"  read {len(picture_jobs)} pictures{extra} ({time.time() - started:.0f}s)")

    # 4. One median picture per year, each pass's tiles laid together first.
    tile_pictures: dict[tuple[int, int], list[np.ndarray]] = {}
    for (year, index, _), picture in zip(picture_jobs, pictures):
        if picture is not None:
            tile_pictures.setdefault((year, index), []).append(picture)
    by_year: dict[int, list[tuple[Pass, np.ndarray]]] = {year: [] for year in years}
    for (year, index), layers in tile_pictures.items():
        picture, _ = overlay(layers, lambda layer: layer.max(axis=0) > 0)
        by_year[year].append((chosen[year][index], picture))
    wet_by_year: dict[int, list[tuple[np.ndarray, np.ndarray]]] = {year: [] for year in years}
    for (year, *_), view in zip(water_jobs, water_views):
        if view is not None:
            wet_by_year[year].append(view)
    for year in years:
        frame = frames[year]
        views = by_year[year]
        if not views:
            frame.note = "no Sentinel-2 passes found" if not found[year] else "no clear view in any pass"
            continue
        frame.composite = median_composite([picture for _, picture in views], [p.mask for p, _ in views])
        frame.dates = sorted(p.date for p, _ in views)
        if frame.composite.empty > 0.5:
            frame.note = "mostly outside the satellite's coverage"
            frame.composite = None
        elif wet_by_year[year]:
            frame.water = water_area(wet_by_year[year], water_grid.resolution)
    return [frames[year] for year in years]
