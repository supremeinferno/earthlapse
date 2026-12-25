import http.server
import itertools
import re
import socketserver
import threading

import numpy as np
import pytest
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import from_origin

from earthlapse.composite import (
    GDAL_OPTIONS,
    choose_passes,
    coarsen,
    ground_mask,
    lost_colour,
    median_composite,
    overlay,
    picture_from_bands,
    read_on_grid,
    water_area,
    water_view,
)
from earthlapse.grid import make_grid
from earthlapse.place import square_around


def test_a_connection_that_goes_silent_is_asked_again(tmp_path, monkeypatch):
    picture = tmp_path / "picture.tif"
    noise = np.random.default_rng(1).integers(1, 255, (512, 512), np.uint8)
    place = {"crs": "EPSG:32643", "transform": from_origin(632_000, 3_360_000, 10, 10)}
    with rasterio.open(picture, "w", driver="GTiff", width=512, height=512, count=1, dtype="uint8", tiled=True, **place) as file:
        file.write(noise, 1)
    data, questions = picture.read_bytes(), itertools.count(1)
    silent, over = threading.Event(), threading.Event()

    class Server(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if next(questions) == 2:
                silent.set()
                over.wait(60)  # and never answers this one
                return
            first, last = map(int, re.match(r"bytes=(\d+)-(\d+)", self.headers["Range"]).groups())
            piece = data[first : last + 1]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {first}-{first + len(piece) - 1}/{len(data)}")
            self.send_header("Content-Length", str(len(piece)))
            self.end_headers()
            self.wfile.write(piece)

        def do_HEAD(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()

        def log_message(self, *args):
            pass

    patience = int(GDAL_OPTIONS["GDAL_HTTP_LOW_SPEED_TIME"])
    monkeypatch.setitem(GDAL_OPTIONS, "GDAL_HTTP_LOW_SPEED_TIME", str(patience // 20))
    grid = make_grid(square_around(30.33, 76.40, 4_000, "Patiala"))
    read = []
    # On GitHub's Macs, looking up a name or an address can take half a minute. So this is not an HTTPServer,
    # which looks up its own, the address is one that needs no lookup, and the clock starts at the silence.
    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Server) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        address = f"http://localhost:{server.server_address[1]}/picture.tif"
        work = threading.Thread(target=lambda: read.append(read_on_grid(address, grid, 10, Resampling.nearest, 1)), daemon=True)
        work.start()
        asked = silent.wait(100)
        work.join(30)  # not without end, should the options stop working
        over.set()
        server.shutdown()
    assert asked and read and read[0].any() and next(questions) > 3


def test_ground_mask_drops_a_cloud_and_grows_it():
    scl = np.full((7, 7), 4, np.uint8)  # vegetation everywhere
    scl[3, 3] = 9  # one cloud pixel
    assert ground_mask(scl, grow=0).sum() == 48
    mask = ground_mask(scl, grow=1)
    assert not mask[3, 3] and not mask[2, 3] and not mask[3, 4]
    assert mask[1, 1]
    assert mask.sum() == 49 - 5  # the cloud plus its four neighbours


def test_ground_mask_keeps_dark_ground_water_and_snow():
    assert ground_mask(np.array([[2, 4, 5, 6, 7, 11]], np.uint8), grow=0).all()
    assert not ground_mask(np.array([[0, 1, 3, 8, 9, 10]], np.uint8), grow=0).any()


def test_choose_passes_covers_both_halves_of_a_tile_edge():
    left = np.zeros((40, 40), bool)
    left[:, :20] = True
    right = ~left
    picked = choose_passes([left, left, left, left, right, right, right], want=3, max_passes=6)
    assert sorted(picked) == [0, 1, 2, 4, 5, 6]  # three of each half, never a fourth left


def test_choose_passes_stops_once_everything_is_covered():
    full = np.ones((20, 20), bool)
    assert len(choose_passes([full] * 10, want=3)) == 3


def test_past_the_cap_only_parts_no_pass_covers_get_another_pass():
    # A big box over four tiles: the cap of 2 is spent on the first quarter, but the other three
    # still get one pass each. No quarter gets a second, since the cap is already spent.
    quarters = []
    for top, left in [(0, 0), (0, 20), (20, 0), (20, 20)]:
        mask = np.zeros((40, 40), bool)
        mask[top : top + 20, left : left + 20] = True
        quarters += [mask, mask]
    assert choose_passes(quarters, want=3, max_passes=2, covered=quarters) == [0, 1, 2, 4, 6]
    assert choose_passes(quarters, want=3, max_passes=2) == [0, 1]  # without coverage: the cap holds


def test_past_the_cap_cloud_gets_no_extra_pass():
    # Both passes cover everything; the first is cloudy on the right. That's cloud, not a gap, so
    # the cap holds and the right is filled from its cloudy view, even though pass 1 is clear there.
    left = np.zeros((40, 40), bool)
    left[:, :20] = True
    everywhere = np.ones((40, 40), bool)
    assert choose_passes([left, ~left], want=1, max_passes=1, covered=[everywhere, everywhere]) == [0]


def test_past_the_cap_a_sliver_too_small_to_matter_is_left():
    most = np.ones((80, 80), bool)
    most[0, 0] = False  # one of the 400 pixels the choice looks at: 0.25% of the area
    sliver = ~most
    assert choose_passes([most, sliver], want=1, max_passes=1, covered=[most, sliver]) == [0]


def test_choose_passes_ignores_passes_that_add_nothing():
    empty = np.zeros((20, 20), bool)
    assert choose_passes([empty, empty]) == []
    assert choose_passes([]) == []


def test_median_ignores_views_the_map_calls_cloudy():
    ground = np.full((3, 4, 4), 100, np.uint8)
    cloud = np.full((3, 4, 4), 250, np.uint8)
    clear, cloudy = np.ones((4, 4), bool), np.zeros((4, 4), bool)
    composite = median_composite([ground, ground.copy(), cloud], [clear, clear, cloudy])
    assert (composite.image == 100).all()
    assert composite.clear == 1.0 and composite.filled == 0.0


def test_median_rejects_a_cloud_the_map_missed():
    pictures = [np.full((3, 2, 2), v, np.uint8) for v in (100, 104, 240)]  # the 240 is an unflagged cloud
    composite = median_composite(pictures, [np.ones((2, 2), bool)] * 3)
    assert (composite.image == 104).all()


def test_pixels_never_seen_clearly_are_filled_and_counted():
    picture = np.full((3, 2, 2), 200, np.uint8)
    mask = np.ones((2, 2), bool)
    mask[0, 0] = False
    composite = median_composite([picture], [mask])
    assert composite.image[:, 0, 0].tolist() == [200, 200, 200]
    assert composite.filled == 0.25 and composite.clear == 0.75 and composite.empty == 0.0


def test_no_data_stays_black_and_counts_as_empty():
    picture = np.full((3, 2, 2), 90, np.uint8)
    picture[:, 1, 1] = 0
    composite = median_composite([picture], [np.ones((2, 2), bool)])
    assert composite.image[:, 1, 1].tolist() == [0, 0, 0]
    assert composite.empty == 0.25


def test_water_is_greener_than_near_infrared_whatever_offset_the_files_add():
    green = np.array([[900, 300], [800, 0]], np.uint16)
    nir = np.array([[200, 1500], [700, 50]], np.uint16)
    snow = np.array([[False, False], [True, False]])
    clear, wet = water_view(np.stack([green, nir]), np.ones((2, 2), bool), snow)
    assert clear.tolist() == [[True, True], [True, False]]  # 0 is no data
    assert wet.tolist() == [[True, False], [False, False]]  # snow is greener too, but never water
    # Newer files add 1000 to both bands: the answer must not move.
    _, shifted = water_view(np.stack([green + 1000, nir + 1000]), np.ones((2, 2), bool) & (green > 0), snow)
    assert shifted.tolist() == wet.tolist()


def test_water_area_shares_each_pixel_between_its_clear_views():
    clear_all = np.ones((2, 2), bool)
    views = [
        (clear_all, np.array([[True, True], [False, False]])),
        (clear_all, np.array([[True, False], [False, False]])),
        (np.array([[True, True], [True, False]]), np.array([[True, False], [False, False]])),
    ]
    water = water_area(views, pixel_m=1000)  # 1 km pixels, so km² read as pixel counts
    assert water.km2 == pytest.approx(1 + 1 / 3)  # top-left water every time; top-right once in three
    assert water.unseen_km2 == 0 and water.box_km2 == 4
    cloudy = water_area([(np.array([[True, False], [False, False]]), np.zeros((2, 2), bool))], pixel_m=20)
    assert cloudy.unseen_km2 == pytest.approx(3 * 0.0004) and cloudy.km2 == 0


def test_coarsen_keeps_a_big_pixel_clear_only_if_all_its_small_ones_are():
    mask = np.ones((5, 4), bool)
    mask[0, 1] = False
    assert coarsen(mask, 2).tolist() == [[False, True], [True, True]]  # the odd fifth row is dropped
    assert coarsen(mask, 1) is mask


def test_overlay_takes_each_pixel_from_the_first_layer_with_data():
    top = np.array([[5, 0, 0]], np.uint8)
    middle = np.array([[7, 8, 0]], np.uint8)
    bottom = np.array([[9, 9, 9]], np.uint8)
    laid, used = overlay([top, middle, bottom], lambda layer: layer > 0)
    assert laid.tolist() == [[5, 8, 9]] and used == [0, 1, 2]
    _, used = overlay([bottom, top], lambda layer: layer > 0)
    assert used == [0]  # the second adds nothing, so its picture never needs reading


def test_overlay_takes_all_of_a_pixels_bands_from_one_layer():
    # Two tiles of one moment can carry different offsets: never pair one's green with the other's near-infrared.
    half = np.array([[[1100]], [[0]]], np.uint16)  # green, but no near-infrared
    whole = np.array([[[900]], [[950]]], np.uint16)
    laid, used = overlay([half, whole], lambda layer: (layer[0] > 0) & (layer[1] > 0))
    assert laid[:, 0, 0].tolist() == [900, 950] and used == [1]


def flat(red, green, blue, dtype):
    return np.stack([np.full((20, 20), value, dtype) for value in (red, green, blue)])


def test_sand_loses_its_colour_in_the_ready_made_picture_but_snow_and_towns_dont():
    assert lost_colour(flat(255, 255, 180, np.uint8)) == 1.0  # tan sand, now yellow
    assert lost_colour(flat(255, 255, 255, np.uint8)) == 0.0  # snow and cloud are white anyway
    assert lost_colour(flat(120, 110, 90, np.uint8)) == 0.0
    assert lost_colour(np.zeros((3, 20, 20), np.uint8)) == 0.0  # no data at all


@pytest.mark.parametrize("added", [0, 1000])
def test_bands_give_the_same_picture_without_the_cut_whether_or_not_1000_was_added(added):
    light = np.linspace(100, 6000, 400).reshape(20, 20)
    bands = np.stack([light, light * 0.8, light * 0.5]).astype(np.uint16)
    ready_made = np.clip(1 + bands * (254 / 2500), 0, 255).astype(np.uint8)
    ready_made[:, 0, 0] = 0  # one pixel outside the tile
    bands = bands + np.uint16(added)
    bands[2, 5, 5] = 0  # and one the picture shows, but not every band
    picture = picture_from_bands(bands, ready_made)
    uncut = (ready_made < 250) & (ready_made > 0)
    assert np.abs(picture[uncut] - ready_made[uncut]).max() <= 1
    assert picture.max() > 600
    assert picture[:, 0, 0].tolist() == [0, 0, 0]
    assert picture[:, 5, 5].tolist() == ready_made[:, 5, 5].tolist()


def test_bands_with_nothing_to_compare_them_with_are_not_used():
    white = flat(255, 255, 255, np.uint8)
    assert np.array_equal(picture_from_bands(flat(5000, 5000, 5000, np.uint16), white), white)
