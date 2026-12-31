"""Offline server shared by the HTTP and browser tests."""

import http.client
import json
import threading
import time

import numpy as np
import pytest

import earthlapse.pipeline as pipeline
import earthlapse.web as web
from earthlapse.composite import Composite
from earthlapse.place import Area
from earthlapse.timelapse import YearFrame

AREA = Area("Test Place", 13.70, 52.36, 13.76, 52.40, found="Test Place, Brandenburg, Germany (industrial)")


class Page:
    """A running server, and what a browser on this computer would send it."""

    def __init__(self, server: web.Server):
        self.server = server

    def ask(self, method: str, path: str, body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        if body is not None and not isinstance(body, bytes):
            body = json.dumps(body).encode()
            headers.setdefault("Content-Type", "application/json")
        connection.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
        response = connection.getresponse()
        content = response.read()
        connection.close()
        return response, content

    def json(self, method: str, path: str, body=None, **headers):
        response, content = self.ask(method, path, body, **headers)
        return response.status, json.loads(content)

    def make(self, **form):
        """Send the form and wait for the timelapse, or for what went wrong."""
        status, job = self.json("POST", "/timelapses", {"place": "Test Place", "from": 2024, "to": 2026, **form})
        assert status == 202, job
        until = time.monotonic() + 60  # one took 17 seconds on a busy computer
        while job["status"] in ("queued", "running"):
            assert time.monotonic() < until, "the timelapse wasn't finished after 60 seconds"
            time.sleep(0.02)
            status, job = self.json("GET", f"/timelapses/{job['id']}")
            assert status == 200
        return job


@pytest.fixture
def flowing():
    """Clear it and downloads hang until it's set again."""
    event = threading.Event()
    event.set()
    yield event
    event.set()


@pytest.fixture
def page(monkeypatch, tmp_path, flowing):
    monkeypatch.setenv("EARTHLAPSE_OUT", str(tmp_path / "out"))
    monkeypatch.setenv("EARTHLAPSE_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(pipeline, "resolve_area", lambda *a, **k: (AREA, [f"Found {AREA.found}"]))
    monkeypatch.setattr(pipeline, "clearest_months", lambda *a, **k: (7, 9))

    def fake_build_years(area, grid, years, months, cache, log, max_passes=6, progress=None, water=False, green=False, catalogue=None):
        progress.begin("downloading pictures", 2)
        progress.step()
        assert flowing.wait(10), "the test never let the downloads finish"
        rng = np.random.default_rng(1)
        frames = [YearFrame(year, Composite(rng.integers(20, 200, (3, 60, 80), dtype=np.uint8), 3, 1.0, 0.0, 0.0)) for year in years]
        if 2025 in years:
            frames[years.index(2025)] = YearFrame(2025, None, note="no clear view in any pass")
        return frames

    monkeypatch.setattr(pipeline, "build_years", fake_build_years)
    server = web.Server(0, log=lambda line: None)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
    thread.start()
    yield Page(server)
    flowing.set()
    server.shutdown()
    thread.join()
    server.server_close()
    server._builder.shutdown()
