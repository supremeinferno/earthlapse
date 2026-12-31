import http.client
import io
import os
import time
from datetime import date, timedelta

import pytest

from earthlapse import stac
from earthlapse.cache import Cache
from earthlapse.stac import (
    KEEP_ASSETS,
    SCENE_FIELDS,
    Scene,
    _search_all,
    _tile_from_id,
    allowed_months,
    best_window,
    clearest_months,
    coverage,
    dedupe,
    find_scenes,
    footprint,
    month_label,
    parse_months,
    period,
    pick_candidates,
    scene_from_feature,
)

BOX = (73.0, 19.0, 73.1, 19.1)


def square(west, south, east, north):
    return [[west, south], [east, south], [east, north], [west, north], [west, south]]


def test_coverage_of_a_footprint():
    assert coverage({"type": "Polygon", "coordinates": [square(72, 18, 74, 20)]}, BOX) == 1.0
    assert coverage({"type": "Polygon", "coordinates": [square(73.05, 18, 74, 20)]}, BOX) == pytest.approx(0.5)
    assert coverage({"type": "Polygon", "coordinates": [square(80, 18, 81, 20)]}, BOX) == 0.0
    multi = {"type": "MultiPolygon", "coordinates": [[square(72, 18, 73.05, 20)], [square(73.05, 19.05, 74, 20)]]}
    assert coverage(multi, BOX) == pytest.approx(0.75)
    assert coverage(None, BOX) == 1.0


def test_a_tile_that_only_grazes_the_area_ranks_below_the_one_that_covers_it():
    # The real bug: in a dry season every pass says 0% cloud, so cloud alone can't rank them.
    grazing = feature("S2B_T43QCA_20230117T055039_L2A", "sentinel-2-c1-l2a", cloud=0.0, when="2023-01-17T05:00:00Z")
    covering = feature("S2A_T43QBB_20230206T055151_L2A", "sentinel-2-c1-l2a", cloud=0.0, when="2023-02-06T05:00:00Z")
    grazing["geometry"] = {"type": "Polygon", "coordinates": [square(73.095, 18, 74, 20)]}
    covering["geometry"] = {"type": "Polygon", "coordinates": [square(72, 18, 74, 20)]}
    scenes = [scene_from_feature(f, bbox=BOX) for f in (grazing, covering)]
    assert [s.tile for s in dedupe(scenes)] == ["43QBB", "43QCA"]


def test_footprint_marks_the_points_a_pass_reaches_row_by_row_from_the_south_west():
    west_half = {"type": "Polygon", "coordinates": [square(72, 18, 73.05, 20)]}
    assert footprint(west_half, BOX, samples=4) == "1100" * 4
    holed = {"type": "Polygon", "coordinates": [square(72, 18, 74, 20), square(73.05, 19.05, 74, 20)]}
    assert footprint(holed, BOX, samples=2) == "1110"  # the hole takes the north-east point
    assert footprint(None, BOX) == ""
    # On the same points it agrees with coverage, which ranks the passes.
    multi = {"type": "MultiPolygon", "coordinates": [[square(72, 18, 73.05, 20)], [square(73.05, 19.05, 74, 20)]]}
    for shape in (west_half, holed, multi):
        points = footprint(shape, BOX, samples=12)
        assert points.count("1") / len(points) == coverage(shape, BOX)


def scene(name, reach):
    visual, scl = "https://x/TCI.tif", "https://x/SCL.tif"
    return Scene(name, "sentinel-2-c1-l2a", "2024-01-02", name[:5], 0.0, visual, scl, footprint=reach)


def test_a_part_of_the_box_the_best_passes_miss_gets_passes_that_reach_it():
    # Four points: the three most promising passes never reach the last one, a strip on a third tile.
    best = [scene(f"main{i}", "1110") for i in range(3)]
    strip = [scene(f"strp{i}", "0001") for i in range(3)]
    again = scene("again", "1000")
    picked = pick_candidates([*best, *strip, again], count=3, per_part=2)
    assert [s.id for s in picked] == ["main0", "main1", "main2", "strp0", "strp1"]


def test_a_box_the_best_passes_already_cover_gets_exactly_those():
    scenes = [scene(f"main{i}", "1111") for i in range(3)] + [scene("graze", "0001")]
    assert pick_candidates(scenes, count=3, per_part=2) == scenes[:3]
    unknown = [scene(f"main{i}", "") for i in range(5)]
    assert pick_candidates(unknown, count=3, per_part=8) == unknown[:3]


def feature(scene_id, collection, cloud=1.0, when="2024-01-02T05:00:00Z", grid=None, visual="https://x/TCI.tif", scl="https://x/SCL.tif"):
    props = {"datetime": when, "eo:cloud_cover": cloud}
    if grid:
        props["grid:code"] = grid
    return {"id": scene_id, "collection": collection, "properties": props, "assets": {"visual": {"href": visual}, "scl": {"href": scl}}}


def test_tile_from_both_id_styles():
    assert _tile_from_id("S2B_T43QBA_20240428T054131_L2A") == "43QBA"
    assert _tile_from_id("S2A_43QCB_20240317_0_L2A") == "43QCB"


def test_scene_from_feature_skips_requester_pays_copies():
    paid = feature("S2A_43QCB_20170413_0_L2A", "sentinel-2-l1c", visual="s3://sentinel-s2-l2a/tiles/43/Q/CB/TCI.jp2")
    assert scene_from_feature(paid) is None
    scene = scene_from_feature(feature("S2B_T43QBA_20240428T054131_L2A", "sentinel-2-c1-l2a", grid="MGRS-43QBA"))
    assert scene.tile == "43QBA" and scene.date == "2024-01-02"


def test_scene_from_feature_keeps_the_bands_only_as_free_https_links():
    raw = feature("S2B_T43QBA_20240428T054131_L2A", "sentinel-2-c1-l2a")
    raw["assets"]["green"] = {"href": "https://x/B03.tif"}
    raw["assets"]["red"] = {"href": "https://x/B04.tif"}
    raw["assets"]["nir"] = {"href": "s3://paid/B08.tif"}
    scene = scene_from_feature(raw)
    assert scene.green == "https://x/B03.tif" and scene.red == "https://x/B04.tif"
    assert scene.nir == "" and scene.blue == ""
    assert scene_from_feature(feature("S2A_43QCB_20240317_0_L2A", "sentinel-2-l2a")).green == ""


def test_dedupe_prefers_collection_1_then_the_newest_reprocessing():
    when = "2024-03-17T05:00:00Z"
    old0 = scene_from_feature(feature("S2A_43QCB_20240317_0_L2A", "sentinel-2-l2a", cloud=0.1, when=when))
    old1 = scene_from_feature(feature("S2A_43QCB_20240317_1_L2A", "sentinel-2-l2a", cloud=0.1, when=when))
    c1 = scene_from_feature(feature("S2A_T43QCB_20240317T054431_L2A", "sentinel-2-c1-l2a", cloud=0.3, when=when, grid="MGRS-43QCB"))
    other = scene_from_feature(feature("S2B_43QCA_20240102_0_L2A", "sentinel-2-l2a", cloud=0.0))
    assert [s.id for s in dedupe([old0, old1, c1, other])] == ["S2B_43QCA_20240102_0_L2A", "S2A_T43QCB_20240317T054431_L2A"]
    assert dedupe([old0, old1])[0].id == "S2A_43QCB_20240317_1_L2A"


def test_the_trimmed_answer_keeps_every_field_we_read():
    # The catalogue drops a field named in "exclude", and everything inside one.
    for field in SCENE_FIELDS["include"]:
        assert not [cut for cut in SCENE_FIELDS["exclude"] if field == cut or field.startswith(cut + ".")]
    assert {f"assets.{name}.href" for name in KEEP_ASSETS} <= set(SCENE_FIELDS["include"])


def catalogue(monkeypatch, *answers):
    """Stand in for Earth Search: give these answers in turn, and keep what each request asked."""
    asked = []

    def post(body, retries=3, *, planetary=False):
        asked.append(body)
        return answers[len(asked) - 1]

    monkeypatch.setattr(stac, "_post", post)
    return asked


def page(ids, following=None, merge=False, matched=None):
    answer = {"features": [{"id": i} for i in ids], "links": []}
    if following is not None:
        answer["links"].append({"rel": "next", "method": "POST", "body": following, "merge": merge})
    if matched is not None:
        answer["numberMatched"] = matched
    return answer


def test_the_search_follows_the_next_links_until_a_page_comes_back_empty(monkeypatch):
    second = {"collections": ["c"], "limit": 2, "next": "p2"}
    asked = catalogue(
        monkeypatch,
        page(["a", "b"], following=second),
        page(["c"], following={"next": "p3"}, merge=True),  # only the changes: keep the rest
        page([], following={"next": "p4"}),
    )
    assert [f["id"] for f in _search_all({"collections": ["c"], "limit": 2})] == ["a", "b", "c"]
    assert asked[1:] == [second, {**second, "next": "p3"}]


def test_the_search_stops_once_it_has_every_match_or_cannot_follow_the_link(monkeypatch):
    asked = catalogue(monkeypatch, page(["a", "b"], following={"next": "p2"}, matched=2))
    assert len(_search_all({})) == 2 and len(asked) == 1
    by_address = page(["a"])
    by_address["links"] = [{"rel": "next", "method": "GET", "href": "https://x/search?token=p2"}]
    asked = catalogue(monkeypatch, by_address)
    assert len(_search_all({})) == 1 and len(asked) == 1


def test_a_catalogue_that_never_stops_offering_pages_is_cut_off(monkeypatch):
    catalogue(monkeypatch, *[page([str(i)], following={"next": str(i)}) for i in range(5)])
    monkeypatch.setattr(stac, "MAX_PAGES", 3)
    assert [f["id"] for f in _search_all({})] == ["0", "1", "2"]


def test_the_clearest_months_come_from_every_page_of_the_year(monkeypatch, tmp_path):
    # A place passed over daily has more passes a year than one page holds: here the first page only
    # reaches back to July, and the clear spring is on the second. Read alone, the first page would
    # choose Jul-Sep, since months it never saw count as fully cloudy.
    def passes(months, cloud):
        return [{"properties": {"datetime": f"2025-{m:02d}-15T10:00:00Z", "eo:cloud_cover": cloud}} for m in months]

    first = {"features": passes(range(7, 13), 50.0), "links": [{"rel": "next", "method": "POST", "body": {"next": "p2"}, "merge": True}]}
    asked = catalogue(monkeypatch, first, {"features": passes(range(1, 7), 5.0), "links": []})
    assert clearest_months(10.0, 20.0, 2025, Cache(root=tmp_path)) == (1, 3)
    assert [body.get("next") for body in asked] == [None, "p2"]
    assert asked[0]["limit"] == stac.PAGE_SIZE and asked[1]["limit"] == stac.PAGE_SIZE


def test_months_parsing_and_labels():
    assert parse_months("auto") is None
    assert parse_months("1-3") == (1, 3)
    assert parse_months("Jan-Apr") == (1, 4)
    assert parse_months("mar") == (3, 3)
    for bad in ("11-2", "13", "1-2-3", "spring"):
        with pytest.raises(ValueError):
            parse_months(bad)
    assert month_label((1, 3)) == "Jan–Mar"
    assert month_label((6, 6)) == "Jun"


def test_period_ends_on_the_last_day_of_the_month():
    assert period(2024, (1, 2)) == (date(2024, 1, 1), date(2024, 2, 29))
    assert period(2023, (11, 12)) == (date(2023, 11, 1), date(2023, 12, 31))


def test_best_window_avoids_the_monsoon():
    monsoon = {1: 2, 2: 1, 3: 3, 4: 8, 5: 20, 6: 90, 7: 95, 8: 92, 9: 70, 10: 30, 11: 10, 12: 5}
    assert best_window(monsoon) == (1, 3)


def test_best_window_skips_snowy_winters_far_north():
    sunny_winter = {1: 5, 2: 5, 3: 6, 4: 40, 5: 30, 6: 20, 7: 25, 8: 30, 9: 45, 10: 60, 11: 10, 12: 5}
    assert best_window(sunny_winter, allowed=allowed_months(55)) == (5, 7)
    assert allowed_months(-40) == {1, 2, 3, 10, 11, 12}
    assert allowed_months(10) == set(range(1, 13))


def test_a_list_from_before_the_last_passes_came_in_isnt_kept_for_good(monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(stac, "_search_all", lambda body, **options: asked.append(body) or [])
    cache, end = Cache(root=tmp_path), date.today() - timedelta(days=45)

    def questions(days_old):
        """How many the same search needs when the list it finds was written so many days ago."""
        for path in (tmp_path / "scenes").glob("*.json"):
            os.utime(path, (time.time() - days_old * 86400,) * 2)
        asked.clear()
        find_scenes(BOX, end - timedelta(days=80), end, cache)
        return len(asked)

    assert questions(0) == len(stac.COLLECTIONS)  # nothing there yet
    assert questions(2) == 0  # written 43 days after the end: complete
    assert questions(60) == len(stac.COLLECTIONS)  # written 15 days before the end: passes are missing


class CutOff(io.BytesIO):
    def read(self, *args):
        raise http.client.IncompleteRead(b"{", 500)


@pytest.mark.parametrize("bad", [CutOff, lambda: io.BytesIO(b"<html>Log in to the Wi-Fi</html>"), lambda: io.BytesIO(b'{"code": 500}')])
def test_half_an_answer_is_asked_for_again_and_then_a_network_problem(monkeypatch, bad):
    answers = [bad(), io.BytesIO(b'{"features": []}'), bad(), bad(), bad()]
    monkeypatch.setattr(stac.urllib.request, "urlopen", lambda request, timeout: answers.pop(0))
    monkeypatch.setattr(stac.time, "sleep", lambda seconds: None)
    assert stac._post({}) == {"features": []}
    with pytest.raises(ConnectionError, match="couldn't be read"):
        stac._post({})
