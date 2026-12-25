"""Build one cloud-free picture out of several satellite passes.

Every Sentinel-2 pass comes with a scene classification map (SCL) that labels each 20 m pixel:
ground, water, cloud, cloud shadow and so on. For each period we:

1. read that map for each pass and keep the pixels that show the ground (`ground_mask`);
2. pick the passes that, together, see every pixel clearly a few times (`choose_passes`);
3. read their true-colour pictures and take the per-pixel median of the clear views (`median_composite`).

The median does the heavy lifting: a wisp of cloud the map missed is bright in one pass only, so it
is an outlier and drops out. Reading every pass onto one shared grid also stitches neighbouring
tiles together for free, which is why an area on a tile edge still gets a full picture.

A pass is what one satellite saw on one day. Where two tiles overlap, that moment is in both, so
their maps and pictures are laid together into one view first (`overlay`): counted twice, a wisp
the map missed would be in two views of three and win the median.
"""

from __future__ import annotations

import warnings
from collections.abc import Callable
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
    # Seconds. Without these a connection that has gone silent is waited for without end; now it is
    # given up, and the file is asked for again.
    "GDAL_HTTP_CONNECTTIMEOUT": "20",
    "GDAL_HTTP_LOW_SPEED_TIME": "20",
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


SNOW = 11  # the scene classification's "snow or ice" class
WATER_RES_M = 20.0  # water is measured on pixels no finer than the cloud map's: finer only adds download


@dataclass
class Water:
    """Open water inside the box in one period."""

    km2: float  # each pixel counted by the share of its clear views that showed water
    unseen_km2: float  # never seen clearly (cloud every time, or outside every pass): could be anything
    box_km2: float
    pixel_m: float


def water_view(bands: np.ndarray, mask: np.ndarray, snow: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Where one pass sees clearly, and where it shows open water, from its green and near-infrared bands.

    Water gives back more green light than near-infrared; plants, soil, rock and roofs the opposite
    (the normalized difference water index is above zero, McFeeters 1996). We compare the two raw
    values and nothing else, on purpose: newer files add 1000 to every value in both bands, which
    leaves their difference, and so this test, the same in every year. A cut-off anywhere but zero
    would shift between years. Snow and ice pass the test too, so `snow` is never water.
    """
    green, nir = bands[0], bands[1]
    clear = mask & (green > 0) & (nir > 0)  # 0 is "no data" in these files
    return clear, clear & (green > nir) & ~snow


def water_area(views: list[tuple[np.ndarray, np.ndarray]], pixel_m: float) -> Water:
    """km² of open water from several passes' `water_view`s.

    A pixel counts by the share of its clear views that showed water: water in 2 views of 3 is
    two-thirds. So the tide, or one bad view, moves a pixel part of the way instead of all of it.
    """
    seen_count = np.zeros(views[0][0].shape, np.float32)
    wet_count = np.zeros(views[0][0].shape, np.float32)
    for clear, wet in views:
        seen_count += clear
        wet_count += wet
    seen = seen_count > 0
    km2 = pixel_m * pixel_m / 1e6
    return Water(
        km2=float((wet_count[seen] / seen_count[seen]).sum() * km2),
        unseen_km2=float((~seen).sum() * km2),
        box_km2=float(seen.size * km2),
        pixel_m=pixel_m,
    )


def coarsen(mask: np.ndarray, factor: int) -> np.ndarray:
    """`mask` on pixels `factor` times bigger: True only where every small pixel under it is True.
    A partial big pixel at the right or bottom edge is dropped, as `Grid.coarser` drops it."""
    if factor == 1:
        return mask
    height, width = mask.shape[0] // factor, mask.shape[1] // factor
    return mask[: height * factor, : width * factor].reshape(height, factor, width, factor).all(axis=(1, 3))


def overlay(layers: list[np.ndarray], has_data: Callable[[np.ndarray], np.ndarray]) -> tuple[np.ndarray, list[int]]:
    """Lay one moment's tiles together: each pixel comes from the first layer, in the order given,
    that has data there. Returns the result and the layers it took pixels from.

    A pixel's bands all come from one layer. That matters for water: the test compares a tile's green
    with its own near-infrared, and two tiles of one moment can carry different offsets.
    """
    out = layers[0].copy()
    have = has_data(layers[0])
    used = [0] if have.any() else []
    for index, layer in enumerate(layers[1:], start=1):
        take = has_data(layer) & ~have
        if take.any():
            out[..., take] = layer[..., take]
            have |= take
            used.append(index)
    return out, used


def choose_passes(
    masks: list[np.ndarray],
    want: int = 3,
    target: float = 0.99,
    max_passes: int = 6,
    covered: list[np.ndarray] | None = None,
    uncovered: float = 0.005,
) -> list[int]:
    """Pick passes, best first, until `target` of the pixels have been seen clearly `want` times.

    "Best" means the pass that clearly sees the most pixels we still need. Picking by that instead
    of by overall clearness matters on tile edges: ten clear passes of the same half of the area
    don't help the other half at all.

    `max_passes` bounds the downloads. But on a big area the cap can come before the passes chosen
    have reached every part of it: a strip that only a third tile covers would come out black. So
    with `covered` (where each pass has data at all, cloudy or not), past the cap we keep adding a
    pass for parts that no chosen pass covers, preferring one that sees them clearly, while it adds
    more than `uncovered` of the area, and never past three times the cap. Parts that are covered
    but cloudy get no extra pass: they are filled from their cloudy views, as before.
    """
    if not masks:
        return []
    small = [m[::4, ::4] for m in masks]  # every 4th pixel is plenty to decide, and 16x faster
    reach = [c[::4, ::4] for c in covered] if covered is not None else None
    seen = np.zeros(small[0].shape, np.uint8)
    reached = np.zeros(small[0].shape, bool)
    remaining = list(range(len(masks)))
    chosen: list[int] = []
    while remaining and len(chosen) < (max_passes if reach is None else 3 * max_passes):
        if len(chosen) < max_passes:
            need = seen < want
            gains = [int((small[i] & need).sum()) for i in remaining]
            best = int(np.argmax(gains))
            if gains[best] == 0:
                break
        else:
            missing = ~reached  # no chosen pass has any data here
            adds = [int((reach[i] & missing).sum()) for i in remaining]
            gains = [add + int((small[i] & missing).sum()) for add, i in zip(adds, remaining)]  # clear counts double
            best = int(np.argmax(gains))
            if adds[best] <= uncovered * missing.size:
                break
        index = remaining.pop(best)
        chosen.append(index)
        seen += small[index]
        if reach is not None:
            reached |= reach[index]
        if (seen >= want).mean() >= target:
            break
    return chosen


# The ready-made picture turns 0 to 25% of light reflected into 1 to 255, and anything brighter is 255.
# In the bands, 25% is 2500; most files have 1000 added to every value, and the catalogue's note on
# which ones do is wrong for some, so `picture_from_bands` finds out by comparing the two.
LEVELS_PER_STEP = 254 / 2500
BAND_OFFSETS = (0, 1000)
CLIPPED = 250  # as good as cut off: some files' brightest pixels say 253 or 254


def lost_colour(picture: np.ndarray) -> float:
    """Share of the picture whose colour is lost because its brightest parts were cut off.

    Desert sand reflects more than 25% of red and green light but less of blue, so in the ready-made
    picture red and green stop at 255 and tan sand comes out yellow. Snow and cloud are cut off in all
    three colours, and stay white as they should, so they don't count.
    """
    valid = picture.max(axis=0) > 0
    clipped = picture >= CLIPPED
    lost = clipped.any(axis=0) & ~clipped.all(axis=0)
    return float(lost[valid].mean()) if valid.any() else 0.0


def picture_from_bands(bands: np.ndarray, picture: np.ndarray) -> np.ndarray:
    """The same picture as the ready-made one, on the same scale, but with nothing cut off at 255.

    `bands` are one tile's red, green and blue (16-bit), `picture` its ready-made picture. Comparing
    them where the picture isn't cut off shows whether these bands have the extra 1000. A band can
    also be 0 ("no data") on very dark water that the picture does show: there the picture stays.
    """
    usable = (bands > 0).all(axis=0)
    sample = usable & (picture > 5) & (picture < CLIPPED)
    if np.count_nonzero(sample) < 100:
        return picture.astype(np.float32)  # nothing to compare with, so keep what we know is right
    levels = [1 + (bands.astype(np.float32) - offset) * LEVELS_PER_STEP for offset in BAND_OFFSETS]
    best = min(levels, key=lambda level: float(np.median(np.abs(level[sample] - picture[sample]))))
    seen = picture.max(axis=0) > 0
    return np.where(seen, np.where(usable, np.maximum(best, 1.0), picture), 0.0).astype(np.float32)


@dataclass
class Composite:
    image: np.ndarray  # (3, height, width) RGB; 0, 0, 0 where nothing was seen at all. uint8, or
    # float32 on the same scale but past 255, when it was made from the bands (see `lost_colour`)
    passes: int
    clear: float  # share of pixels seen clearly at least once
    filled: float  # share with only cloudy views, filled from those
    empty: float  # share with no view at all

    @property
    def full_range(self) -> bool:
        """Made from the bands because the ground is too bright for the ready-made pictures."""
        return self.image.dtype != np.uint8


def median_composite(pictures: list[np.ndarray], masks: list[np.ndarray]) -> Composite:
    """Per-pixel median of the clear views. Pixels never seen clearly fall back to the median of
    all their views (cloudy ones too), so the frame has no holes; `filled` says how many."""
    valid = np.stack([p.max(axis=0) > 0 for p in pictures])  # (k, h, w) the pass covers this pixel
    clear = np.stack(masks) & valid
    seen_clear = clear.any(axis=0)
    seen_any = valid.any(axis=0)
    out = np.zeros(pictures[0].shape, pictures[0].dtype)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN pixels are handled below
        for band in range(out.shape[0]):  # one band at a time keeps memory low
            stack = np.stack([p[band] for p in pictures]).astype(np.float32)
            clear_median = np.nanmedian(np.where(clear, stack, np.nan), axis=0)
            any_median = np.nanmedian(np.where(valid, stack, np.nan), axis=0)
            value = np.where(seen_clear, clear_median, any_median)
            value = np.nan_to_num(value, nan=0.0)
            out[band] = np.clip(np.rint(value), 0, 255) if out.dtype == np.uint8 else value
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
