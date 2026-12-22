import pytest

from earthlapse.cache import Cache, make_key
from earthlapse.place import (
    MAX_SIDE_M,
    MIN_SIDE_M,
    POINT_SIDE_M,
    fit_side,
    parse_bbox,
    parse_center,
    parse_size,
    resolve_area,
    square_around,
)


@pytest.mark.parametrize("text,metres", [("8km", 8000), ("500m", 500), ("8", 8000), (" 2.5 km ", 2500), (".5km", 500)])
def test_parse_size(text, metres):
    assert parse_size(text) == metres


@pytest.mark.parametrize("bad", ["", "km", "-3km", "8 miles", "0"])
def test_parse_size_rejects_nonsense(bad):
    with pytest.raises(ValueError):
        parse_size(bad)


def test_square_around_is_square_on_the_ground():
    area = square_around(52.4, 13.79, 6000, "x")
    width, height = area.size_m()
    assert width == pytest.approx(6000, rel=1e-6)
    assert height == pytest.approx(6000, rel=1e-6)
    assert area.center == pytest.approx((52.4, 13.79))


def test_fit_side_pads_small_places_and_caps_huge_ones():
    assert fit_side(0, 0) == (POINT_SIDE_M, None)
    side, note = fit_side(6000, 2600)
    assert side == pytest.approx(6000 * 1.3) and note is None
    assert fit_side(800, 600)[0] == MIN_SIDE_M
    side, note = fit_side(60_000, 40_000)
    assert side == MAX_SIDE_M and "--size" in note


def test_parse_center_and_bbox():
    assert parse_center("18.99, 73.07") == (18.99, 73.07)
    with pytest.raises(ValueError):
        parse_center("73.07,18.99,1")
    with pytest.raises(ValueError):
        parse_center("100,20")  # latitude past the pole
    assert parse_bbox("73.02,18.95,73.12,19.03") == (73.02, 18.95, 73.12, 19.03)
    with pytest.raises(ValueError):
        parse_bbox("73.12,18.95,73.02,19.03")  # west is east of east


def test_resolve_area_from_a_cached_place_makes_a_padded_square(tmp_path):
    cache = Cache(root=tmp_path)
    cache.put_json(
        "geocode",
        make_key("nominatim-v2", "test airport"),
        {"label": "Test Airport", "display_name": "Test Airport, Somewhere", "south": 18.98, "north": 19.0, "west": 73.04, "east": 73.09},
    )
    area, notes = resolve_area("Test Airport", None, None, "auto", cache)
    assert area.label == "Test Airport"
    width, height = area.size_m()
    assert width == pytest.approx(height, rel=1e-6)
    assert width == pytest.approx(0.05 * 111_320 * 0.9455 * 1.3, rel=0.01)  # longest side, padded
    assert notes[0].startswith("Found Test Airport")


def test_resolve_area_needs_something_to_go_on(tmp_path):
    with pytest.raises(ValueError):
        resolve_area(None, None, None, "auto", Cache(root=tmp_path))


def _cached_place(tmp_path, kind):
    cache = Cache(root=tmp_path)
    cache.put_json(
        "geocode",
        make_key("nominatim-v2", "somewhere"),
        {"label": "Somewhere", "display_name": "Somewhere, Earth", "kind": kind, "south": 1.0, "north": 1.02, "west": 2.0, "east": 2.02},
    )
    return resolve_area("Somewhere", None, None, "auto", cache)[0]


def test_the_match_says_what_kind_of_place_openstreetmap_found(tmp_path):
    assert _cached_place(tmp_path, "aerodrome").found == "Somewhere, Earth (aerodrome)"
    assert _cached_place(tmp_path / "b", "yes").found == "Somewhere, Earth"  # "yes" says nothing


def test_points_and_boxes_have_no_match_to_report(tmp_path):
    assert resolve_area(None, "18.99,73.07", None, "auto", Cache(root=tmp_path))[0].found == ""
