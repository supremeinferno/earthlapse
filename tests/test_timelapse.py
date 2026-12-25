import numpy as np
import pytest

import earthlapse.timelapse as timelapse
from earthlapse.cache import Cache
from earthlapse.grid import make_grid
from earthlapse.pipeline import STAGES
from earthlapse.place import Area
from earthlapse.stac import Scene
from earthlapse.timelapse import Progress, build_years, combine_tiles


def tile(scene_id, date, scl):
    scene = Scene(scene_id, "sentinel-2-c1-l2a", date, scene_id.split("_")[1][-5:], 0.0, "https://x/TCI.tif", "https://x/SCL.tif")
    return scene, np.array(scl, np.uint8)


def test_one_moment_on_two_tiles_is_one_pass():
    # As at the Mumbai Coastal Road: Sentinel-2B on 3 January 2018, cut into tiles of two UTM zones.
    west = tile("S2B_T42QZG_20180103T055330_L2A", "2018-01-03", [[4, 4, 0]])
    east = tile("S2B_T43QBB_20180103T055330_L2A", "2018-01-03", [[9, 4, 5]])
    later = tile("S2B_43QBB_20180222_0_L2A", "2018-02-22", [[4, 4, 4]])
    other_satellite = tile("S2A_T43QBB_20180103T053010_L2A", "2018-01-03", [[4, 4, 4]])
    passes = combine_tiles([west, east, later, other_satellite], grow=0)
    assert [[scene.id for scene in p.scenes] for p in passes] == [
        [west[0].id, east[0].id],
        [later[0].id],
        [other_satellite[0].id],
    ]
    together = passes[0]
    assert together.date == "2018-01-03"
    assert together.scl.tolist() == [[4, 4, 5]]  # the west tile on top; the east one fills its gap
    assert together.mask.tolist() == [[True, True, True]]  # the east tile's cloud is under the west tile


def test_a_tile_that_adds_nothing_is_left_out_of_its_pass():
    first = tile("S2A_T43QBA_20240110T053000_L2A", "2024-01-10", [[4, 4]])
    copy = tile("S2A_T43QBB_20240110T053000_L2A", "2024-01-10", [[4, 4]])
    nothing = tile("S2B_T43QBA_20240115T053000_L2A", "2024-01-15", [[0, 0]])
    passes = combine_tiles([first, copy, nothing], grow=0)
    assert [[scene.id for scene in p.scenes] for p in passes] == [[first[0].id]]


BOX = Area("Test Place", 31.70, 30.00, 31.73, 30.03)
SAND = (4000, 3000, 1800)  # reflects more than 25% of red and green light: cut off in the ready-made picture
TOWN = (1500, 1400, 1200)


class Stages(Progress):
    def __init__(self):
        super().__init__()
        self.seen = []

    def begin(self, stage, total):
        self.seen.append(stage)
        super().begin(stage, total)


def build(monkeypatch, tmp_path, ground, failures=None):
    """Two years over one box: `ground` gives each year's red, green and blue values. The left tenth is dark road.
    `failures` says how many times reading something of a year fails before it works: {("visual", 2021): 1}."""
    failures = dict(failures or {})
    grid = make_grid(BOX)
    read = []

    def fake_scenes(bbox, start, end, cache):
        name = f"S2A_T36RUU_{start.year}0401T083000_L2A"
        return [Scene(name, "sentinel-2-c1-l2a", f"{start.year}-04-01", "36RUU", 0.0, "https://x/TCI.tif", "https://x/SCL.tif")]

    def fake_read(scene, asset, grid, cache):
        read.append(asset)
        shape = (grid.height, grid.width)
        failure = asset, int(scene.date[:4])
        if failures.get(failure, 0) > 0:
            failures[failure] -= 1
            return None
        if asset == "scl":
            return np.full(shape, 5, np.uint8)
        values = np.empty((3, *shape), np.uint16)
        values[:] = np.array(ground[int(scene.date[:4])])[:, None, None]
        values[:, :, : grid.width // 10] = 900
        if asset == "colour":
            return values + 1000  # like most files, with 1000 added
        return np.clip(1 + values * (254 / 2500), 0, 255).astype(np.uint8)

    monkeypatch.setattr(timelapse, "find_scenes", fake_scenes)
    monkeypatch.setattr(timelapse, "_read", fake_read)
    progress = Stages()
    years = sorted(ground)
    frames = build_years(BOX, grid, years, (3, 5), Cache(root=tmp_path), lambda line: None, progress=progress)
    assert set(progress.seen) <= set(STAGES)  # or the agent would be told 0%
    return frames, read


def test_a_desert_is_made_from_the_bands_in_every_year(monkeypatch, tmp_path):
    frames, _ = build(monkeypatch, tmp_path, {2020: SAND, 2021: TOWN})  # by 2021 the sand is built over
    assert all(frame.composite.full_range for frame in frames)  # both years, or colours would jump
    red, green, blue = frames[0].composite.image[:, 5, -5]
    assert red > green > 255 > blue  # nothing cut off, so the sand keeps its colour
    assert red / blue == pytest.approx(SAND[0] / SAND[2], rel=0.02)


def test_other_places_never_download_the_bands(monkeypatch, tmp_path):
    frames, read = build(monkeypatch, tmp_path, {2020: TOWN, 2021: TOWN})
    assert "colour" not in read
    assert not any(frame.composite.full_range for frame in frames)


def test_one_bright_year_isnt_a_desert(monkeypatch, tmp_path):
    # Stargate's data centre in Texas: a big bright building site, but only in the last years.
    frames, read = build(monkeypatch, tmp_path, {2019: TOWN, 2020: TOWN, 2021: SAND})
    assert "colour" not in read
    assert not any(frame.composite.full_range for frame in frames)


@pytest.mark.parametrize("asset", ["scl", "visual", "colour"])
def test_what_a_slow_connection_dropped_is_asked_for_once_more(monkeypatch, tmp_path, asset):
    frames, _ = build(monkeypatch, tmp_path, {2020: SAND, 2021: SAND}, failures={(asset, 2021): 1})
    assert all(frame.composite.full_range for frame in frames)


@pytest.mark.parametrize("asset", ["scl", "visual"])
def test_a_year_that_couldnt_be_downloaded_doesnt_blame_the_clouds(monkeypatch, tmp_path, asset):
    frames, _ = build(monkeypatch, tmp_path, {2020: TOWN, 2021: TOWN}, failures={(asset, 2021): 99})
    assert frames[0].composite and not frames[1].composite
    assert frames[1].note == "its pictures couldn't be downloaded, so try again"


def test_if_one_years_bands_cant_be_read_no_year_uses_them(monkeypatch, tmp_path):
    # Khavda on a slow connection: three of eight years came out grey between brown ones.
    frames, _ = build(monkeypatch, tmp_path, {2020: SAND, 2021: SAND}, failures={("colour", 2021): 99})
    assert [frame.composite.image[:, 5, -5].tolist() for frame in frames] == [[255, 255, 183]] * 2
    assert not any(frame.composite.full_range for frame in frames)
