"""The water report: what people and agents read, so its rounding and wording are tested."""

from datetime import date
from pathlib import Path

import numpy as np

from earthlapse.composite import Composite, Water
from earthlapse.grid import Grid
from earthlapse.pipeline import Plan, Result, one_figure, rough_km2, water_report
from earthlapse.place import Area
from earthlapse.timelapse import YearFrame


def test_rough_km2_keeps_two_or_three_figures():
    assert [rough_km2(v) for v in (133.61, 9.96, 6.11, 0.996, 0.432, 0.004)] == ["134", "10", "6.1", "1.0", "0.43", "0.00"]


def test_a_change_gets_one_figure_because_its_size_is_rough():
    assert [one_figure(v) for v in (8.81, 17.4, 0.81, 0.11, 0.096, 2.0)] == ["9", "20", "0.8", "0.1", "0.1", "2"]


def result_with(frames, today=date(2027, 1, 15)):
    grid = Grid(32611, 700000.0, 4000000.0, 40.0, 640, 640)
    plan = Plan(Area("Lake", 0, 0, 1, 1), grid, (6, 8), False, [f.year for f in frames], [], today)
    picture = np.zeros((3, 4, 4), np.uint8)
    for frame in frames:
        frame.composite = frame.composite or Composite(picture, 3, 1.0, 0.0, 0.0)
    shown = [f.year for f in frames]
    return Result(Path("x.webp"), plan, frames, shown, [], 720, 720, 1, 1.0)


def water(km2, unseen=0.0):
    return Water(km2=km2, unseen_km2=unseen, box_km2=655.36, pixel_m=40.0)


def test_report_rounds_names_the_box_and_says_what_moves_the_figure():
    lines = water_report(
        result_with(
            [
                YearFrame(2017, water=water(133.61, unseen=40.0)),
                YearFrame(2019),  # a picture, but its bands couldn't be read
                YearFrame(2022, water=water(120.61)),
                YearFrame(2025, water=water(124.80)),
            ]
        )
    )
    text = "\n".join(lines)
    assert lines[0] == "Open water inside the 25.6 × 25.6 km box (the box, not the whole place), on 40 m pixels:"
    assert "  2017  134 km²  (6% of the box never seen clearly, so this may be low)" in lines
    assert "  2019  not measured: its green and near-infrared bands couldn't be read" in lines
    assert "  2022  121 km²" in lines
    assert "  2017 to 2025: down about 9 km²" in lines
    assert "  Least in 2022 (121 km²), most in 2017 (134 km²)" in lines
    assert "tides" in text and "NDWI" in text


def test_report_marks_a_year_whose_months_arent_over():
    lines = water_report(result_with([YearFrame(2026, water=water(5.0)), YearFrame(2027, water=water(5.0))], today=date(2027, 7, 1)))
    assert "  2027  5.0 km²  (these months aren't over yet)" in lines
    assert "  2026 to 2027: about the same" in lines
