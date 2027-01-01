"""Make the pictures the website shows: `uv run python site/build.py`, or with ids to redo only those. After a change to
history.json or to the words below, `uv run python site/build.py words` writes them without making a picture again.

The website is the page of `earthlapse web` (src/earthlapse/page) next to the files written here:
places.json, and in places/<id>/ one small picture per year and the one that chat apps show with a link to
the place. The globe to pick a place from is in globe/. .github/workflows/website.yml puts them together, and
site/pages.py gives each place its page. To add a place, add it to PLACES, then run this and site/globe.py again.

close.py makes the pictures from up close that some of the places have, and `words` brings them into places.json.

history.json, which is written by hand, tells what is behind each year's picture, and where that was read. A line belongs
to the first picture that shows it: what happened after a year's months goes to the next year. Without a source it says
only what can be seen.
"""

import json
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from earthlapse.cache import Cache
from earthlapse.pipeline import make_plan, make_timelapse
from earthlapse.web import picture_bytes, place_data

HERE = Path(__file__).parent
WIDTH, QUALITY = 1000, 78  # every year of every place stays in the repository's history: keep them small
THUMB_WIDTH = 360

# id, title, name on the globe, center, size, months, first year, what to look for, name in the title of its page
PLACES = [
    (
        "navi-mumbai-airport", "Navi Mumbai International Airport", "Navi Mumbai's airport", "18.99,73.07", "8km", "1-4", 2017,
        "Mangroves and hills become a runway and a terminal. Flights began on 25 December 2025.",
        "Navi Mumbai International Airport",
    ),
    (
        "the-line", "The Line, Saudi Arabia", "The Line", "28.100,35.205", "11.6km", "3-5", 2020,
        "The planned 170 km city was announced in January 2021. Digging starts in 2022, and later water stands in the trench.",
        "The Line in Saudi Arabia",
    ),
    (
        "hunga-tonga", "Hunga Tonga-Hunga Ha'apai", "Hunga Tonga", "-20.545,-175.393", "6km", "7-9", 2017,
        "A volcanic island in the Pacific, until the eruption of January 2022 left two fragments.",
        "The island of Hunga Tonga",
    ),
    (
        "stargate-abilene", "Stargate data centre, Abilene", "Stargate, Texas", "32.4987,-99.7862", "6km", "8-10", 2021,
        "Open land in Texas becomes OpenAI's Stargate data centre.",
        "OpenAI's Stargate data centre in Texas",
    ),
    (
        "gerd", "Grand Ethiopian Renaissance Dam", "Nile dam, Ethiopia", "11.190,35.150", "30km", "1-3", 2019,
        "The Blue Nile fills the reservoir behind Africa's largest hydroelectric dam.",
        "The Grand Ethiopian Renaissance Dam",
    ),
    (
        "egypt-new-capital", "New capital, Egypt", "Egypt's new capital", "30.010,31.740", "24km", "3-5", 2017,
        "A new city goes up in the desert east of Cairo.",
        "Egypt's new capital",
    ),
    (
        "la-palma", "La Palma, Canary Islands", "La Palma", "28.610,-17.900", "9km", "6-8", 2020,
        "Lava from the 2021 eruption covers part of the island's west side.",
        "La Palma's lava",
    ),
    (
        "giga-berlin", "Gigafactory Berlin-Brandenburg", "Giga Berlin", "52.396,13.795", "6km", "7-9", 2018,
        "Tesla's factory near Berlin, built in pine forest from 2020.",
        "Tesla's Gigafactory Berlin",
    ),
]
LAST = 2026


def build(place: tuple, cache: Cache, scratch: Path) -> dict:
    name, title, _, center, size, months, first, story, _ = place
    plan = make_plan(title, center, None, size, first, LAST, months, cache, print)
    result = make_timelapse(plan, cache, print, out=scratch / f"{name}.webp", width=64)
    if result.washed_out or len(result.shown) != len(plan.years):
        sys.exit(f"{name}: a year or its colours are missing. Run this again: what was downloaded is kept.")
    folder = HERE / "places" / name
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.webp"):
        old.unlink()
    for year, rgb in zip(result.shown, result.pictures):
        (folder / f"{year}.webp").write_bytes(picture_bytes(rgb, WIDTH, QUALITY))
    (folder / "thumb.webp").write_bytes(picture_bytes(result.pictures[-1], THUMB_WIDTH, QUALITY))
    preview(name, title, first)
    command = f'uvx earthlapse timelapse "{title}" --center={center} --size {size} --months {months} --from {first}'
    return {
        "id": name,
        **place_data(result, lambda year: f"places/{name}/{year}.webp"),
        "thumb": f"places/{name}/thumb.webp",
        "story": story,
        "command": command,
    }


def close(name: str) -> dict:
    """The pictures from up close, where close.py has made some."""
    made = HERE / "places" / name / "close" / "close.json"
    return {"close": json.loads(made.read_text("utf-8"))} if made.exists() else {}


def preview(name: str, title: str, first: int) -> None:
    """The first and the last year side by side, in the shape that chat apps and social networks show with a link."""
    folder, font = HERE / "places" / name, ImageFont.load_default
    width, height, foot, gap, pad = 1200, 630, 84, 4, 28
    half = (width - gap) // 2
    sheet = Image.new("RGB", (width, height), "#141414")
    draw = ImageDraw.Draw(sheet)
    for year, left in ((first, 0), (LAST, half + gap)):
        with Image.open(folder / f"{year}.webp") as picture:
            sheet.paste(ImageOps.fit(picture.convert("RGB"), (half, height - foot), Image.Resampling.LANCZOS), (left, 0))
        label = Image.new("L", (152, 68))
        ImageDraw.Draw(label).rounded_rectangle((0, 0, 151, 67), 14, fill=190)
        sheet.paste("#000000", (left + 22, 22), label)  # the ground shines through, as it does behind the year on the page
        draw.text((left + 98, 57), str(year), font=font(size=52), fill="white", anchor="mm", stroke_width=1)
    middle = height - foot // 2
    draw.text((pad, middle), title, font=font(size=34), fill="white", anchor="lm")
    draw.text((width - pad, middle - 14), "earthlapse", font=font(size=26), fill="white", anchor="rm")
    draw.text((width - pad, middle + 16), f"Contains modified Copernicus Sentinel data {first}, {LAST}", font=font(size=15), fill="#a8a8a8", anchor="rm")
    for quality in range(88, 40, -4):
        sheet.save(folder / "preview.jpg", quality=quality, optimize=True, progressive=True)
        if (folder / "preview.jpg").stat().st_size < 300_000:  # some apps leave a bigger one out
            break


def main(wanted: list[str]) -> None:
    index = HERE / "places.json"
    history = json.loads((HERE / "history.json").read_text("utf-8"))
    made = {place["id"]: place for place in json.loads(index.read_text("utf-8"))["places"]} if index.exists() else {}
    cache = Cache()
    with tempfile.TemporaryDirectory() as scratch:
        for place in PLACES:
            if not wanted or place[0] in wanted:
                made[place[0]] = build(place, cache, Path(scratch))
    places = [
        {
            **made[name], "story": story, "short": short, "page": f"{called} from space, {first} to {LAST}",
            "history": history.get(name, []),
            **close(name),
        }
        for name, _, short, _, _, _, first, story, called in PLACES
        if name in made
    ]
    website = {"app": False, "globe": "./globe/globe.js", "search": "./search/worker.js", "views": True, "cities": "./search/cities.js", "video": "./video/video.js", "places": places}
    index.write_text(json.dumps(website, ensure_ascii=False, indent=1) + "\n", "utf-8")


if __name__ == "__main__":
    main(sys.argv[1:])  # "words" is no place, so nothing is made
