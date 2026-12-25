"""Give each of the website's places a page of its own: `python3 site/pages.py <the folder of the website>`.

It is index.html again, one folder down, and opens at that place. The lines that search engines read, and that chat apps
show with a link, are the place's: its name, its story and the picture of its first and last year.
.github/workflows/website.yml runs this whenever it puts the website together, so that these pages are never out of date.
"""

import hashlib
import json
import re
import sys
from html import escape
from pathlib import Path

ABOUT = "A satellite timelapse, with one picture for every year."


def plain(text: str) -> str:
    """For use in HTML. An apostrophe stays one: not everything that reads these lines knows what &#x27; is."""
    return escape(text, quote=False).replace('"', "&quot;")


def swap(html: str, old: str, new: str) -> str:
    """Change a line that must be there, once."""
    found = re.findall(old, html)
    if len(found) != 1:
        sys.exit(f"index.html has {len(found)} times what site/pages.py looks for: {old}")
    return html.replace(found[0], new)


def page(html: str, place: dict, version: dict) -> str:
    home = re.search(r'<meta property="og:url" content="([^"]*)">', html)[1]
    title, story, address = plain(place["page"]), plain(place["story"]), f"{home}{place['id']}/"
    years = [place["years"][i]["year"] for i in (0, -1)]
    picture = "\n".join([
        f'<meta property="og:image" content="{home}places/{place["id"]}/preview.jpg">',
        '<meta property="og:image:width" content="1200">',
        '<meta property="og:image:height" content="630">',
        f'<meta property="og:image:alt" content="{plain(place["title"])} from above, in {years[0]} and in {years[1]}">',
    ])
    for old, new in [
        (r"<title>[^<]*</title>", f"<title>{title} · earthlapse</title>"),
        (r'<meta name="description" content="[^"]*">', f'<meta name="description" content="{story} {ABOUT}">'),
        (r'<meta property="og:title" content="[^"]*">', f'<meta property="og:title" content="{title}">'),
        (r'<meta property="og:description" content="[^"]*">', f'<meta property="og:description" content="{story} {ABOUT}">'),
        (r'<meta property="og:url" content="[^"]*">', f'<meta property="og:url" content="{address}">'),
        (r'<meta property="og:image" content="[^"]*">', picture),
        # The files are one folder up. A browser may keep one for ten minutes: another version is another address.
        (r'href="page\.css"', f'href="../page.css?{version["page.css"]}"'),
        (r'src="page\.js"', f'src="../page.js?{version["page.js"]}"'),
        (r'class="name" href="\./"', 'class="name" href="../"'),
        # What page.js writes as well, for readers that don't run it.
        (r'<h2 id="title" tabindex="-1"></h2>', f'<h2 id="title" tabindex="-1">{plain(place["title"])}</h2>'),
        (r'<p class="about" id="about"></p>', f'<p class="about" id="about">{story}</p>'),
    ]:
        html = swap(html, old, new)
    return html


def main(website: Path) -> None:
    html = (website / "index.html").read_text("utf-8")
    version = {name: hashlib.sha256((website / name).read_bytes()).hexdigest()[:8] for name in ("page.css", "page.js")}
    for place in json.loads((website / "places.json").read_text("utf-8"))["places"]:
        folder = website / place["id"]
        folder.mkdir()  # an error if a folder of the website has that name already
        (folder / "index.html").write_text(page(html, place, version), "utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
