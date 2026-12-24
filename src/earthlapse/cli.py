"""The command line: earthlapse timelapse "Navi Mumbai International Airport" """

from __future__ import annotations

import argparse
import sys
import urllib.error
from collections.abc import Callable
from pathlib import Path

from . import __version__
from .cache import Cache
from .pipeline import FORMATS, NothingToShow, make_plan, make_timelapse, water_report
from .place import POINT_SIDE_M, PlaceNotFound, PlaceSearchFailed
from .render import GIF_MAX_BYTES


def _logger(quiet: bool) -> Callable[[str], None]:
    def log(message: str) -> None:
        if not quiet:
            print(message, file=sys.stderr, flush=True)

    return log


def _path(text: str) -> Path:
    """A path from the command line, with ~ expanded even when it arrives quoted (agents often quote)."""
    return Path(text).expanduser()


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
    t.add_argument(
        "place",
        nargs="?",
        help='a place name, looked up in OpenStreetMap, e.g. "Lake Mead" (with --center or --bbox it is not looked up: it only becomes the title)',
    )
    t.add_argument(
        "--center",
        metavar="LAT,LON",
        help="the middle of the area, instead of a place name (a name given too is not looked up: it only becomes the title)",
    )
    t.add_argument(
        "--bbox",
        metavar="W,S,E,N",
        help="an exact area in degrees: west,south,east,north (a name given too is not looked up: it only becomes the title)",
    )
    t.add_argument(
        "--size",
        default="auto",
        help=f"side of the square area, e.g. 8km or 500m (default: fit the place, or {POINT_SIDE_M / 1000:g} km around --center)",
    )
    t.add_argument("--from", dest="first", type=int, default=2017, metavar="YEAR", help="first year (default 2017)")
    t.add_argument("--to", dest="last", type=int, metavar="YEAR", help="last year (default: the last year whose months are over)")
    t.add_argument("--months", default="auto", help="months of each year to use, e.g. 1-3 or jan-mar (default: the 3 clearest)")
    t.add_argument("--out", type=_path, help="output file: .gif (default), .webp or .mp4")
    t.add_argument("--width", type=int, default=720, help="output width in pixels (default 720)")
    t.add_argument("--frames-dir", type=_path, help="also save every year as a full-size PNG in this folder")
    t.add_argument(
        "--sheet", type=_path, metavar="FILE", help="also save every year side by side in one .jpg or .png (for AI agents)"
    )
    t.add_argument(
        "--no-watermark",
        dest="watermark",
        action="store_false",
        help='leave out the small "earthlapse" at the right of the bar above each picture (the data credit stays)',
    )
    t.add_argument(
        "--water",
        action="store_true",
        help="also measure the open water in the area each year, in km² (downloads two more bands per pass)",
    )
    t.add_argument(
        "--max-passes",
        type=int,
        default=6,
        help=(
            "most satellite passes to blend per year (default 6); "
            "a big area can get a few more, for parts that no chosen pass covers"
        ),
    )
    t.add_argument("--no-cache", action="store_true", help="don't read or write the download cache")
    t.add_argument("--quiet", action="store_true", help="print only the output path")

    w = commands.add_parser(
        "web",
        help="open a page in your browser: type a place, watch it download, see every year",
        description=(
            "Open earthlapse as a page in your browser. It runs on this computer and answers only this computer. "
            "Timelapses are saved in ~/earthlapse, or in $EARTHLAPSE_OUT if set."
        ),
    )
    w.add_argument("--port", type=int, help="port to use (default 8765, or any free one if that is taken)")
    w.add_argument("--no-browser", dest="browser", action="store_false", help="only print the address, don't open it")

    commands.add_parser(
        "mcp",
        help="run as an MCP server, so AI agents (Claude Code, Codex, Cursor...) can make timelapses",
        description=(
            "Talk MCP over stdin/stdout. Point your agent at the command `earthlapse mcp`. "
            "Animations are saved in ~/earthlapse, or in $EARTHLAPSE_OUT if set."
        ),
    )
    return parser


def run_timelapse(args: argparse.Namespace) -> int:
    log = _logger(args.quiet)
    if args.out is not None and args.out.suffix.lower() not in FORMATS:
        raise ValueError(f"--out must end in {', '.join(FORMATS)}")
    if args.width < 64:
        raise ValueError("--width must be at least 64 pixels")
    if args.sheet is not None and args.sheet.suffix.lower() not in (".jpg", ".jpeg", ".png"):
        raise ValueError("--sheet must end in .jpg or .png")

    cache = Cache(enabled=not args.no_cache)
    plan = make_plan(args.place, args.center, args.bbox, args.size, args.first, args.last, args.months, cache, log)
    try:
        result = make_timelapse(
            plan,
            cache,
            log,
            out=args.out,
            width=args.width,
            max_passes=args.max_passes,
            frames_dir=args.frames_dir,
            water=args.water,
            watermark=args.watermark,
        )
    except NothingToShow as error:
        log(str(error))
        return 1

    if args.water:
        for line in water_report(result):
            log(line)

    log(f"Wrote {result.path} ({result.size_bytes / 1e6:.1f} MB, {len(result.shown)} frames) in {result.seconds:.0f}s")
    if result.width < result.frame_width:
        # Below GIF_MIN_WIDTH the GIF writer gives up, so the file can be over 3 MB: claim the limit only if met.
        goal = " to stay under 3 MB" if result.size_bytes <= GIF_MAX_BYTES else ""
        log(f"  The GIF was shrunk to {result.width} px{goal}. For full size, use --out with .webp or .mp4")
    if args.sheet:
        if args.sheet.parent != Path():
            args.sheet.parent.mkdir(parents=True, exist_ok=True)
        result.sheet().save(args.sheet, quality=85)
        log(f"Wrote {args.sheet}: every year side by side")
    log(f'When you share it, credit: "{result.credit}"')
    print(result.path)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "mcp":
        from .mcp_server import serve  # imported only here, so the timelapse command starts fast

        return serve()
    if args.command == "web":
        from .web import serve as serve_web

        return serve_web(args.port, args.browser)
    try:
        if args.command == "timelapse":
            return run_timelapse(args)
    except (ValueError, PlaceNotFound) as error:
        print(f"earthlapse: {error}", file=sys.stderr)
        return 2
    except PlaceSearchFailed as error:
        print(
            f"earthlapse: {error} Give the area with --center LAT,LON or --bbox W,S,E,N instead, "
            f"which needs no search, or {error.server_advice()}.",
            file=sys.stderr,
        )
        return 3
    except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
        print(f"earthlapse: network problem: {getattr(error, 'reason', error)}", file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        return 130
    return 0
