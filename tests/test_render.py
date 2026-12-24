import numpy as np
import pytest
from PIL import Image

from earthlapse.render import (
    ATTRIBUTION,
    BAR,
    annotate,
    contact_sheet,
    apply_stretch,
    frame_durations,
    label_bars,
    nice_scale,
    remove_haze,
    save_gif,
    save_mp4,
    save_webp,
    scale_label,
    white_point,
    year_strip,
    _font,
)


def scene(water, land, haze=(0, 0, 0)):
    """Half water, half land, plus an even haze glow per colour."""
    picture = np.zeros((3, 10, 10), np.uint8)
    for band in range(3):
        picture[band, :, :5] = water + haze[band]
        picture[band, :, 5:] = land + haze[band]
    return picture


def test_haze_is_removed_but_real_brightness_changes_survive():
    clear_year = scene(water=10, land=100)
    hazy_year = scene(water=10, land=100, haze=(20, 25, 40))  # same ground, smoggy air
    greener_year = scene(water=10, land=60)  # the ground really changed
    a, b, c = remove_haze([clear_year, hazy_year, greener_year])
    assert np.array_equal(a, b)  # haze alone no longer changes the picture
    assert a[:, :, 5:].mean() > c[:, :, 5:].mean()  # a real change still does
    assert a[:, :, :5].max() == 0  # the darkest things (water) end up black


def test_a_clear_year_among_hazy_ones_keeps_its_own_lower_offset():
    # Mumbai: smog in most years, clear air in 2018. Lifting 2018 to the others' offset made it flash darker.
    hazy = [scene(water=10, land=100, haze=(22, 27, 15)) for _ in range(3)]
    clear = scene(water=10, land=100)
    out = remove_haze([*hazy, clear])
    assert all(np.array_equal(out[0], frame) for frame in out)


def test_a_year_without_dark_water_keeps_the_colour_of_its_ground():
    # Before a dam filled, the darkest pixels were red soil: taking their colour for haze turned the frame purple.
    lake = scene(water=0, land=100, haze=(20, 32, 28))
    soil = scene(water=60, land=100, haze=(35, 19, 0))  # no water: the darkest pixels are reddish
    _, _, dry = remove_haze([lake, lake, soil])
    red, green, blue = dry[:, 0, 7]  # its land
    assert red > green > blue  # still reddish, not grey or purple


def test_a_desert_keeps_the_colour_of_its_sand():
    # Egypt's new capital: with no water or shadow in any year, the sand itself was taken for haze and turned green.
    years = [scene(water=0, land=100, haze=(150, 110, 70)) for _ in range(3)]
    clean = remove_haze(years, desert=True)
    valid = np.ones((10, 10), bool)
    white = white_point(clean, [valid] * 3, desert=True)
    red, green, blue = apply_stretch(clean[0], white, valid)[0, 7].astype(int)
    assert red > green + 10 and green > blue + 10


def test_a_year_with_water_leaves_a_deserts_sand_the_same_colour():
    # Khavda's salt flats: flooded in 2026, dry in most other years.
    dry = scene(water=150, land=200)
    flooded = scene(water=20, land=200)
    a, b, c = remove_haze([dry, dry, flooded], desert=True)
    assert a[:, 0, 7].tolist() == b[:, 0, 7].tolist() == c[:, 0, 7].tolist()


def test_one_white_point_for_all_frames_keeps_real_differences():
    bright, dull = remove_haze([scene(10, 160), scene(10, 100)])
    valid = np.ones((10, 10), bool)
    white = white_point([bright, dull], [valid, valid])
    assert apply_stretch(bright, white, valid).mean() > apply_stretch(dull, white, valid).mean()
    assert apply_stretch(bright, white, valid).shape == (10, 10, 3)


def test_no_data_stays_black():
    picture = np.full((3, 4, 4), 100.0, np.float32)
    valid = np.ones((4, 4), bool)
    valid[0, 0] = False
    out = apply_stretch(picture, np.array([200.0, 200, 200]), valid)
    assert out[0, 0].tolist() == [0, 0, 0]
    assert out[1, 1].max() > 0


def test_scale_bar_lengths():
    assert nice_scale(7200) == 1000
    assert nice_scale(25000) == 5000
    assert scale_label(1000) == "1 km"
    assert scale_label(2000) == "2 km"
    assert scale_label(500) == "500 m"


def test_annotate_writes_in_bars_around_the_picture_and_credits_copernicus():
    picture = np.full((300, 400, 3), 80, np.uint8)
    frame = annotate(picture, "Somewhere", 2021, "Jan–Mar", 10.0)
    top, bottom = label_bars(400)
    assert frame.size == (400, top + 300 + bottom)
    assert np.array_equal(np.asarray(frame)[top : top + 300], picture)  # no label covers the picture
    assert ATTRIBUTION.format(year=2021) == "Contains modified Copernicus Sentinel data 2021"


@pytest.mark.parametrize("width", [64, 400, 720, 1080])
def test_the_name_goes_small_at_the_right_of_the_top_bar_and_nowhere_else(width):
    picture = np.full((width * 3 // 4, width, 3), 80, np.uint8)
    on = np.asarray(annotate(picture, "Somewhere", 2021, "Jan–Mar", 10.0))
    off = np.asarray(annotate(picture, "Somewhere", 2021, "Jan–Mar", 10.0, watermark=False))
    top, _ = label_bars(width)
    changed = np.argwhere((on != off).any(axis=2))
    assert len(changed) > 0
    assert changed[:, 0].max() < top  # in the bar above: the picture, the scale bar and the credit are untouched
    assert changed[:, 1].min() > width // 2  # at its right, clear of the place, the year and the months
    assert (off[:top, width // 2 :] == BAR).all()  # without it, that part of the bar is empty


def test_the_name_is_left_out_rather_than_crowd_the_months():
    picture = np.full((300, 400, 3), 80, np.uint8)
    months = "Jan–Mar, " * 8  # runs to the edge of the frame
    on = annotate(picture, "Somewhere", 2021, months, 10.0)
    assert np.array_equal(np.asarray(on), np.asarray(annotate(picture, "Somewhere", 2021, months, 10.0, watermark=False)))


def _noise_frames(count=4, size=(64, 48)):
    rng = np.random.default_rng(0)
    return [Image.fromarray(rng.integers(0, 255, (size[1], size[0], 3), dtype=np.uint8)) for _ in range(count)]


def test_gif_keeps_every_frame(tmp_path):
    path = tmp_path / "t.gif"
    save_gif(_noise_frames(), path)
    with Image.open(path) as gif:
        assert gif.n_frames == 4


def test_gif_shrinks_until_it_fits(tmp_path):
    path = tmp_path / "t.gif"
    save_gif(_noise_frames(count=3, size=(300, 200)), path, max_bytes=120_000)  # noise barely compresses
    assert path.stat().st_size <= 120_000


def test_gif_keeps_shrinking_past_half_size_when_it_must(tmp_path):
    path = tmp_path / "t.gif"
    width = save_gif(_noise_frames(count=3, size=(600, 400)), path, max_bytes=120_000)
    assert path.stat().st_size <= 120_000 and width < 300


def test_mp4_and_webp_are_written(tmp_path):
    frames = _noise_frames(count=3, size=(65, 49))  # odd sizes on purpose: H.264 needs even ones
    save_mp4(frames, tmp_path / "t.mp4", fps=10, hold_s=0.2, fade_s=0.1, last_hold_s=0.2)
    assert (tmp_path / "t.mp4").stat().st_size > 0
    save_webp(frames, tmp_path / "t.webp")
    with Image.open(tmp_path / "t.webp") as webp:
        assert webp.n_frames == 3


def test_the_last_frame_is_held_longer():
    assert frame_durations(3) == [800, 800, 2200]


def test_contact_sheet_puts_every_year_in_a_grid_about_1200_px_wide():
    pictures = [np.full((90, 100, 3), 25 * i, np.uint8) for i in range(10)]
    sheet = contact_sheet(pictures, list(range(2017, 2027)), "Test Place, Jan–Apr each year", "Contains modified Copernicus Sentinel data 2017–2026")
    tile = (1200 - 3 * 4) // 4  # ten years: four columns, three rows
    assert sheet.width == 4 * tile + 3 * 4 <= 1200
    strip = year_strip(_font(max(16, min(44, tile // 9))))  # each year in a strip above its picture
    assert sheet.height == 30 + 3 * (strip + round(90 * tile / 100)) + 2 * 4 + 22
    assert contact_sheet(pictures[:3], [2024, 2025, 2026], "t", "c").width == 3 * ((1200 - 8) // 3) + 8  # one row


def test_the_sheet_puts_the_name_at_the_right_of_the_credit_line_unless_left_out():
    pictures = [np.full((90, 100, 3), 25 * i, np.uint8) for i in range(4)]
    args = (pictures, [2023, 2024, 2025, 2026], "Test Place, Jan–Apr each year", "Contains modified Copernicus Sentinel data 2023–2026")
    on, off = np.asarray(contact_sheet(*args)), np.asarray(contact_sheet(*args, watermark=False))
    changed = np.argwhere((on != off).any(axis=2))
    assert len(changed) > 0
    assert changed[:, 0].min() >= on.shape[0] - 22  # in the footer only
    assert changed[:, 1].min() > on.shape[1] // 2  # at its right: the credit, at its left, is untouched
