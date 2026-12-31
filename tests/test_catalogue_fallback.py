"""Catalogue failures are simulated. No test asks either service for pictures."""

import io
import json
import threading
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timezone

import numpy as np
import pytest
from rasterio.errors import RasterioIOError

from earthlapse import cli, pipeline, planetary, stac, timelapse
from earthlapse.cache import Cache, make_key
from earthlapse.grid import make_grid
from earthlapse.place import Area

BOX = Area("Test Place", 73.85, 18.51, 73.86, 18.52)
ROOT = "https://sentinel2l2a01.blob.core.windows.net/sentinel2-l2/"


def feature(year=2021, tile="43QCA", made="20210201T010513"):
    return {
        "id": f"S2B_MSIL2A_{year}0124T053109_R105_T{tile}_{made}",
        "properties": {"datetime": f"{year}-01-24T05:31:09Z", "s2:mgrs_tile": tile, "eo:cloud_cover": 1.0},
        "assets": {name: {"href": ROOT + name + ".tif"} for name in ("visual", "SCL", "B02", "B03", "B04", "B08")},
    }


def pretend(monkeypatch, answer):
    calls = []

    def open_request(request, timeout):
        body = json.loads(request.data)
        primary = request.full_url == stac.SEARCH_URL
        if not primary:
            assert request.full_url == "https://planetarycomputer.microsoft.com/api/stac/v1/search"
        calls.append((primary, body))
        reply = answer(primary, body)
        if isinstance(reply, int):
            raise urllib.error.HTTPError(request.full_url, reply, "error", {}, None)
        return io.BytesIO(reply if isinstance(reply, bytes) else json.dumps({"features": reply}).encode())

    monkeypatch.setattr(stac.urllib.request, "urlopen", open_request)
    monkeypatch.setattr(stac.time, "sleep", lambda seconds: None)
    return calls


def plan(cache, log):
    return pipeline.make_plan(None, "18.515,73.855", None, "1km", 2021, 2021, "auto", cache, log.append)


@pytest.mark.parametrize("failure", [429, 503, b"<html>Sign in</html>", b'{"features": [null]}'])
def test_months_pin_the_second_catalogue_for_the_years(monkeypatch, tmp_path, failure):
    calls = pretend(monkeypatch, lambda primary, body: failure if primary else [feature()] if "intersects" in body else [])
    log, cache = [], Cache(root=tmp_path)
    picked = plan(cache, log)
    with pytest.raises(pipeline.NothingToShow):
        pipeline.make_timelapse(picked, cache, log.append)
    assert [primary for primary, _ in calls] == [True] * 3 + [False, False]
    assert sum("Planetary Computer" in line for line in log) == 1
    lat, lon = picked.area.center
    original_key = make_key("months-v2", round(lat, 3), round(lon, 3), picked.today.year - 1, 3)
    assert cache.get_json("months", original_key) is None
    stac.clearest_months(lat, lon, picked.today.year - 1, cache, planetary=True)
    assert len(calls) == 5  # the second source kept its own answer


def test_a_bad_query_and_an_empty_answer_never_switch(monkeypatch, tmp_path):
    calls = pretend(monkeypatch, lambda primary, body: 400)
    with pytest.raises(urllib.error.HTTPError) as failed:
        plan(Cache(root=tmp_path), [])
    assert failed.value.code == 400
    assert len(calls) == 1
    calls = pretend(monkeypatch, lambda primary, body: [])
    plan(Cache(root=tmp_path), [])
    assert len(calls) == 1 and calls[0][0]


def test_a_successful_retry_stays_on_earth_search(monkeypatch, tmp_path):
    replies = iter([503, []])
    calls = pretend(monkeypatch, lambda primary, body: next(replies))
    log = []
    picked = plan(Cache(root=tmp_path), log)
    assert not picked.catalogue.planetary
    assert [primary for primary, _ in calls] == [True, True]
    assert not any("Planetary Computer" in line for line in log)


def test_no_connection_still_gives_the_usual_advice(monkeypatch, capsys):
    def offline(primary, body):
        raise urllib.error.URLError("offline")

    calls = pretend(monkeypatch, offline)
    assert cli.main(["timelapse", "--center", "18.515,73.855", "--no-cache", "--quiet"]) == 3
    assert "couldn't reach the satellite image catalogue or OpenStreetMap (offline)" in capsys.readouterr().err
    assert [primary for primary, _ in calls] == [True] * 3 + [False] * 3


def test_a_late_timeout_repeats_all_years_before_any_pixels(monkeypatch, tmp_path):
    def answer(primary, body):
        year = int(body["datetime"][:4])
        assert "-01-01T" in body["datetime"] and "-01-31T" in body["datetime"]
        if primary and year == 2023:
            raise TimeoutError("timed out")
        if primary:
            return [{"id": "S2A_T43QCA_20210124T053109_L2A", "properties": feature()["properties"],
                     "assets": {"visual": {"href": "https://first/TCI.tif"}, "scl": {"href": "https://first/SCL.tif"}}}]
        return [feature(year)]

    calls = pretend(monkeypatch, answer)
    log, read = [], []

    def pixels(scene, asset, grid, cache):
        assert [body["datetime"][:4] for primary, body in calls if not primary] == ["2021", "2023"]
        assert scene.scl.startswith(ROOT)
        read.append(scene.date)
        shape = (grid.height, grid.width)
        if asset == "scl":
            return np.full(shape, 4, np.uint8)
        return np.full((3, *shape), 80, np.uint8)

    monkeypatch.setattr(timelapse, "_read", pixels)
    cache = Cache(root=tmp_path)
    frames = timelapse.build_years(BOX, make_grid(BOX), [2021, 2023], (1, 1), cache, log.append, workers=1)
    assert set(read) == {"2021-01-24", "2023-01-24"}
    assert all(f.composite is not None for f in frames)
    assert sum("Planetary Computer" in line for line in log) == 1
    # The earlier Earth Search answer is still there, under its original key.
    start, end = stac.period(2021, (1, 1))
    key = make_key("scenes-v6", BOX.bbox, start, end, 80.0, stac.COLLECTIONS)
    assert cache.get_json("scenes", key)[0]["visual"] == "https://first/TCI.tif"
    assert "planetary" not in cache.get_json("scenes", key)[0]


def test_two_tiles_and_the_latest_copy_of_a_pass(monkeypatch, tmp_path):
    newer = feature(made="20220315T074539")
    newer["assets"]["visual"]["href"] += "?old-token"
    other = feature(tile="43QCC")
    del other["properties"]["s2:mgrs_tile"]  # the tile is also in the product id
    newer["properties"]["s2:mgrs_tile"] = "43QCB"
    older = feature()
    older["properties"]["s2:mgrs_tile"] = "43QCB"
    calls = pretend(monkeypatch, lambda primary, body: [newer, older, other])
    args = (BOX.bbox, *stac.period(2021, (1, 1)), Cache(root=tmp_path))
    scenes = stac.find_scenes(*args, planetary=True)
    assert stac.find_scenes(*args, planetary=True) == scenes and len(calls) == 1
    assert calls[0][1]["collections"] == ["sentinel-2-l2a"]
    by_tile = {s.tile: s for s in scenes}
    assert set(by_tile) == {"43QCB", "43QCC"}
    scene = by_tile["43QCB"]
    assert scene.id == newer["id"]
    assert [scene.visual, scene.scl, scene.red, scene.green, scene.blue, scene.nir] == [
        ROOT + name + ".tif" for name in ("visual", "SCL", "B04", "B03", "B02", "B08")
    ]
    assert "old-token" not in next((tmp_path / "scenes").glob("*.json")).read_text()


@pytest.fixture(autouse=True)
def reset_planetary_token(monkeypatch):
    monkeypatch.setattr(planetary, "_token", "")
    monkeypatch.setattr(planetary, "_expires", datetime.min.replace(tzinfo=timezone.utc))
    monkeypatch.setattr(planetary, "_failure", None)


def test_only_uncached_planetary_files_need_a_token(monkeypatch, tmp_path):
    cache, grid = Cache(root=tmp_path), make_grid(BOX)
    scene = stac.scene_from_feature(feature(), planetary=True)
    earth = replace(scene, planetary=False)
    cache.put_array("scl", make_key("scl", "v1", scene.id, grid.signature()), np.array([[4]]))
    tokens, reads = [], []

    def issue_token(request, timeout):
        assert request.full_url == planetary.TOKEN_URL
        tokens.append(str(len(tokens) + 1))
        return io.BytesIO(json.dumps({"token": tokens[-1], "msft:expiry": "2099-01-01T00:00:00Z"}).encode())

    def read(url, *args):
        reads.append(url)
        if url.endswith("?1"):
            raise RasterioIOError("HTTP response code: 403")
        return np.array([[5]])

    monkeypatch.setattr(planetary.urllib.request, "urlopen", issue_token)
    monkeypatch.setattr(timelapse, "read_on_grid", read)
    assert timelapse._read(earth, "scl", grid, cache).item() == 4 and not tokens
    assert timelapse._read(scene, "scl", grid, cache).item() == 5
    assert reads == [scene.scl + "?1", scene.scl + "?2"]
    assert planetary.signed(scene.red, rejected=scene.red + "?1") == scene.red + "?2"
    assert timelapse._read(scene, "vegetation", grid, cache).shape == (2, 1, 1)
    assert reads[2:] == [scene.red + "?2", scene.nir + "?2"]
    monkeypatch.setattr(planetary, "_expires", datetime.min.replace(tzinfo=timezone.utc))
    assert timelapse._read(scene, "scl", grid, cache).item() == 5 and len(tokens) == 2
    assert planetary.signed(scene.visual) == scene.visual + "?3"
    assert timelapse._read(earth, "scl", grid, cache).item() == 4


@pytest.mark.parametrize("failures", [[503], [429, 503], [TimeoutError(), b"{}"]])
def test_a_temporary_token_failure_is_retried_and_the_result_is_shared(monkeypatch, failures):
    replies = iter([*failures, b'{"token":"fresh","msft:expiry":"2099-01-01T00:00:00Z"}'])
    waits = []

    def issue_token(request, timeout):
        assert request.full_url == planetary.TOKEN_URL
        reply = next(replies)
        if isinstance(reply, int):
            raise urllib.error.HTTPError(request.full_url, reply, "busy", {}, None)
        if isinstance(reply, TimeoutError):
            raise reply
        return io.BytesIO(reply)

    monkeypatch.setattr(planetary.urllib.request, "urlopen", issue_token)
    monkeypatch.setattr(time, "sleep", waits.append)
    for band in ("B04.tif", "B08.tif"):
        assert planetary.signed(ROOT + band) == ROOT + band + "?fresh"
    assert waits == [2, 4][:len(failures)]


@pytest.mark.parametrize("status, waits", [(400, []), (503, [2, 4])])
def test_token_retries_stop_on_a_bad_request_or_after_three_attempts(monkeypatch, status, waits):
    calls, delays = [], []

    def unavailable(request, timeout):
        calls.append(request.full_url)
        raise urllib.error.HTTPError(request.full_url, status, "error", {}, None)

    monkeypatch.setattr(planetary.urllib.request, "urlopen", unavailable)
    monkeypatch.setattr(time, "sleep", delays.append)
    with pytest.raises(urllib.error.HTTPError) as failed:
        planetary.signed(ROOT + "visual.tif")
    assert failed.value.code == status
    assert calls == [planetary.TOKEN_URL] * (len(waits) + 1)
    assert delays == waits


def test_readers_share_a_token_outage_then_retry_after_a_minute(monkeypatch):
    readers = threading.Barrier(6, timeout=5)
    calls = []
    now = 100

    def unavailable(request, timeout):
        calls.append(request.full_url)
        raise urllib.error.HTTPError(request.full_url, 503, "busy", {}, None)

    def read(index):
        readers.wait()
        with pytest.raises(OSError, match="503"):
            planetary.signed(ROOT + f"{index}.tif")

    monkeypatch.setattr(planetary.urllib.request, "urlopen", unavailable)
    monkeypatch.setattr(time, "monotonic", lambda: now)
    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(read, range(6)))
    now += 59
    with pytest.raises(OSError, match="503"):
        planetary.signed(ROOT + "visual.tif")
    assert calls == [planetary.TOKEN_URL] * 3

    now += 1
    response = io.BytesIO(b'{"token":"fresh","msft:expiry":"2099-01-01T00:00:00Z"}')
    monkeypatch.setattr(planetary.urllib.request, "urlopen", lambda *args, **kwargs: response)
    assert planetary.signed(ROOT + "visual.tif") == ROOT + "visual.tif?fresh"


def test_unexpected_asset_hosts_never_get_a_token(monkeypatch):
    monkeypatch.setattr(planetary.urllib.request, "urlopen", lambda *a, **kw: pytest.fail("unexpected token request"))
    with pytest.raises(ConnectionError):
        planetary.signed("https://example.com/sentinel2-l2/visual.tif")
