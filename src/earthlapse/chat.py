"""The page that a chat app shows with earthlapse's answer: every year, with a slider.

Apps that support MCP Apps load `chat.html` into a frame of its own. The page can't reach the
internet. It asks this server for everything, through the app, with the tool `timelapse_pictures`.
Other apps never hear of that tool or the page: to them earthlapse is one tool, as it always was.

A new place takes longer than one call, so the agent calls `timelapse` again until it's done, and
each of those answers gets a page. All of them look at the same album. The page of the newest answer
shows it, and the earlier ones step back.
"""

import base64
import io
import json
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mcp.server.apps import Apps, client_supports_apps
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from PIL import Image

from .pipeline import Plan, Result, percent_done
from .stac import month_label
from .timelapse import Progress

PAGE = "ui://earthlapse/timelapse.html"
# In an answer's _meta, which goes to the page and not to the agent:
KEY = "earthlapse/key"  # what the page asks for
AGAIN = "earthlapse/again"  # how to ask for the same timelapse later, when the album is gone

FOR_THE_AGENT = "If this app can show it, the user also has every year in the chat, with a slider."

KEPT = 10  # albums in memory, a few MB each
SIDE = 1000  # of a picture in an album: about 0.4 MB at most, which apps pass on in one piece

apps = Apps()
apps.add_html_resource(
    PAGE,
    (Path(__file__).parent / "chat.html").read_text(encoding="utf-8"),
    name="timelapse",
    title="Satellite timelapse",
    prefers_border=True,
)


@dataclass
class Album:
    """What the pages show of one timelapse: how far it is, then a picture of every year.

    It must not hold on to the Result. Its arrays take up to 40 MB, and an album stays for as long as
    somebody may scroll back to it."""

    place: str
    progress: Progress
    status: str = "queued"  # then "running", and "done" or "failed"
    problem: str = ""
    facts: dict[str, Any] = field(default_factory=dict)
    pictures: dict[int, bytes] = field(default_factory=dict)
    request: str = ""  # the arguments of the latest call that asked for it
    keys: list[str] = field(default_factory=list)  # one for each answer, the newest last
    seen: int = 0  # the newest answer whose page has asked

    def answer(self, request: str) -> str:
        """A key for one more answer about this timelapse."""
        self.request = request
        self.keys.append(secrets.token_urlsafe(9))
        return self.keys[-1]

    def fill(self, result: Result) -> None:
        for year, pixels in zip(result.shown, result.pictures, strict=True):
            picture = Image.fromarray(pixels)
            picture.thumbnail((SIDE, SIDE), Image.LANCZOS)  # only ever makes it smaller
            buffer = io.BytesIO()
            picture.save(buffer, "WEBP", quality=75)
            self.pictures[year] = buffer.getvalue()
        width_km, height_km = result.box_km()
        height, width = result.pictures[0].shape[:2]
        self.facts = {
            "years": [
                {
                    "year": frame.year,
                    "cloudy": round(float(frame.composite.filled), 3),  # share only ever seen through cloud
                    "unfinished": result.plan.unfinished(frame.year),
                }
                for frame in result.frames
                if frame.composite is not None
            ],
            "skipped": [{"year": frame.year, "why": frame.note} for frame in result.frames if frame.composite is None],
            "months": month_label(result.plan.months),
            "size": f"{width_km:.1f} × {height_km:.1f} km",
            "shape": [width, height],
            "credit": result.credit,
        }


_albums: list[Album] = []  # the newest last


def new_album(place: str, progress: Progress) -> Album:
    _albums.append(Album(place, progress))
    del _albums[:-KEPT]
    return _albums[-1]


def fingerprint(request: dict[str, Any]) -> str:
    """A request in one spelling, so that the page's copy of the arguments matches the agent's own."""
    plain = {
        name: int(value) if isinstance(value, float) and value.is_integer() else value
        for name, value in request.items()
        if value is not None
    }
    return json.dumps(plain, sort_keys=True)


def again(plan: Plan, **options: Any) -> dict[str, Any]:
    """The arguments for the same timelapse once more. Months left to "auto", or a last year left out,
    can come out differently by then, and the pictures would no longer fit the answer above them."""
    first, last = plan.months
    return {
        "place": plan.area.label,
        "bbox": ",".join(repr(float(edge)) for edge in plan.area.bbox),
        "months": f"{first}-{last}",
        "from_year": plan.years[0],
        "to_year": plan.years[-1],
        **options,
    }


def _for_page(**data: Any) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=data["status"])], structured_content=data)


@apps.tool(
    resource_uri=PAGE,
    visibility=["app"],
    title="Pictures for the slider",
    annotations=ToolAnnotations(title="Pictures for the slider", read_only_hint=True, open_world_hint=False),
)
async def timelapse_pictures(
    key: str = "", request: dict[str, Any] | None = None, year: int | None = None
) -> CallToolResult:
    """Only for the page that earthlapse shows in the chat: how far a timelapse is, or its picture of
    one year. To make a timelapse, call `timelapse` instead."""
    if key:
        album = next((a for a in _albums if key in a.keys), None)
    else:  # the page's answer isn't there yet, or was too long for the app to hand it over
        wanted = fingerprint(request or {})
        album = next((a for a in reversed(_albums) if a.request == wanted), None)
    if album is None:
        return _for_page(status="unknown")
    if year in album.pictures:
        webp = base64.b64encode(album.pictures[year]).decode("ascii")
        return _for_page(status="picture", year=year, webp=webp)

    key = key or album.keys[-1]
    number = album.keys.index(key)
    album.seen = max(album.seen, number)
    if number < album.seen:
        return _for_page(status="elsewhere")
    about: dict[str, Any] = {"key": key, "place": album.place}
    if album.status == "running":
        about |= {"stage": album.progress.snapshot()[0], "percent": round(percent_done(album.progress))}
    elif album.status == "failed":
        about["problem"] = album.problem
    elif album.status == "done":
        about |= album.facts
    return _for_page(status=album.status, **about)


async def only_for_pages(ctx: Any, call_next: Any) -> Any:
    """Leave the page and its tool out of what an app hears about, unless it can show the page."""
    result = await call_next(ctx)
    if ctx.method == "tools/list" and not client_supports_apps(ctx):
        tools = [tool for tool in result["tools"] if tool["name"] != timelapse_pictures.__name__]
        for tool in tools:
            tool.get("_meta", {}).pop("ui", None)
        return {**result, "tools": tools}
    if ctx.method == "resources/list" and not client_supports_apps(ctx):
        return {**result, "resources": [resource for resource in result["resources"] if resource["uri"] != PAGE]}
    return result
