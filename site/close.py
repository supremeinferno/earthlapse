"""Make the pictures behind "Up close" on the website: `uv run python site/close.py`, or with ids to redo only those. Then
`uv run python site/build.py words` puts them into places.json.

A satellite pixel is 10 m wide, and a house is smaller than that. For some places a government gives away photos taken from
a plane, with pixels of 0.2 to 0.6 m, for some years. They are made smaller here, to pixels of a little over 1 m. Two other places are so wide that their pictures on the website have
40 m pixels: for those the satellite itself can go closer. The other places have nothing better that may be shown here.

Every picture is cut out on the map grid of the place's own pictures, so that one lies exactly on the other. In
places/<id>/close/ there is one for each year, and close.json with where it lies, when it was taken and whose it is.
"""

import io
import json
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageFilter

from earthlapse.cache import Cache
from earthlapse.grid import Grid
from earthlapse.pipeline import make_plan, make_timelapse
from earthlapse.web import picture_bytes, place_data

HERE = Path(__file__).parent
ACROSS, QUALITY = 1200, 76
AGENT = {"User-Agent": "close-pictures/1.0"}

# The United States' photos of its farmland, in the public domain. https://catalog.data.gov/dataset/national-agriculture-imagery-program-naip-imagery
NAIP = "https://planetarycomputer.microsoft.com/api"
# Spain's yearly photos from the air, CC BY 4.0 scne.es, as the service itself says.
PNOA = "https://www.ign.es/wms/pnoa-historico"

# id: from where, the middle, how far across in metres, which years, what is seen
CLOSE = {
    "stargate-abilene": ("naip", "32.5061,-99.7787", 1500, (2020, 2022, 2024), "Photos from a plane, about eight times sharper than the satellite's. Brush and fields until 2022, the first buildings in 2024."),
    "la-palma": ("pnoa", "28.6145,-17.9100", 1600, (2018, 2021, 2024), "Photos from a plane, about eight times sharper than the satellite's. The village of 2021 lies under lava in 2024."),
    "gerd": ("satellite", "11.2150,35.0930", 6000, None, "The dam itself, from the same satellite but four times sharper."),
    "egypt-new-capital": ("satellite", "30.0170,31.7540", 7000, None, "The middle of the new city, from the same satellite but four times sharper."),
}


def ask(address: str, **values: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(f"{address}?{urllib.parse.urlencode(values)}", headers=AGENT), timeout=90) as answer:
        return answer.read()


def naip(box: list[float], epsg: int, lon: float, lat: float, year: int) -> tuple[Image.Image, str]:
    """A year's photo is cut into sheets, and a place may lie on several."""
    found = json.loads(ask(f"{NAIP}/stac/v1/search", collections="naip", bbox=f"{lon - 0.02},{lat - 0.02},{lon + 0.02},{lat + 0.02}", datetime=f"{year}-01-01T00:00:00Z/{year}-12-31T23:59:59Z", limit="20"))
    whole = Image.new("RGBA", (ACROSS, ACROSS))
    for sheet in sorted(found["features"], key=lambda one: one["id"]):
        cut = ask(
            f"{NAIP}/data/v1/item/bbox/{','.join(map(str, box))}/{ACROSS}x{ACROSS}.png", collection="naip", item=sheet["id"], assets="image", asset_bidx="image|1,2,3",
            coord_crs=f"epsg:{epsg}", dst_crs=f"epsg:{epsg}", resampling="bilinear", reproject="bilinear",
        )
        part = Image.open(io.BytesIO(cut)).convert("RGBA")
        whole.paste(part, mask=part.getchannel("A").filter(ImageFilter.MinFilter(5)))  # the last pixels of a sheet are half black
    day = min(sheet["properties"]["datetime"][:10] for sheet in found["features"])
    return whole, day


def pnoa(box: list[float], epsg: int, lon: float, lat: float, year: int) -> tuple[Image.Image, str]:
    """The service tells the year of a photo, but not its day."""
    cut = ask(
        PNOA, SERVICE="WMS", VERSION="1.1.1", REQUEST="GetMap", LAYERS=f"PNOA{year}", STYLES="", SRS=f"EPSG:{epsg}", BBOX=",".join(map(str, box)),
        WIDTH=str(ACROSS), HEIGHT=str(ACROSS), FORMAT="image/png", TRANSPARENT="TRUE",
    )
    return Image.open(io.BytesIO(cut)).convert("RGBA"), str(year)


CREDITS = {
    "naip": lambda years: f"Photos: USDA NAIP {', '.join(map(str, years))}",
    "pnoa": lambda years: f"Photos: PNOA {', '.join(map(str, years))}, CC BY 4.0 scne.es",
}


def on_the_wide_picture(wide: Grid, left: float, top: float, across: float, down: float) -> list[float]:
    """Where it lies on the place's own pictures: from the left, from the top, how wide and how high, in parts of the whole."""
    width, height = wide.width * wide.resolution, wide.height * wide.resolution
    part = [(left - wide.left) / width, (wide.top - top) / height, across / width, down / height]
    assert min(part) > 0 and part[0] + part[2] < 1 and part[1] + part[3] < 1, "it reaches past the wide picture"
    return [round(one, 5) for one in part]


def make(name: str, place: dict, cache: Cache, scratch: Path) -> None:
    kind, center, side, years, story = CLOSE[name]
    lat, lon = map(float, center.split(","))
    wide = make_plan(place["title"], ",".join(map(str, place["center"])), None, place["command"].split("--size ")[1].split()[0], 2024, 2024, "1-3", cache, print).grid
    folder = HERE / "places" / name / "close"
    folder.mkdir(exist_ok=True)
    made = {}
    if kind == "satellite":
        first = place["years"][0]["year"]
        plan = make_plan(place["title"], center, None, f"{side / 1000:g}km", first, place["years"][-1]["year"], place["command"].split("--months ")[1].split()[0], cache, print)
        result = make_timelapse(plan, cache, print, out=scratch / f"{name}.webp", width=64)
        grid = plan.grid
        assert grid.epsg == wide.epsg and not result.washed_out and len(result.shown) == len(plan.years)
        box = on_the_wide_picture(wide, grid.left, grid.top, grid.width * grid.resolution, grid.height * grid.resolution)
        for year, rgb in zip(result.shown, result.pictures):
            made[year] = picture_bytes(rgb, ACROSS, QUALITY)
        about = {key: value for key, value in place_data(result, lambda year: f"places/{name}/close/{year}.webp").items() if key in ("size_km", "pixel_m", "shape", "months", "years", "credit")}
    else:
        from rasterio.warp import transform

        (x,), (y,) = transform("EPSG:4326", wide.crs, [lon], [lat])
        left, top = round(x - side / 2), round(y + side / 2)
        taken = []
        for year in years:
            photo, day = {"naip": naip, "pnoa": pnoa}[kind]([left, top - side, left + side, top], wide.epsg, lon, lat, year)
            assert photo.getextrema()[3][0] == 255 and photo.convert("L").getextrema()[1] > 100, f"{name} {year}: a part of the photo is missing"
            buffer = io.BytesIO()
            photo.convert("RGB").save(buffer, "WEBP", quality=QUALITY, method=6)
            made[year] = buffer.getvalue()
            taken.append({"year": year, "picture": f"places/{name}/close/{year}.webp", "taken": day})
        box = on_the_wide_picture(wide, left, top, side, side)
        about = {"size_km": [side / 1000, side / 1000], "pixel_m": round(side / ACROSS, 2), "shape": [ACROSS, ACROSS], "months": "", "years": taken, "credit": CREDITS[kind](years)}
    for old in folder.glob("*.webp"):
        old.unlink()
    for year, picture in made.items():
        (folder / f"{year}.webp").write_bytes(picture)
    (folder / "close.json").write_text(json.dumps({"kind": "photos" if years else "satellite", "story": story, "box": box, **about}, ensure_ascii=False, indent=1) + "\n", "utf-8")
    print(name, box, {year: f"{len(picture) // 1000} KB" for year, picture in made.items()})


if __name__ == "__main__":
    places = {place["id"]: place for place in json.loads((HERE / "places.json").read_text("utf-8"))["places"]}
    with tempfile.TemporaryDirectory() as folder:
        for wanted in sys.argv[1:] or CLOSE:
            make(wanted, places[wanted], Cache(), Path(folder))
