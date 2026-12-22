"""Build one cloud-free picture out of several satellite passes.

Every Sentinel-2 pass comes with a scene classification map (SCL) that labels each 20 m pixel:
ground, water, cloud, cloud shadow and so on. For each period we:

1. read that map for each pass and keep the pixels that show the ground (`ground_mask`);
2. pick the passes that, together, see every pixel clearly a few times (`choose_passes`);
3. read their true-colour pictures and take the per-pixel median of the clear views (`median_composite`).

The median does the heavy lifting: a wisp of cloud the map missed is bright in one pass only, so it
is an outlier and drops out. Reading every pass onto one shared grid also stitches neighbouring
tiles together for free, which is why an area on a tile edge still gets a full picture.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.vrt import WarpedVRT

from .grid import Grid, overview_level

# SCL values that are not ground, from ESA's Sentinel-2 Level-2A product specification.
# The catalogue doesn't publish these classes, so they are written out here.
# We keep 2 (dark area) and 7 (unclassified): they are usually real dark ground.
NOT_GROUND = {
    0: "no data",
    1: "saturated or defective",
    3: "cloud shadow",
    8: "cloud, medium probability",
    9: "cloud, high probability",
    10: "thin cirrus",
}
SCL_RES_M = 20.0
VISUAL_RES_M = 10.0

GDAL_OPTIONS = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",  # don't list the bucket folder on every open
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif,.TIF",
    "GDAL_HTTP_MULTIRANGE": "YES",  # fetch several pieces of a file in one request
    "GDAL_HTTP_MERGE_CONSECUTIVE_RANGES": "YES",
    "GDAL_HTTP_MAX_RETRY": "4",
    "GDAL_HTTP_RETRY_DELAY": "1",
    "VSI_CACHE": "TRUE",
}


def read_on_grid(
    href: str, grid: Grid, asset_res: float, resampling: Resampling, bands: int | list[int]
) -> np.ndarray:
    """Read one remote file, warped onto our grid. Only the pieces under our area are downloaded.

    0 means "no data" in these files. We say so explicitly because the newer files don't declare it,
    and without that the black border of a tile would be blended into the picture as a dark seam.
    """
    level = overview_level(asset_res, grid.resolution)
    with rasterio.Env(**GDAL_OPTIONS):
        with rasterio.open(href, **({} if level is None else {"overview_level": level})) as src:
            with WarpedVRT(
                src,
                crs=grid.crs,
                transform=grid.transform,
                width=grid.width,
                height=grid.height,
                resampling=resampling,
                src_nodata=0,
                nodata=0,
            ) as vrt:
                return vrt.read(bands)


def ground_mask(scl: np.ndarray, grow: int = 1) -> np.ndarray:
    """True where the pass shows the ground (or water); False for cloud, shadow and no data.

    The bad area is grown by `grow` pixels in every direction, because cloud edges are soft and
    the map is coarser (20 m) than the picture (10 m): the rim around a cloud is often hazy.
    """
    bad = np.isin(scl, list(NOT_GROUND))
    for _ in range(grow):
        grown = bad.copy()
        grown[1:, :] |= bad[:-1, :]
        grown[:-1, :] |= bad[1:, :]
        grown[:, 1:] |= bad[:, :-1]
        grown[:, :-1] |= bad[:, 1:]
        bad = grown
    return ~bad


def choose_passes(masks: list[np.ndarray], want: int = 3, target: float = 0.99, max_passes: int = 6) -> list[int]:
    """Pick passes, best first, until `target` of the pixels have been seen clearly `want` times.

    "Best" means the pass that clearly sees the most pixels we still need. Picking by that instead
    of by overall clearness matters on tile edges: ten clear passes of the same half of the area
    don't help the other half at all.
    """
    if not masks:
        return []
    small = [m[::4, ::4] for m in masks]  # every 4th pixel is plenty to decide, and 16x faster
    seen = np.zeros(small[0].shape, np.uint8)
    remaining = list(range(len(masks)))
    chosen: list[int] = []
    while remaining and len(chosen) < max_passes:
        need = seen < want
        gains = [int((small[i] & need).sum()) for i in remaining]
        best = int(np.argmax(gains))
        if gains[best] == 0:
            break
        index = remaining.pop(best)
        chosen.append(index)
        seen += small[index]
        if (seen >= want).mean() >= target:
            break
    return chosen


@dataclass
class Composite:
    image: np.ndarray  # (3, height, width) uint8 RGB; 0, 0, 0 where nothing was seen at all
    passes: int
    clear: float  # share of pixels seen clearly at least once
    filled: float  # share with only cloudy views, filled from those
    empty: float  # share with no view at all


def median_composite(pictures: list[np.ndarray], masks: list[np.ndarray]) -> Composite:
    """Per-pixel median of the clear views. Pixels never seen clearly fall back to the median of
    all their views (cloudy ones too), so the frame has no holes; `filled` says how many."""
    valid = np.stack([p.max(axis=0) > 0 for p in pictures])  # (k, h, w) the pass covers this pixel
    clear = np.stack(masks) & valid
    seen_clear = clear.any(axis=0)
    seen_any = valid.any(axis=0)
    out = np.zeros(pictures[0].shape, np.uint8)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN pixels are handled below
        for band in range(out.shape[0]):  # one band at a time keeps memory low
            stack = np.stack([p[band] for p in pictures]).astype(np.float32)
            clear_median = np.nanmedian(np.where(clear, stack, np.nan), axis=0)
            any_median = np.nanmedian(np.where(valid, stack, np.nan), axis=0)
            value = np.where(seen_clear, clear_median, any_median)
            out[band] = np.clip(np.rint(np.nan_to_num(value, nan=0.0)), 0, 255).astype(np.uint8)
    # A real pixel must never be exactly black, since black means "no data" further on.
    black = (out.max(axis=0) == 0) & seen_any
    out[:, black] = 1
    return Composite(
        image=out,
        passes=len(pictures),
        clear=float(seen_clear.mean()),
        filled=float((seen_any & ~seen_clear).mean()),
        empty=float((~seen_any).mean()),
    )
