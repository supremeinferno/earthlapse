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

from . import planetary
from .cache import Cache
from .composite import (
    SCL_RES_M,
    SNOW,
    VISUAL_RES_M,
    WATER_RES_M,
    Composite,
    Cover,
    choose_passes,
    coarsen,
    cover_area,
    green_view,
    ground_mask,
    lost_colour,
    median_composite,
    overlay,
    picture_from_bands,
    read_on_grid,
    water_view,
)
from .grid import Grid
from .place import Area
from .stac import Catalogue, Scene, catalogue_key, find_scenes, period, pick_candidates

# How many passes per year we check the cloud map of: the most promising (coverage x clear sky)...
CANDIDATES_PER_YEAR = 16
# ...plus, for any part of the area fewer of them reach, passes that do reach it, up to this many.
CANDIDATES_PER_PART = 8
# Past this share of a typical year's picture with its colour cut off, use the bands: see `too_bright`.
MAX_LOST_COLOUR = 0.1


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
    water: Cover | None = None  # only when asked for: it costs a second, smaller download per pass
    green: Cover | None = None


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
    """One pass's cloud map ("scl"), picture ("visual"), green or red with near-infrared
    ("water" or "vegetation") or full-range RGB ("colour"), from the cache if we have it."""
    key = catalogue_key(scene.planetary, asset, "v1", scene.id, grid.signature())
    array = cache.get_array(asset, key)
    if array is not None:
        return array

    def read(href, resolution, sampling, bands):
        if not scene.planetary:
            return read_on_grid(href, grid, resolution, sampling, bands)
        url = planetary.signed(href)
        try:
            return read_on_grid(url, grid, resolution, sampling, bands)
        except RasterioError as error:
            if "403" not in str(error):
                raise
            return read_on_grid(planetary.signed(href, rejected=url), grid, resolution, sampling, bands)

    try:
        if asset == "scl":
            array = read(scene.scl, SCL_RES_M, Resampling.nearest, 1)
        elif asset == "visual":
            array = read(scene.visual, VISUAL_RES_M, Resampling.bilinear, [1, 2, 3])
        elif asset == "water" and scene.green and scene.nir:
            bands = [read(href, VISUAL_RES_M, Resampling.average, 1) for href in (scene.green, scene.nir)]
            array = np.stack(bands)
        elif asset == "vegetation" and scene.red and scene.nir:
            array = np.stack([read(href, VISUAL_RES_M, Resampling.bilinear, 1) for href in (scene.red, scene.nir)])
        elif asset == "colour" and scene.red and scene.green and scene.blue:
            hrefs = (scene.red, scene.green, scene.blue)
            array = np.stack([read(href, VISUAL_RES_M, Resampling.bilinear, 1) for href in hrefs])
        else:
            return None
    except RasterioError:
        return None  # a missing, broken or unreachable file: skip this pass, the others carry the year
    cache.put_array(asset, key, array)
    return array


def too_bright(pictures: list[np.ndarray]) -> bool:
    """Is this a place, such as a desert, whose ready-made yearly pictures lose the ground's colour?

    Judged by the median year. Around Lake Mead that loses 24%, in deserts 47% and more; most other
    places lose under 1%. A building site on open land can lose 13% in its last year and 2% in the
    median one: it stays with the ready-made pictures, as the wider range would darken all the rest.
    """
    return bool(pictures) and float(np.median([lost_colour(picture) for picture in pictures])) > MAX_LOST_COLOUR


def _blend(
    chosen: dict[int, list[Pass]],
    jobs: list[tuple[int, int, Scene]],
    picture: Callable[[int], np.ndarray | None],
) -> dict[int, tuple[list[Pass], Composite]]:
    """Each year's median picture, and the passes in it. `jobs` say which year, pass and tile each
    picture belongs to; `picture` gives the picture of one job, or None if it couldn't be read."""
    blended = {}
    for year in chosen:
        tiles: dict[int, list[np.ndarray]] = {}
        for i, (job_year, index, _) in enumerate(jobs):
            if job_year == year and (layer := picture(i)) is not None:
                tiles.setdefault(index, []).append(layer)
        if tiles:
            passes = [chosen[year][index] for index in tiles]
            layers = [overlay(layers, lambda layer: layer.max(axis=0) > 0)[0] for layers in tiles.values()]
            blended[year] = (passes, median_composite(layers, [p.mask for p in passes]))
    return blended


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
    green: bool = False,
    catalogue: Catalogue | None = None,
) -> list[YearFrame]:
    frames = {year: YearFrame(year) for year in years}
    grow = max(1, round(SCL_RES_M / grid.resolution))  # grow cloud masks by about 20 m
    factor = max(1, int(WATER_RES_M // grid.resolution))
    if min(grid.width, grid.height) < factor:
        factor = 1  # a box narrower than one water pixel: measure it on its own pixels
    water_grid = grid.coarser(factor)

    def search_years(planetary: bool) -> dict[int, list[Scene]]:
        def search(year: int) -> list[Scene]:
            scenes = find_scenes(area.bbox, *period(year, months), cache, planetary=planetary)
            return pick_candidates(scenes, CANDIDATES_PER_YEAR, CANDIDATES_PER_PART)

        if progress is not None:
            progress.begin("searching the catalogue", len(years))
        with ThreadPoolExecutor(max_workers=workers) as searches:
            return dict(zip(years, searches.map(_counted(search, progress), years)))

    def measure_water(job: tuple[int, Pass]) -> tuple[np.ndarray, np.ndarray] | None:
        """One chosen pass's water view, on the water grid. Done here, in the worker, so only two
        small masks per pass are kept instead of its bands."""
        _, chosen_pass = job
        tiles = [_read(scene, "water", water_grid, cache) for scene in chosen_pass.scenes]
        tiles = [bands for bands in tiles if bands is not None]
        if not tiles:
            return None
        bands, _ = overlay(tiles, lambda layer: (layer[0] > 0) & (layer[1] > 0))  # both bands from one tile
        return water_view(bands, coarsen(chosen_pass.mask, factor), ~coarsen(chosen_pass.scl != SNOW, factor))

    def measure_green(job: tuple[int, Pass]) -> tuple[np.ndarray, np.ndarray] | None:
        """Use the picture grid so each red pixel can be compared with its own visual red."""
        _, chosen_pass = job
        layers = []
        for scene in chosen_pass.scenes:
            picture = visual_by_id[scene.id]
            if picture is None:
                continue
            bands = _read(scene, "vegetation", grid, cache)
            if bands is not None:
                layers.append(np.stack(green_view(bands, picture[0])))
        if not layers:
            return None
        (seen, leafy), _ = overlay(layers, lambda layer: layer[0])
        clear = seen & chosen_pass.mask
        return (clear, clear & leafy & (chosen_pass.scl != SNOW)) if clear.any() else None

    # 1. If even one year fails, repeat the whole search with the same months
    # before reading any pixels. A change of source can look like a change on the ground.
    started = time.time()
    found = (catalogue or Catalogue()).search(search_years, log)
    log(f"  found {sum(map(len, found.values()))} candidate passes ({time.time() - started:.0f}s)")

    with ThreadPoolExecutor(max_workers=workers) as pool:

        def read_all(asset: str, jobs: list[tuple]) -> list[np.ndarray | None]:
            """One asset for every job, whose last part is the scene. A slow connection drops some:
            those are asked for once more."""

            def read(job: tuple) -> np.ndarray | None:
                return _read(job[-1], asset, grid, cache)

            arrays = list(pool.map(_counted(read, progress), jobs))
            missing = [i for i, array in enumerate(arrays) if array is None]
            for i, array in zip(missing, pool.map(read, [jobs[i] for i in missing])):
                arrays[i] = array
            return arrays

        # 2. Read every candidate's cloud map (small) to see how much of our area it shows clearly.
        started = time.time()
        jobs = [(year, scene) for year in years for scene in found[year]]
        if progress is not None:
            progress.begin("checking cloud maps", len(jobs))
        maps = read_all("scl", jobs)
        log(f"  checked their cloud maps ({time.time() - started:.0f}s)")
        tile_maps: dict[int, list[tuple[Scene, np.ndarray]]] = {year: [] for year in years}
        for (year, scene), scl in zip(jobs, maps):
            if scl is not None:
                tile_maps[year].append((scene, scl))
        candidates = {year: combine_tiles(tile_maps[year], grow) for year in years}

        # 3. Choose the passes each year needs, then read only their pictures (the big downloads),
        #    and, if asked, the same passes' bands for measuring water or vegetation.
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
        passes_to_measure = [(year, p) for year in years for p in chosen[year]] if water or green else []
        water_jobs = passes_to_measure if water else []
        green_jobs = passes_to_measure if green else []
        if progress is not None:
            progress.begin("downloading pictures", len(picture_jobs) + len(water_jobs) + len(green_jobs))
        measuring = pool.map(_counted(measure_water, progress), water_jobs)  # side by side with the pictures
        pictures, water_views = read_all("visual", picture_jobs), list(measuring)
        visual_by_id = {job[-1].id: picture for job, picture in zip(picture_jobs, pictures)}
        green_views = list(pool.map(_counted(measure_green, progress), green_jobs))
        measures = [name for name, asked in (("water", water), ("green vegetation", green)) if asked]
        extra = f" and measured {' and '.join(measures)} in them" if measures else ""
        log(f"  read {len(picture_jobs)} pictures{extra} ({time.time() - started:.0f}s)")

        # 4. One median picture per year, each pass's tiles laid together first.
        blended = _blend(chosen, picture_jobs, pictures.__getitem__)

        # 5. Ground too bright for the ready-made pictures, such as desert sand: make them again from
        #    the red, green and blue bands.
        if too_bright([composite.image for _, composite in blended.values()]):
            started = time.time()
            if progress is not None:
                progress.begin("downloading the full range of colours", len(picture_jobs))
            bands = read_all("colour", picture_jobs)

            def full_range(i: int) -> np.ndarray | None:
                return None if bands[i] is None or pictures[i] is None else picture_from_bands(bands[i], pictures[i])

            brighter = _blend(chosen, picture_jobs, full_range)
            # All years or none, so colours don't jump between frames, and no year may come out cloudier
            # because one of its passes is missing.
            if all(
                year in brighter and brighter[year][1].clear >= composite.clear - 0.005
                for year, (_, composite) in blended.items()
            ):
                blended = brighter
            log(f"  bright ground: read the full range of colours too ({time.time() - started:.0f}s)")

    def measured(jobs, views, pixel_m):
        by_year: dict[int, list[tuple[np.ndarray, np.ndarray]]] = {}
        for (year, _), view in zip(jobs, views):
            if view is not None:
                by_year.setdefault(year, []).append(view)
        return {year: cover_area(group, pixel_m) for year, group in by_year.items()}

    wet_by_year = measured(water_jobs, water_views, water_grid.resolution)
    green_by_year = measured(green_jobs, green_views, grid.resolution)
    for year in years:
        frame = frames[year]
        if year not in blended:
            if not found[year]:
                frame.note = "no Sentinel-2 passes found"
            elif chosen[year] or not tile_maps[year]:
                frame.note = "its pictures couldn't be downloaded, so try again"
            else:
                frame.note = "no clear view in any pass"
            continue
        passes, frame.composite = blended[year]
        frame.dates = sorted(p.date for p in passes)
        if frame.composite.empty > 0.5:
            frame.note = "mostly outside the satellite's coverage"
            frame.composite = None
        else:
            frame.water = wet_by_year.get(year)
            frame.green = green_by_year.get(year)
    return [frames[year] for year in years]
