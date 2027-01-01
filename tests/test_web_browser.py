"""Exercise the shared page in Chromium using only invented pictures."""

import io
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image

from web_fixture import AREA

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect
pytestmark = pytest.mark.browser
SEARCH = Path(__file__).parents[1] / "site" / "search"


@pytest.fixture(scope="module")
def chromium():
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch()
        try:
            yield browser
        finally:
            browser.close()


@pytest.fixture
def tab(chromium, page):
    origin = f"http://127.0.0.1:{page.server.server_port}"
    context = chromium.new_context(reduced_motion="reduce", service_workers="block")
    try:
        browser_tab = context.new_page()
        unexpected = []

        def offline(route):
            if route.request.url.startswith(origin + "/"):
                route.continue_()
            else:
                unexpected.append(route.request.url)
                route.abort()

        context.route("**/*", offline)
        yield browser_tab, origin
        assert not unexpected, unexpected
    finally:
        context.close()


def submit(browser_tab, *, button="Make timelapse", months="auto"):
    browser_tab.get_by_label("Place", exact=True).fill(AREA.label)
    options = browser_tab.get_by_text("More options", exact=True)
    if not browser_tab.get_by_label("First year").is_visible():
        options.click()
    browser_tab.get_by_label("First year").select_option("2024")
    browser_tab.get_by_label("Last year").select_option("2026")
    browser_tab.get_by_label("Months to use").select_option(months)
    browser_tab.get_by_role("button", name=button, exact=True).click()


def test_make_a_timelapse_and_compare_its_years(tab):
    browser_tab, origin = tab
    browser_tab.goto(origin)
    submit(browser_tab)
    expect(browser_tab.get_by_role("heading", name=AREA.label, exact=True)).to_be_visible()
    year = browser_tab.get_by_role("slider", name="Year", exact=True)
    expect(year).to_have_attribute("aria-valuetext", "2024")
    expect(browser_tab.locator("#save-picture")).to_be_hidden()  # the local app has its own Download link
    expect(browser_tab.locator("#water")).to_be_hidden()  # no satellite worker here
    expect(browser_tab.locator("#thanks")).to_be_hidden()  # only the website asks for a star
    browser_tab.wait_for_function("() => document.querySelector('#pictures img')?.naturalWidth > 0")
    year.press("End")
    expect(year).to_have_attribute("aria-valuetext", "2026")

    compare = browser_tab.get_by_role("button", name="Before and after")
    compare.click()
    expect(compare).to_have_attribute("aria-pressed", "true")
    before = browser_tab.get_by_label("Before", exact=True)
    after = browser_tab.get_by_label("After", exact=True)
    expect(before).to_have_value("0")
    expect(after).to_have_value("1")
    browser_tab.wait_for_function(
        "() => ['#before', '#after'].every(id => document.querySelector(id).naturalWidth > 0)"
    )
    divider = browser_tab.get_by_role("slider")
    expect(divider).to_have_accessible_name("How much of the 2024 picture shows")
    before.select_option(label="2026")
    after.select_option(label="2024")
    expect(divider).to_have_accessible_name("How much of the 2026 picture shows")
    divider.press("Home")
    expect(divider).to_have_attribute("aria-valuenow", "0")


def test_save_the_year_on_screen_without_a_video_encoder(tab, page):
    browser_tab, origin = tab
    browser_tab.set_viewport_size({"width": 360, "height": 740})
    browser_tab.add_init_script("delete window.VideoEncoder")
    place = {**page.make()["place"], "file": None}
    # Only the second picture is lime, so a correct filename alone won't pass.
    place["years"][-1]["picture"] = (
        'data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg" width="80" height="60">'
        '<rect width="80" height="60" fill="lime"/></svg>'
    )
    video = Path(__file__).parents[1] / "site" / "video" / "video.js"
    browser_tab.route("**/places.json", lambda route: route.fulfill(json={"places": [place], "video": "./video.js"}))
    browser_tab.route("**/video.js", lambda route: route.fulfill(path=video, content_type="text/javascript"))
    browser_tab.goto(origin)
    browser_tab.get_by_role("slider", name="Year", exact=True).press("End")
    save = browser_tab.get_by_role("button", name="Save 2026 as PNG", exact=True)
    expect(save).to_be_visible()
    with browser_tab.expect_download() as saving:
        save.click()
    picture = saving.value
    assert picture.suggested_filename.startswith("test-place_2026_")
    with Image.open(picture.path()) as image:
        assert image.format == "PNG"
        rgb = image.convert("RGB")
        x = image.width // 2
        assert rgb.getpixel((x, image.height // 2)) == (0, 255, 0)
        for y in (0, image.height - 1):  # a bar above and below the picture
            assert rgb.getpixel((x, y)) != (0, 255, 0)
    browser_tab.get_by_role("button", name="Before and after").click()
    expect(browser_tab.locator("#save-picture")).to_be_hidden()


def test_year_by_year_says_which_year_is_on_screen(tab, page):
    browser_tab, origin = tab
    place = page.make()["place"]
    place = {**place, "file": None, "history": [{"year": y["year"], "text": "Something changed."} for y in place["years"]]}
    browser_tab.route("**/places.json", lambda route: route.fulfill(json={"places": [place]}))
    browser_tab.goto(origin)
    lines = browser_tab.locator("#history-years")
    first, last = (lines.get_by_role("button", name=str(place["years"][i]["year"]), exact=True) for i in (0, -1))
    last.press("Enter")
    expect(last).to_have_attribute("aria-pressed", "true")
    expect(first).to_have_attribute("aria-pressed", "false")
    browser_tab.get_by_role("slider", name="Year", exact=True).press("Home")
    expect(first).to_have_attribute("aria-pressed", "true")
    expect(last).to_have_attribute("aria-pressed", "false")

    # Two years are on screen, so neither is the one that is shown.
    pressed = lines.locator("[aria-pressed=true]")
    browser_tab.get_by_role("button", name="Before and after").click()
    expect(pressed).to_have_count(0)
    browser_tab.get_by_label("Before", exact=True).select_option(index=1)
    browser_tab.get_by_label("After", exact=True).select_option(index=0)
    expect(pressed).to_have_count(0)
    browser_tab.get_by_role("button", name="Every year").click()
    expect(pressed).to_have_text([str(place["years"][0]["year"])])
    browser_tab.get_by_role("button", name="Before and after").click()
    last.press("Enter")
    expect(pressed).to_have_text([str(place["years"][-1]["year"])])


def test_theme_survives_reload(tab):
    browser_tab, origin = tab
    browser_tab.goto(origin)
    root = browser_tab.locator("html")
    for button, theme in [("Switch to black", "dark"), ("Switch to white", "light")]:
        browser_tab.get_by_role("button", name=button).click()
        expect(root).to_have_attribute("data-theme", theme)
        browser_tab.reload()
        expect(root).to_have_attribute("data-theme", theme)


def website_with_globe(browser_tab, places, search):
    """Keep the website's navigation even where Chromium can't draw a globe."""
    browser_tab.add_init_script("""
        const getContext = HTMLCanvasElement.prototype.getContext;
        HTMLCanvasElement.prototype.getContext = function (type, ...args) {
            return type === "webgl2" ? {} : getContext.call(this, type, ...args);
        };
    """)
    browser_tab.route("**/places.json", lambda route: route.fulfill(
        json={"places": places, "search": search, "globe": "./fake-globe.js"}
    ))
    browser_tab.route("**/fake-globe.js", lambda route: route.fulfill(
        content_type="text/javascript",
        body="export const makeGlobe = () => ({ show() {}, hide() {}, look() {}, sharpen() {}, fly: async () => true });",
    ))


def test_recent_uses_the_latest_timelapse_for_the_same_place(tab, page):
    browser_tab, origin = tab
    example = page.make()["place"]
    result = {**example, "file": None}
    # Recent is a website feature. The same packaged page gets a local worker
    # standing in for the satellite catalogue, using the server's fake images.
    website_with_globe(browser_tab, [result], "fake-search.js")
    browser_tab.context.route("**/fake-search.js", lambda route: route.fulfill(
        content_type="text/javascript",
        body=f"""
          self.onmessage = ({{data: order}}) => {{
            self.postMessage({{found: {{}}}});
            self.postMessage({{made: {{
              ...{json.dumps(result)},
              used: {{...order, place: "52.38,13.73", size: "6km"}}
            }}}});
          }};
        """,
    ))
    for months in ("1-3", "4-6"):
        browser_tab.goto(origin)
        submit(browser_tab, button="Search", months=months)
        expect(browser_tab).to_have_url(f"{origin}/#at=52.38,13.73&size=6&months={months}&from=2024&to=2026&place=Test+Place")
        expect(browser_tab.locator("#water")).to_be_hidden()  # a cached worker without canMeasure
        browser_tab.wait_for_function(
            """async months => {
                const kept = await caches.open('timelapses-1');
                return (await kept.keys()).some(request =>
                    new URL(request.url).searchParams.get('months') === months
                );
            }""",
            arg=months,
        )

    browser_tab.goto(origin)
    recent = browser_tab.locator("#recent").get_by_role("link", name=AREA.label)
    expect(recent).to_have_count(1)
    assert parse_qs(urlsplit(recent.get_attribute("href")).fragment)["months"] == ["4-6"]


def test_a_search_that_cant_start_says_if_its_the_internet_or_the_browser(tab, page):
    browser_tab, origin = tab
    ready = {**page.make()["place"], "file": None}
    made = {**ready, "id": "made", "title": "Made Here"}
    script = ""  # what the website sends as its search; None: it can't be reached

    def send(route):
        route.abort() if script is None else route.fulfill(content_type="text/javascript", body=script)

    browser_tab.route("**/places.json", lambda route: route.fulfill(json={"places": [ready], "search": "fake-search.js"}))
    browser_tab.context.route("**/fake-search.js", send)
    browser_tab.goto(origin)
    said = browser_tab.locator("#problem")
    for script, words in [
        (None, "Couldn't load the search. Check the internet connection, then try again."),
        ("notInThisBrowser();", "This browser can't make timelapses. Try a newer one."),
        ("let unreadable = ;", "This browser can't make timelapses. Try a newer one."),
        (None, "Couldn't load the search. Check the internet connection, then try again."),
    ]:
        submit(browser_tab, button="Search")
        expect(said).to_have_text(words)
    script = f"self.onmessage = () => {{ self.postMessage({{found: {{}}}}); self.postMessage({{made: {json.dumps(made)}}}); }};"
    submit(browser_tab, button="Search")  # the internet is back
    expect(browser_tab.get_by_role("heading", name="Made Here", exact=True)).to_be_visible()
    expect(said).to_be_hidden()

    script = None  # a shared link has no form to try again with
    browser_tab.goto("about:blank")
    browser_tab.goto(f"{origin}/#at=52.38,13.73&size=6&months=7-9&from=2024&place=Test+Place")
    expect(said).to_have_text("Couldn't load the search. Check the internet connection, then reload the page.")


def test_photos_from_a_plane_of_the_part_that_the_frame_is_on(tab, page):
    """The real site/search/photos.js, with a map service that has only made-up photos."""
    browser_tab, origin = tab
    made = {**page.make()["place"], "file": None, "searched": True, "title": "Strandeiland & more", "center": [52.356, 5.023], "size_km": [6, 6], "wikipedia": None}
    asked = []

    def map_service(route):
        layer, width = (parse_qs(urlsplit(route.request.url).query)[name][0] for name in ("layers", "width"))
        asked.append(layer)
        year = int(layer[:4])
        if year == 2020 or year > 2023:  # no such year: the service says so in a text, and calls it a success
            if width != "40":
                return route.fulfill(status=200, content_type="text/xml", body="<ServiceExceptionReport/>", headers={"Access-Control-Allow-Origin": "*"})
        photo = io.BytesIO()
        Image.new("RGB", (int(width),) * 2, (0, 10 * (year - 2015), 90)).save(photo, "JPEG")
        route.fulfill(status=200, content_type="image/jpeg", body=photo.getvalue(), headers={"Access-Control-Allow-Origin": "*"})

    browser_tab.context.route("https://service.pdok.nl/**", map_service)
    browser_tab.route("**/places.json", lambda route: route.fulfill(json={"places": [], "search": "fake-search.js"}))
    browser_tab.context.route("**/photos.js", lambda route: route.fulfill(path=SEARCH / "photos.js", content_type="text/javascript"))
    browser_tab.context.route("**/fake-search.js", lambda route: route.fulfill(content_type="text/javascript", body=f"""
      self.onmessage = ({{data: order}}) => {{
        self.postMessage({{found: {{}}}});
        self.postMessage({{made: {{...{json.dumps(made)}, used: {{place: "52.356, 5.023", size: "6km", months: "7-9"}}}}}});
      }};
    """))
    link = f"{origin}/#at=52.356,5.023&size=6&months=7-9&from=2024&place=Strandeiland+%26+more"
    browser_tab.goto(link)
    closer, spot, year = browser_tab.locator("#closer"), browser_tab.locator("#spot"), browser_tab.get_by_role("slider", name="Year", exact=True)
    expect(closer).to_have_text("Up close")
    expect(spot).to_be_visible()
    assert asked == ["2024_ortho25"], "before anybody asks for photos, one small picture tells whether there are any"

    # Moving the frame isn't pressing it.
    middle = spot.bounding_box()
    x, y = middle["x"] + middle["width"] / 2, middle["y"] + middle["height"] / 2
    browser_tab.mouse.move(x, y)
    browser_tab.mouse.down()
    browser_tab.mouse.move(x - 60, y + 40, steps=4)
    browser_tab.mouse.up()
    assert abs(spot.bounding_box()["x"] - middle["x"] + 60) < 2
    expect(closer).to_have_text("Up close")
    spot.press("ArrowRight")
    assert len(asked) == 1

    spot.click()
    expect(closer).to_have_text("Zoom out")
    expect(browser_tab.locator("#ticks")).to_have_text("2016201720182019202120222023")
    expect(browser_tab.locator("#credit")).to_have_text("Photos: Beeldmateriaal.nl 2016–2023, CC BY 4.0")
    assert "didn't arrive" not in browser_tab.locator("#about").inner_text()
    assert "2021_orthoHR" in asked and "2021_ortho25" not in asked
    address = parse_qs(urlsplit(browser_tab.url).fragment)
    assert address["place"] == ["Strandeiland & more"]
    left, top = map(float, address["close"][0].split(","))
    assert 0 < left < 0.5 < top < 1

    # Whoever opens the link gets the same part: here from the browser's memory, there from the map service.
    before = len(asked)
    browser_tab.reload()
    expect(closer).to_have_text("Zoom out")
    assert len(asked) == before
    browser_tab.evaluate("() => caches.delete('timelapses-1')")
    browser_tab.reload()
    expect(closer).to_have_text("Zoom out")
    assert len(asked) > before and parse_qs(urlsplit(browser_tab.url).fragment) == address
    year.press("Home")
    expect(year).to_have_attribute("aria-valuetext", "2016")
    closer.click()
    expect(closer).to_have_text("Up close")
    assert browser_tab.url == link


def test_no_photos_are_asked_for_where_no_country_gives_them(tab, page):
    """The tab's own check fails this test if anything but this computer is asked."""
    browser_tab, origin = tab
    browser_tab.goto(origin)
    browser_tab.context.route("**/photos.js", lambda route: route.fulfill(path=SEARCH / "photos.js", content_type="text/javascript"))
    said = browser_tab.evaluate("""(places) => Promise.all(places.map((center) => new Promise((done) => {
      const worker = new Worker("photos.js");
      worker.onmessage = ({ data }) => done(data);
      worker.postMessage({ center, across: 6000 });
      setTimeout(done, 1500, null);
    })))""", [[18.99, 73.07], [52.38, 13.73], [-33.86, 151.2], [61.2, -149.9]])
    assert said == [None] * 4
