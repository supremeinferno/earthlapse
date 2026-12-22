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
