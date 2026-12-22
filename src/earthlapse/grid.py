"""The one pixel grid every frame is drawn on, so the frames line up exactly."""

from __future__ import annotations

import math
from dataclasses import dataclass

from rasterio.transform import Affine
from rasterio.warp import transform_bounds

from .place import Area

SENTINEL2_RES_M = 10  # Sentinel-2's sharpest bands have 10 m pixels
MAX_PIXELS = 1200  # longest side; past this we use coarser pixels so runs stay quick


@dataclass(frozen=True)
class Grid:
    """A north-up grid in a UTM zone: top-left corner, pixel size in metres, and size in pixels."""

    epsg: int
    left: float
    top: float
    resolution: float
    width: int
    height: int

    @property
    def crs(self) -> str:
        return f"EPSG:{self.epsg}"

    @property
    def transform(self) -> Affine:
        return Affine(self.resolution, 0.0, self.left, 0.0, -self.resolution, self.top)

    def signature(self) -> str:
        """Everything that decides which pixels a read returns, for cache keys."""
        return f"{self.epsg}:{self.left}:{self.top}:{self.resolution}:{self.width}x{self.height}"

    def coarser(self, factor: int) -> Grid:
        """The same corner on pixels `factor` times bigger. A partial big pixel at the right or
        bottom edge is dropped, so every big pixel covers exactly `factor` x `factor` small ones."""
        if factor == 1:
            return self
        return Grid(self.epsg, self.left, self.top, self.resolution * factor, self.width // factor, self.height // factor)


def utm_epsg(lat: float, lon: float) -> int:
    """EPSG code of the UTM zone at a point: metres on the ground, little distortion nearby."""
    zone = min(int((lon + 180) // 6) + 1, 60)
    return (32600 if lat >= 0 else 32700) + zone


def resolution_for(longest_m: float, max_pixels: int = MAX_PIXELS) -> int:
    """10 m pixels if they fit, else 20, 40, 80 m... (each step matches a zoom level stored in the files)."""
    res = SENTINEL2_RES_M
    while longest_m / res > max_pixels:
        res *= 2
    return res


def make_grid(area: Area, max_pixels: int = MAX_PIXELS) -> Grid:
    lat, lon = area.center
    epsg = utm_epsg(lat, lon)
    left, bottom, right, top = transform_bounds("EPSG:4326", f"EPSG:{epsg}", *area.bbox, densify_pts=21)
    res = resolution_for(max(right - left, top - bottom), max_pixels)
    # Snap outwards to whole pixels. Sentinel-2 tiles start on whole multiples of 10 m in their UTM
    # zone, so a snapped grid in the same zone takes their pixels as they are, with no resampling blur.
    left = math.floor(left / res) * res
    bottom = math.floor(bottom / res) * res
    right = math.ceil(right / res) * res
    top = math.ceil(top / res) * res
    width = int(round((right - left) / res))
    height = int(round((top - bottom) / res))
    return Grid(epsg, left, top, float(res), width, height)


def overview_level(asset_res: float, grid_res: float) -> int | None:
    """Which zoomed-out copy inside a file to read: None is full detail, 0 is half, 1 a quarter...

    Reading the copy closest to our pixel size downloads far less than reading full detail.
    """
    factor = grid_res / asset_res
    if factor < 2:
        return None
    return int(math.log2(factor)) - 1
