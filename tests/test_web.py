"""The page of `earthlapse web`, offline: the place lookup, the catalogue and the downloads are faked."""

import http.client
import html
import importlib.util
import inspect
import io
import json
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

import earthlapse.pipeline as pipeline
import earthlapse.web as web
from earthlapse.cli import build_parser
from earthlapse.composite import NOT_GROUND, Composite
from earthlapse.place import MATCHES, Area, PlaceNotFound, PlaceSearchFailed
from earthlapse.render import save_mp4
from earthlapse.timelapse import YearFrame

AREA = Area("Test Place", 13.70, 52.36, 13.76, 52.40, found="Test Place, Brandenburg, Germany (industrial)")
SITE = Path(__file__).parent.parent / "site"


class Page:
    """A running server, and what a browser on this computer would send it."""

    def __init__(self, server: web.Server):
        self.server = server

    def ask(self, method: str, path: str, body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        if body is not None and not isinstance(body, bytes):
            body = json.dumps(body).encode()
            headers.setdefault("Content-Type", "application/json")
        connection.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
        response = connection.getresponse()
        content = response.read()
        connection.close()
        return response, content

    def json(self, method: str, path: str, body=None, **headers):
        response, content = self.ask(method, path, body, **headers)
        return response.status, json.loads(content)

    def make(self, **form):
        """Send the form and wait for the timelapse, or for what went wrong."""
        status, job = self.json("POST", "/timelapses", {"place": "Test Place", "from": 2024, "to": 2026, **form})
        assert status == 202, job
        until = time.monotonic() + 10
        while job["status"] in ("queued", "running") and time.monotonic() < until:
            time.sleep(0.02)
            status, job = self.json("GET", f"/timelapses/{job['id']}")
            assert status == 200
        return job


@pytest.fixture
def flowing():
    """Clear it and downloads hang until it's set again."""
    event = threading.Event()
    event.set()
    yield event
    event.set()


@pytest.fixture
def page(monkeypatch, tmp_path, flowing):
    monkeypatch.setenv("EARTHLAPSE_OUT", str(tmp_path / "out"))
    monkeypatch.setenv("EARTHLAPSE_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(pipeline, "resolve_area", lambda *a, **k: (AREA, [f"Found {AREA.found}"]))
    monkeypatch.setattr(pipeline, "clearest_months", lambda *a, **k: (7, 9))

    def fake_build_years(area, grid, years, months, cache, log, max_passes=6, progress=None, water=False):
        progress.begin("downloading pictures", 2)
        progress.step()
        assert flowing.wait(10), "the test never let the downloads finish"
        rng = np.random.default_rng(1)
        frames = [YearFrame(year, Composite(rng.integers(20, 200, (3, 60, 80), dtype=np.uint8), 3, 1.0, 0.0, 0.0)) for year in years]
        if 2025 in years:
            frames[years.index(2025)] = YearFrame(2025, None, note="no clear view in any pass")
        return frames

    monkeypatch.setattr(pipeline, "build_years", fake_build_years)
    server = web.Server(0, log=lambda line: None)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
    thread.start()
    yield Page(server)
    flowing.set()
    server.shutdown()
    thread.join()
    server.server_close()
    server._builder.shutdown()


def test_the_page_and_everything_it_loads_is_in_the_package(page):
    response, html = page.ask("GET", "/")
    assert response.status == 200 and response.getheader("Content-Type").startswith("text/html")
    for name in re.findall(r'(?:src|href)="([^":#]+\.(?:js|css))"', html.decode()):
        response, content = page.ask("GET", f"/{name}")
        assert response.status == 200 and content, name
    assert not re.findall(r'<(?:script|img|link)[^>]+(?:src|href)="https?:', html.decode())  # nothing from other servers


def test_a_finished_timelapse_brings_every_year_and_the_file(page, tmp_path):
    job = page.make()
    assert job["status"] == "done" and job["matched"] == AREA.found
    place = job["place"]
    assert [y["year"] for y in place["years"]] == [2024, 2026]
    assert place["skipped"] == [{"year": 2025, "why": "no clear view in any pass"}]
    assert place["credit"] == "Contains modified Copernicus Sentinel data 2024–2026" and place["months"] == "Jul–Sep"
    for year in place["years"]:
        response, content = page.ask("GET", f"/{year['picture']}")
        picture = Image.open(io.BytesIO(content))
        assert response.status == 200 and picture.format == "WEBP" and list(picture.size) == place["shape"] == [80, 60]
    response, content = page.ask("GET", f"/{place['file']['url']}")
    saved = tmp_path / "out" / place["file"]["name"]
    assert saved.suffix == ".mp4" and content == saved.read_bytes()
    assert response.getheader("Content-Disposition") == f"attachment; filename={saved.name}"
    assert page.json("GET", "/places.json")[1]["places"] == [place]  # still there after a reload


def test_progress_shows_while_it_downloads_and_the_next_one_waits(page, flowing):
    flowing.clear()
    _, first = page.json("POST", "/timelapses", {"place": "Test Place", "from": 2024})
    _, second = page.json("POST", "/timelapses", {"place": "Test Place", "from": 2023})
    until = time.monotonic() + 10
    while first.get("percent") != 50 and time.monotonic() < until:
        _, first = page.json("GET", f"/timelapses/{first['id']}")
    assert first["status"] == "running" and first["stage"] == "downloading pictures, 1 of 2" and first["matched"] == AREA.found
    assert page.json("GET", f"/timelapses/{second['id']}")[1]["status"] == "queued"
    assert page.json("GET", "/places.json")[1]["places"] == []
    assert page.server.busy()


@pytest.mark.parametrize(
    "error, says",
    [
        (PlaceNotFound("x"), "no place called “Test Place”"),
        (PlaceSearchFailed("The place search didn't answer."), "latitude, longitude"),
        (urllib.error.URLError("no route"), "internet connection"),
        (ValueError("--from 2030 is after the last finished year, 2026; add --to to choose"), "The first year 2030 is after"),
        (RuntimeError("odd"), "Something went wrong"),
    ],
)
def test_what_went_wrong_is_said_in_the_pages_words(page, monkeypatch, error, says):
    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(pipeline, "resolve_area", fail)
    job = page.make()
    assert job["status"] == "failed" and says in job["error"] and "--" not in job["error"]


def test_a_point_typed_as_the_place_needs_no_search():
    order = web.Order.read({"place": " 18.99, 73.07 "})
    assert order.center == "18.99,73.07" and (order.first, order.last, order.ext) == (2017, None, ".mp4")
    assert web.Order.read({"place": "Area 51, Nevada"}).center is None


def test_use_my_location_doesnt_print_where_that_is(page, monkeypatch):
    seen = []
    monkeypatch.setattr(pipeline, "resolve_area", lambda *asked: (seen.append(asked[:3]), (AREA, []))[1])
    page.make(place="18.990, 73.070", title="My location")
    page.make(place="18.990, 73.070")
    page.make(place="Test Place", title="ignored: a name brings its own")
    assert seen == [("My location", "18.990,73.070", None), (None, "18.990,73.070", None), ("Test Place", None, None)]


@pytest.mark.parametrize(
    "form", [[], {}, {"place": "  "}, {"place": 5}, {"place": "x" * 201}, {"place": "x", "from": "2017"}, {"place": "x", "format": "exe"}]
)
def test_a_form_that_makes_no_sense_is_refused(page, form):
    status, answer = page.json("POST", "/timelapses", form)
    assert status == 400 and answer["error"].endswith(".")
    assert not page.server.jobs


def test_only_this_computers_own_page_is_answered(page):
    form = {"place": "Test Place"}
    port = page.server.server_port
    assert page.server.server_address[0] == "127.0.0.1"
    assert page.ask("GET", "/", Host=f"localhost:{port}")[0].status == 200
    assert page.ask("GET", "/", Host=f"evil.example:{port}")[0].status == 403  # its name pointed at 127.0.0.1
    assert page.ask("POST", "/timelapses", form, Origin="https://evil.example")[0].status == 403
    assert page.ask("POST", "/timelapses", form, Origin="null")[0].status == 403
    assert page.ask("POST", "/timelapses", b'{"place": "x"}', Content_Type="text/plain")[0].status == 415
    assert page.ask("POST", "/timelapses", b"x" * (web.MAX_REQUEST + 1), Content_Type="application/json")[0].status == 413
    assert not page.server.jobs
    assert page.ask("POST", "/timelapses", form, Origin=f"http://127.0.0.1:{port}")[0].status == 202


def test_addresses_never_reach_other_files(page):
    job = page.make()
    for path in ("/../pyproject.toml", "/page/../web.py", "/web.py", "/files/nope", f"/files/{job['id']}/../x",
                 f"/pictures/{job['id']}/2025.webp", f"/pictures/{job['id']}/../../x", "/timelapses/nope", "/pictures"):
        assert page.ask("GET", path)[0].status == 404, path


def test_old_pictures_are_dropped_but_never_the_files(page, monkeypatch, tmp_path):
    monkeypatch.setattr(web, "KEPT", 2)
    jobs = [page.make(**{"from": first}) for first in (2021, 2022, 2023)]
    assert page.ask("GET", f"/timelapses/{jobs[0]['id']}")[0].status == 404
    assert page.ask("GET", f"/timelapses/{jobs[2]['id']}")[0].status == 200
    assert len(list((tmp_path / "out").glob("*.mp4"))) == 3


def test_the_same_place_again_never_changes_an_earlier_download(page, monkeypatch):
    # Every one of these is offered by the page's own form, and the pictures differ each time.
    forms = [{"months": "1-3"}, {"months": "4-6"}, {"months": "1-3", "format": "gif"}]
    jobs = [page.make(**form) for form in forms]
    larger = Area("Test Place", 13.70, 52.36, 13.7601, 52.40)  # another box that rounds to the same size
    monkeypatch.setattr(pipeline, "resolve_area", lambda *a, **k: (larger, []))
    jobs.append(page.make(months="1-3"))
    jobs.append(page.make(months="1-3"))  # exactly the same again: no need for a second copy
    names = [job["place"]["file"]["name"] for job in jobs]
    assert names[0] == "test-place_2024-2026_jan-mar_4.2km.mp4"
    assert len(set(names[:4])) == 4 and names[4] == names[3]
    for job in jobs:
        path = page.server.jobs[job["id"]].path
        assert path.name == job["place"]["file"]["name"]
        assert page.ask("GET", f"/{job['place']['file']['url']}")[1] == path.read_bytes()


def test_a_taken_port_falls_back_to_a_free_one_unless_it_was_asked_for(page, monkeypatch, capsys):
    taken = page.server.server_port
    assert web.serve(port=taken, browser=False) == 2
    assert f"can't use port {taken}" in capsys.readouterr().err
    assert web.serve(port=99999, browser=False) == 2
    assert "can't use port 99999" in capsys.readouterr().err
    monkeypatch.setattr(web, "PORT", taken)
    monkeypatch.setattr(web.Server, "serve_forever", lambda self: None)
    assert web.serve(browser=False) == 0
    said = capsys.readouterr().err
    assert "http://127.0.0.1:" in said and f":{taken}/" not in said


def test_the_command_line_opens_it():
    args = build_parser().parse_args(["web", "--port", "9000", "--no-browser"])
    assert (args.command, args.port, args.browser) == ("web", 9000, False)


def test_every_picture_the_website_lists_is_there():
    data = json.loads((SITE / "places.json").read_text("utf-8"))
    assert data["app"] is False and len(data["places"]) >= 8
    assert (SITE / "preview.jpg").exists()  # the picture a shared link shows
    listed = set()
    for place in data["places"]:
        assert place["story"] and place["credit"].startswith("Contains modified Copernicus Sentinel data")
        listed |= {place["thumb"], *(year["picture"] for year in place["years"])}
        with Image.open(SITE / place["years"][0]["picture"]) as picture:
            assert abs(picture.width / picture.height - place["shape"][0] / place["shape"][1]) < 0.01
        build_parser().parse_args(shlex.split(place["command"])[2:])
        listed |= {year["picture"] for year in place.get("close", {}).get("years", [])}
    assert listed == {path.relative_to(SITE).as_posix() for path in (SITE / "places").rglob("*.webp")}


def test_pictures_from_up_close_lie_on_the_others_and_name_their_own_source():
    """Made by site/close.py; site/build.py copies what it writes into places.json, which the page reads."""
    places = {place["id"]: place for place in json.loads((SITE / "places.json").read_text("utf-8"))["places"]}
    made = {path.parent.parent.name: json.loads(path.read_text("utf-8")) for path in SITE.glob("places/*/close/close.json")}
    assert {name: place["close"] for name, place in places.items() if "close" in place} == made, "run: uv run python site/build.py words"
    assert {name for name, close in made.items() if close["kind"] == "photos"} == {"la-palma", "stargate-abilene"}
    for name, close in made.items():
        wide, (left, top, width, height) = places[name], close["box"]
        assert 0 < left < left + width < 1 and 0 < top < top + height < 1, name
        for part, side, whole in zip((width, height), close["size_km"], wide["size_km"]):
            assert abs(part - side / whole) < 0.002, f"{name}: the frame on the picture isn't as big as what it shows"
        assert close["pixel_m"] * 4 <= wide["pixel_m"], f"{name} isn't any closer"
        with Image.open(SITE / close["years"][-1]["picture"]) as picture:
            assert list(picture.size) == close["shape"]
        for year in close["years"]:  # each from the year it says
            assert str(year["year"]) in year["picture"] and year.get("taken", str(year["year"])).startswith(str(year["year"]))
        photos = close["kind"] == "photos"
        assert photos != close["credit"].startswith("Contains modified Copernicus Sentinel data"), name
        assert not photos or re.search(r"USDA NAIP|PNOA .+ CC BY 4\.0 scne\.es", close["credit"]), name


def test_the_website_tells_what_happened_in_every_year():
    """Written by hand in site/history.json; site/build.py copies it into places.json, which the page reads."""
    history = json.loads((SITE / "history.json").read_text("utf-8"))
    places = json.loads((SITE / "places.json").read_text("utf-8"))["places"]
    assert {place["id"]: place["history"] for place in places} == history, "run: uv run python site/build.py words"
    for place in places:
        assert [line["year"] for line in place["history"]] == [y["year"] for y in place["years"]], place["id"]
        for line in place["history"]:
            assert line["text"].endswith(".") and len(line["text"]) <= 140, line
            assert not re.search(r"\d (km|m|°C|million|billion|hectares)\b", line["text"]), f"these could be split over two lines: {line}"
            assert ("source" in line) == ("url" in line) and line.get("url", "https://").startswith("https://"), line


def test_the_website_has_everything_its_globe_loads():
    data = json.loads((SITE / "places.json").read_text("utf-8"))
    script = SITE / data["globe"]
    code = script.read_text("utf-8")
    loaded = set(re.findall(r'"(?:\./)?([\w.-]+\.(?:webp|css|js))"', code))
    assert {"globe.css", "three.min.js", "clouds.webp"} <= loaded
    assert not [name for name in loaded if not (script.parent / name).exists()]

    # The name beside each dot, and the sharper ground around it, which site/globe.py makes.
    assert all(place["short"] for place in data["places"])
    assert {place["id"] for place in data["places"]} == {path.stem for path in (script.parent / "near").glob("*.webp")}
    around = re.compile(r"AROUND = (\d+)")
    assert around.search(code)[1] == around.search((SITE / "globe.py").read_text("utf-8"))[1]

    workflow = (SITE.parent / ".github" / "workflows" / "website.yml").read_text("utf-8")
    assert re.search(r"cp -R .*\bsite/globe\b.* website/", workflow)


def test_the_websites_search_is_there_and_agrees_with_the_program():
    data = json.loads((SITE / "places.json").read_text("utf-8"))
    code = (SITE / data["search"]).read_text("utf-8")
    unclear = re.search(r"UNCLEAR = new Set\(\[([\d, ]+)\]\)", code)[1]
    assert {int(kind) for kind in unclear.split(",")} == set(NOT_GROUND)
    around = re.compile(r"AROUND = (\d+)")
    assert around.search(code)[1] == around.search((SITE / data["globe"]).read_text("utf-8"))[1]
    assert int(re.search(r'format: "jsonv2", limit: (\d+)', code)[1]) == MATCHES
    # Whoever hears of a search is named at the foot of the page, and about/ says what each of them gets and links to it.
    foot = (web.PAGE / "index.html").read_text("utf-8").partition("<footer>")[2]
    more = (SITE / "pages" / "about.html").read_text("utf-8").partition('id="searches"')[2].partition("</dl>")[0]
    hosts = re.findall(r'^const \w+ = "https://([^/"]+)', code, re.M)
    assert len(hosts) == 5 and not [host for host in hosts if ".".join(host.split(".")[-2:]) not in more]
    assert not [host for host in hosts if host.split(".")[-2] not in foot.lower()] and 'href="./about/#searches"' in foot

    workflow = (SITE.parent / ".github" / "workflows" / "website.yml").read_text("utf-8")
    assert re.search(r"cp -R .*\bsite/search\b.* website/", workflow)


def test_the_website_suggests_cities_from_a_list_of_its_own():
    """Made by site/cities.py. The page finds a city in it with functions of its own, which have to agree with that script."""
    spec = importlib.util.spec_from_file_location("site_cities", SITE / "cities.py")
    maker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(maker)
    data = json.loads((SITE / "places.json").read_text("utf-8"))
    script, folder = SITE / data["cities"], (SITE / data["cities"]).parent / "cities"
    files = {int(path.stem): path.read_text("utf-8").splitlines() for path in folder.glob("*.txt")}
    assert files.keys() == set(range(maker.PARTS)) and f"PARTS = {maker.PARTS}," in script.read_text("utf-8")

    found = {}
    for part, (credit, *lines) in files.items():
        assert credit == maker.CREDIT
        for line in lines:
            name, region, lat, lon, people, wiki, others = (line.split("\t") + ["", ""])[:7]
            assert name and region and abs(float(lat)) <= 90 and abs(float(lon)) <= 180 and float(people.rstrip("~")) >= 5, line
            assert re.fullmatch(r"(Q[1-9]\d*)?", wiki), line
            assert all(maker.part_of(maker.fold(other)) == part for other in others.split("|") if other), line
            for called in (name, *others.split("|")):
                found.setdefault((part, maker.fold(called)), []).append((name, region))
    asked = {"Patiala": "Punjab, India", "पटियाला": "Punjab, India", "ਪਟਿਆਲਾ": "Punjab, India", "Navi Mumbai": "Maharashtra, India", "São Paulo": "Brazil", "Manali": "Himachal Pradesh, India"}
    for called, region in asked.items():
        folded = maker.fold(called)
        assert region in [where for _, where in found[maker.part_of(folded), folded]], called

    if node := shutil.which("node"):
        names = [*asked, "Łódź", "Straße", "İzmir", "Đà Nẵng", "Xi’an", "St. John's", "Þingeyri", "क़ाज़ी", "ഗുഡ്\u200cഗാവ്", "東京", "Ærø", "Nāblus", " New  Delhi "]
        code = f"import {{ fold, partOf }} from {json.dumps(script.resolve().as_uri())}; console.log(JSON.stringify({json.dumps(names)}.map((name) => [fold(name), partOf(fold(name))])))"
        told = subprocess.run([node, "--input-type=module", "-e", code], capture_output=True, text=True, encoding="utf-8", check=True).stdout
        assert json.loads(told) == [[maker.fold(name), maker.part_of(maker.fold(name))] for name in names]

    # Their licence asks for the credit: it is at the foot of the page with the search as well.
    assert "geonames.org" in (SITE / "pages.py").read_text("utf-8")
    assert "geonames.org" in (about := (SITE / "pages" / "about.html").read_text("utf-8")) and "licenses/by/4.0" in about


def test_the_websites_videos_keep_the_programs_timing():
    data = json.loads((SITE / "places.json").read_text("utf-8"))
    code = (SITE / data["video"]).read_text("utf-8")
    timing = {name.lower(): float(value) for name, value in re.findall(r"\b(FPS|HOLD_S|FADE_S|LAST_HOLD_S) = ([\d.]+)", code)}
    program = {name: parameter.default for name, parameter in inspect.signature(save_mp4).parameters.items()}
    assert len(timing) == 4 and timing == {name: program[name] for name in timing}

    workflow = (SITE.parent / ".github" / "workflows" / "website.yml").read_text("utf-8")
    assert re.search(r"cp -R .*\bsite/video\b.* website/", workflow)


@pytest.fixture(scope="module")
def website(tmp_path_factory):
    """The website as .github/workflows/website.yml puts it together, without the pictures."""
    folder = tmp_path_factory.mktemp("built").resolve() / "website"
    shutil.copytree(web.PAGE, folder)
    shutil.copy(SITE / "places.json", folder)
    subprocess.run([sys.executable, SITE / "pages.py", folder], check=True)
    return folder


def test_the_website_starts_with_the_page_of_earthlapse_web(website):
    pattern, first = ((folder / "index.html").read_text("utf-8") for folder in (web.PAGE, website))
    main, others = re.compile(r"<main>.+</main>", re.S), re.compile(r'(?<=id="all" hidden>).+?(?=</p>)')
    cities = ', cities: <a href="https://www.geonames.org">GeoNames</a>'  # only the website suggests any
    assert cities in first and cities not in pattern
    assert others.sub("", main.search(first)[0]).replace(cities, "") == others.sub("", main.search(pattern)[0]).replace('id="hello" hidden', 'id="hello"')
    data = json.loads((SITE / "places.json").read_text("utf-8"))["places"]
    assert f"</span>{len(data)} places that changed" in first and f'src="./{data[0]["thumb"]}"' in first
    assert '<body data-view="home">' in first and "data-view" not in pattern and "popover" not in pattern


def test_every_page_of_the_website_has_all_it_needs(website):
    pages = {path.parent.name: path for path in website.rglob("index.html")}
    assert pages.keys() >= {"places", "profile", "install", "about", website.name}
    titles = set()
    for name, path in pages.items():
        code = path.read_text("utf-8")
        titles.add(re.search(r"<title>(.+)</title>", code)[1])
        assert code.index("theme.js") < code.index("page.css") < code.index("site.css"), name
        for address in re.findall(r'(?:src|href)="((?!https:|data:)[^"]+)"', code):
            file, _, part = address.partition("#")
            leads = (path.parent / file.partition("?")[0]).resolve() if file else path
            if leads.is_dir():
                leads /= "index.html"
            if not leads.exists():
                leads = SITE / leads.relative_to(website)  # a picture
            if part == "close":  # page.js goes there, where site/close.py has made pictures
                assert (SITE / "places" / leads.parent.name / "close" / "close.json").exists(), f"{name}: {address}"
                continue
            assert leads.exists() and (not part or f'id="{part}"' in leads.read_text("utf-8")), f"{name}: {address}"
        # A page asks nobody but this website itself, except for the main branch of a profile.
        asks = re.search(r"connect-src ([^;]+);", code)[1]
        assert asks == ("'self' https://api.github.com" if name == "profile" else "'self'"), name
        here = [name] if name in ("places", "profile", "install", "about") else []
        assert re.findall(r'href="\.\./(\w+)/" aria-current="page"', code) == here
    assert len(titles) == len(pages)


def test_an_address_that_leads_nowhere_gets_a_page_too(website):
    code = (website / "404.html").read_text("utf-8")
    home = re.search(r'"og:url" content="https://[^/]+(/[^"]*)"', (website / "index.html").read_text("utf-8"))[1]
    # GitHub shows it in place of any address, however many folders deep: from there only links from the top lead home.
    inside = re.findall(r'(?:src|href)="((?!https:|data:)[^"]+)"', code)
    assert len(inside) > 10 and all(address.startswith(home) for address in inside)
    for address in inside:
        leads = website / address.removeprefix(home).partition("?")[0]
        assert (leads / "index.html" if leads.is_dir() else leads).is_file(), address


def test_search_engines_get_a_list_of_every_page(website):
    home = re.search(r'"og:url" content="([^"]+)"', (website / "index.html").read_text("utf-8"))[1]
    listed = re.findall(r"<loc>([^<]+)</loc>", (website / "sitemap.xml").read_text("utf-8"))
    assert sorted(listed) == sorted(re.search(r'"og:url" content="([^"]+)"', path.read_text("utf-8"))[1] for path in website.rglob("index.html"))
    assert listed[0] == home and len(set(listed)) == len(listed)


def test_the_keyboard_can_pass_the_menu(website):
    for path in website.rglob("*.html"):
        body = path.read_text("utf-8").partition("<body")[2]
        assert body.index('id="skip"') < body.index('class="name"') < body.index("<main"), path
    for code in (web.PAGE / "page.js", SITE / "pages" / "site.js"):
        assert '$("skip").addEventListener("click"' in code.read_text("utf-8"), code


def test_white_and_black_are_kept_in_one_file(website):
    """Two copies of it once disagreed after Back, and in a second tab."""
    code = (web.PAGE / "theme.js").read_text("utf-8")
    assert all(f'"{event}"' in code for event in ("pageshow", "storage", "click"))
    assert not [path.name for path in (web.PAGE / "page.js", SITE / "pages" / "site.js") if "localStorage.getItem(\"theme" in path.read_text("utf-8")]
    for path in [web.PAGE / "index.html", *website.rglob("*.html")]:
        page = path.read_text("utf-8")
        script = re.search(r'<script src="[^"]*theme\.js[^"]*"([^>]*)>', page)
        assert script and not script[1], path  # with defer, a black page would first be drawn white
        assert page.index('name="color-scheme"') < script.start() < page.index('rel="stylesheet"'), path
        assert '<meta name="darkreader-lock">' in page, path  # else that extension turns the white page black at every reload


def test_every_place_of_the_website_gets_a_page_of_its_own(website):
    first = (website / "index.html").read_text("utf-8")
    home = re.search(r'"og:url" content="([^"]+)"', first)[1]
    assert f'WEBSITE = "{home.removeprefix("https://").rstrip("/")}"' in (web.PAGE / "page.js").read_text("utf-8")

    places = json.loads((website / "places.json").read_text("utf-8"))["places"]
    for place in places:
        folder = website / place["id"]
        code = (folder / "index.html").read_text("utf-8")
        assert html.unescape(re.search(r"<title>(.+)</title>", code)[1]) == f"{place['page']} · earthlapse"
        assert html.unescape(re.search(r'"og:title" content="(.+)"', code)[1]) == place["page"]
        assert html.unescape(re.search(r'"og:description" content="(.+)"', code)[1]).startswith(place["story"])
        assert re.search(r'"og:url" content="(.+)"', code)[1] == f"{home}{place['id']}/"
        assert "canonical" not in code  # phones share that address, and it would stay when another place is opened

        # The picture that chat apps show with the link: some leave a big one out.
        picture = SITE / re.search(r'"og:image" content="(.+)"', code)[1].removeprefix(home)
        assert picture.parent.name == place["id"] and picture.stat().st_size < 300_000
        with Image.open(picture) as image:
            assert (image.format, image.size) == ("JPEG", (1200, 630))

        listed = (website / "places" / "index.html").read_text("utf-8")
        assert f'href="../{place["id"]}/"' in listed and f'src="../places/{place["id"]}/preview.jpg"' in listed
        assert not (SITE / place["id"]).exists()  # its folder's name is free
    assert len({place["page"] for place in places}) == len(places)

    workflow = (SITE.parent / ".github" / "workflows" / "website.yml").read_text("utf-8")
    assert re.search(r"cp -R .* website/\n +python3 site/pages\.py website\n", workflow)
