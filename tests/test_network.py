"""End-to-end check against the real catalogue and files. Off by default: it needs the internet."""

import os

import pytest

pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(os.environ.get("EARTHLAPSE_NETWORK_TESTS") != "1", reason="set EARTHLAPSE_NETWORK_TESTS=1 to run"),
]


def test_small_timelapse_end_to_end(tmp_path):
    from earthlapse.cli import main

    out = tmp_path / "navi.gif"
    args = ["timelapse", "--center", "18.9914,73.0657", "--size", "3km", "--from", "2024", "--to", "2025"]
    args += ["--months", "1-3", "--out", str(out), "--quiet", "--no-cache"]
    assert main(args) == 0
    assert out.exists() and out.stat().st_size > 0


def test_lake_mead_water_is_lowest_in_2022(tmp_path):
    """The check that ruled out the scene classification's own water class: it labels the bare
    "bathtub ring" left by falling water as water, so it stayed flat through Lake Mead's record low
    in July 2022. Green against near-infrared shows the dip."""
    from earthlapse.cache import Cache
    from earthlapse.pipeline import make_plan, make_timelapse

    cache = Cache(enabled=False)
    plan = make_plan("Lake Mead", None, None, "auto", 2021, 2023, "6-8", cache, lambda message: None)
    result = make_timelapse(plan, cache, lambda message: None, folder=tmp_path, ext=".webp", water=True)
    water = {frame.year: frame.water.km2 for frame in result.frames}
    assert water[2022] < water[2021] and water[2022] < water[2023]
