"""The page in the chat, in Chromium: a small chat app around it, the real server behind it."""

import re

import pytest
from anyio.from_thread import start_blocking_portal
from mcp import Client

import earthlapse.chat as chat
import earthlapse.mcp_server as mcp_server
import earthlapse.pipeline as pipeline
from test_chat import REQUEST, SHOWS_PAGES, world  # noqa: F401 - world is a fixture
from test_mcp import downloads  # noqa: F401 - a fixture too

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect
pytestmark = pytest.mark.browser

# A chat app in short: a frame for every answer, as closed as the MCP Apps specification wants it when a
# page names no other sites, and a messenger between the page and the server.
POLICY = (
    "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; media-src 'self' data:; connect-src 'none'"
)
APP = """<!doctype html><body><script>
const frames = [];
const tell = (at, message) => frames[at].contentWindow.postMessage({ jsonrpc: "2.0", ...message }, "*");
function place(html, width, context) {
  const frame = document.createElement("iframe");
  frame.setAttribute("sandbox", "allow-scripts");
  Object.assign(frame, { srcdoc: html, width, height: 120, context });
  frames.push(frame);
  document.body.append(frame);
}
addEventListener("message", async ({ source, data: { id, method, params } }) => {
  const at = frames.findIndex((frame) => frame.contentWindow === source);
  const answer = (result) => tell(at, { id, result });
  if (method === "ui/initialize") answer({ protocolVersion: params.protocolVersion, hostInfo: { name: "test", version: "1" }, hostCapabilities: { serverTools: {} }, hostContext: frames[at].context });
  if (method === "ui/notifications/initialized") frames[at].ready = true;
  if (method === "ui/notifications/size-changed") frames[at].height = params.height;
  if (method === "ui/request-display-mode") answer({ mode: params.mode });
  if (method === "tools/call") answer(await callTool(params.name, params.arguments));
});
</script>"""


@pytest.fixture(scope="module")
def chromium():
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch()
        try:
            yield browser
        finally:
            browser.close()


class ChatApp:
    def __init__(self, tab, portal, client):
        self.tab, self.portal, self.client = tab, portal, client
        self.asked = []  # what the pages have asked the server for
        tab.expose_function("callTool", self.call)
        tab.set_content(APP)
        html = portal.call(client.read_resource, chat.PAGE).contents[0].text
        assert "await wait(2000)" in html
        html = html.replace("await wait(2000)", "await wait(100)")  # asks more often than in real life: no test waits long
        self.html = html.replace("<head>", f'<head><meta http-equiv="Content-Security-Policy" content="{POLICY}">')

    def call(self, name, arguments):
        self.asked.append((name, arguments))
        return wire(self.portal.call(self.client.call_tool, name, arguments))

    def agent(self, request):
        """The agent's own call. It goes on in the background, as the page has to ask in the meantime."""
        return self.portal.start_task_soon(self.client.call_tool, "timelapse", request)

    def page(self, request, width=700, **context):
        """Show a page for an answer that isn't there yet."""
        at = self.tab.evaluate("frames.length")
        self.tab.evaluate("([html, width, context]) => place(html, width, context)", [self.html, width, context])
        self.tab.wait_for_function("(at) => frames[at].ready", arg=at)
        self.tell(at, "ui/notifications/tool-input", {"arguments": request})
        return at, self.tab.frame_locator("iframe").nth(at)

    def tell(self, at, method, params):
        self.tab.evaluate("([at, method, params]) => tell(at, { method, params })", [at, method, params])

    def answer(self, at, result):
        self.tell(at, "ui/notifications/tool-result", wire(result))


def wire(result):
    return result.model_dump(mode="json", by_alias=True, exclude_none=True)


@pytest.fixture
def app(chromium, world):  # noqa: F811
    context = chromium.new_context(reduced_motion="reduce")
    troubles = []
    context.on("console", lambda message: troubles.append(message.text) if message.type == "error" else None)
    context.on("weberror", lambda error: troubles.append(str(error.error)))
    context.on("request", lambda request: None if request.url.startswith("data:") else troubles.append(request.url))
    with start_blocking_portal() as portal:
        with portal.wrap_async_context_manager(Client(mcp_server.server, extensions=SHOWS_PAGES)) as client:
            yield ChatApp(context.new_page(), portal, client)
            world.set()
    context.close()
    assert not troubles, troubles


def test_the_page_shows_the_work_and_then_every_year(app, world, monkeypatch):  # noqa: F811
    monkeypatch.setenv("EARTHLAPSE_MCP_WAIT", "0.2")
    world.clear()
    first_at, first = app.page(REQUEST)
    app.answer(first_at, app.agent(REQUEST).result(timeout=10))
    expect(first.get_by_role("heading")).to_have_text("Test Place")
    expect(first.get_by_role("status")).to_have_text("Downloading pictures")
    expect(first.get_by_role("progressbar")).to_have_attribute("aria-valuenow", re.compile(r"^\d+$"))

    monkeypatch.setenv("EARTHLAPSE_MCP_WAIT", "10")
    second_at, second = app.page(REQUEST)
    answer = app.agent(REQUEST)
    expect(second.get_by_role("progressbar")).to_be_visible()
    expect(first.get_by_role("status")).to_have_text("See the answer below.")
    world.set()
    expect(second.get_by_role("status")).to_have_text(re.compile(r"^2024 to 2026, Jul–Sep each year, [\d.]+\s×\s[\d.]+\skm$"))
    asked = len(app.asked)
    app.answer(second_at, answer.result(timeout=10))  # the page has them already, and doesn't ask again

    expect(second.get_by_text("Contains modified Copernicus Sentinel data 2024–2026")).to_be_visible()
    expect(second.get_by_role("img")).to_have_attribute("alt", "Test Place from space in 2026")
    year = second.get_by_role("slider", name="Year")
    expect(year).to_have_attribute("aria-valuetext", "2026")
    year.press("Home")
    expect(year).to_have_attribute("aria-valuetext", "2024")
    expect(second.get_by_role("img")).to_have_attribute("alt", "Test Place from space in 2024")
    assert second.get_by_role("img").evaluate("(picture) => picture.naturalWidth") > 0
    second.get_by_role("button", name="Play").click()
    expect(year).to_have_attribute("aria-valuetext", "2025")
    second.get_by_role("button", name="Pause").click()
    assert len(app.asked) == asked


def test_before_and_after_by_mouse_and_by_keyboard(app):
    at, page = app.page(REQUEST)
    app.answer(at, app.agent(REQUEST).result(timeout=10))
    compare = page.get_by_role("button", name="Before and after")
    compare.click()
    expect(compare).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_label("Before", exact=True)).to_have_value("0")
    expect(page.get_by_label("After", exact=True)).to_have_value("2")
    divider = page.get_by_role("slider")
    expect(divider).to_have_accessible_name("How much of the 2024 picture shows")
    expect(divider).to_have_attribute("aria-valuenow", "50")
    divider.press("ArrowRight")
    expect(divider).to_have_attribute("aria-valuenow", "55")
    early = page.get_by_alt_text("Test Place from space in 2024")
    expect(early).to_have_css("clip-path", "inset(0px 45% 0px 0px)")
    box = early.bounding_box()
    app.tab.mouse.click(box["x"] + box["width"] / 4, box["y"] + box["height"] / 2)
    expect(divider).to_have_attribute("aria-valuenow", "25")
    page.get_by_label("Before", exact=True).select_option(label="2025")
    expect(divider).to_have_accessible_name("How much of the 2025 picture shows")
    compare.click()
    expect(page.get_by_role("slider", name="Year")).to_have_attribute("aria-valuetext", "2026")


def test_an_old_chat_gets_the_same_pictures_back_with_one_button(app, monkeypatch):
    before = app.agent({**REQUEST, "out": "mine.webp"}).result(timeout=10)
    chat._albums.clear()  # as after a restart
    monkeypatch.setattr(pipeline, "clearest_months", lambda *a, **k: (1, 3))

    at, page = app.page({**REQUEST, "out": "mine.webp"})
    app.answer(at, before)
    expect(page.get_by_role("status")).to_have_text("These pictures are no longer in memory.")
    page.get_by_role("button", name="Show the pictures").click()
    expect(page.get_by_role("status")).to_contain_text("2024 to 2026, Jul–Sep each year")
    (made,) = [arguments for name, arguments in app.asked if name == "timelapse"]
    assert "out" not in made and made["months"] == "7-9"


def test_a_year_without_a_picture_is_named(app, monkeypatch):
    drawn = pipeline.build_years

    def patchy(*args, **kwargs):
        frames = drawn(*args, **kwargs)
        frames[1].composite, frames[1].note = None, "every pass was too cloudy"
        frames[2].composite.filled = 0.118
        return frames

    monkeypatch.setattr(pipeline, "build_years", patchy)
    monkeypatch.setattr(pipeline.Plan, "unfinished", lambda self, year: year == 2026)
    at, page = app.page(REQUEST)
    app.answer(at, app.agent(REQUEST).result(timeout=10))
    expect(page.get_by_text("2025 is missing: every pass was too cloudy.")).to_have_text(
        "2025 is missing: every pass was too cloudy. 2026's months aren't over yet. "
        "Partly seen only through cloud: 2026 (12%)."
    )


def test_ten_years_fit_into_a_side_bar(app):
    """VS Code gives the page about 225 pixels until somebody makes the chat wider."""
    request = {"place": "Test Place", "from_year": 2017, "to_year": 2026}
    at, page = app.page(request, width=225, availableDisplayModes=["inline", "fullscreen"])
    app.answer(at, app.agent(request).result(timeout=10))
    compare, full = page.get_by_role("button", name="Before and after"), page.get_by_role("button", name="Full screen")
    expect(full).to_be_visible()
    assert page.locator("html").evaluate("(html) => html.scrollWidth <= html.clientWidth")
    assert full.bounding_box()["y"] == compare.bounding_box()["y"]  # one row
    compare.click()
    assert page.locator("html").evaluate("(html) => html.scrollWidth <= html.clientWidth")


def test_the_page_takes_the_apps_colours_and_its_full_screen(app):
    look = {"theme": "dark", "styles": {"variables": {"--color-background-primary": "rgb(1, 2, 3)"}}}
    at, page = app.page(REQUEST, availableDisplayModes=["inline", "fullscreen"], displayMode="inline", **look)
    app.answer(at, app.agent(REQUEST).result(timeout=10))
    expect(page.locator("body")).to_have_css("background-color", "rgb(1, 2, 3)")
    expect(page.locator("body")).to_have_css("color", "rgb(245, 245, 245)")  # its own, for dark
    page.get_by_role("button", name="Full screen").click()
    expect(page.get_by_role("button", name="Close full screen")).to_be_visible()

    at, page = app.page(REQUEST)  # an app without a full screen
    app.answer(at, app.agent(REQUEST).result(timeout=10))
    expect(page.get_by_role("slider", name="Year")).to_be_visible()
    expect(page.get_by_role("button", name=re.compile("full screen", re.I))).to_be_hidden()


def test_the_page_says_what_went_wrong_or_that_it_was_stopped(app):
    at, page = app.page({"place": "Test Place", "to_year": 1999})
    app.answer(at, app.agent({"place": "Test Place", "to_year": 1999}).result(timeout=10))
    expect(page.get_by_role("status")).to_have_text("No pictures this time. The answer says why.")

    at, page = app.page({**REQUEST, "out": "mine.webp"})
    app.tell(at, "ui/notifications/tool-cancelled", {"reason": "the person pressed stop"})
    expect(page.get_by_role("status")).to_have_text("Stopped.")
    expect(page.get_by_role("progressbar")).to_be_hidden()
    page.get_by_role("button", name="Show the pictures").click()
    expect(page.get_by_role("slider", name="Year")).to_be_visible()
    assert ("timelapse", REQUEST) in app.asked  # without `out`: a file that the agent named is the agent's business
