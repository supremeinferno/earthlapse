"""From a request to a finished timelapse: the steps the command line and the MCP server share.

Nothing in here prints. Messages go to the `log` function the caller passes in, because the MCP
server talks to the agent over stdout and a stray print would break that conversation.
"""

from __future__ import annotations

import errno
import os
import re
import secrets
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image

from .cache import Cache
from .composite import GREEN_NDVI, GREEN_NIR_MIN
from .grid import Grid, make_grid
from .place import Area, resolve_area
from .render import (
    GIF_MAX_BYTES,
    MAX_SIDE_PX,
    annotate,
    apply_stretch,
    cant_draw,
    contact_sheet,
    label_bars,
    remove_haze,
    resize,
    save_animation,
    white_point,
)
from .stac import Catalogue, clearest_months, month_label, parse_months, period
from .timelapse import Progress, YearFrame, build_years, too_bright

FORMATS = (".gif", ".webp", ".mp4")
FIRST_YEAR = 2015  # Sentinel-2's first satellite went up in mid-2015

WATER_METHOD = (
    "Water here means pixels that reflect more green light than near-infrared (NDWI above 0), "
    "shared out over each year's clear passes. Each pass is one moment, so tides, floods, dry spells "
    "and the passes' dates move the figure; on a tidal creek they moved it by about a fifth from one "
    "year to the next. Trust big, lasting changes."
)

GREEN_METHOD = (
    f"Each pixel counts by the share of its clear views with NDVI at least {GREEN_NDVI:.2f} "
    f"and near-infrared reflectance at least {GREEN_NIR_MIN / 10000:.0%}. "
    "NDVI is (near-infrared − red) / (near-infrared + red). "
    "The reflectance check keeps dark water from looking green. These cutoffs can miss sparse plants. "
    "Rain, harvests and the dates of the passes can change the figure even within a month. "
    "A drop alone doesn't show that trees were cut down."
)

PLANETARY_SOURCE = "Earth Search didn't answer, so the passes for all years came from Microsoft's Planetary Computer."

WASHED_OUT = (
    "The ground here is very bright, and its full range of colours couldn't be downloaded, so sand may look "
    "yellow and washed out. The same command again tries once more, and keeps what it already has."
)

# Rough share of a first run each stage takes (timed on a ten-year run), so progress moves evenly.
STAGES = {
    "searching the catalogue": (0, 5),
    "checking cloud maps": (5, 20),
    "downloading pictures": (20, 80),
    "downloading the full range of colours": (80, 98),  # deserts only: see `too_bright`
    "making the animation": (98, 100),
}

Log = Callable[[str], None]


def percent_done(progress: Progress) -> float:
    stage, done, total = progress.snapshot()
    low, high = STAGES.get(stage, (0, 0))
    return low + (high - low) * (done / total if total else 0)


def stage_text(progress: Progress) -> str:
    stage, done, total = progress.snapshot()
    return f"{stage}, {done} of {total}" if total > 1 else stage


def output_folder() -> Path:
    """Where the MCP server and the web page save animations. Never the folder they were started in,
    where a file could get committed by mistake."""
    return Path(os.environ.get("EARTHLAPSE_OUT") or "~/earthlapse").expanduser().resolve()


class NothingToShow(Exception):
    """Not one year had a usable picture."""


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "area"


def credit(first: int, last: int) -> str:
    """The credit line the Copernicus licence asks for on anything shared."""
    years = str(first) if first == last else f"{first}–{last}"
    return f"Contains modified Copernicus Sentinel data {years}"


@dataclass
class Plan:
    """Where and when: everything decided before any picture is downloaded."""

    area: Area
    grid: Grid
    months: tuple[int, int]
    months_auto: bool  # chosen by us as the clearest months, not asked for
    years: list[int]
    notes: list[str]  # worth passing on, e.g. which place OpenStreetMap matched
    today: date
    catalogue: Catalogue = field(default_factory=Catalogue)

    def unfinished(self, year: int) -> bool:
        """Are this year's months still going on, so its picture may be missing or partial?"""
        return period(year, self.months)[1] >= self.today


def make_plan(
    place: str | None,
    center: str | None,
    bbox: str | None,
    size: str,
    first: int,
    last: int | None,
    months: str,
    cache: Cache,
    log: Log,
) -> Plan:
    if last is not None and first > last:
        raise ValueError("--from must not be after --to")
    if first < FIRST_YEAR:
        raise ValueError(f"Sentinel-2 started in mid-{FIRST_YEAR}, so --from must be {FIRST_YEAR} or later")
    today = date.today()
    if last is not None and last > today.year:  # each year is a question to a free catalogue
        raise ValueError(f"--to {last} is in the future: {today.year} is the last year there can be pictures of")
    chosen = parse_months(months)  # a typo here should fail before anything is looked up
    auto = chosen is None

    area, notes = resolve_area(place, center, bbox, size, cache)
    if boxes := cant_draw(area.label):
        notes.append(
            f"the saved pictures can't show these letters of the name, and have boxes instead: {boxes} "
            "(names in Latin, Greek and Cyrillic letters work)"
        )
    for note in notes:
        log(note)
    grid = make_grid(area)
    log(
        f"Area: {grid.width * grid.resolution / 1000:.1f} × {grid.height * grid.resolution / 1000:.1f} km, "
        f"{grid.resolution:g} m pixels ({grid.width} × {grid.height})"
    )

    catalogue = Catalogue()
    if auto:
        reference = today.year - 1
        chosen = catalogue.search(lambda pc: clearest_months(*area.center, reference, cache, planetary=pc), log)
        log(f"Months: {month_label(chosen)}, the clearest in {reference} (change with --months)")
    else:
        log(f"Months: {month_label(chosen)}")

    plan = Plan(area, grid, chosen, auto, [], notes, today, catalogue)
    # By default stop at the last year whose months are over, so a run in January 2027 with
    # Jul-Sep months ends at 2026 instead of showing an empty or half-made 2027.
    if last is None:
        last = today.year - 1 if plan.unfinished(today.year) else today.year
    if first > last:
        raise ValueError(f"--from {first} is after the last finished year, {last}; add --to to choose")
    plan.years = list(range(first, last + 1))
    return plan


@dataclass
class Result:
    path: Path
    plan: Plan
    frames: list[YearFrame]  # every year asked for, skipped ones included (with a note)
    shown: list[int]  # the years in the animation
    pictures: list[np.ndarray]  # their finished colour pictures at full size, (h, w, 3) uint8
    frame_width: int  # width the frames were drawn at
    width: int  # width written: smaller when a GIF had to shrink to stay under max_bytes
    size_bytes: int
    seconds: float
    watermark: bool = True  # whether the pictures, this sheet included, carry the tool's name
    washed_out: bool = False  # a desert whose bands couldn't be read: see WASHED_OUT

    @property
    def credit(self) -> str:
        return credit(self.shown[0], self.shown[-1])

    def sheet(self) -> Image.Image:
        """Every year side by side in one still picture, for an AI agent: it can't watch the animation."""
        title = f"{self.plan.area.label}, {month_label(self.plan.months)} each year"
        return contact_sheet(self.pictures, self.shown, title, self.credit, watermark=self.watermark)

    def box_km(self) -> tuple[float, float]:
        grid = self.plan.grid
        return grid.width * grid.resolution / 1000, grid.height * grid.resolution / 1000


def rough_km2(value: float) -> str:
    """An area rounded to what one snapshot a pass can carry: whole km² from 10 up, then 0.1, then 0.01."""
    if value >= 9.95:
        return f"{value:.0f}"
    if value >= 0.995:
        return f"{value:.1f}"
    return f"{value:.2f}"


def one_figure(value: float) -> str:
    """A change between years, to one significant figure: 8.8 -> "9", 0.81 -> "0.8". Its size is only
    good to about a factor of two, and a figure like "8.8 km² (7%)" would claim far more."""
    return f"{float(f'{value:.1g}'):g}"


def water_report(result: Result) -> list[str]:
    """The water measured each year, for people and agents alike: rounded, and about the box only."""
    width_km, height_km = result.box_km()
    measured = [f for f in result.frames if f.water is not None]
    if not measured:
        return ["Water: couldn't be measured, because no year's green and near-infrared bands could be read."]
    lines = [
        (
            f"Open water inside the {width_km:.1f} × {height_km:.1f} km box (the box, not the whole place), "
            f"on {measured[0].water.pixel_m:g} m pixels:"
        )
    ]
    for frame in result.frames:
        water = frame.water
        if frame.composite is None:
            continue  # a skipped year, already explained with the others
        if water is None:
            lines.append(f"  {frame.year}  not measured: its green and near-infrared bands couldn't be read")
            continue
        notes = []
        unseen = water.unseen_km2 / water.box_km2 if water.box_km2 else 0.0
        if unseen > 0.05:
            notes.append(f"{unseen:.0%} of the box never seen clearly, so this may be low")
        if result.plan.unfinished(frame.year):
            notes.append("these months aren't over yet")
        lines.append(f"  {frame.year}  {rough_km2(water.km2)} km²" + (f"  ({'; '.join(notes)})" if notes else ""))
    if len(measured) >= 2:
        first, last = measured[0], measured[-1]
        change = last.water.km2 - first.water.km2
        if abs(change) < 0.01:
            lines.append(f"  {first.year} to {last.year}: about the same")
        else:
            lines.append(f"  {first.year} to {last.year}: {'up' if change > 0 else 'down'} about {one_figure(abs(change))} km²")
    if len(measured) >= 3:
        low = min(measured, key=lambda f: f.water.km2)
        high = max(measured, key=lambda f: f.water.km2)
        lines.append(f"  Least in {low.year} ({rough_km2(low.water.km2)} km²), most in {high.year} ({rough_km2(high.water.km2)} km²)")
    lines.append(WATER_METHOD)
    return lines


def green_report(result: Result) -> list[str]:
    """Green cover in the same months each year, without treating gaps as bare ground."""
    width, height = result.box_km()
    months = month_label(result.plan.months)
    lines = [f"Green vegetation inside the {width:.1f} × {height:.1f} km box, {months} each year:"]
    for frame in result.frames:
        if frame.composite is None:
            continue
        green = frame.green
        if green is None:
            lines.append(f"  {frame.year}  not measured (no usable red and near-infrared pairs)")
            continue
        notes = []
        if green.unseen_km2 > 0.05 * green.box_km2:
            notes.append(f"{green.unseen_km2 / green.box_km2:.0%} of the box unmeasured, so this may be low")
        if result.plan.unfinished(frame.year):
            notes.append("these months aren't over yet")
        lines.append(f"  {frame.year}  {rough_km2(green.km2)} km²" + (f"  ({'; '.join(notes)})" if notes else ""))
    lines.append(GREEN_METHOD)
    return lines


def _save_geotiff(path: Path, grid: Grid, rgb: np.ndarray, valid: np.ndarray, year: int) -> None:
    """Keep the coverage mask in the file, since a pixel we saw can also turn black after stretching."""
    with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True), rasterio.open(
        path, "w", driver="GTiff", width=grid.width, height=grid.height, count=3, dtype="uint8",
        crs=grid.crs, transform=grid.transform, photometric="RGB", compress="deflate",
    ) as tif:
        tif.write(rgb.transpose(2, 0, 1))
        tif.write_mask(valid)
        tif.update_tags(TIFFTAG_COPYRIGHT=credit(year, year))


def check_places(out: Path | None, folders: list[Path]) -> None:
    """Stop before the downloads, not after them, if the files can't be written."""
    if out is not None and out.is_dir():
        raise IsADirectoryError(errno.EISDIR, "There is a folder with that name", str(out))
    if out is not None and out.exists() and not os.access(out, os.W_OK):
        raise PermissionError(errno.EACCES, "That file is write-protected", str(out))
    for folder in folders:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=folder):
            pass


def _save_whole(frames: list[Image.Image], path: Path, seconds: float | None, max_bytes: int) -> int:
    """`save_animation` under another name first, so a run that is stopped or finds the disk full
    leaves the file that was there before as it was."""
    path = path.resolve()  # where a link points to, so the link stays one
    partial = path.with_name(f".earthlapse-{secrets.token_hex(6)}{path.suffix}")
    try:
        width = save_animation(frames, partial, seconds=seconds, max_bytes=max_bytes)
        os.replace(partial, path)
    finally:
        partial.unlink(missing_ok=True)
    return width


def make_timelapse(
    plan: Plan,
    cache: Cache,
    log: Log,
    out: Path | None = None,
    folder: Path = Path(),
    ext: str = ".gif",
    width: int = 720,
    max_passes: int = 6,
    frames_dir: Path | None = None,
    geotiff_dir: Path | None = None,
    progress: Progress | None = None,
    water: bool = False,
    watermark: bool = True,
    seconds: float | None = None,
    max_bytes: int = GIF_MAX_BYTES,
    green: bool = False,
) -> Result:
    """Download, blend and draw every year of the plan, then save the animation.

    `out` is the file to write; without it the file goes in `folder`, named after the place and years.
    With `water`, each year's frame also measures the open water in the box (see `water_report`).
    With `green`, it estimates the green vegetation (see `green_report`).
    Without `watermark`, the pictures leave out the tool's name (see `render.annotate`).
    """
    started = time.time()
    height = round(plan.grid.height * width / plan.grid.width) + sum(label_bars(width))
    if max(width, height) > MAX_SIDE_PX:
        raise ValueError(
            f"each picture would be {width:,} x {height:,} pixels, and {MAX_SIDE_PX:,} is the most a side can have: "
            "choose a smaller --width, or a box that isn't so narrow"
        )
    check_places(out, [d for d in (out.parent if out else folder, frames_dir, geotiff_dir) if d is not None])
    years, months = plan.years, plan.months
    log(f"Building {years[0]}–{years[-1]}:")
    frames = build_years(
        plan.area, plan.grid, years, months, cache, log,
        max_passes=max_passes, progress=progress, water=water, green=green, catalogue=plan.catalogue,
    )
    if cache.trouble:
        log(f"  the downloads couldn't be kept for next time: {cache.trouble}")
    for frame in frames:
        in_progress = plan.unfinished(frame.year)
        if frame.composite is None:
            if in_progress:
                frame.note = f"{month_label(months)} {frame.year} isn't over yet"
            log(f"  {frame.year}  skipped: {frame.note}")
            continue
        c = frame.composite
        cloudy = f", {c.filled:.0%} seen only through cloud" if c.filled >= 0.005 else ""
        partial = " (these months aren't over yet)" if in_progress else ""
        log(f"  {frame.year}  {c.passes} passes, {c.clear:.0%} seen clearly{cloudy}{partial}")

    usable = [f for f in frames if f.composite is not None]
    if not usable:
        raise NothingToShow("No usable pictures for any year. Try other --months, or a later --from.")
    full_range = usable[0].composite.full_range  # all years or none
    washed_out = not full_range and too_bright([f.composite.image for f in usable])
    if washed_out:
        log(f"  {WASHED_OUT}")
    if progress is not None:
        progress.begin("making the animation", 1)

    valids = [f.composite.image.max(axis=0) > 0 for f in usable]
    desert = full_range or washed_out
    clean = remove_haze([f.composite.image for f in usable], desert=desert)
    white = white_point(clean, valids, desert=desert)
    season = month_label(months)
    label, resolution = plan.area.label, plan.grid.resolution
    pictures, rendered = [], []
    for frame, picture, valid in zip(usable, clean, valids):
        rgb = apply_stretch(picture, white, valid)
        pictures.append(rgb)
        if geotiff_dir:
            geotiff_dir.mkdir(parents=True, exist_ok=True)
            _save_geotiff(geotiff_dir / f"{slugify(label)}_{frame.year}.tif", plan.grid, rgb, valid, frame.year)
        if frames_dir:
            frames_dir.mkdir(parents=True, exist_ok=True)
            full = annotate(rgb, label, frame.year, season, resolution, watermark=watermark)
            full.save(frames_dir / f"{slugify(label)}_{frame.year}.png")
        small = resize(rgb, width)
        metres_per_px = resolution * rgb.shape[1] / small.shape[1]
        rendered.append(annotate(small, label, frame.year, season, metres_per_px, watermark=watermark))

    if out is None:
        out = folder / f"{slugify(label)}_{usable[0].year}-{usable[-1].year}{ext}"
    written = _save_whole(rendered, out, seconds, max_bytes)
    if progress is not None:
        progress.step()
    return Result(
        path=out,
        plan=plan,
        frames=frames,
        shown=[f.year for f in usable],
        pictures=pictures,
        frame_width=rendered[0].width,
        width=written,
        size_bytes=out.stat().st_size,
        seconds=time.time() - started,
        watermark=watermark,
        washed_out=washed_out,
    )
