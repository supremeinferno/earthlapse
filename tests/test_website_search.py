"""The website's own search (site/search/worker.js) in Chromium, with a satellite service of ours that can be made to fail."""

import io
import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image

from test_web_browser import SEARCH, chromium, expect, tab, website_with_globe  # noqa: F401 (two are fixtures)

pytestmark = pytest.mark.browser
YEARS = [2022, 2023, 2024, 2025]
LINK = "#at=52.38,13.73&size=1&months=7-9&from=2022&to=2025&place=Somewhere"


class Service:
    """Microsoft's Planetary Computer, as far as the search uses it: three cloudless passes a year, each year in one grey."""

    def __init__(self):
        self.asked = Counter()  # how often it was asked for (kind, year)
        self.broken = set()  # which of those it fails at
        self.days = (5, 15, 25)  # of August, when it has pictures
        self.paint = None  # a test can put clouds or water in a particular tile

    def answer(self, route):
        request, url = route.request, urlsplit(route.request.url)
        headers = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "*"}
        if request.method == "OPTIONS":
            return route.fulfill(status=204, headers=headers)
        if url.path.endswith("/search"):
            kind, year = "list", int(request.post_data_json["datetime"][:4])
        else:
            query = parse_qs(url.query)
            year = int(query["item"][0][11:15])
            if "expression" in query:
                # The service settles equal readings before rounding to a black and white picture.
                assert query["expression"] == ["where(B03>B08,1,0)"]
                assert query["asset_as_band"] == ["true"] and query["rescale"] == ["0,1"]
                kind = "water"
            else:
                kind = "clouds" if query["assets"] == ["SCL"] else "picture"
        self.asked[kind, year] += 1
        if (kind, year) in self.broken:
            return route.fulfill(status=503, headers=headers)
        if kind == "list":
            return route.fulfill(json={"features": [self.scene(year, day) for day in self.days]}, headers=headers)
        size = tuple(map(int, re.search(r"/(\d+)x(\d+)\.", url.path).groups()))
        picture, ground = io.BytesIO(), 4 * 255 // 12  # the cloud map's class for plants, on the scale that is asked for
        shade = {"clouds": ground, "water": 0}.get(kind, 60 + 20 * (year - 2020))
        image = Image.new("RGBA", size, (shade, shade, shade, 255))
        if self.paint:
            self.paint(image, kind, query["item"][0])
        fmt = "WEBP" if kind == "picture" else "PNG"
        image.save(picture, fmt, lossless=True)
        route.fulfill(content_type=f"image/{fmt.lower()}", body=picture.getvalue(), headers=headers)

    @staticmethod
    def scene(year, day):
        moment = f"{year}08{day:02}"
        return {
            "id": f"S2A_MSIL2A_{moment}T100000_R022_T33UVU_{moment}T150000",
            "geometry": {"type": "Polygon", "coordinates": [[[13, 52], [14, 52], [14, 53], [13, 53], [13, 52]]]},
            "properties": {"datetime": f"{year}-08-{day:02}T10:00:00Z", "eo:cloud_cover": 1, "s2:mgrs_tile": "33UVU", "s2:processing_baseline": "05.00"},
        }


@pytest.fixture
def website(tab, page):  # noqa: F811
    """The website's page with one ready place, its search, and the service behind that."""
    browser_tab, origin = tab
    ready = {**page.make()["place"], "file": None, "title": "Ready Place"}
    service = Service()
    browser_tab.route("**/places.json", lambda route: route.fulfill(json={"places": [ready], "search": "worker.js"}))
    browser_tab.context.route("**/worker.js", lambda route: route.fulfill(path=SEARCH / "worker.js", content_type="text/javascript"))
    browser_tab.context.route("https://planetarycomputer.microsoft.com/**", service.answer)
    browser_tab.context.route("https://gibs.earthdata.nasa.gov/**", lambda route: route.abort())  # only for the globe
    browser_tab.add_init_script("""addEventListener("DOMContentLoaded", () => {
      window.stages = [];
      new MutationObserver(() => stages.push(document.querySelector("#stage").textContent)).observe(document.querySelector("#stage"), { childList: true, characterData: true, subtree: true });
    })""")
    return browser_tab, origin, service


def test_a_search_shows_every_year(website):
    browser_tab, origin, service = website
    browser_tab.goto(f"{origin}/{LINK}")
    expect(browser_tab.get_by_role("heading", name="Somewhere", exact=True)).to_be_visible(timeout=15000)
    assert browser_tab.locator("#ticks span").all_inner_texts() == [str(year) for year in YEARS]
    expect(browser_tab.locator("#left-out")).to_be_hidden()
    expect(browser_tab.get_by_role("button", name="Measure the water")).to_be_visible()
    assert not any(kind == "water" for kind, _ in service.asked)
    with browser_tab.workers[0].expect_event("close"):
        browser_tab.locator("#cards").get_by_text("Ready Place").click()
    expect(browser_tab.locator("#water")).to_be_hidden()


def test_back_from_the_globe_keeps_the_search(website):
    browser_tab, origin, service = website
    website_with_globe(browser_tab, [], "worker.js")
    service.broken = {("list", 2023)}
    browser_tab.goto(f"{origin}/{LINK}")
    missing = browser_tab.get_by_role("button", name="Get the missing pictures")
    expect(missing).to_be_visible(timeout=20000)
    service.asked.clear()
    browser_tab.get_by_role("button", name="Back to the globe").click()
    browser_tab.go_back()
    expect(missing).to_be_visible()
    expect(browser_tab.get_by_role("button", name="Measure the water")).to_be_visible()
    assert not service.asked


def test_water_uses_the_same_clear_views_and_keeps_zero_apart_from_unseen(website):
    browser_tab, origin, service = website
    pictures, measured = [], []

    def paint(image, kind, item):
        year, day = int(item[11:15]), int(item[17:19])
        if kind == "picture" and image.width == 200:
            pictures.append(item)
        if kind == "clouds" and year == 2023:
            image.paste("rgb(234,234,234)", (0, 0, 100, 100))  # class 11, snow
        if kind == "clouds" and year == 2024:
            image.paste("rgb(170,170,170)", (0, 0, 24, 100))  # class 8, plus a one-pixel rim
        if kind == "water":
            assert image.size == (100, 100)
            measured.append(item)
            if year == 2025:
                image.putalpha(0)  # no data even though the cloud map says clear
            elif year != 2022 or day != 5:
                image.paste("white", (0, 0, 100, 100))

    service.paint = paint
    browser_tab.set_viewport_size({"width": 390, "height": 844})
    # A slow phone might still be saving the pictures when the water figures arrive.
    browser_tab.add_init_script("""{
      const put = Cache.prototype.put, saved = new Promise(resolve => window.finishSaving = resolve);
      Cache.prototype.put = async function (...args) { await saved; return put.apply(this, args); };
    }""")
    browser_tab.goto(f"{origin}/{LINK.replace('size=1', 'size=2')}")
    measure = browser_tab.get_by_role("button", name="Measure the water")
    expect(measure).to_be_visible()
    assert not measured
    browser_tab.get_by_role("button", name="Switch to black").click()
    service.asked.clear()
    with browser_tab.workers[0].expect_event("close"):
        measure.press("Enter")
    table = browser_tab.get_by_role("table", name="Open water in this box")
    expect(table).to_be_visible()
    expect(browser_tab.locator("#water-title")).to_be_focused()
    assert Counter(measured) == Counter(pictures)
    assert service.asked == {("water", year): 3 for year in YEARS}
    assert table.get_by_role("rowheader").all_inner_texts() == [str(y) for y in YEARS]
    assert table.get_by_role("cell").all_inner_texts() == ["2.7", "0%", "0.00", "0%", "3.0", "25%", "No clear view"]
    widths = table.locator(".water-track span").evaluate_all("bars => bars.map(b => parseFloat(b.style.width))")
    assert widths == pytest.approx([200 / 3, 0, 75])
    assert table.evaluate("t => t.getBoundingClientRect().right <= innerWidth")
    expect(browser_tab.locator("#command")).to_contain_text("--from 2022 --to 2025 --water")

    # Recent keeps only the figures. Reopening it needs neither a worker nor the pictures again.
    browser_tab.evaluate("finishSaving()")
    browser_tab.wait_for_function("""async () => {
      const cache = await caches.open('timelapses-1'), [key] = await cache.keys();
      return key && (await (await cache.match(key)).json()).place.water;
    }""")
    service.asked.clear()
    browser_tab.reload()
    expect(table).to_be_visible()
    expect(measure).to_be_hidden()
    assert not service.asked


def test_missing_water_maps_are_retried_without_repeating_the_others(website):
    browser_tab, origin, service = website
    failed, asked = [], []

    def missing(route):
        url = route.request.url
        if "expression=" in url:
            asked.append(url)
            if ("20230815" in url or "20230825" in url) and url not in failed:
                failed.append(url)
                status = 404 if "20230815" in url else 200  # a missing picture and an unreadable one
                return route.fulfill(status=status, headers={"Access-Control-Allow-Origin": "*"}, body="no picture")
        service.answer(route)

    browser_tab.context.route("https://planetarycomputer.microsoft.com/**", missing)
    browser_tab.goto(f"{origin}/{LINK}")
    browser_tab.get_by_role("button", name="Measure the water").evaluate("b => { b.click(); b.click(); }")
    row = browser_tab.get_by_role("row").filter(has_text="2023")
    expect(row).to_contain_text("Missing water pictures")
    assert len(asked) == 12
    service.asked.clear()
    asked.clear()
    browser_tab.get_by_role("button", name="Measure the remaining years").press("Enter")
    expect(row).to_contain_text("0.00")
    assert Counter(asked) == Counter(failed)
    assert service.asked == {("water", 2023): 2}


def test_overlapping_tiles_are_one_view_and_unpicked_days_cost_nothing(website):
    browser_tab, origin, service = website
    service.days = (4, 9, 15, 20, 25)  # three are enough

    def across_two_tiles(route):
        if route.request.method != "POST":
            return service.answer(route)
        tiles = []
        for day in service.days:
            for name, west, east in [("33UVU", 13, 13.735), ("33UVV", 13.727, 14)]:
                scene = service.scene(2022, day)
                scene["id"] = scene["id"].replace("33UVU", name)
                scene["properties"]["s2:mgrs_tile"] = name
                scene["geometry"]["coordinates"] = [[[west, 52], [east, 52], [east, 53], [west, 53], [west, 52]]]
                tiles.append(scene)
        route.fulfill(json={"features": tiles}, headers={"Access-Control-Allow-Origin": "*"})

    def paint(image, kind, item):
        if "33UVU" in item:  # the first tile is wet and covers the left 70%, the second is dry
            if kind == "clouds":
                image.paste("black", (70, 0, 100, 100))
            if kind == "water":
                image.paste("white", (0, 0, 100, 100))

    service.paint = paint
    browser_tab.context.route("https://planetarycomputer.microsoft.com/**", across_two_tiles)
    link = LINK.replace("size=1", "size=2").replace("to=2025", "to=2022")
    browser_tab.goto(f"{origin}/{link}")
    browser_tab.get_by_role("button", name="Measure the water").click()
    expect(browser_tab.get_by_role("cell", name="2.8")).to_be_visible()
    assert service.asked["water", 2022] == 6


@pytest.mark.parametrize("kind", ["list", "clouds", "picture"])
def test_a_year_that_fails_doesnt_stop_the_others_and_isnt_ready(website, kind):
    browser_tab, origin, service = website
    service.broken = {(kind, 2023)}
    browser_tab.goto(f"{origin}/{LINK}")
    expect(browser_tab.get_by_role("heading", name="Somewhere", exact=True)).to_be_visible(timeout=20000)
    assert browser_tab.locator("#ticks span").all_inner_texts() == ["2022", "2024", "2025"]
    expect(browser_tab.locator("#left-out")).to_contain_text("2023 is missing: its pictures didn't arrive.")
    expect(browser_tab.locator("#working")).to_be_hidden()  # nothing is being made any more
    ready = [int(n) for stage in browser_tab.evaluate("stages") for n in re.findall(r"(\d+) of 4 years ready", stage)]
    assert ready and max(ready) == 3


def test_a_link_that_fails_shows_no_other_place(website):
    browser_tab, origin, service = website
    service.broken = {(kind, year) for kind in ("list", "clouds", "picture") for year in YEARS}
    browser_tab.goto(f"{origin}/{LINK}")
    expect(browser_tab.locator("#problem")).to_contain_text("Couldn't reach the satellite pictures", timeout=20000)
    expect(browser_tab.get_by_role("heading", name="Ready Place", exact=True)).to_be_hidden()
    assert browser_tab.url == f"{origin}/{LINK}"


def test_only_the_missing_year_is_asked_for_again(website):
    browser_tab, origin, service = website
    service.broken = {("clouds", 2023)}
    browser_tab.goto(f"{origin}/{LINK}")
    get_rest = browser_tab.get_by_role("button", name="Get the missing pictures")
    expect(get_rest).to_be_visible(timeout=20000)
    year = browser_tab.get_by_role("slider", name="Year", exact=True)
    year.press("End")

    get_rest.click()  # the service still fails
    expect(browser_tab.locator("#get-rest")).to_contain_text("Getting them")
    expect(browser_tab.locator("#working")).to_be_hidden()  # the years that are there can be looked at meanwhile
    expect(browser_tab.get_by_role("button", name="They didn't come. Try again")).to_be_visible(timeout=20000)
    assert browser_tab.locator("#ticks span").all_inner_texts() == ["2022", "2024", "2025"]

    service.broken.clear()
    service.asked.clear()
    browser_tab.get_by_role("button", name="They didn't come. Try again").press("Enter")
    expect(browser_tab.locator("#ticks span")).to_have_count(4, timeout=20000)
    assert {asked_year for _, asked_year in service.asked} == {2023}
    assert ("list", 2023) not in service.asked  # that part had come
    expect(year).to_have_attribute("aria-valuetext", "2025")  # still the year that was on screen
    expect(browser_tab.locator("#get-rest")).to_be_hidden()
    expect(browser_tab.locator("#left-out")).to_be_hidden()
    expect(browser_tab.locator("#title")).to_be_focused()  # the keyboard's place, now that the button is gone

    service.asked.clear()
    browser_tab.wait_for_function("async () => (await (await caches.open('timelapses-1')).keys()).length === 1")
    browser_tab.reload()  # whole now, so this browser has kept it
    expect(browser_tab.locator("#ticks span")).to_have_count(4)
    expect(browser_tab.locator("#water")).to_be_hidden()  # no measurements saved and no passes left
    assert not service.asked


def test_a_year_without_some_of_its_pictures_says_so_and_can_get_them(website):
    browser_tab, origin, service = website
    whole, left = service.answer, [3]  # one picture of 2024, three tries

    def one_fails(route):
        item = parse_qs(urlsplit(route.request.url).query).get("item", [""])[0]
        if left[0] and "20240815" in item and "visual" in route.request.url and "/200x200." in route.request.url:
            left[0] -= 1
            return route.fulfill(status=503, headers={"Access-Control-Allow-Origin": "*"})
        whole(route)

    browser_tab.context.route("https://planetarycomputer.microsoft.com/**", one_fails)
    browser_tab.goto(f"{origin}/{LINK.replace('size=1', 'size=2')}")
    note = browser_tab.locator("#left-out")
    expect(note).to_have_text("Not all pictures of 2024 arrived, so that year may look worse than it should.", timeout=20000)
    assert browser_tab.locator("#ticks span").all_inner_texts() == [str(year) for year in YEARS]
    browser_tab.get_by_role("button", name="Measure the water").click()
    row = browser_tab.get_by_role("row").filter(has_text="2024")
    expect(row).to_contain_text("Missing pictures")
    assert service.asked["water", 2024] == 0
    browser_tab.get_by_role("button", name="Get the missing pictures").click()
    expect(note).to_be_hidden(timeout=20000)
    expect(row).to_contain_text("Not measured yet")
    service.asked.clear()
    browser_tab.get_by_role("button", name="Measure the remaining years").click()
    expect(row).to_contain_text("0.00")
    assert service.asked == {("water", 2024): 3}


def test_a_service_that_says_nothing_is_waited_for_once(website):
    browser_tab, origin, service = website
    impatient = (SEARCH / "worker.js").read_text(encoding="utf-8").replace("PATIENCE = 45000", "PATIENCE = 1500")
    browser_tab.context.route("**/worker.js", lambda route: route.fulfill(body=impatient, content_type="text/javascript"))
    asked = []

    def silent(route):
        if route.request.method == "POST" and route.request.post_data_json["datetime"].startswith("2023"):
            return asked.append(route)  # and no answer
        service.answer(route)

    browser_tab.context.route("https://planetarycomputer.microsoft.com/**", silent)
    browser_tab.goto(f"{origin}/{LINK}")
    expect(browser_tab.locator("#left-out")).to_contain_text("2023 is missing: its pictures didn't arrive.", timeout=15000)
    assert len(asked) == 1


def test_another_place_ends_the_wait_for_missing_pictures(website):
    browser_tab, origin, service = website
    service.broken = {("picture", 2023)}
    browser_tab.goto(f"{origin}/{LINK}")
    expect(browser_tab.locator("#get-rest")).to_be_visible(timeout=20000)
    browser_tab.locator("#cards").get_by_text("Ready Place").click()
    expect(browser_tab.get_by_role("heading", name="Ready Place", exact=True)).to_be_visible()
    expect(browser_tab.locator("#get-rest")).to_be_hidden()


@pytest.mark.parametrize("sand", [False, True])
def test_pictures_that_show_how_bright_the_ground_is_can_come_later(website, sand):
    browser_tab, origin, service = website
    failing, bands = [True], []

    def answer(route):
        if route.request.method != "GET":
            return service.answer(route)
        query = parse_qs(urlsplit(route.request.url).query)
        if "/100x100." in route.request.url and query["assets"] == ["visual"]:  # the small ones that are looked at first
            if failing[0]:
                return route.fulfill(status=503, headers={"Access-Control-Allow-Origin": "*"})
            if sand:
                yellow = io.BytesIO()
                Image.new("RGB", (100, 100), (255, 255, 150)).save(yellow, "WEBP", lossless=True)
                return route.fulfill(content_type="image/webp", body=yellow.getvalue(), headers={"Access-Control-Allow-Origin": "*"})
        if query["assets"] == ["B04", "B03", "B02"]:
            bands.append(int(query["item"][0][11:15]))
        service.answer(route)

    browser_tab.context.route("https://planetarycomputer.microsoft.com/**", answer)
    browser_tab.goto(f"{origin}/{LINK.replace('size=1', 'size=2')}")
    note = browser_tab.locator("#left-out")
    expect(note).to_have_text("The pictures that show how bright the ground is didn't arrive, so sand may look yellow and washed out.", timeout=20000)
    assert not bands
    failing[0] = False
    service.asked.clear()
    browser_tab.get_by_role("button", name="Get the missing pictures").click()
    expect(note).to_be_hidden(timeout=20000)
    assert browser_tab.locator("#ticks span").all_inner_texts() == [str(year) for year in YEARS]
    if sand:
        assert set(bands) == set(YEARS)  # all of them again, with room for brighter ground
    else:
        assert sum(service.asked.values()) == 3 and not bands  # nothing but the small ones


def test_a_new_search_takes_the_button_for_the_last_one_away(website):
    browser_tab, origin, service = website
    errors = []
    browser_tab.on("pageerror", lambda error: errors.append(str(error)))
    service.broken = {("picture", 2023)}
    browser_tab.goto(f"{origin}/{LINK}")
    expect(browser_tab.locator("#get-rest")).to_be_visible(timeout=20000)
    service.broken.clear()
    browser_tab.evaluate("link => { location.hash = link }", LINK.replace("52.38,13.73", "52.50,13.40").replace("Somewhere", "Elsewhere"))
    expect(browser_tab.locator("#get-rest")).to_be_hidden(timeout=1000)
    expect(browser_tab.get_by_role("heading", name="Elsewhere", exact=True)).to_be_visible(timeout=20000)
    expect(browser_tab.locator("#get-rest")).to_be_hidden()
    assert not errors


def test_a_retry_leaves_a_paused_year_alone(website):
    browser_tab, origin, service = website
    browser_tab.emulate_media(reduced_motion="no-preference")  # so that a new timelapse plays by itself
    service.broken = {("picture", 2023)}
    browser_tab.goto(f"{origin}/{LINK}")
    expect(browser_tab.get_by_role("button", name="Pause")).to_be_visible(timeout=20000)
    browser_tab.get_by_role("button", name="Pause").click()
    year = browser_tab.get_by_role("slider", name="Year", exact=True)
    year.press("End")
    service.broken.clear()
    browser_tab.locator("#get-rest").click()
    expect(browser_tab.locator("#ticks span")).to_have_count(4, timeout=20000)
    browser_tab.wait_for_timeout(2500)  # longer than a year is shown while it plays
    expect(year).to_have_attribute("aria-valuetext", "2025")
    expect(browser_tab.locator("#play")).to_have_attribute("aria-label", "Play")


@pytest.mark.parametrize("kind", ["clouds", "picture"])
def test_a_year_that_says_nothing_doesnt_hold_the_others_up_for_long(website, kind):
    browser_tab, origin, service = website
    impatient = (SEARCH / "worker.js").read_text(encoding="utf-8").replace("PATIENCE = 45000", "PATIENCE = 1500")
    browser_tab.context.route("**/worker.js", lambda route: route.fulfill(body=impatient, content_type="text/javascript"))
    service.days = range(1, 31)  # as many as a real summer has, so there are always more to ask for
    asked = []

    def silent(route):
        query = parse_qs(urlsplit(route.request.url).query)
        if route.request.method == "GET" and query["item"][0][11:15] == "2023" and (query["assets"] == ["SCL"]) == (kind == "clouds"):
            return asked.append(route)  # and no answer
        service.answer(route)

    browser_tab.context.route("https://planetarycomputer.microsoft.com/**", silent)
    browser_tab.goto(f"{origin}/{LINK}")
    expect(browser_tab.locator("#ticks span")).to_have_count(3, timeout=5000)
    expect(browser_tab.locator("#left-out")).to_contain_text("2023 is missing: its pictures didn't arrive.")
    assert 0 < len(asked) <= 6


def test_a_retry_that_ends_while_the_visitor_is_up_close(website):
    browser_tab, origin, service = website
    errors = []
    browser_tab.on("pageerror", lambda error: errors.append(str(error)))
    photos = """const years = [2010, 2012, 2014, 2016, 2018, 2020, 2022, 2024].map((year) => ({ year, taken: `${year}-05-01`,
      picture: "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' width='8' height='8'/>" }));
    onmessage = ({ data }) => postMessage(data.center ? { part: 0.4 } : { close: { kind: "photos", at: data.at, story: "Photos taken from a plane.",
      box: [0.3, 0.3, 0.4, 0.4], size_km: [0.4, 0.4], pixel_m: 0.2, shape: [8, 8], months: "", years, credit: "Nobody", lost: false } });"""
    browser_tab.context.route("**/photos.js", lambda route: route.fulfill(body=photos, content_type="text/javascript"))
    held = []

    def answer(route):  # the retry is only answered once the visitor is up close
        held.append(route) if hold[0] and route.request.method == "GET" else service.answer(route)

    hold = [False]
    browser_tab.context.route("https://planetarycomputer.microsoft.com/**", answer)
    service.broken = {("picture", 2023)}
    browser_tab.goto(f"{origin}/{LINK}")
    expect(browser_tab.locator("#get-rest")).to_be_visible(timeout=20000)
    service.broken.clear()
    hold[0] = True
    browser_tab.locator("#get-rest").click()
    browser_tab.locator("#closer").click()
    ticks, year = browser_tab.locator("#ticks span"), browser_tab.get_by_role("slider", name="Year", exact=True)
    expect(ticks).to_have_count(8)
    year.press("End")

    hold[0] = False
    for route in held:
        service.answer(route)
    expect(browser_tab.locator("#get-rest")).to_be_hidden(timeout=20000)
    expect(browser_tab.locator("#left-out")).to_be_hidden()
    expect(ticks).to_have_count(8)  # still up close, at the same photo
    expect(year).to_have_attribute("aria-valuetext", "2024")
    browser_tab.locator("#closer").click()  # back out, where 2023 has arrived
    assert ticks.all_inner_texts() == [str(year) for year in YEARS]
    expect(year).to_have_attribute("aria-valuetext", "2024")
    expect(browser_tab.locator("#closer")).to_be_visible()  # and the photos are still there
    assert not errors
