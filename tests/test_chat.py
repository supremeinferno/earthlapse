"""The page in the chat, as the server sees it: offline, with the fake world of test_mcp."""

import base64
import io
import re
import time
import urllib.error

import anyio
import pytest
from mcp import Client
from mcp.client.extension import advertise
from mcp.server.apps import APP_MIME_TYPE, EXTENSION_ID
from PIL import Image

import earthlapse.chat as chat
import earthlapse.mcp_server as mcp_server
import earthlapse.pipeline as pipeline
from earthlapse.place import resolve_area
from earthlapse.timelapse import Progress
from test_mcp import downloads  # noqa: F401 - a fixture

SHOWS_PAGES = [advertise(EXTENSION_ID, {"mimeTypes": [APP_MIME_TYPE]})]  # as VS Code, Claude and Goose say it
REQUEST = {"place": "Test Place", "from_year": 2024, "to_year": 2026}


@pytest.fixture
def world(downloads):  # noqa: F811
    chat._albums.clear()
    yield downloads
    chat._albums.clear()


def in_an_app(conversation, extensions=SHOWS_PAGES):
    """Run `conversation(client)` in an app that shows pages."""

    async def go():
        async with Client(mcp_server.server, extensions=extensions) as client:
            return await conversation(client)

    return anyio.run(go)


async def look(client, **what) -> dict:
    """What the page hears when it asks."""
    answer = await client.call_tool("timelapse_pictures", what)
    assert not answer.is_error, answer
    return answer.structured_content


async def until(client, status, **what) -> dict:
    give_up = time.monotonic() + 10
    while (heard := await look(client, **what))["status"] != status:
        assert time.monotonic() < give_up, heard
        await anyio.sleep(0.02)
    return heard


def key_of(answer) -> str:
    return answer.meta[chat.KEY]


def test_an_app_that_cant_show_pages_hears_nothing_of_them(world):
    async def conversation(client):
        return await client.list_tools(), await client.list_resources(), await client.call_tool("timelapse", REQUEST)

    tools, resources, answer = in_an_app(conversation, extensions=None)
    assert [tool.name for tool in tools.tools] == ["timelapse"]
    assert "ui" not in tools.tools[0].meta
    assert resources.resources == []
    assert not (answer.meta or {}).keys() & {chat.KEY, chat.AGAIN}
    assert chat.FOR_THE_AGENT not in answer.content[1].text
    assert chat._albums == []  # and no pictures are made for nobody


def test_an_app_that_shows_pages_gets_one_that_needs_nothing_from_elsewhere(world):
    async def conversation(client):
        return await client.list_tools(), await client.read_resource(chat.PAGE)

    tools, page = in_an_app(conversation)
    meta = {tool.name: tool.meta["ui"] for tool in tools.tools}
    assert meta["timelapse"] == {"resourceUri": chat.PAGE}
    assert meta["timelapse_pictures"]["visibility"] == ["app"]  # so the agent isn't told about it
    (html,) = page.contents
    assert html.mime_type == APP_MIME_TYPE
    assert not re.findall(r"https?://|<link|@import|\bfetch\(|\bsrc=", html.text)


def test_the_page_follows_the_work_and_only_the_newest_answer_shows_it(world, monkeypatch):
    monkeypatch.setenv("EARTHLAPSE_MCP_WAIT", "0.2")
    world.clear()

    async def conversation(client):
        first = await client.call_tool("timelapse", REQUEST)
        assert first.structured_content["status"] == "running"
        assert chat.AGAIN not in first.meta  # an old chat gets one button, on the answer that had the pictures
        # A page whose answer isn't there yet knows only what was asked.
        seen = await look(client, request=REQUEST)
        assert seen["status"] == "running" and seen["key"] == key_of(first) and seen["place"] == "Test Place"
        assert seen["stage"] == "downloading pictures" and 0 <= seen["percent"] < 100

        second = await client.call_tool("timelapse", REQUEST)
        assert (await look(client, key=key_of(first)))["status"] == "running"  # no page below it yet
        assert (await look(client, request=REQUEST))["key"] == key_of(second)
        assert (await look(client, key=key_of(first)))["status"] == "elsewhere"

        world.set()
        await until(client, "done", key=key_of(second))
        third = await client.call_tool("timelapse", REQUEST)
        assert third.structured_content["status"] == "done"
        assert chat.FOR_THE_AGENT in third.content[1].text
        done = await look(client, key=key_of(third))
        assert (await look(client, key=key_of(second)))["status"] == "elsewhere"

        for _ in range(2):  # an app may load the page anew when somebody scrolls back to it
            assert await look(client, key=key_of(third)) == done
            for year in (2024, 2025, 2026):
                heard = await look(client, key=key_of(third), year=year)
                picture = Image.open(io.BytesIO(base64.b64decode(heard["webp"])))
                assert picture.format == "WEBP" and list(picture.size) == done["shape"]
        return done

    done = in_an_app(conversation)
    assert [year["year"] for year in done["years"]] == [2024, 2025, 2026]
    assert done["months"] == "Jul–Sep" and done["skipped"] == []
    assert done["credit"] == "Contains modified Copernicus Sentinel data 2024–2026"
    (album,) = chat._albums
    held = {type(value).__name__ for value in vars(album).values()}
    assert held <= {"str", "int", "dict", "list", "Progress"}  # above all not the Result, with its big arrays


def test_if_the_agent_stops_asking_its_last_answer_shows_the_pictures(world, monkeypatch):
    monkeypatch.setenv("EARTHLAPSE_MCP_WAIT", "0.1")
    world.clear()

    async def conversation(client):
        only = await client.call_tool("timelapse", REQUEST)
        with anyio.move_on_after(0.05):  # the person presses stop, and no page for this call ever asks
            await client.call_tool("timelapse", REQUEST)
        world.set()
        done = await until(client, "done", key=key_of(only))
        return await look(client, key=key_of(only), year=done["years"][0]["year"])

    assert in_an_app(conversation)["webp"]


def test_the_same_timelapse_can_be_made_again_after_a_restart(world, monkeypatch):
    """With "auto" months and no last year, the same arguments could give other pictures by then."""

    async def conversation(client):
        request = {"place": "Test Place", "from_year": 2024, "format": "mp4", "width": 320, "out": "mine.mp4"}
        before = await client.call_tool("timelapse", request)
        once_more = before.meta[chat.AGAIN]
        chat._albums.clear()  # as after a restart
        assert (await look(client, key=key_of(before)))["status"] == "unknown"
        monkeypatch.setattr(pipeline, "clearest_months", lambda *a, **k: (1, 3))
        monkeypatch.setattr(pipeline, "resolve_area", resolve_area)  # the real one; a box needs no search
        after = await client.call_tool("timelapse", once_more)
        return before, once_more, after

    before, once_more, after = in_an_app(conversation)
    assert "out" not in once_more  # a file that the agent named is left alone
    assert once_more["format"] == "mp4" and once_more["width"] == 320
    old, new = before.structured_content, after.structured_content
    assert new["months"] == old["months"] == "Jul–Sep"
    assert [year["year"] for year in new["years"]] == [year["year"] for year in old["years"]]
    for same in ("label", "center", "bbox", "size_km"):
        assert new["place"][same] == old["place"][same]


def test_the_page_says_why_there_are_no_pictures(world, monkeypatch):
    monkeypatch.setenv("EARTHLAPSE_MCP_WAIT", "0.1")
    world.clear()

    def no_internet(*args, **kwargs):
        assert world.wait(10)
        raise urllib.error.URLError("no route to host")

    monkeypatch.setattr(pipeline, "build_years", no_internet)

    async def conversation(client):
        waiting = await client.call_tool("timelapse", REQUEST)
        world.set()
        page = await until(client, "failed", key=key_of(waiting))
        return page, await client.call_tool("timelapse", REQUEST)

    page, agent = in_an_app(conversation)
    assert "no route to host" in page["problem"] and "Check the internet connection" in page["problem"]
    assert agent.is_error and page["problem"] in agent.content[0].text  # the same as the agent hears


def test_missing_cloudy_and_unfinished_years_are_named(world, monkeypatch):
    drawn = pipeline.build_years

    def patchy(*args, **kwargs):
        frames = drawn(*args, **kwargs)
        frames[1].composite, frames[1].note = None, "every pass was too cloudy"
        frames[2].composite.filled = 0.118
        return frames

    monkeypatch.setattr(pipeline, "build_years", patchy)
    monkeypatch.setattr(pipeline.Plan, "unfinished", lambda self, year: year == 2026)

    async def conversation(client):
        answer = await client.call_tool("timelapse", REQUEST)
        return await look(client, key=key_of(answer))

    done = in_an_app(conversation)
    assert done["skipped"] == [{"year": 2025, "why": "every pass was too cloudy"}]
    assert [(y["year"], y["cloudy"], y["unfinished"]) for y in done["years"]] == [(2024, 0.0, False), (2026, 0.118, True)]


def test_a_page_that_asks_for_something_unknown_hears_so(world):
    async def conversation(client):
        return [await look(client, key="made-up"), await look(client, request={"place": "Nowhere"}), await look(client)]

    assert in_an_app(conversation) == [{"status": "unknown"}] * 3


def test_the_pages_copy_of_the_arguments_matches_the_agents():
    assert chat.fingerprint({"center": "1,2", "from_year": 2020.0}) == chat.fingerprint(
        {"from_year": 2020, "center": "1,2", "place": None}
    )
    assert chat.fingerprint({"water": True}) != chat.fingerprint({"water": False})


def test_only_the_newest_albums_stay_in_memory():
    chat._albums.clear()
    first = chat.new_album("first", Progress())
    for number in range(chat.KEPT):
        chat.new_album(str(number), Progress())
    assert len(chat._albums) == chat.KEPT and first not in chat._albums
    chat._albums.clear()
