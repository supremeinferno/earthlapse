"""The command line: earthlapse timelapse "Navi Mumbai International Airport" """

from __future__ import annotations

import argparse
import re
import sys
import time
import urllib.error
from collections.abc import Callable
from datetime import date
from pathlib import Path

from . import __version__
from .cache import Cache
from .grid import make_grid
from .place import PlaceNotFound, resolve_area
from .render import annotate, apply_stretch, remove_haze, resize, save_animation, white_point
from .stac import clearest_months, month_label, parse_months, period
from .timelapse import build_years

FORMATS = (".gif", ".webp", ".mp4")


def _logger(quiet: bool) -> Callable[[str], None]:
    def log(message: str) -> None:
        if not quiet:
            print(message, file=sys.stderr, flush=True)

    return log


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "area"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="earthlapse", description="Watch any place on Earth change, from free Sentinel-2 satellite images."
    )
    parser.add_argument("--version", action="version", version=f"earthlapse {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    t = commands.add_parser(
        "timelapse",
        help="one cloud-free picture per year, as a GIF, WebP or MP4",
        description="Make a timelapse of a place: one cloud-free picture per year, from the same months each year.",
        epilog=(
            "examples:\n"
            '  earthlapse timelapse "Navi Mumbai International Airport"\n'
            "  earthlapse timelapse --center 52.40,13.79 --size 6km --from 2018 --out giga-berlin.mp4"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    t.add_argument("place", nargs="?", help='a place name, looked up in OpenStreetMap, e.g. "Lake Mead"')
    t.add_argument("--center", metavar="LAT,LON", help="the middle of the area, instead of a place name")
    t.add_argument("--bbox", metavar="W,S,E,N", help="an exact area in degrees: west,south,east,north")
    t.add_argument("--size", default="auto", help="side of the square area, e.g. 8km or 500m (default: fit the place)")
    t.add_argument("--from", dest="first", type=int, default=2017, metavar="YEAR", help="first year (default 2017)")
    t.add_argument("--to", dest="last", type=int, metavar="YEAR", help="last year (default: the last year whose months are over)")
    t.add_argument("--months", default="auto", help="months of each year to use, e.g. 1-3 or jan-mar (default: the 3 clearest)")
    t.add_argument("--out", type=Path, help="output file: .gif (default), .webp or .mp4")
    t.add_argument("--width", type=int, default=720, help="output width in pixels (default 720)")
    t.add_argument("--frames-dir", type=Path, help="also save every year as a full-size PNG in this folder")
    t.add_argument("--max-passes", type=int, default=6, help="most satellite passes to blend per year (default 6)")
    t.add_argument("--no-cache", action="store_true", help="don't read or write the download cache")
    t.add_argument("--quiet", action="store_true", help="print only the output path")
    return parser


def run_timelapse(args: argparse.Namespace) -> int:
    log = _logger(args.quiet)
    started = time.time()
    if args.out is not None and args.out.suffix.lower() not in FORMATS:
        raise ValueError(f"--out must end in {', '.join(FORMATS)}")
    if args.last is not None and args.first > args.last:
        raise ValueError("--from must not be after --to")
    if args.first < 2015:
        raise ValueError("Sentinel-2 started in mid-2015, so --from must be 2015 or later")
    if args.width < 64:
        raise ValueError("--width must be at least 64 pixels")

    cache = Cache(enabled=not args.no_cache)
    area, notes = resolve_area(args.place, args.center, args.bbox, args.size, cache)
    for note in notes:
        log(note)
    grid = make_grid(area)
    log(
        f"Area: {grid.width * grid.resolution / 1000:.1f} × {grid.height * grid.resolution / 1000:.1f} km, "
        f"{grid.resolution:g} m pixels ({grid.width} × {grid.height})"
    )

    months = parse_months(args.months)
    if months is None:
        reference = date.today().year - 1
        months = clearest_months(*area.center, reference, cache)
        log(f"Months: {month_label(months)}, the clearest in {reference} (change with --months)")
    else:
        log(f"Months: {month_label(months)}")

    today = date.today()

    def unfinished(year: int) -> bool:
        return period(year, months)[1] >= today

    # By default stop at the last year whose months are over, so a run in January 2027 with
    # Jul-Sep months ends at 2026 instead of showing an empty or half-made 2027.
    last = args.last if args.last is not None else (today.year - 1 if unfinished(today.year) else today.year)
    if args.first > last:
        raise ValueError(f"--from {args.first} is after the last finished year, {last}; add --to to choose")
    years = list(range(args.first, last + 1))
    log(f"Building {years[0]}–{years[-1]}:")
    frames = build_years(area, grid, years, months, cache, log, max_passes=args.max_passes)
    for frame in frames:
        in_progress = unfinished(frame.year)
        if frame.composite is None:
            reason = f"{month_label(months)} {frame.year} isn't over yet" if in_progress else frame.note
            log(f"  {frame.year}  skipped: {reason}")
            continue
        c = frame.composite
        cloudy = f", {c.filled:.0%} seen only through cloud" if c.filled >= 0.005 else ""
        partial = " (these months aren't over yet)" if in_progress else ""
        log(f"  {frame.year}  {c.passes} passes, {c.clear:.0%} seen clearly{cloudy}{partial}")

    usable = [f for f in frames if f.composite is not None]
    if not usable:
        log("No usable pictures for any year. Try other --months, or a later --from.")
        return 1

    valids = [f.composite.image.max(axis=0) > 0 for f in usable]
    clean = [remove_haze(f.composite.image) for f in usable]
    white = white_point(clean, valids)
    season = month_label(months)
    out = args.out or Path(f"{slugify(area.label)}_{usable[0].year}-{usable[-1].year}.gif")
    rendered = []
    for frame, picture, valid in zip(usable, clean, valids):
        rgb = apply_stretch(picture, white, valid)
        if args.frames_dir:
            args.frames_dir.mkdir(parents=True, exist_ok=True)
            full = annotate(rgb, area.label, frame.year, season, grid.resolution)
            full.save(args.frames_dir / f"{slugify(area.label)}_{frame.year}.png")
        small = resize(rgb, args.width)
        metres_per_px = grid.resolution * rgb.shape[1] / small.shape[1]
        rendered.append(annotate(small, area.label, frame.year, season, metres_per_px))

    if out.parent != Path(""):
        out.parent.mkdir(parents=True, exist_ok=True)
    written_width = save_animation(rendered, out)
    log(f"Wrote {out} ({out.stat().st_size / 1e6:.1f} MB, {len(rendered)} frames) in {time.time() - started:.0f}s")
    if written_width < rendered[0].width:
        log(f"  The GIF was shrunk to {written_width} px to stay under 3 MB. For full size, use --out with .webp or .mp4")
    log(f'When you share it, credit: "Contains modified Copernicus Sentinel data {usable[0].year}–{usable[-1].year}"')
    print(out)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "timelapse":
            return run_timelapse(args)
    except (ValueError, PlaceNotFound) as error:
        print(f"earthlapse: {error}", file=sys.stderr)
        return 2
    except urllib.error.URLError as error:
        print(f"earthlapse: network problem: {error.reason}", file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        return 130
    return 0
