"""Put the website's pages together: `python3 site/pages.py <the folder of the website>`.

.github/workflows/website.yml runs this whenever it publishes the website, so that no page is ever out of date. index.html, the
page of `earthlapse web`, is the pattern for all of them, and site/pages/ has what is different here:

- index.html itself, the globe with the search, gets the website's bar and look.
- Each place gets a page one folder down, which opens at that place. The lines that search engines read, and that chat apps
  show with a link, are the place's: its name, its story and the picture of its first and last year.
- places/, profile/, install/ and about/ are site/pages/*.html between the same head and bar. So is 404.html, which GitHub
  shows for any address that leads nowhere.
- sitemap.xml lists all of them but the last, for search engines.
"""

import hashlib
import json
import re
import shutil
import sys
from html import escape
from pathlib import Path

HERE = Path(__file__).parent / "pages"
ABOUT = "A satellite timelapse, with one picture for every year."
GITHUB = "https://api.github.com"  # the only other service that a page itself asks: profile/, for the main branch of a profile


def plain(text: str) -> str:
    """For use in HTML. An apostrophe stays one: not everything that reads these lines knows what &#x27; is."""
    return escape(text, quote=False).replace('"', "&quot;")


def swap(html: str, old: str, new: str) -> str:
    """Change a part that must be there, once."""
    found = re.findall(old, html, re.S)
    if len(found) != 1:
        sys.exit(f"index.html has {len(found)} times what site/pages.py looks for: {old}")
    return html.replace(found[0], new)


def dress(html: str, view: str, script: str, version: dict, up: str, here: str = "") -> str:
    """The website's bar and look, for a page from which `up` leads to the first one."""
    file = {name: f"{up}{name}?{digest}" for name, digest in version.items()}  # a browser may keep a file for ten minutes: another version is another address
    bar = (HERE / "bar.html").read_text("utf-8").strip()
    if here:
        bar = swap(bar, rf'href="\./{here}/"', f'href="./{here}/" aria-current="page"')
    looks = [f'<link rel="stylesheet" href="{file[name]}">' for name in ("page.css", "site.css")]
    html = swap(html, r'<link rel="stylesheet" href="page\.css">', "\n".join(looks))
    html = swap(html, r'src="theme\.js"', f'src="{file["theme.js"]}"')
    html = swap(html, r'src="page\.js"', f'src="{file[script]}"')
    html = swap(html, r"<nav>.*?</nav>", bar)
    html = swap(html, r"<body>", f'<body data-view="{view}">\n<button type="button" class="skip" id="skip">Skip to the content</button>')
    html = swap(html, r"<title>", f'<link rel="apple-touch-icon" href="{up}icon.png">\n<title>')  # on the home screen of a phone
    return html.replace('href="./', f'href="{up}')


def tell(html: str, title: str, about: str, address: str) -> str:
    """What search engines and chat apps say about a page."""
    for old, new in [
        (r"<title>[^<]*</title>", f"<title>{title} · earthlapse</title>"),
        (r'<meta name="description" content="[^"]*">', f'<meta name="description" content="{about}">'),
        (r'<meta property="og:title" content="[^"]*">', f'<meta property="og:title" content="{title}">'),
        (r'<meta property="og:description" content="[^"]*">', f'<meta property="og:description" content="{about}">'),
        (r'<meta property="og:url" content="[^"]*">', f'<meta property="og:url" content="{address}">'),
    ]:
        html = swap(html, old, new)
    return html


def years(place: dict) -> tuple[int, int]:
    return place["years"][0]["year"], place["years"][-1]["year"]


def place_page(html: str, place: dict, home: str) -> str:
    title, story = plain(place["title"]), plain(place["story"])
    first, last = years(place)
    picture = "\n".join([
        f'<meta property="og:image" content="{home}places/{place["id"]}/preview.jpg">',
        '<meta property="og:image:width" content="1200">',
        '<meta property="og:image:height" content="630">',
        f'<meta property="og:image:alt" content="{title} from above, in {first} and in {last}">',
    ])
    html = tell(html, plain(place["page"]), f"{story} {ABOUT}", f"{home}{place['id']}/")
    html = swap(html, r'<meta property="og:image" content="[^"]*">', picture)
    # What page.js writes as well, for readers that don't run it.
    html = swap(html, r'<h2 id="title" tabindex="-1"></h2>', f'<h2 id="title" tabindex="-1">{title}</h2>')
    return swap(html, r'<p class="about" id="about"></p>', f'<p class="about" id="about">{story}</p>')


def invite(html: str, places: list[dict], up: str) -> str:
    """The first page's link to places/, with a look at three of them."""
    few = "".join(f'<img src="{up}{place["thumb"]}" width="40" height="40" loading="lazy" alt="">' for place in places[:3])
    return swap(html, r'<a href="\./places/">See places that changed</a>', f'<a href="./places/"><span class="stack">{few}</span>{len(places)} places that changed</a>')


def credit(html: str) -> str:
    """The cities that the website's search suggests are GeoNames'."""
    return swap(html, r'OpenStreetMap contributors</a>\.</span>', 'OpenStreetMap contributors</a>, cities: <a href="https://www.geonames.org">GeoNames</a>.</span>')


def gallery(places: list[dict]) -> str:
    cards = []
    for place in places:
        first, last = years(place)
        title = plain(place["title"])
        cards.append(
            f'<li><a class="place" href="./{place["id"]}/">\n'
            f'  <img src="../places/{place["id"]}/preview.jpg" width="1200" height="630" loading="lazy" alt="From above, in {first} and in {last}">\n'
            f"  <h2>{title}</h2>\n"
            f"  <p>{plain(place['story'])}</p>\n"
            + ('  <span class="tag">Also up close</span>\n' if place.get("close") else "") +
            "</a></li>"
        )
    return "\n".join(cards)


def main(website: Path) -> None:
    index = credit((website / "index.html").read_text("utf-8"))
    home = re.search(r'<meta property="og:url" content="([^"]*)">', index)[1]
    places = json.loads((website / "places.json").read_text("utf-8"))["places"]
    for name in ("site.css", "site.js", "sample.webp", "icon.png"):
        shutil.copy(HERE / name, website)
    for picture, name in (("web.webp", "app.webp"), ("web-dark.webp", "app-dark.webp")):
        shutil.copy(HERE.parents[1] / "docs" / picture, website / name)
    version = {name: hashlib.sha256((website / name).read_bytes()).hexdigest()[:8] for name in ("page.css", "page.js", "site.css", "site.js", "theme.js")}

    first = dress(invite(index, places, "./"), "home", "page.js", version, "./")
    (website / "index.html").write_text(swap(first, r'id="hello" hidden', 'id="hello"'), "utf-8")

    foot = (HERE / "foot.html").read_text("utf-8").strip()
    one_down = dress(invite(index, places, "../"), "place", "page.js", version, "../")
    for place in places:
        folder = website / place["id"]
        folder.mkdir()  # an error if a folder of the website has that name already
        (folder / "index.html").write_text(place_page(one_down, place, home), "utf-8")

    for path in sorted(HERE.glob("*.html")):
        if path.stem in ("bar", "foot"):
            continue
        title, about, content = re.fullmatch(r"<title>(.+?)</title>\n<meta name=\"description\" content=\"(.+?)\">\n(.+)", path.read_text("utf-8"), re.S).groups()
        content = content.replace("<!-- the places -->", gallery(places)).replace("</main>", f"  {foot}\n</main>").strip()
        html = swap(index, r"<main>.*?</main>", content)
        if path.stem == "404":  # it stands in for addresses in any folder, so its links start at the top
            top = "/" + home.split("/", 3)[3]
            (website / "404.html").write_text(tell(dress(html, "page", "site.js", version, top), title, about, home), "utf-8")
            continue
        html = tell(dress(html, "page", "site.js", version, "../", path.stem), title, about, f"{home}{path.stem}/")
        if path.stem == "profile":
            html = swap(html, r"connect-src 'self'", f"connect-src 'self' {GITHUB}")
        folder = website / path.stem
        folder.mkdir(exist_ok=path.stem == "places")  # the places' pictures are in there
        (folder / "index.html").write_text(html, "utf-8")

    pages = sorted(path.parent.relative_to(website).as_posix() for path in website.glob("*/index.html"))
    lines = "\n".join(f"<url><loc>{home}{page}</loc></url>" for page in ["", *(f"{page}/" for page in pages)])
    listed = f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{lines}\n</urlset>\n'
    (website / "sitemap.xml").write_text(listed, "utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
