import numpy as np

from earthlapse.stac import Scene
from earthlapse.timelapse import combine_tiles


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
