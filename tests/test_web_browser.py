"""Exercise the shared page in Chromium using only invented pictures."""

import json
from urllib.parse import parse_qs, urlsplit

import pytest

from web_fixture import AREA

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect
pytestmark = pytest.mark.browser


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
    browser_tab.wait_for_function("() => document.querySelector('#pictures img')?.naturalWidth > 0")
    year.press("End")
    expect(year).to_have_attribute("aria-valuetext", "2026")

    compare = browser_tab.get_by_role("button", name="Before and after")
    compare.click()
    expect(compare).to_have_attribute("aria-pressed", "true")
    expect(browser_tab.get_by_label("Before", exact=True)).to_have_value("0")
    expect(browser_tab.get_by_label("After", exact=True)).to_have_value("1")
    browser_tab.wait_for_function(
        "() => ['#before', '#after'].every(id => document.querySelector(id).naturalWidth > 0)"
    )
    divider = browser_tab.get_by_role("slider", name="How much of the earlier picture shows")
    divider.press("Home")
    expect(divider).to_have_attribute("aria-valuenow", "0")


def test_theme_survives_reload(tab):
    browser_tab, origin = tab
    browser_tab.goto(origin)
    root = browser_tab.locator("html")
    for button, theme in [("Switch to black", "dark"), ("Switch to white", "light")]:
        browser_tab.get_by_role("button", name=button).click()
        expect(root).to_have_attribute("data-theme", theme)
        browser_tab.reload()
        expect(root).to_have_attribute("data-theme", theme)


def test_recent_uses_the_latest_timelapse_for_the_same_place(tab, page):
    browser_tab, origin = tab
    example = page.make()["place"]
    result = {**example, "file": None}
    # Recent is a website feature. The same packaged page gets a local worker
    # standing in for the satellite catalogue, using the server's fake images.
    browser_tab.add_init_script("""
        const getContext = HTMLCanvasElement.prototype.getContext;
        HTMLCanvasElement.prototype.getContext = function (type, ...args) {
            return type === "webgl2" ? {} : getContext.call(this, type, ...args);
        };
    """)
    browser_tab.route("**/places.json", lambda route: route.fulfill(
        json={"places": [result], "search": "fake-search.js", "globe": "fake-globe.js"}
    ))
    browser_tab.route("**/fake-globe.js", lambda route: route.fulfill(
        content_type="text/javascript",
        body="export const makeGlobe = () => ({ show() {}, hide() {}, look() {}, fly: async () => true });",
    ))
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
