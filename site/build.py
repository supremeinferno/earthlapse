"""Make the pictures the website shows: `uv run python site/build.py`, or with ids to redo only those.

The website is the page of `earthlapse web` (src/earthlapse/page) next to the files written here:
places.json and one small picture per year in places/<id>/, and the globe to pick a place from, in globe/.
.github/workflows/website.yml puts them together. To add a place, add it to PLACES, then run this and
site/globe.py again.
"""

import json
import sys
import tempfile
from pathlib import Path

from earthlapse.cache import Cache
from earthlapse.pipeline import make_plan, make_timelapse
from earthlapse.web import picture_bytes, place_data

HERE = Path(__file__).parent
WIDTH, QUALITY = 1000, 78  # every year of every place stays in the repository's history: keep them small
THUMB_WIDTH = 360

# id, title, name on the globe, center, size, months, first year, what to look for
PLACES = [
    (
        "navi-mumbai-airport", "Navi Mumbai International Airport", "Navi Mumbai's airport", "18.99,73.07", "8km", "1-4", 2017,
        "Mangroves and hills become a runway and a terminal. Flights began on 25 December 2025.",
    ),
    (
        "the-line", "The Line, Saudi Arabia", "The Line", "28.100,35.205", "11.6km", "3-5", 2020,
        "The planned 170 km city was announced in January 2021. Digging starts in 2022, and later water stands in the trench.",
    ),
    (
        "hunga-tonga", "Hunga Tonga-Hunga Ha'apai", "Hunga Tonga", "-20.545,-175.393", "6km", "7-9", 2017,
        "A volcanic island in the Pacific, until the eruption of January 2022 left two fragments.",
    ),
    (
        "stargate-abilene", "Stargate data centre, Abilene", "Stargate, Texas", "32.4987,-99.7862", "6km", "8-10", 2021,
        "Open land in Texas becomes OpenAI's Stargate data centre.",
    ),
    (
        "gerd", "Grand Ethiopian Renaissance Dam", "Nile dam, Ethiopia", "11.190,35.150", "30km", "1-3", 2019,
        "The Blue Nile fills the reservoir behind Africa's largest hydroelectric dam.",
    ),
    (
        "egypt-new-capital", "New capital, Egypt", "Egypt's new capital", "30.010,31.740", "24km", "3-5", 2017,
        "A new city goes up in the desert east of Cairo.",
    ),
    (
        "la-palma", "La Palma, Canary Islands", "La Palma", "28.610,-17.900", "9km", "6-8", 2020,
        "Lava from the 2021 eruption covers part of the island's west side.",
    ),
    (
        "giga-berlin", "Gigafactory Berlin-Brandenburg", "Giga Berlin", "52.396,13.795", "6km", "7-9", 2018,
        "Tesla's factory near Berlin, built in pine forest from 2020.",
    ),
]
LAST = 2026


def build(place: tuple, cache: Cache, scratch: Path) -> dict:
    name, title, _, center, size, months, first, story = place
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
    command = f'uvx earthlapse timelapse "{title}" --center={center} --size {size} --months {months} --from {first}'
    return {
        "id": name,
        **place_data(result, lambda year: f"places/{name}/{year}.webp"),
        "thumb": f"places/{name}/thumb.webp",
        "story": story,
        "command": command,
    }


def main(wanted: list[str]) -> None:
    index = HERE / "places.json"
    made = {place["id"]: place for place in json.loads(index.read_text("utf-8"))["places"]} if index.exists() else {}
    cache = Cache()
    with tempfile.TemporaryDirectory() as scratch:
        for place in PLACES:
            if not wanted or place[0] in wanted:
                made[place[0]] = build(place, cache, Path(scratch))
    places = [{**made[place[0]], "short": place[2]} for place in PLACES if place[0] in made]
    website = {"app": False, "globe": "./globe/globe.js", "search": "./search/worker.js", "video": "./video/video.js", "places": places}
    index.write_text(json.dumps(website, ensure_ascii=False, indent=1) + "\n", "utf-8")


if __name__ == "__main__":
    main(sys.argv[1:])
