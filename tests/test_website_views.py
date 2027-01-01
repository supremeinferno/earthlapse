"""The website's other views of a place, single days and the last 24 hours, and going closer, in Chromium.

The services are ours, and invent their pictures: see test_website_search.py for the one behind the days.
"""

import io
import re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image

from test_web_browser import SEARCH, chromium, expect, tab  # noqa: F401 (two are fixtures)
from test_website_search import Service, website  # noqa: F401 (a fixture)

pytestmark = pytest.mark.browser
PLACE = "#at=52.38,13.73&size=1&months=7-9&from=2022&to=2025"


class Passes(Service):
    """The same service, with a pass on each of `when`. `cloud` says how much of the picture is white on a day."""

    def __init__(self, when, cloud=()):
        super().__init__()
        self.when, self.cloud, self.months = when, dict(cloud), []

    def answer(self, route):
        request = route.request
        if request.method == "POST":
            first, last = (date.fromisoformat(moment[:10]) for moment in request.post_data_json["datetime"].split("/"))
            if first.month == last.month:
                self.months.append(first)
                scenes = [self.scene_on(day) for day in self.when if first <= day <= last]
                return route.fulfill(json={"features": scenes}, headers={"Access-Control-Allow-Origin": "*"})
        super().answer(route)

    paint = property(lambda self: self.cover, lambda self, _: None)  # the service paints with it

    def cover(self, image, kind, item):
        day = date(int(item[11:15]), int(item[15:17]), int(item[17:19]))
        if kind == "clouds" and day in self.cloud:
            image.paste("rgb(191,191,191)", (0, 0, round(self.cloud[day] * image.width), image.height))  # class 9, thick cloud

    def scene_on(self, day):
        scene = self.scene(day.year, 1)
        scene["id"] = scene["id"].replace(f"{day.year}0801", f"{day:%Y%m%d}")
        scene["properties"]["datetime"] = f"{day}T10:00:00Z"
        return scene


class Weather:
    """EUMETView and GIBS: a grey picture for every moment, and a message for those in `missing`."""

    def __init__(self):
        self.asked, self.boxes, self.missing = [], [], set()

    def answer(self, route):
        query = {name: values[0] for name, values in parse_qs(urlsplit(route.request.url).query, keep_blank_values=True).items()}
        headers, size = {"Access-Control-Allow-Origin": "*"}, (int(query["width"]), int(query["height"]))
        self.boxes.append(query["bbox"])
        picture = io.BytesIO()
        if "coastline" in query["layers"]:
            Image.new("RGBA", size, (255, 255, 255, 0)).save(picture, "PNG")
            return route.fulfill(content_type="image/png", body=picture.getvalue(), headers=headers)
        then = datetime.fromisoformat(query["time"])
        self.asked.append((query["layers"], then))
        if len({moment for _, moment in self.asked}) in self.missing:
            return route.fulfill(content_type="application/vnd.ogc.se_xml", body="<ServiceExceptionReport/>", headers=headers)
        shade = 40 + then.hour * 8 + then.minute // 10
        Image.new("RGB", size, (shade, shade, shade)).save(picture, "JPEG")
        route.fulfill(content_type="image/jpeg", body=picture.getvalue(), headers=headers)


@pytest.fixture
def views(website, page):  # noqa: F811
    """The website with its other views, and the weather service. A test puts its own passes behind the days."""
    browser_tab, origin, _ = website
    ready = {**page.make()["place"], "file": None, "title": "Ready Place"}
    weather, settings = Weather(), {"places": [ready], "search": "worker.js", "views": True}
    browser_tab.route("**/places.json", lambda route: route.fulfill(json=settings))
    browser_tab.context.route(re.compile(r"/(days|sky)\.js$"), lambda route: route.fulfill(path=SEARCH / route.request.url.split("/")[-1], content_type="text/javascript"))
    browser_tab.context.route("https://view.eumetsat.int/**", weather.answer)
    browser_tab.context.route("https://gibs.earthdata.nasa.gov/wms/epsg3857/**", weather.answer)

    def passes(when, cloud=()):
        service = Passes(when, cloud)
        browser_tab.context.route("https://planetarycomputer.microsoft.com/**", service.answer)
        return service

    return browser_tab, origin, passes, weather


def pressed(browser_tab):
    return browser_tab.locator("#views [aria-pressed=true] strong").inner_text()


def test_a_date_shows_the_nearest_clear_days_before_and_after_it(views):
    browser_tab, origin, passes, _ = views
    when = [date(2024, 10, day) for day in (1, 11, 21, 26, 31)] + [date(2024, 11, day) for day in (5, 10, 15)]
    passes(when, {date(2024, 10, 31): 0.3, date(2024, 11, 5): 0.9})
    browser_tab.goto(f"{origin}/{PLACE}&place=Somewhere")
    browser_tab.get_by_role("button", name="Any day").click(timeout=15000)
    expect(browser_tab.locator("#getting-text")).to_contain_text("Try a day from a drier season.")  # nothing lately, but the date is still there to pick
    browser_tab.get_by_label("What did it look like around a day?").fill("2024-10-30")
    browser_tab.get_by_role("button", name="Show", exact=True).click()
    expect(browser_tab.locator("#view-note")).to_contain_text("26 Oct 2024 and 10 Nov 2024 are the nearest clear days before and after 30 Oct 2024.")
    assert pressed(browser_tab) == "Any day"
    assert (browser_tab.locator("#year").inner_text(), browser_tab.locator("#year-later").inner_text()) == ("26 Oct 2024", "10 Nov 2024")
    assert "view=days:2024-10-30" in browser_tab.url and browser_tab.url.endswith("place=Somewhere")
    expect(browser_tab.locator("#credit")).to_have_text("Contains modified Copernicus Sentinel data 2024")
    # The first look after a flood counts, even through some clouds. It says so, and a picture that is all cloud stays out.
    browser_tab.get_by_role("button", name="Day by day").click()
    assert browser_tab.locator("#ticks span").all_inner_texts() == ["11 Oct", "21 Oct", "26 Oct", "31 Oct", "10 Nov", "15 Nov"]
    browser_tab.locator("#when").fill("3")
    expect(browser_tab.locator("#season")).to_have_text(re.compile(r"10:00 UTC, 3\d% cloud"))
    expect(browser_tab.locator("#history")).to_be_hidden()
    expect(browser_tab.locator("#water")).to_be_hidden()

    browser_tab.get_by_role("button", name="Every year").first.click()
    expect(browser_tab.locator("#year")).to_have_text(re.compile(r"^20\d\d$"))
    assert "view=" not in browser_tab.url and browser_tab.url.endswith("place=Somewhere")


def test_a_link_to_a_day_opens_it(views):
    browser_tab, origin, passes, _ = views
    passes([date(2024, 10, 26), date(2024, 11, 10)])
    browser_tab.goto(f"{origin}/{PLACE}&view=days:2024-10-30&place=Somewhere")
    expect(browser_tab.locator("#year-later")).to_have_text("10 Nov 2024", timeout=20000)
    expect(browser_tab.get_by_label("What did it look like around a day?")).to_have_value("2024-10-30")


def test_typing_a_date_doesnt_zoom(views):
    browser_tab, origin, passes, _ = views
    passes([date(2024, 10, 26), date(2024, 11, 10)])
    browser_tab.goto(f"{origin}/{PLACE}&view=days:2024-10-30&place=Somewhere")
    field = browser_tab.get_by_label("What did it look like around a day?")
    expect(field).to_have_value("2024-10-30", timeout=20000)
    browser_tab.get_by_role("button", name="Day by day").click()
    browser_tab.get_by_role("button", name="Zoom in").click()
    size = browser_tab.locator("#scale-text").inner_text()
    for key in "0-+":  # also keys for the zoom, but not in a field
        field.press(key)
    assert browser_tab.locator("#scale-text").inner_text() == size
    browser_tab.locator("#viewer h2").click()
    browser_tab.keyboard.press("0")
    assert browser_tab.locator("#scale-text").inner_text() != size


def test_back_and_forward_change_between_the_views_of_two_places(views):
    browser_tab, origin, passes, _ = views
    passes([date(2024, 10, 26), date(2024, 11, 10)])
    browser_tab.goto(f"{origin}/{PLACE}&view=days:2024-10-30&place=Somewhere")
    days = re.compile(r"^(26 Oct|10 Nov) 2024$")
    expect(browser_tab.locator("#year")).to_have_text(days, timeout=20000)
    browser_tab.evaluate("address => { location.hash = address; }", PLACE.replace("52.38", "52.48") + "&place=Elsewhere")
    expect(browser_tab.locator("#title")).to_have_text("Elsewhere", timeout=20000)
    expect(browser_tab.locator("#year")).to_have_text(re.compile(r"^20\d\d$"))
    browser_tab.go_back()
    expect(browser_tab.locator("#title")).to_have_text("Somewhere")
    expect(browser_tab.locator("#year")).to_have_text(days)
    browser_tab.go_forward()
    expect(browser_tab.locator("#title")).to_have_text("Elsewhere")
    expect(browser_tab.locator("#year")).to_have_text(re.compile(r"^20\d\d$"))


def test_ones_own_location_stays_out_of_the_address_in_every_view(views):
    browser_tab, origin, passes, _ = views
    passes([date(2024, 10, 26), date(2024, 11, 10)])
    browser_tab.context.grant_permissions(["geolocation"])
    browser_tab.context.set_geolocation({"latitude": 52.38, "longitude": 13.73})
    browser_tab.set_viewport_size({"width": 1280, "height": 900})
    browser_tab.goto(f"{origin}/")
    browser_tab.locator("details:has(#size) summary").click()
    browser_tab.locator("#size").select_option("25km")
    browser_tab.locator("#here").click()
    browser_tab.wait_for_url("**/#search-my-location", timeout=30000)  # which says nothing about where that is
    browser_tab.get_by_role("button", name="Any day").click()
    browser_tab.get_by_label("What did it look like around a day?").fill("2024-10-30")
    browser_tab.get_by_role("button", name="Show", exact=True).click()
    expect(browser_tab.locator("#year-later")).to_have_text("10 Nov 2024", timeout=15000)
    assert browser_tab.url == f"{origin}/#search-my-location"
    browser_tab.get_by_role("button", name="Every year").first.click()
    expect(browser_tab.locator("#year")).to_have_text(re.compile(r"^20\d\d$"))
    assert browser_tab.url == f"{origin}/#search-my-location"
    for _ in range(3):
        browser_tab.get_by_role("button", name="Zoom in").click()
    browser_tab.get_by_role("button", name="See this part sharper").click()
    expect(browser_tab.get_by_role("button", name="Zoom out")).to_be_disabled(timeout=20000)
    assert browser_tab.url == f"{origin}/#search-my-location"


def test_the_newest_days_look_back_until_enough_are_clear(views):
    browser_tab, origin, passes, _ = views
    today = datetime.now(timezone.utc).date()
    when = [today - timedelta(days=days) for days in range(3, 120, 5)]
    service = passes(when, {when[0]: 1, when[2]: 0.5})
    browser_tab.goto(f"{origin}/{PLACE}&view=days&place=Somewhere")
    expect(browser_tab.locator("#view-note")).to_contain_text(re.compile(r"The newest clear picture is from .+, 8 days ago\."), timeout=20000)
    clear = [day for day in when if day not in service.cloud][:6]
    assert browser_tab.locator("#ticks span").all_inner_texts() == [f"{day.day} {day:%b}" for day in reversed(clear)]
    assert min(service.months) >= (clear[-1].replace(day=1) - timedelta(days=1)).replace(day=1)  # and no further


def test_days_that_are_all_cloud_say_so(views):
    browser_tab, origin, passes, _ = views
    when = [date(2024, 10, 26), date(2024, 11, 10)]
    passes(when, dict.fromkeys(when, 1))
    browser_tab.goto(f"{origin}/{PLACE}&view=days:2024-10-30&place=Somewhere")
    expect(browser_tab.locator("#getting-text")).to_have_text("There is no clear picture within 3 months of 30 Oct 2024. Try another day, or the years.", timeout=20000)
    expect(browser_tab.locator("#year")).to_have_text(re.compile(r"^20\d\d$"))  # the years are still there


@pytest.mark.parametrize(("at", "layers", "frames", "credit"), [
    ("52.38,13.73", {"mtg_fd:rgb_geocolour"}, 25, "Contains modified EUMETSAT Meteosat data"),
    ("28.61,77.21", {"msg_iodc:rgb_naturalenhncd", "msg_iodc:ir108"}, 25, "Contains modified EUMETSAT Meteosat data"),
    ("40.71,-74.01", {"GOES-East_ABI_GeoColor"}, 49, "Contains modified NOAA GOES-East data, NASA GIBS"),
    ("35.68,139.76", {"Himawari_AHI_Band3_Red_Visible_1km", "Himawari_AHI_Band13_Clean_Infrared"}, 49, "Contains modified JMA Himawari data, NASA GIBS"),
])
def test_the_last_24_hours_come_from_the_satellite_over_the_place(views, at, layers, frames, credit):
    browser_tab, origin, passes, weather = views
    service = passes([])
    service.scene = lambda year, day: {**Service.scene(year, day), "geometry": {"type": "Polygon", "coordinates": [[[-180, -80], [180, -80], [180, 80], [-180, 80], [-180, -80]]]}}
    browser_tab.goto(f"{origin}/{PLACE.replace('52.38,13.73', at)}&view=sky&place=Somewhere")
    expect(browser_tab.locator("#view-note")).to_contain_text("The ring is Somewhere. The latest picture is from", timeout=40000)
    assert {layer for layer, _ in weather.asked} == layers
    moments = sorted({then for _, then in weather.asked})
    assert len(moments) == frames and moments[-1] - moments[0] == timedelta(hours=24)
    # EUMETSAT's are free from an hour on. No service hears where exactly the place is, only the region.
    assert moments[-1] <= datetime.now(timezone.utc) - timedelta(hours=1)
    lat, lon = map(float, at.split(","))
    west, _, east, _ = map(float, weather.boxes[0].split(","))
    assert (west + east) / 2 / 20037508.34 * 180 == pytest.approx(round(2 * lon) / 2, abs=0.001)
    assert len(set(weather.boxes)) == 1
    expect(browser_tab.locator("#credit")).to_contain_text(credit)
    expect(browser_tab.get_by_role("button", name="Before and after")).to_be_hidden()
    assert pressed(browser_tab) == "Last 24 hours"


def test_an_hour_that_is_missing_is_left_out_and_said(views):
    browser_tab, origin, passes, weather = views
    passes([])
    weather.missing = {5}
    browser_tab.goto(f"{origin}/{PLACE}&view=sky&place=Somewhere")
    expect(browser_tab.locator("#view-note")).to_contain_text("The service lacks 1 of the 25 pictures.", timeout=30000)
    assert browser_tab.locator("#when").get_attribute("max") == "23"


def test_near_a_pole_the_last_24_hours_explain_themselves(views):
    browser_tab, origin, passes, weather = views
    service = passes([])
    service.scene = lambda year, day: {**Service.scene(year, day), "geometry": {"type": "Polygon", "coordinates": [[[-180, -80], [180, -80], [180, 80], [-180, 80], [-180, -80]]]}}
    browser_tab.goto(f"{origin}/{PLACE.replace('52.38,13.73', '69.65,18.96')}&view=sky&place=Somewhere")
    expect(browser_tab.locator("#getting-text")).to_contain_text("can't see a place this close to a pole", timeout=20000)
    assert not weather.asked


def test_two_fingers_go_closer_and_one_still_scrolls_the_page(chromium, tab, page):  # noqa: F811
    _, origin = tab
    context = chromium.new_context(viewport={"width": 390, "height": 600}, has_touch=True, is_mobile=True, reduced_motion="reduce")
    phone = context.new_page()
    ready = {**page.make()["place"], "file": None, "title": "Ready Place"}
    phone.route("**/places.json", lambda route: route.fulfill(json={"places": [ready]}))
    phone.goto(origin)
    phone.locator("#cards").get_by_text("Ready Place").click()
    expect(phone.locator("#loading")).to_be_hidden()
    phone.locator("#stage-box").scroll_into_view_if_needed()
    stage, hand = phone.locator("#stage-box").bounding_box(), context.new_cdp_session(phone)
    x, y = stage["x"] + stage["width"] / 2, stage["y"] + stage["height"] / 2

    def touch(*steps):
        for i, points in enumerate([*steps, []]):
            kind = "touchStart" if i == 0 else "touchMove" if points else "touchEnd"
            hand.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": a, "y": b, "id": n} for n, (a, b) in enumerate(points)]})
            phone.wait_for_timeout(20)

    larger = "Number((/scale\\((.+)\\)/.exec(document.querySelector('#pictures').style.transform) || [0, 1])[1])"
    touch(*[[(x - apart, y), (x + apart, y)] for apart in range(30, 75, 5)])
    assert phone.evaluate(larger) > 1.3 and phone.evaluate("visualViewport.scale") == 1
    touch(*[[(x - apart, y), (x + apart, y)] for apart in range(90, 20, -5)])
    assert phone.evaluate(larger) == 1
    before = phone.evaluate("scrollY")
    touch(*[[(x, y - far)] for far in range(0, 160, 20)])
    phone.wait_for_function("before => scrollY !== before", arg=before)
    context.close()


def test_going_closer_keeps_the_year_and_the_line_between_two(views):
    browser_tab, origin, passes, _ = views
    service = passes([])
    browser_tab.set_viewport_size({"width": 1280, "height": 900})
    browser_tab.goto(f"{origin}/{PLACE.replace('size=1', 'size=14')}&place=Somewhere")
    play = browser_tab.locator("#play")
    expect(browser_tab.get_by_role("heading", name="Somewhere", exact=True)).to_be_visible(timeout=20000)
    expect(play).to_have_attribute("aria-label", "Play")
    closer, further, sharper = (browser_tab.get_by_role("button", name=name) for name in ("Zoom in", "Zoom out", "See this part sharper"))
    expect(further).to_be_disabled()
    expect(sharper).to_be_hidden()
    bar = browser_tab.locator("#scale-text").inner_text()
    closer.click()
    closer.click()
    expect(further).to_be_enabled()
    assert browser_tab.locator("#scale-text").inner_text() != bar
    stage = browser_tab.locator("#stage-box").bounding_box()
    middle = stage["x"] + stage["width"] / 2, stage["y"] + stage["height"] / 2
    browser_tab.mouse.move(*middle)
    before = browser_tab.locator("#pictures").get_attribute("style")
    browser_tab.mouse.down()
    browser_tab.mouse.move(middle[0] - 90, middle[1] - 50, steps=4)
    browser_tab.mouse.up()
    assert browser_tab.locator("#pictures").get_attribute("style") != before
    expect(play).to_have_attribute("aria-label", "Play")  # moving it is no press

    # The line stays where it is on the screen: what is left of it is the earlier year, however close.
    browser_tab.get_by_role("button", name="Before and after").click()
    closer.click()
    line = browser_tab.locator("#cut").evaluate("c => c.getBoundingClientRect().left + c.offsetWidth / 2")
    edge = browser_tab.locator("#before").evaluate("""picture => {
      const box = picture.getBoundingClientRect(), [, right] = /inset\\(0(?:px)? ([\\d.]+)%/.exec(picture.style.clipPath);
      return box.right - (box.width * right) / 100;
    }""")
    assert edge == pytest.approx(line, abs=1.5)

    service.asked.clear()
    sharper.click()
    browser_tab.wait_for_url(re.compile(r"#at=52\.3\d+,13\.7\d+&size=[2-9]"), timeout=20000)
    expect(browser_tab.get_by_role("heading", name="Somewhere", exact=True)).to_be_visible()
    assert {year for kind, year in service.asked if kind == "picture"} == {2022, 2023, 2024, 2025}
    expect(further).to_be_disabled()
