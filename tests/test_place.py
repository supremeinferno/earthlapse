import io
import json
import re
import urllib.error

import pytest

from earthlapse import place
from earthlapse.cache import Cache, make_key
from earthlapse.place import (
    MAX_SIDE_M,
    MIN_SIDE_M,
    POINT_SIDE_M,
    PlaceSearchFailed,
    fit_side,
    geocode,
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
        make_key("nominatim-v3", "test airport"),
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
        make_key("nominatim-v3", "somewhere"),
        {"label": "Somewhere", "display_name": "Somewhere, Earth", "kind": kind, "south": 1.0, "north": 1.02, "west": 2.0, "east": 2.02},
    )
    return resolve_area("Somewhere", None, None, "auto", cache)[0]


def test_the_match_says_what_kind_of_place_openstreetmap_found(tmp_path):
    assert _cached_place(tmp_path, "aerodrome").found == "Somewhere, Earth (aerodrome)"
    assert _cached_place(tmp_path / "b", "yes").found == "Somewhere, Earth"  # "yes" says nothing


def test_points_and_boxes_have_no_match_to_report(tmp_path):
    assert resolve_area(None, "18.99,73.07", None, "auto", Cache(root=tmp_path))[0].found == ""


MATCH = {
    "name": "Lake Mead",
    "display_name": "Lake Mead, Clark County, Nevada, United States",
    "type": "reservoir",
    "lat": "36.21",
    "lon": "-114.41",
    "boundingbox": ["35.9", "36.5", "-114.8", "-114.0"],
}


@pytest.fixture
def search(monkeypatch):
    """A stand-in for the place search server. It keeps every request and answers with `reply`,
    raising it if it is an error. Nothing reaches the real server."""
    asked = []
    state = {"reply": [MATCH]}

    def urlopen(request, timeout):
        asked.append(request)
        reply = state["reply"]
        if isinstance(reply, BaseException):
            raise reply
        return io.BytesIO(reply if isinstance(reply, bytes) else json.dumps(reply).encode())

    monkeypatch.setattr(place.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(place, "_wait_turn", lambda: None)
    monkeypatch.delenv(place.SERVER_SETTING, raising=False)
    return asked, state


def match(name, addresstype, lat, lon, km, display_name):
    """One answer of the place search, a square of this many kilometres around the point."""
    square = place.square_around(lat, lon, km * 1000, name)
    box = [str(v) for v in (square.south, square.north, square.west, square.east)]
    return {
        "name": name, "addresstype": addresstype, "type": "administrative",
        "lat": str(lat), "lon": str(lon), "boundingbox": box, "display_name": display_name,
    }


DISTRICT = match("Patiala", "state_district", 30.209, 76.340, 93, "Patiala, Punjab, India")
CITY = match("Patiala", "city", 30.330, 76.401, 10, "Patiala, Patiala Tahsil, Patiala, Punjab, India")


def test_a_district_gives_way_to_the_city_of_its_name(search, tmp_path):
    asked, state = search
    state["reply"] = [DISTRICT, CITY]
    area, notes = resolve_area("Patiala", None, None, "auto", Cache(root=tmp_path))
    assert notes == ["Found Patiala, Patiala Tahsil, Patiala, Punjab, India (administrative)"]
    assert area.center == pytest.approx((30.330, 76.401)) and area.size_m()[1] == pytest.approx(13_000)
    assert len(asked) == 1  # one question, as before


@pytest.mark.parametrize(
    "replies",
    [
        [DISTRICT],
        [match("Kent", "ceremonial", 51.2, 0.72, 66, "Kent, England"), match("Kent", "city", 47.38, -122.23, 11, "Kent, Washington")],
        [match("Utrecht", "municipality", 52.08, 5.10, 13, "Utrecht"), match("Utrecht", "city", 52.09, 5.12, 12, "Utrecht")],
        [match("Delhi", "state", 28.63, 77.22, 53, "Delhi"), match("Delhi", "city", 28.63, 77.22, 53, "Delhi, Old Delhi")],
        [match("Goa", "state", 15.30, 74.09, 116, "Goa"), match("Panaji", "city", 15.50, 73.83, 9, "Panaji, Goa")],
        [match("Goa", "state", 15.30, 74.09, 116, "Goa"), match("Goa", "village", 15.31, 74.10, 2, "Goa, Goa")],
    ],
    ids=["no city", "a city elsewhere", "small enough", "a city as big", "another name", "a village"],
)
def test_otherwise_the_first_match_stands(search, tmp_path, replies):
    _, state = search
    state["reply"] = replies
    assert geocode("somewhere", Cache(root=tmp_path))["display_name"] == replies[0]["display_name"]


@pytest.mark.parametrize("size,side", [("auto", 25_000), ("40km", 40_000)])
def test_a_city_too_big_to_show_is_shown_around_its_centre(search, tmp_path, size, side):
    _, state = search
    old_town = {"lat": "39.906", "lon": "116.391"}
    state["reply"] = [match("Beijing", "city", 40.25, 116.46, 200, "Beijing, China") | old_town]
    area, _ = resolve_area("Beijing", None, None, size, Cache(root=tmp_path / "a"))  # the middle is up in the mountains
    assert area.center == pytest.approx((39.906, 116.391)) and area.size_m()[1] == pytest.approx(side)
    state["reply"] = [MATCH]  # a lake stays in the middle of its outline
    area, _ = resolve_area("Lake Mead", None, None, size, Cache(root=tmp_path / "b"))
    assert area.center == pytest.approx((36.2, -114.4))


def refusal(code, reason):
    return urllib.error.HTTPError(place.NOMINATIM_URL, code, reason, {}, None)


def test_names_go_to_openstreetmap_unless_the_setting_names_another_server(search, monkeypatch, tmp_path):
    asked, _ = search
    assert geocode("Lake Mead", Cache(root=tmp_path / "a"))["label"] == "Lake Mead"
    assert asked[-1].full_url.startswith("https://nominatim.openstreetmap.org/search?q=Lake+Mead&")
    assert asked[-1].get_header("User-agent").startswith("earthlapse/")
    monkeypatch.setenv(place.SERVER_SETTING, "https://geo.example.org/v1/search?key=abc")  # with a key of its own
    geocode("Lake Mead", Cache(root=tmp_path / "b"))
    assert asked[-1].full_url.startswith("https://geo.example.org/v1/search?key=abc&q=Lake+Mead&")


def test_a_refusal_says_why_and_isnt_remembered(search, tmp_path):
    asked, state = search
    cache = Cache(root=tmp_path)
    state["reply"] = refusal(403, "Forbidden")
    with pytest.raises(PlaceSearchFailed) as failed:
        geocode("Lake Mead", cache)
    assert str(failed.value).startswith("OpenStreetMap's place search turned the request away (HTTP 403 Forbidden).")
    assert "allowance" in str(failed.value)
    assert failed.value.server_advice() == "name another Nominatim server in EARTHLAPSE_NOMINATIM_URL"
    state["reply"] = [MATCH]
    assert geocode("Lake Mead", cache)["label"] == "Lake Mead"  # asked again: a refusal isn't cached
    assert len(asked) == 2


@pytest.mark.parametrize(
    "reply,said",
    [
        (refusal(429, "Too Many Requests"), "turned the request away (HTTP 429 Too Many Requests)"),
        (refusal(503, "Service Unavailable"), "isn't working right now (HTTP 503 Service Unavailable)"),
        (TimeoutError("timed out"), "didn't answer within 30 seconds"),
        (urllib.error.URLError(TimeoutError("timed out")), "didn't answer within 30 seconds"),
        (b"<html>Busy, try later</html>", "isn't a search answer"),
        ({"error": "Unable to geocode"}, "isn't a search answer"),
    ],
)
def test_a_slow_or_struggling_server_is_a_failed_search_not_a_crash(search, tmp_path, reply, said):
    search[1]["reply"] = reply
    with pytest.raises(PlaceSearchFailed, match=re.escape(said)):
        geocode("Lake Mead", Cache(root=tmp_path))


def test_no_connection_at_all_stays_a_plain_network_problem(search, tmp_path):
    search[1]["reply"] = urllib.error.URLError(OSError("nodename nor servname provided"))
    with pytest.raises(urllib.error.URLError):
        geocode("Lake Mead", Cache(root=tmp_path))


def test_a_server_from_the_setting_is_never_shown_since_it_can_hold_a_key(search, monkeypatch, tmp_path):
    asked, state = search
    monkeypatch.setenv(place.SERVER_SETTING, "geo.example.org/search?key=secret")
    with pytest.raises(PlaceSearchFailed) as failed:
        geocode("Lake Mead", Cache(root=tmp_path / "a"))
    assert "https://" in str(failed.value) and "secret" not in str(failed.value) and not asked
    monkeypatch.setenv(place.SERVER_SETTING, "https://geo.example.org/search?key=secret")
    state["reply"] = refusal(403, "Forbidden")
    with pytest.raises(PlaceSearchFailed) as failed:
        geocode("Lake Mead", Cache(root=tmp_path / "b"))
    message = str(failed.value)
    assert message.startswith("The place search in EARTHLAPSE_NOMINATIM_URL turned the request away")
    assert "secret" not in message and "allowance" not in message  # OpenStreetMap's allowance isn't the issue
    assert failed.value.server_advice() == "check the address in EARTHLAPSE_NOMINATIM_URL"
