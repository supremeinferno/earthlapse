import numpy as np

from earthlapse.composite import choose_passes, ground_mask, median_composite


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
