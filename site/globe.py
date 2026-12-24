"""Make the pictures of the website's globe: `uv run python site/globe.py`.

The Earth is NASA's Blue Marble (July), with a sharper piece around each place for the flight down to it:
run this again after adding a place to build.py. The clouds are those of one real day, 22 September 2026,
taken out of the pictures of two weather satellites, which NASA's Global Imagery Browse Services (GIBS) hand
out. NASA asks to be named for both; the page and the README do that.
"""

import io
import math
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
from build import PLACES
from PIL import Image, ImageFilter

HERE = Path(__file__).parent / "globe"
EARTH = (
    "https://assets.science.nasa.gov/content/dam/science/esd/eo/images/bmng/bmng-topography-bathymetry/"
    "july/world.topo.bathy.200407.3x21600x10800.jpg"
)
AROUND = 8  # degrees to each side of a place, as in globe.js


def download(url: str) -> Image.Image:
    with urllib.request.urlopen(url, timeout=120) as response:
        return Image.open(io.BytesIO(response.read())).convert("RGB")


def whole_earth(satellite: str, day: str) -> Image.Image:
    return download("https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi?" + urllib.parse.urlencode({
        "SERVICE": "WMS", "VERSION": "1.1.1", "REQUEST": "GetMap", "SRS": "EPSG:4326", "BBOX": "-180,-90,180,90",
        "WIDTH": 2048, "HEIGHT": 1024, "FORMAT": "image/jpeg", "TIME": day,
        "LAYERS": f"VIIRS_{satellite}_CorrectedReflectance_TrueColor",
    }))


def between(low: float, high: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - low) / (high - low), 0, 1)
    return t * t * (3 - 2 * t)


def cloud_cover(day: str) -> np.ndarray:
    """How much cloud hides the ground, from 0 to 1."""
    covers = []
    for satellite in ("NOAA20", "NOAA21"):
        rgb = np.asarray(whole_earth(satellite, day), dtype=np.float32) / 255
        low, high = rgb.min(axis=2), rgb.max(axis=2)
        grey = 1 - between(0.10, 0.30, (high - low) / np.maximum(high, 0.001))  # sand is as bright, but not grey
        covers.append(between(0.38, 0.95, low) * grey)
    # The sun's glint on the sea is as bright too, but it is somewhere else in each satellite's picture.
    return np.minimum(*covers)


def clouds() -> Image.Image:
    # A day's pictures go once round, from the date line to the date line. By then a day has passed, and it is
    # the next day's clouds that fit the ones they started with: go over to those on the last degrees.
    share = between(0.92, 1, np.linspace(0, 1, 2048))
    cover = cloud_cover("2026-09-22") * (1 - share) + cloud_cover("2026-09-23") * share

    # The satellites don't see the poles: from 78 degrees on, go over to what the last rows have on average.
    count = cover.shape[0]
    latitude = 90 - 180 * (np.arange(count) + 0.5) / count
    for pole in (latitude > 0, latitude < 0):
        edge = pole & (np.abs(latitude) > 74) & (np.abs(latitude) < 78)
        far = between(76, 81, np.abs(latitude)) * pole
        cover = cover * (1 - far[:, None]) + cover[edge].mean() * far[:, None]
    return Image.fromarray((cover * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.8))


def piece(earth: Image.Image, lat: float, lon: float) -> Image.Image:
    """The ground around a place. Further from the equator it takes more degrees to the side."""
    pixels = earth.width / 360
    up, side = AROUND * pixels, AROUND / math.cos(math.radians(lat)) * pixels
    x, y = (lon + 180) * pixels, (90 - lat) * pixels
    wide = Image.new("RGB", (earth.width * 2, round(2 * up)))  # twice round, for a place next to the date line
    row = earth.crop((0, round(y - up), earth.width, round(y - up) + wide.height))
    wide.paste(row, (0, 0))
    wide.paste(row, (earth.width, 0))
    x += earth.width if x < side else 0
    return wide.crop((round(x - side), 0, round(x + side), wide.height)).resize((768, 768), Image.Resampling.LANCZOS)


def main() -> None:
    (HERE / "near").mkdir(parents=True, exist_ok=True)
    Image.MAX_IMAGE_PIXELS = None  # NASA's picture is larger than Pillow expects of an honest one
    earth = download(EARTH)
    for width in (2048, 4096):
        earth.resize((width, width // 2), Image.Resampling.LANCZOS).save(HERE / f"earth-{width}.webp", quality=72, method=6)
    for name, _, _, center, *_ in PLACES:
        piece(earth, *map(float, center.split(","))).save(HERE / "near" / f"{name}.webp", quality=66, method=6)
    clouds().save(HERE / "clouds.webp", quality=40, method=6)
    for path in sorted(HERE.rglob("*.webp")):
        print(f"{path.relative_to(HERE)}: {path.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
