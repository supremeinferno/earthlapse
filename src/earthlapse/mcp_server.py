"""earthlapse for AI agents: an MCP server with one tool, `timelapse`.

Start it with `earthlapse mcp`; it talks MCP over stdin/stdout.

A place that hasn't been fetched before takes a minute or more to download, and some agents stop
waiting for a tool after about a minute. So the work runs in the background: each call waits up
to EARTHLAPSE_MCP_WAIT seconds (40 by default), and if the timelapse isn't ready by then it
answers "running" and asks the agent to call again with the same arguments. The next call picks
up the same job, so nothing is lost or downloaded twice.

Chat apps that can show a page with an answer also get every year with a slider: see chat.py.
"""

import base64
import io
import logging
import os
import sys
import time
import urllib.error
from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

import anyio
from mcp.server.apps import client_supports_apps
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, ImageContent, TextContent, ToolAnnotations
from pydantic import Field

from . import __version__, chat
from .cache import Cache
from .pipeline import (
    FORMATS,
    GREEN_METHOD,
    PLANETARY_SOURCE,
    WASHED_OUT,
    WATER_METHOD,
    NothingToShow,
    Plan,
    Result,
    green_report,
    make_plan,
    make_timelapse,
    output_folder,
    percent_done,
    rough_km2,
    stage_text,
    water_report,
)
from .place import PlaceNotFound, PlaceSearchFailed
from .render import GIF_MAX_BYTES
from .stac import month_label
from .timelapse import Progress

DEFAULT_WAIT_S = 40.0  # under the ~60 s some agents give a tool call, with room left for the reply

INSTRUCTIONS = """\
earthlapse shows how any place on Earth has changed since 2017, from free Sentinel-2 satellite \
images: one cloud-free picture per year, from the same months each year. Pixels are 10 m, so \
roads, buildings, airports, lakes, rivers, coastlines, fields and forests show; cars and single \
trees don't. On request it also estimates open water and green vegetation in the box each year.

Use the timelapse tool when someone asks how a place changed over the years, or wants to see \
something being built, drying up, flooding, eroding or being cleared.

- A place that hasn't been fetched before takes one to three minutes, a desert longer. If the result's status is \
"running" or "queued", call timelapse again with exactly the same arguments: it picks up where \
it left off.
- The result includes a picture of every year side by side. Look at it before describing what \
changed and when.
- Check which place OpenStreetMap matched. If it's the wrong one, call again with a fuller name \
or with center="lat,lon".
- For lakes, reservoirs, rivers, floods, wetlands or coastlines, set water=true to get the open \
water inside the box each year, in km². It is the box, not the whole place, and each year is a \
few passes, so tides and the passes' dates move it: give the figures as rough and describe big, \
lasting changes.
- Set green=true when asked about green cover (alone or together with water=true). It counts crops, \
lawns and trees alike, and may miss sparse plants. Pass on the unmeasured shares; don't count them \
as bare ground. A drop alone doesn't show that trees were cut down. These two are all the tool \
measures; don't put numbers on anything else.
- Anything shared must carry the credit line from the result ("Contains modified Copernicus \
Sentinel data ...").
"""


_request: ContextVar[str] = ContextVar("request", default="")  # this call's arguments, as the page in the chat knows them


class _Server(MCPServer):
    async def call_tool(self, name: str, arguments: dict[str, Any], context: Context | None = None) -> CallToolResult:
        """Refuse arguments the tool doesn't have. The library drops them without a word, and an agent
        that sent an unsupported option would think it had asked for something."""
        for tool in await self.list_tools():
            known = tool.input_schema["properties"]
            unknown = [argument for argument in arguments if argument not in known]
            if tool.name == name and unknown:
                raise ToolError(
                    f"Nothing was made: {name} has no argument called {' or '.join(unknown)}. It has {', '.join(known)}. "
                    "Some options, such as --seconds, are only on the command line: see earthlapse timelapse --help."
                )
        _request.set(chat.fingerprint(arguments))
        return await super().call_tool(name, arguments, context)


server = _Server(
    name="earthlapse",
    title="earthlapse",
    version=__version__,
    instructions=INSTRUCTIONS,
    extensions=[chat.apps],
    middleware=[chat.only_for_pages],
)
# The SDK turns logging on; rasterio then chatters ("boto3 not available...") into the agent's MCP log.
logging.getLogger("rasterio").setLevel(logging.WARNING)

# One build at a time. Each already downloads in parallel; two at once would only compete.
_builder = ThreadPoolExecutor(max_workers=1, thread_name_prefix="earthlapse-build")


@dataclass
class Job:
    future: Future
    progress: Progress
    plan: Plan
    album: chat.Album | None  # for the page in the chat, if this app shows one


_jobs: dict[tuple, Job] = {}
_ours: set[Path] = set()  # files named by an agent that this server was asked to write, so may write again

# The pipeline's messages name command-line flags; agents know these as tool arguments.
_ARGUMENT_NAMES = {"--from": "from_year", "--to": "to_year", "--months": "months", "--size": "size", "--center": "center", "--bbox": "bbox", "--width": "width"}


def _wait_budget() -> float:
    try:
        return max(0.0, float(os.environ.get("EARTHLAPSE_MCP_WAIT", DEFAULT_WAIT_S)))
    except ValueError:
        return DEFAULT_WAIT_S


def _log(message: str) -> None:
    """Build messages go to stderr: stdout carries the MCP conversation and must stay clean."""
    print(message, file=sys.stderr, flush=True)


def _quiet(message: str) -> None:
    """The plan is worked out again on every follow-up call; its messages would only repeat."""


def _for_agents(text: str) -> str:
    for flag, name in _ARGUMENT_NAMES.items():
        text = text.replace(flag, name)
    return text


def _target(out: str | None, fmt: str) -> Path | None:
    """The file to write, if the agent named one, with links and ".." followed to where they lead.
    Its extension, if it has one, decides the format."""
    if not out:
        return None
    path = Path(out).expanduser()
    if not path.suffix:
        path = path.with_suffix(f".{fmt}")
    if path.suffix.lower() not in FORMATS:
        raise ValueError(f"out must end in {', '.join(FORMATS)}, or have no extension")
    folder = output_folder()
    target = (folder / path).resolve()  # a full path stays as it is
    if not path.is_absolute() and not target.is_relative_to(folder):
        raise ValueError(f"out leads out of the output folder, {folder}: give a name inside it, or a full path")
    return target


def _check_free(target: Path) -> None:
    """An agent can be mistaken, or be talked into something by a page it read, so it may not write
    over somebody's own video. Files in the output folder are earthlapse's, and can be made again."""
    if target.exists() and target not in _ours and not target.is_relative_to(output_folder()):
        raise ToolError(f"{target} exists already, and earthlapse didn't make it just now. Choose another name for out.")


def _tool_error(error: Exception, place: str | None) -> ToolError:
    if isinstance(error, PlaceNotFound):
        return ToolError(
            f"OpenStreetMap has no place called {place!r}. Try a fuller name (add the city or country), "
            'or give center as "lat,lon" instead.'
        )
    if isinstance(error, PlaceSearchFailed):
        return ToolError(
            f'{error} If you know where {place!r} is, call again with center as "lat,lon" (and a size) or '
            'bbox as "west,south,east,north": that needs no search. Don\'t call again with the same place '
            f"name straight away. The user can also {error.server_advice()}."
        )
    if isinstance(error, NothingToShow):
        return ToolError("No year had a usable picture of this place. Try other months, or a later from_year.")
    if isinstance(error, ValueError):
        return ToolError(_for_agents(str(error)))
    if isinstance(error, (urllib.error.URLError, TimeoutError, ConnectionError)):
        reason = getattr(error, "reason", error)
        return ToolError(
            f"Couldn't reach the satellite image catalogue or OpenStreetMap ({reason}). "
            "Check the internet connection, then call again."
        )
    return ToolError(f"earthlapse failed: {type(error).__name__}: {error}")


def _make(album: chat.Album | None, place: str | None, plan: Plan, *args: Any, **options: Any) -> Result:
    """The work of a job: the timelapse, and its pictures for the page in the chat if this app shows one."""
    if album is None:
        return make_timelapse(plan, *args, **options)
    album.status = "running"
    try:
        result = make_timelapse(plan, *args, **options)
        album.fill(result)
    except Exception as error:
        album.problem, album.status = str(_tool_error(error, place)), "failed"
        raise
    album.status = "done"
    return result


def _not_yet(job: Job) -> CallToolResult:
    label = job.plan.area.label
    if not job.future.running():
        text = (
            f"Queued: another timelapse is still downloading, and {label} is next. "
            "Call timelapse again with exactly the same arguments to keep waiting."
        )
        data: dict = {"status": "queued"}
    else:
        stage, done, total = job.progress.snapshot()
        percent = percent_done(job.progress)
        text = (
            f"Still working on {label}: {stage_text(job.progress)} (about {percent:.0f}% done). "
            "A first run for a place downloads about 15 MB per year, or 50 MB in a desert; after that it takes seconds.\n"
            "Call timelapse again with exactly the same arguments to keep waiting. "
            "The work carries on in the background, and nothing is downloaded twice."
        )
        data = {"status": "running", "stage": stage, "done": done, "total": total, "percent": round(percent)}
    return CallToolResult(content=[TextContent(type="text", text=text)], structured_content=data)


def _finished(result: Result, water: bool = False, green: bool = False) -> CallToolResult:
    plan, area, grid = result.plan, result.plan.area, result.plan.grid
    path = result.path.expanduser().resolve()
    season = month_label(plan.months)
    lat, lon = area.center
    width_km, height_km = grid.width * grid.resolution / 1000, grid.height * grid.resolution / 1000
    notes = [_for_agents(n) for n in plan.notes if not n.startswith("Found ")]
    if plan.catalogue.planetary:
        notes.append(PLANETARY_SOURCE)
    if result.washed_out:
        notes.append(WASHED_OUT.replace("The same command again", "Calling again with the same arguments"))

    buffer = io.BytesIO()
    result.sheet().save(buffer, "JPEG", quality=85)

    lines = [
        f"Timelapse saved: {path}",
        f"({path.suffix[1:].upper()}, {len(result.shown)} frames, {result.width} px wide, {result.size_bytes / 1e6:.1f} MB)",
    ]
    if result.width < result.frame_width:
        # Below GIF_MIN_WIDTH the GIF writer gives up, so the file can be over 3 MB: claim the limit only if met.
        goal = " to stay under 3 MB" if result.size_bytes <= GIF_MAX_BYTES else ""
        lines.append(f"The GIF was shrunk from {result.frame_width} px to {result.width} px{goal}; webp or mp4 keep full size.")
    if area.found:
        lines.append(f"Place matched in OpenStreetMap: {area.found}")
    lines.append(f"Area: {width_km:.1f} × {height_km:.1f} km around {lat:.4f}, {lon:.4f}, with {grid.resolution:g} m pixels.")
    why = ", the clearest months here" if plan.months_auto else ""
    lines.append(f"Each frame blends cloud-free views from {season} of that year{why}.")
    lines += notes
    lines += ["", "Years:"]
    years = []
    for frame in result.frames:
        c = frame.composite
        unfinished = plan.unfinished(frame.year)
        if c is None:
            lines.append(f"  {frame.year}: skipped, {frame.note}")
        else:
            cloudy = f", {c.filled:.0%} seen only through cloud" if c.filled >= 0.005 else ""
            partial = " (these months aren't over yet)" if unfinished else ""
            lines.append(f"  {frame.year}: {c.passes} passes ({', '.join(frame.dates)}), {c.clear:.0%} seen clearly{cloudy}{partial}")
        year = {
            "year": frame.year,
            "shown": c is not None,
            "passes": int(c.passes) if c else 0,
            "clear": round(float(c.clear), 3) if c else 0.0,
            "dates": list(frame.dates),
            "unfinished": unfinished,  # the year's months are still going on, so its picture may be partial
            "note": frame.note or None,
        }
        if water:
            w = frame.water
            year["water_km2"] = float(rough_km2(w.km2)) if w else None
            year["water_unseen_km2"] = float(rough_km2(w.unseen_km2)) if w else None
        if green:
            g = frame.green
            year["green_km2"] = float(rough_km2(g.km2)) if g else None
            year["green_unseen_km2"] = float(rough_km2(g.unseen_km2)) if g else None
        years.append(year)
    if water:
        lines += ["", *water_report(result)]
    if green:
        lines += ["", *green_report(result)]
    lines += [
        "",
        f"The image shows every year in order, {result.shown[0]} at top left.",
        f'When sharing, credit: "{result.credit}"',
    ]
    data = {
        "status": "done",
        "path": str(path),
        "format": path.suffix[1:].lower(),
        "frames": len(result.shown),
        "width": int(result.width),
        "size_bytes": int(result.size_bytes),
        "place": {
            "label": area.label,
            "matched": area.found or None,
            "center": [round(lat, 5), round(lon, 5)],
            "bbox": [round(v, 5) for v in area.bbox],
            "size_km": [round(width_km, 2), round(height_km, 2)],
        },
        "pixel_m": float(grid.resolution),
        "months": season,
        "months_auto": plan.months_auto,
        "years": years,
        "notes": notes,
        "credit": result.credit,
    }
    if water:
        measured = [f.water for f in result.frames if f.water is not None]
        data["water"] = {
            "box_km": [round(width_km, 2), round(height_km, 2)],
            "pixel_m": float(measured[0].pixel_m) if measured else None,
            "method": WATER_METHOD,
        }
    if green:
        measured = [f.green for f in result.frames if f.green is not None]
        data["green"] = {
            "box_km": [round(width_km, 2), round(height_km, 2)],
            "pixel_m": float(measured[0].pixel_m) if measured else None,
            "method": GREEN_METHOD,
        }
    image = ImageContent(type="image", data=base64.b64encode(buffer.getvalue()).decode("ascii"), mime_type="image/jpeg")
    return CallToolResult(content=[image, TextContent(type="text", text="\n".join(lines))], structured_content=data)


@server.tool(
    title="Satellite timelapse of a place",
    annotations=ToolAnnotations(
        title="Satellite timelapse of a place",
        read_only_hint=False,  # it saves a file
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=True,  # it looks places and images up on the internet
    ),
    # Claude Code shows a server's tools by name only until they're needed, and Claude then often
    # makes its first call without arguments. There is one tool here, so ask for it in full.
    meta={"anthropic/alwaysLoad": True, "ui": {"resourceUri": chat.PAGE}},
)
async def timelapse(
    ctx: Context,
    place: Annotated[
        str | None,
        Field(
            description='A place name, looked up in OpenStreetMap: "Navi Mumbai International Airport", "Lake Mead", '
            '"Gigafactory Texas". Be specific (add the city or country) so the right place is matched. '
            "Given together with center or bbox it isn't looked up: it only becomes the title."
        ),
    ] = None,
    center: Annotated[
        str | None,
        Field(
            description='Instead of a name: the middle of the area as "lat,lon" in degrees, e.g. "18.99,73.07". '
            "With center or bbox, place only sets the title."
        ),
    ] = None,
    bbox: Annotated[
        str | None, Field(description='Instead of a name: an exact area as "west,south,east,north" in degrees.')
    ] = None,
    size: Annotated[
        str,
        Field(
            description='Side of the square area, e.g. "8km" or "500m". "auto" fits a named place '
            "(4 to 25 km); a center alone gets 6 km."
        ),
    ] = "auto",
    from_year: Annotated[
        int, Field(ge=2015, description="First year to show. Images start in 2015; 2017 is the first full year everywhere.")
    ] = 2017,
    to_year: Annotated[
        int | None, Field(description="Last year to show. By default, the latest year whose months are over.")
    ] = None,
    months: Annotated[
        str,
        Field(
            description='Months of each year to use, e.g. "1-3" or "jan-mar". "auto" picks the clearest 3 months in a '
            "row of last year (never across New Year), by the median cloud cover of each month's passes over the "
            "centre of the area, and uses them for every year. Beyond 35°N only runs inside April to October are "
            "considered; beyond 35°S only January to March or October to December."
        ),
    ] = "auto",
    format: Annotated[
        Literal["webp", "gif", "mp4"],
        Field(
            description='"webp": small and full size, plays in browsers and on GitHub. "gif": plays everywhere, '
            'but shrinks to stay under 3 MB. "mp4": for video posts.'
        ),
    ] = "webp",
    width: Annotated[int, Field(ge=64, le=2048, description="Width of the animation in pixels.")] = 720,
    water: Annotated[
        bool,
        Field(
            description="Also measure the open water inside the box each year, in km²: for lakes, reservoirs, "
            "rivers, floods, wetlands and coastlines. Adds a smaller second download per pass."
        ),
    ] = False,
    green: Annotated[
        bool,
        Field(
            description="Also estimate the green vegetation inside the box each year, in km², using the red and "
            "near-infrared bands. Can be combined with water. Includes crops, lawns and trees, not just forest."
        ),
    ] = False,
    watermark: Annotated[
        bool,
        Field(
            description='Write "earthlapse" small at the right of the bar above each picture. Set false only if '
            "the user asks for it to be left out. The data credit stays either way."
        ),
    ] = True,
    out: Annotated[
        str | None,
        Field(
            description="File to save to. A bare name or relative path goes inside the output folder "
            "(~/earthlapse, or $EARTHLAPSE_OUT). By default: <place>_<first>-<last>.<format> there. "
            "Outside that folder, a file that exists already isn't written over."
        ),
    ] = None,
) -> CallToolResult:
    """Make a cloud-free satellite timelapse of a place: one picture per year since 2017, from the
    same months each year, saved as an animation.

    Give a place name, or center, or bbox. Returns a picture of every year side by side, the saved
    file's path, the place OpenStreetMap matched, and how clear each year was; with water=true, also
    the open water in the box each year, and with green=true, the green vegetation. A new place
    takes one to three minutes: if the status is
    "running" or "queued", call again with exactly the same arguments.
    """
    started = time.monotonic()
    budget = _wait_budget()
    cache = Cache()
    try:
        target = _target(out, format)
        plan = await anyio.to_thread.run_sync(
            lambda: make_plan(place, center, bbox, size, from_year, to_year, months, cache, _quiet)
        )
    except Exception as error:
        raise _tool_error(error, place) from error

    ext = target.suffix.lower() if target else f".{format}"
    # The label is the title on every frame, so a call that only renames the place is a new job.
    key = (plan.grid.signature(), plan.area.label, tuple(plan.years), plan.months, ext, width, str(target), water, green, watermark)
    job = _jobs.get(key)
    if job is None:
        for old in [k for k, j in _jobs.items() if j.future.done()]:
            del _jobs[old]  # results nobody came back for; the disk cache makes a rerun quick anyway
        if target:
            _check_free(target)
            _ours.add(target)
        progress = Progress()
        album = chat.new_album(plan.area.label, progress) if client_supports_apps(ctx) else None
        future = _builder.submit(
            _make,
            album,
            place,
            plan,
            cache,
            _log,
            out=target,
            folder=output_folder(),
            ext=ext,
            width=width,
            progress=progress,
            water=water,
            green=green,
            watermark=watermark,
        )
        job = _jobs[key] = Job(future, progress, plan, album)
    for_page = {chat.KEY: job.album.answer(_request.get())} if job.album else None

    reported = -1.0
    while not job.future.done():
        if job.future.running():
            percent = percent_done(job.progress)
            if percent > reported:  # progress must only go up
                await ctx.report_progress(percent, 100, stage_text(job.progress))
                reported = percent
        left = budget - (time.monotonic() - started)
        if left <= 0:
            break
        await anyio.sleep(min(0.25, left))

    if not job.future.done():
        answer = _not_yet(job)
        answer.meta = for_page
        return answer
    _jobs.pop(key, None)  # another call may have tidied it away already; we still hold the job
    try:
        result = job.future.result()
    except Exception as error:
        raise _tool_error(error, place) from error
    answer = _finished(result, water, green)
    if for_page:
        once_more = chat.again(plan, format=ext[1:], width=width, water=water, green=green, watermark=watermark)
        answer.meta = for_page | {chat.AGAIN: once_more}
        answer.content[-1].text += f"\n{chat.FOR_THE_AGENT}"
    return answer


def serve() -> int:
    server.run("stdio")
    return 0
