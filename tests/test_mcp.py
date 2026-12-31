"""The MCP server, offline: the place lookup, the catalogue and the downloads are faked."""

import base64
import io
import threading
from datetime import date
from pathlib import Path

import anyio
import numpy as np
import pytest
from mcp import Client
from PIL import Image

import earthlapse.mcp_server as mcp_server
import earthlapse.pipeline as pipeline
from earthlapse.composite import Composite, Cover, Water
from earthlapse.place import Area, PlaceNotFound, PlaceSearchFailed
from earthlapse.timelapse import YearFrame

AREA = Area("Test Place", 13.70, 52.36, 13.76, 52.40, found="Test Place, Brandenburg, Germany (industrial)")


@pytest.fixture
def downloads(monkeypatch, tmp_path):
    """A fake world with one place, July to September as its clearest months, and instant pictures.
    Yields an Event: clear it and downloads hang until it's set again."""
    monkeypatch.setenv("EARTHLAPSE_OUT", str(tmp_path / "out"))
    monkeypatch.setenv("EARTHLAPSE_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("EARTHLAPSE_MCP_WAIT", "10")
    monkeypatch.setattr(pipeline, "resolve_area", lambda *a, **k: (AREA, [f"Found {AREA.found}"]))
    monkeypatch.setattr(pipeline, "clearest_months", lambda *a, **k: (7, 9))
    flowing = threading.Event()
    flowing.set()

    def fake_build_years(area, grid, years, months, cache, log, max_passes=6, progress=None, water=False, green=False, catalogue=None):
        if progress is not None:
            progress.begin("downloading pictures", len(years))
        assert flowing.wait(10), "the test never let the downloads finish"
        rng = np.random.default_rng(1)
        frames = []
        for year in years:
            picture = rng.integers(20, 200, (3, 60, 60), dtype=np.uint8)
            frame = YearFrame(year, Composite(picture, 3, 1.0, 0.0, 0.0), [f"{year}-07-0{d}" for d in (1, 2, 3)])
            if water:
                frame.water = Water(km2=2.5 - 0.5 * (year - years[0]), unseen_km2=0.0, box_km2=36.0, pixel_m=20.0)
            if green and year != years[-1]:
                frame.green = Cover(km2=0.0 if year == years[0] else 3.4, unseen_km2=3.6,
                                    box_km2=36.0, pixel_m=20.0)
            frames.append(frame)
            if progress is not None:
                progress.step()
        return frames

    monkeypatch.setattr(pipeline, "build_years", fake_build_years)
    mcp_server._jobs.clear()
    yield flowing
    flowing.set()  # never leave the shared builder stuck for the next test
    for job in list(mcp_server._jobs.values()):
        job.future.result(timeout=10)
    mcp_server._jobs.clear()


def call(arguments: dict, on_progress=None):
    async def go():
        async with Client(mcp_server.server) as client:
            return await client.call_tool("timelapse", arguments, progress_callback=on_progress)

    return anyio.run(go)


def test_one_tool_whose_schema_explains_every_argument():
    async def go():
        async with Client(mcp_server.server) as client:
            return (await client.list_tools()).tools

    tools = anyio.run(go)
    assert [tool.name for tool in tools] == ["timelapse"]
    tool = tools[0]
    arguments = tool.input_schema["properties"]
    assert set(arguments) == {
        "place", "center", "bbox", "size", "from_year", "to_year", "months", "format", "width", "out", "water", "green", "watermark"
    }
    assert arguments["water"]["default"] is False and arguments["watermark"]["default"] is True
    assert arguments["green"]["default"] is False
    assert all(spec.get("description") for spec in arguments.values())
    assert arguments["format"]["enum"] == ["webp", "gif", "mp4"]
    assert tool.annotations.open_world_hint is True
    assert tool.annotations.read_only_hint is False  # it saves a file
    assert "call again" in tool.description and '"running" or "queued"' in tool.description
    assert "median" in arguments["months"]["description"] and "title" in arguments["place"]["description"]
    assert tool.meta["anthropic/alwaysLoad"] is True  # or Claude Code's first call comes without arguments


def test_a_finished_timelapse_brings_back_a_picture_the_path_the_match_and_the_credit(downloads, tmp_path, capsys):
    result = call({"place": "Test Place", "from_year": 2024, "to_year": 2026})

    assert not result.is_error
    image, text = result.content
    assert image.type == "image" and image.mime_type == "image/jpeg"
    sheet = Image.open(io.BytesIO(base64.b64decode(image.data)))
    assert sheet.format == "JPEG" and sheet.width <= 1200
    data = result.structured_content
    assert data["status"] == "done" and data["frames"] == 3
    path = Path(data["path"])
    assert path == (tmp_path / "out" / "test-place_2024-2026.webp").resolve() and path.exists()
    assert str(path) in text.text
    assert data["place"]["matched"] == AREA.found and AREA.found in text.text
    assert data["credit"] == "Contains modified Copernicus Sentinel data 2024–2026" and data["credit"] in text.text
    assert [year["dates"] for year in data["years"]][0] == ["2024-07-01", "2024-07-02", "2024-07-03"]
    assert capsys.readouterr().out == ""  # stdout carries the MCP conversation: nothing else may write there


def test_a_slow_first_run_says_running_and_the_next_call_picks_up_the_same_work(downloads, monkeypatch):
    monkeypatch.setenv("EARTHLAPSE_MCP_WAIT", "0.3")
    downloads.clear()
    arguments = {"place": "Test Place", "from_year": 2025, "to_year": 2026}
    reported = []

    async def on_progress(progress, total, message):
        reported.append(progress)

    first = call(arguments, on_progress)
    assert not first.is_error  # not finished yet is not a failure
    assert first.structured_content["status"] == "running"
    assert "exactly the same arguments" in first.content[0].text
    assert reported and all(0 <= p <= 100 for p in reported)
    assert len(mcp_server._jobs) == 1

    downloads.set()
    monkeypatch.setenv("EARTHLAPSE_MCP_WAIT", "10")
    second = call(arguments)
    assert second.structured_content["status"] == "done"
    assert mcp_server._jobs == {}  # collected, so the next call starts fresh


def test_an_unknown_place_is_an_error_that_says_what_to_try(downloads, monkeypatch):
    def nowhere(*args, **kwargs):
        raise PlaceNotFound("nope")

    monkeypatch.setattr(pipeline, "resolve_area", nowhere)
    result = call({"place": "Atlantis"})
    assert result.is_error
    message = result.content[0].text
    assert "Atlantis" in message and "center" in message


def test_a_refused_place_search_asks_for_a_center_or_box_instead(downloads, monkeypatch):
    def refused(*args, **kwargs):
        raise PlaceSearchFailed("OpenStreetMap's place search turned the request away (HTTP 429 Too Many Requests).")

    monkeypatch.setattr(pipeline, "resolve_area", refused)
    result = call({"place": "Lake Mead"})
    assert result.is_error
    message = result.content[0].text
    assert "'Lake Mead'" in message and 'center as "lat,lon"' in message and "bbox" in message
    assert "same place name" in message and "--" not in message  # the tool's argument names, not the CLI's


def test_mistakes_are_explained_with_the_tool_argument_names(downloads):
    result = call({"place": "Test Place", "from_year": 2024, "to_year": 2020})
    assert result.is_error
    message = result.content[0].text
    assert "from_year" in message and "--" not in message


@pytest.mark.parametrize("extra", [{"seconds": 2}, {"seconds": 2, "max_mb": 5}])
def test_an_argument_the_tool_doesnt_have_is_refused_not_dropped(downloads, tmp_path, extra):
    result = call({"place": "Test Place", **extra})
    assert result.is_error
    message = result.content[0].text
    assert all(name in message for name in extra) and "from_year" in message and "command line" in message
    assert not (tmp_path / "out").exists()  # nothing was made


def test_the_out_extension_picks_the_format_and_names_go_in_the_output_folder(downloads, tmp_path):
    result = call({"place": "Test Place", "from_year": 2025, "to_year": 2026, "out": "berlin.gif"})
    path = Path(result.structured_content["path"])
    assert path == (tmp_path / "out" / "berlin.gif").resolve() and path.exists()
    assert result.structured_content["format"] == "gif"


def test_an_out_extension_that_isnt_an_animation_is_refused(downloads):
    result = call({"place": "Test Place", "out": "berlin.png"})
    assert result.is_error and ".webp" in result.content[0].text


def test_a_relative_name_cant_lead_out_of_the_output_folder(downloads, tmp_path):
    film = tmp_path / "film.mp4"
    film.write_bytes(b"somebody's film")
    (tmp_path / "out").mkdir()
    names = ["../film.mp4", "a/../../film.mp4"]
    try:
        (tmp_path / "out" / "link.mp4").symlink_to(film)
        names.append("link.mp4")
    except OSError:
        pass  # Windows lets only some people make links
    for name in names:
        result = call({"place": "Test Place", "from_year": 2025, "to_year": 2026, "out": name})
        assert result.is_error and "output folder" in result.content[0].text
    assert film.read_bytes() == b"somebody's film"


def test_a_file_elsewhere_is_never_written_over_unless_it_was_made_here(downloads, tmp_path, monkeypatch):
    film, new = tmp_path / "film.mp4", tmp_path / "new.webp"
    film.write_bytes(b"somebody's film")
    asked = {"place": "Test Place", "from_year": 2025, "to_year": 2026}
    result = call({**asked, "out": str(film)})
    assert result.is_error and "exists already" in result.content[0].text
    assert film.read_bytes() == b"somebody's film"

    # A new file there is fine, also when the call that collects it comes after it was written...
    monkeypatch.setenv("EARTHLAPSE_MCP_WAIT", "0")
    downloads.clear()
    assert call({**asked, "out": str(new)}).structured_content["status"] in ("queued", "running")
    downloads.set()
    next(iter(mcp_server._jobs.values())).future.result(timeout=10)
    assert new.exists()
    monkeypatch.setenv("EARTHLAPSE_MCP_WAIT", "10")
    assert call({**asked, "out": str(new)}).structured_content["status"] == "done"
    # ...and so is making it again with other years.
    assert call({**asked, "from_year": 2024, "out": str(new)}).structured_content["frames"] == 3


def test_water_numbers_come_back_only_when_asked(downloads):
    plain = call({"place": "Test Place", "from_year": 2024, "to_year": 2025})
    assert "water" not in plain.structured_content and "water_km2" not in plain.structured_content["years"][0]
    assert "Open water" not in plain.content[1].text

    result = call({"place": "Test Place", "from_year": 2024, "to_year": 2025, "water": True})
    data, text = result.structured_content, result.content[1].text
    assert [year["water_km2"] for year in data["years"]] == [2.5, 2.0]
    assert data["water"]["pixel_m"] == 20.0 and "NDWI" in data["water"]["method"]
    assert "the box, not the whole place" in text and "  2024  2.5 km²" in text
    assert "2024 to 2025: down about 0.5 km²" in text


@pytest.mark.parametrize("water", [False, True])
def test_green_numbers_come_back_only_when_asked(downloads, water):
    request = {"place": "Test Place", "from_year": 2023, "to_year": 2025, "water": water}
    plain = call(request)
    assert not plain.is_error
    assert "green" not in plain.structured_content
    assert all("green_km2" not in year for year in plain.structured_content["years"])
    assert "Green vegetation" not in plain.content[1].text

    result = call({**request, "green": True})
    assert not result.is_error
    data, text = result.structured_content, result.content[1].text
    assert [year["green_km2"] for year in data["years"]] == [0.0, 3.4, None]
    assert [year["green_unseen_km2"] for year in data["years"]] == [3.6, 3.6, None]
    assert data["green"]["pixel_m"] == 20.0
    assert "NDVI" in data["green"]["method"]
    for warning in ("can miss sparse plants", "A drop alone doesn't show that trees were cut down"):
        assert warning in text and warning in data["green"]["method"]
    assert "10% of the box unmeasured" in text and "2025  not measured" in text
    assert ("water" in data) is water and ("Open water" in text) is water


def test_green_option_distinguishes_background_jobs(downloads, monkeypatch):
    monkeypatch.setenv("EARTHLAPSE_MCP_WAIT", "0.3")
    downloads.clear()
    request = {"place": "Test Place", "from_year": 2024, "to_year": 2025}
    assert call(request).structured_content["status"] == "running"
    assert call({**request, "green": True}).structured_content["status"] == "queued"
    assert len(mcp_server._jobs) == 2
    downloads.set()
    monkeypatch.setenv("EARTHLAPSE_MCP_WAIT", "10")
    result = call({**request, "green": True})
    assert result.structured_content["status"] == "done"
    assert result.structured_content["years"][0]["green_km2"] == 0.0


def test_a_year_whose_months_arent_over_says_so(downloads, monkeypatch):
    class FixedDate(date):
        @classmethod
        def today(cls):
            return date(2026, 8, 15)  # Jul-Sep 2026 is still going on

    monkeypatch.setattr(pipeline, "date", FixedDate)
    result = call({"place": "Test Place", "from_year": 2025, "to_year": 2026})
    data, text = result.structured_content, result.content[1].text
    assert [year["unfinished"] for year in data["years"]] == [False, True]
    lines = {line.split(":")[0].strip(): line for line in text.splitlines() if line.startswith("  20")}
    assert "aren't over yet" in lines["2026"] and "aren't over yet" not in lines["2025"]


def test_a_new_name_for_the_same_box_is_a_new_job_with_its_own_title(downloads, monkeypatch):
    # Only place differs: the title is drawn on every frame, so the old job's must not come back.
    monkeypatch.setattr(pipeline, "resolve_area", lambda place, *a, **k: (Area(place or "Custom area", *AREA.bbox), []))
    monkeypatch.setenv("EARTHLAPSE_MCP_WAIT", "0.3")
    downloads.clear()
    box = {"center": "52.38,13.73", "from_year": 2025, "to_year": 2026}
    first = call({"place": "Old name", **box})
    second = call({"place": "New name", **box})
    assert first.structured_content["status"] == "running" and "Old name" in first.content[0].text
    assert second.structured_content["status"] == "queued" and "New name" in second.content[0].text
    assert len(mcp_server._jobs) == 2

    downloads.set()
    monkeypatch.setenv("EARTHLAPSE_MCP_WAIT", "10")
    done = call({"place": "New name", **box})
    assert done.structured_content["place"]["label"] == "New name"


def test_leaving_the_name_out_is_its_own_job_and_reaches_every_picture(downloads, monkeypatch):
    seen = []

    def spy(kind, real):
        def drawn(*args, **kwargs):
            seen.append((kind, kwargs["watermark"]))
            return real(*args, **kwargs)

        return drawn

    monkeypatch.setattr(pipeline, "annotate", spy("frame", pipeline.annotate))
    monkeypatch.setattr(pipeline, "contact_sheet", spy("sheet", pipeline.contact_sheet))
    monkeypatch.setenv("EARTHLAPSE_MCP_WAIT", "0.3")
    downloads.clear()
    plain = {"place": "Test Place", "from_year": 2025, "to_year": 2026, "watermark": False}
    named = {"place": "Test Place", "from_year": 2025, "to_year": 2026}
    assert call(plain).structured_content["status"] == "running"
    assert call(named).structured_content["status"] == "queued"  # not the first job, whose pictures lack the name
    assert len(mcp_server._jobs) == 2

    downloads.set()
    monkeypatch.setenv("EARTHLAPSE_MCP_WAIT", "10")
    assert call(plain).structured_content["status"] == "done"
    assert call(named).structured_content["status"] == "done"
    # The jobs run one after the other, so their frames may be drawn before either sheet.
    assert sorted(seen) == sorted([("frame", False)] * 2 + [("sheet", False)] + [("frame", True)] * 2 + [("sheet", True)])


def shrunk_gif(monkeypatch, size_bytes):
    """Make the GIF writer shrink the frames to 400 px and leave a file of this size."""

    def save(frames, path, *, seconds, max_bytes):
        path.write_bytes(b"\0" * size_bytes)
        return 400

    monkeypatch.setattr(pipeline, "save_animation", save)


def test_a_shrunk_gif_claims_the_3_mb_limit_only_if_it_met_it(downloads, monkeypatch):
    shrunk_gif(monkeypatch, 2_500_000)
    text = call({"place": "Test Place", "from_year": 2025, "to_year": 2026, "format": "gif"}).content[1].text
    assert "to 400 px to stay under 3 MB" in text

    shrunk_gif(monkeypatch, 3_500_000)
    text = call({"place": "Test Place", "from_year": 2025, "to_year": 2026, "format": "gif", "out": "big.gif"}).content[1].text
    assert "to 400 px;" in text and "3 MB" not in text


def test_the_agent_gets_the_fallback_source_in_the_text_and_notes(downloads, monkeypatch):
    def months(*args, planetary):
        if not planetary:
            raise TimeoutError
        return 7, 9

    monkeypatch.setattr(pipeline, "clearest_months", months)
    result = call({"place": "Test Place"})
    [note] = result.structured_content["notes"]
    assert "Planetary Computer" in note and note in result.content[1].text


def test_the_agent_hears_when_a_deserts_colours_couldnt_be_read(downloads, monkeypatch):
    def yellow_sand(area, grid, years, *rest, **options):
        picture = np.stack([np.full((60, 60), value, np.uint8) for value in (255, 255, 180)])
        return [YearFrame(year, Composite(picture, 3, 1.0, 0.0, 0.0), [f"{year}-07-01"]) for year in years]

    assert call({"place": "Test Place"}).structured_content["notes"] == []
    monkeypatch.setattr(pipeline, "build_years", yellow_sand)
    [note] = call({"place": "Test Place", "from_year": 2020}).structured_content["notes"]
    assert "washed out" in note and "Calling again with the same arguments" in note
