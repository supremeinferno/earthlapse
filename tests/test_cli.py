"""The command line, offline: the place lookup, the catalogue and the downloads are faked."""

import urllib.error
from datetime import date
from pathlib import Path

import numpy as np
import pytest
import rasterio
from PIL import Image

import earthlapse.cli as cli
import earthlapse.pipeline as pipeline
from earthlapse.cache import Cache, make_key
from earthlapse.composite import Composite, Cover, Water
from earthlapse.grid import Grid
from earthlapse.place import Area, PlaceSearchFailed
from earthlapse.timelapse import YearFrame
from earthlapse.render import GIF_MAX_BYTES


def test_cache_in_shared_folder(tmp_path, monkeypatch, capsys):
    root = tmp_path / "shared"
    monkeypatch.setenv("EARTHLAPSE_CACHE", str(root))
    assert cli.main(["cache"]) == 0
    assert "0 bytes" in capsys.readouterr().out
    assert not root.exists()

    cache = Cache()
    key = make_key("test")
    cache.put_json("months", key, [4, 6])
    cache.put_array("visual", key, np.zeros((3, 2, 2)))
    cache.put_array("vegetation", key, np.zeros((2, 2, 2)))
    entries = [root / "months" / f"{key}.json", root / "visual" / f"{key}.npz", root / "vegetation" / f"{key}.npz"]
    size = sum(path.stat().st_size for path in entries)
    others = [root / "notes", root / "months" / "notes.json", root / "visual" / f"{key}.json",
              root / "other" / f"{key}.npz"]
    for path in others:
        path.parent.mkdir(exist_ok=True)
        path.write_text("keep")

    assert cli.main(["cache"]) == 0
    output = capsys.readouterr().out
    assert str(root) in output and f"{size} bytes" in output
    assert all(path.exists() for path in entries)
    assert cli.main(["cache", "--clear"]) == 0
    assert f"Freed {size} bytes" in capsys.readouterr().out
    assert not any(path.exists() for path in entries)
    assert all(path.read_text() == "keep" for path in others)
    assert cli.main(["cache", "--clear"]) == 0
    assert "Freed 0 bytes" in capsys.readouterr().out


def test_clear_skips_linked_files_and_folders(tmp_path, monkeypatch):
    monkeypatch.setenv("EARTHLAPSE_CACHE", str(tmp_path))
    target = tmp_path / f"{make_key('other')}.json"
    target.write_text("keep")
    (tmp_path / "months").mkdir()
    link = tmp_path / "months" / target.name
    link.symlink_to(target)
    (tmp_path / "scenes").symlink_to(tmp_path, target_is_directory=True)
    assert cli.main(["cache", "--clear"]) == 0
    assert link.is_symlink()
    assert target.read_text() == "keep"


def run(monkeypatch, tmp_path, argv, months=(7, 9), today=date(2027, 1, 15), out=None, quiet=True):
    """Run the CLI with a fake place, fake clearest months, fake pictures and a fixed 'today'."""
    seen = {}
    monkeypatch.setattr(pipeline, "resolve_area", lambda *a, **k: (Area("Test Place", 13.70, 52.36, 13.76, 52.40), []))
    monkeypatch.setattr(pipeline, "clearest_months", lambda *a, **k: months)

    def fake_build_years(area, grid, years, months_, cache, log, max_passes=6, progress=None, water=False, green=False, catalogue=None):
        seen["years"], seen["water"], seen["green"] = years, water, green
        rng = np.random.default_rng(1)
        frames = []
        for i, year in enumerate(years):
            frame = YearFrame(year, Composite(rng.integers(20, 200, (3, 60, 60), dtype=np.uint8), 3, 1.0, 0.0, 0.0))
            if water:
                frame.water = Water(km2=12.3 - i, unseen_km2=0.0, box_km2=20.0, pixel_m=20.0)
            if green and i == 0:
                frame.green = Cover(km2=6.18, unseen_km2=4.0, box_km2=20.0, pixel_m=10.0)
            frames.append(frame)
        return frames

    monkeypatch.setattr(pipeline, "build_years", fake_build_years)

    class FixedDate(date):
        @classmethod
        def today(cls):
            return today

    monkeypatch.setattr(pipeline, "date", FixedDate)
    out = out or str(tmp_path / "t.gif")
    code = cli.main(argv + ["--out", out, "--no-cache"] + (["--quiet"] if quiet else []))
    return code, seen, Path(out).expanduser()


def test_default_end_year_skips_months_that_arent_over(monkeypatch, tmp_path):
    # On 15 Jan 2027, Jul-Sep 2027 hasn't happened: stop at 2026 instead of an empty 2027.
    code, seen, _ = run(monkeypatch, tmp_path, ["timelapse", "Test Place", "--from", "2024"])
    assert code == 0 and seen["years"] == [2024, 2025, 2026]


def test_default_end_year_includes_this_year_once_its_months_are_over(monkeypatch, tmp_path):
    code, seen, _ = run(monkeypatch, tmp_path, ["timelapse", "Test Place", "--from", "2025"], months=(1, 3), today=date(2027, 4, 2))
    assert code == 0 and seen["years"] == [2025, 2026, 2027]


def test_writes_one_frame_per_year(monkeypatch, tmp_path):
    code, _, out = run(monkeypatch, tmp_path, ["timelapse", "Test Place", "--from", "2024", "--to", "2026"])
    assert code == 0
    with Image.open(out) as gif:
        assert gif.n_frames == 3


def test_seconds_sets_year_duration_and_keeps_last_pause(monkeypatch, tmp_path):
    code, _, out = run(monkeypatch, tmp_path, ["timelapse", "Test Place", "--from", "2024", "--to", "2026", "--seconds", "1.5"])
    assert code == 0
    with Image.open(out) as gif:
        for i, expected in enumerate([1500, 1500, 2900]):
            gif.seek(i)
            assert gif.info["duration"] == expected


@pytest.mark.parametrize(
    "argv",
    [
        ["timelapse", "x", "--out", "t.png"],  # unknown format
        ["timelapse", "x", "--seconds", "0"],
        ["timelapse", "x", "--seconds", "nan"],
        ["timelapse", "x", "--from", "2014"],  # before Sentinel-2
        ["timelapse", "x", "--from", "2024", "--to", "2020"],  # backwards
        ["timelapse", "x", "--sheet", "years.txt"],  # a sheet is a picture
        ["timelapse", "x", "--to", "3000"],  # a question to the free catalogue for each year until then
        ["timelapse", "x", "--max-passes", "0"],
        ["timelapse", "x", "--months", "²"],  # a digit to isdigit(), but not to int()
    ],
)
def test_bad_arguments_are_refused_before_any_download(monkeypatch, tmp_path, argv):
    monkeypatch.setattr(pipeline, "resolve_area", lambda *a, **k: pytest.fail("should stop before looking anything up"))
    assert cli.main(argv) == 2


def test_sheet_puts_every_year_in_one_picture_for_agents(monkeypatch, tmp_path):
    sheet = tmp_path / "sheets" / "years.jpg"
    code, _, _ = run(monkeypatch, tmp_path, ["timelapse", "Test Place", "--from", "2024", "--to", "2026", "--sheet", str(sheet)])
    assert code == 0
    with Image.open(sheet) as picture:
        assert picture.format == "JPEG" and picture.width <= 1200


def watermark_spies(monkeypatch):
    """Record whether each frame and sheet drawn carries the name: [("frame", True), ("sheet", True), ...]."""
    seen = []

    def spy(kind, real):
        def drawn(*args, **kwargs):
            seen.append((kind, kwargs["watermark"]))
            return real(*args, **kwargs)

        return drawn

    monkeypatch.setattr(pipeline, "annotate", spy("frame", pipeline.annotate))
    monkeypatch.setattr(pipeline, "contact_sheet", spy("sheet", pipeline.contact_sheet))
    return seen


def test_no_watermark_reaches_every_picture_and_the_name_is_on_otherwise(monkeypatch, tmp_path):
    seen = watermark_spies(monkeypatch)
    argv = ["timelapse", "Test Place", "--from", "2025", "--to", "2026", "--sheet", str(tmp_path / "s.jpg"), "--frames-dir", str(tmp_path / "f")]
    assert run(monkeypatch, tmp_path, argv)[0] == 0
    assert seen == [("frame", True)] * 4 + [("sheet", True)]  # two years, each a full-size PNG and a frame
    seen.clear()
    assert run(monkeypatch, tmp_path, argv + ["--no-watermark"])[0] == 0
    assert seen == [("frame", False)] * 4 + [("sheet", False)]


def test_geotiffs_keep_the_grid_and_pixels_without_the_bars(monkeypatch, tmp_path):
    grid = Grid(32633, 420000.0, 5800000.0, 20.0, 96, 64)
    monkeypatch.setattr(pipeline, "make_grid", lambda area: grid)

    def picture(year, band, missing_row):
        image = np.full((3, grid.height, grid.width), 10, dtype=np.uint8)
        image[band, :, 1:] = 180  # the first column will turn black, but a pass saw it
        image[:, missing_row] = 0
        return YearFrame(year, Composite(image, 3, 1.0, 0.0, 0.0))

    frames = [picture(2022, 0, 1), YearFrame(2023), picture(2024, 2, 2)]
    monkeypatch.setattr(pipeline, "build_years", lambda *a, **k: frames)
    folder = tmp_path / "maps" / "years"
    out = tmp_path / "movie.gif"
    argv = [
        "timelapse", "Test Place", "--center", "52.4,13.8", "--months", "6-8", "--from", "2022", "--to", "2024",
        "--width", "64", "--out", str(out), "--frames-dir", str(tmp_path), "--geotiff-dir", str(folder),
    ]
    assert cli.main(argv) == 0
    assert out.exists()
    assert sorted(p.name for p in folder.iterdir()) == ["test-place_2022.tif", "test-place_2024.tif"]
    for year, band, missing_row in [(2022, 0, 1), (2024, 2, 2)]:
        assert (tmp_path / f"test-place_{year}.png").exists()
        with rasterio.open(folder / f"test-place_{year}.tif") as tif:
            assert tif.dtypes == ("uint8", "uint8", "uint8")
            assert tif.crs == grid.crs and tif.transform == grid.transform
            assert tif.tags()["TIFFTAG_COPYRIGHT"] == f"Contains modified Copernicus Sentinel data {year}"
            rgb = np.zeros((3, grid.height, grid.width), dtype=np.uint8)
            rgb[band, :, 1:] = 255
            rgb[:, missing_row] = 0
            np.testing.assert_array_equal(tif.read(), rgb)
            valid = np.ones((grid.height, grid.width), dtype=bool)
            valid[missing_row] = False
            np.testing.assert_array_equal(tif.dataset_mask() > 0, valid)


def test_a_quoted_tilde_still_means_the_home_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))  # agents often quote paths, so the shell never expands ~
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # where Windows looks for ~
    code, _, out = run(monkeypatch, tmp_path, ["timelapse", "Test Place", "--from", "2025", "--to", "2026"], out="~/earthlapse/t.webp")
    assert code == 0 and out == tmp_path / "earthlapse" / "t.webp" and out.exists()
    assert not (Path.cwd() / "~").exists()


def test_green_reports_the_months_cutoff_and_gaps_alongside_water(monkeypatch, tmp_path, capsys):
    argv = ["timelapse", "Test Place", "--from", "2024", "--to", "2025", "--months", "7-9", "--water", "--green"]
    code, seen, out = run(monkeypatch, tmp_path, argv, quiet=False)
    captured = capsys.readouterr()
    assert code == 0 and seen["green"] and seen["water"]
    assert captured.out.strip() == str(out)
    assert "Open water" in captured.err and "Green vegetation" in captured.err
    assert "Jul" in captured.err and "Sep" in captured.err and "NDVI" in captured.err and "0.30" in captured.err
    assert "near-infrared reflectance at least 3%" in captured.err
    assert "2024  6.2 km²" in captured.err and "20%" in captured.err
    assert "2025  not measured" in captured.err


def test_water_is_measured_only_when_asked_and_reported_on_stderr(monkeypatch, tmp_path, capsys):
    code, seen, out = run(monkeypatch, tmp_path, ["timelapse", "Test Place", "--from", "2024", "--to", "2026"], quiet=False)
    assert code == 0 and seen["water"] is False and "Open water" not in capsys.readouterr().err
    assert seen["green"] is False

    argv = ["timelapse", "Test Place", "--from", "2024", "--to", "2026", "--water"]
    code, seen, out = run(monkeypatch, tmp_path, argv, quiet=False)
    captured = capsys.readouterr()
    assert code == 0 and seen["water"] is True
    assert captured.out.strip() == str(out)  # stdout stays just the path, for scripts
    assert "the box, not the whole place" in captured.err
    assert "  2024  12 km²" in captured.err and "  2026  10 km²" in captured.err
    assert "  2024 to 2026: down about 2 km²\n" in captured.err  # one rough figure, no percentage


def test_a_shrunk_gif_claims_the_3_mb_limit_only_if_it_met_it(monkeypatch, tmp_path, capsys):
    def shrunk_to_400(size_bytes):
        def save(frames, path, *, seconds, max_bytes):
            path.write_bytes(b"\0" * size_bytes)
            return 400

        monkeypatch.setattr(pipeline, "save_animation", save)

    argv = ["timelapse", "Test Place", "--from", "2024", "--to", "2026"]
    shrunk_to_400(2_500_000)
    run(monkeypatch, tmp_path, argv, quiet=False)
    assert "shrunk to 400 px to stay under 3 MB" in capsys.readouterr().err

    shrunk_to_400(3_500_000)
    run(monkeypatch, tmp_path, argv, quiet=False)
    err = capsys.readouterr().err
    assert "shrunk to 400 px." in err and "3 MB. For" not in err

@pytest.mark.parametrize("bad", ["0", "-5", "big", "nan", "inf", "1e-7", "1e308"])
def test_bad_max_mb_says_what_is_allowed(monkeypatch, capsys, bad):
    monkeypatch.setattr(pipeline, "resolve_area", lambda *a, **k: pytest.fail("should stop before looking anything up"))
    with pytest.raises(SystemExit) as error:
        cli.main(["timelapse", "x", "--max-mb", bad])
    assert error.value.code == 2
    assert "positive" in capsys.readouterr().err


@pytest.mark.parametrize("out", ["t.webp", "t.mp4", "t.MP4"])
def test_max_mb_with_non_gif_out_errors_before_lookup(monkeypatch, capsys, out):
    monkeypatch.setattr(pipeline, "resolve_area", lambda *a, **k: pytest.fail("should stop before looking anything up"))
    assert cli.main(["timelapse", "x", "--max-mb", "10", "--out", out]) == 2
    assert "only works with .gif" in capsys.readouterr().err


def test_max_mb_sets_the_gif_limit_and_message(monkeypatch, tmp_path, capsys):
    seen = {}

    def fake_save(frames, path, *, seconds, max_bytes):
        seen["max_bytes"] = max_bytes
        path.write_bytes(b"\0" * 9_500_000)
        return 400

    monkeypatch.setattr(pipeline, "save_animation", fake_save)
    argv = ["timelapse", "Test Place", "--from", "2024", "--to", "2026"]

    run(monkeypatch, tmp_path, argv, quiet=False)
    assert seen["max_bytes"] == GIF_MAX_BYTES
    assert "shrunk to 400 px." in capsys.readouterr().err

    run(monkeypatch, tmp_path, argv + ["--max-mb", "10"], quiet=False)
    assert seen["max_bytes"] == 10_000_000
    assert "shrunk to 400 px to stay under 10 MB" in capsys.readouterr().err

    # 2.3 * 1_000_000 is 2299999.9999999995 in float: round() keeps 2_300_000.
    run(monkeypatch, tmp_path, argv + ["--max-mb", "2.3"], quiet=False)
    assert seen["max_bytes"] == 2_300_000
    err = capsys.readouterr().err
    assert "shrunk to 400 px." in err and "2.3 MB. For" not in err


def test_max_mb_works_without_out(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(pipeline, "resolve_area", lambda *a, **k: (Area("Test Place", 13.70, 52.36, 13.76, 52.40), []))
    monkeypatch.setattr(pipeline, "clearest_months", lambda *a, **k: (7, 9))

    def fake_build_years(area, grid, years, months_, cache, log, max_passes=6, progress=None, water=False, green=False, catalogue=None):
        rng = np.random.default_rng(1)
        return [YearFrame(year, Composite(rng.integers(20, 200, (3, 60, 60), dtype=np.uint8), 3, 1.0, 0.0, 0.0)) for year in years]

    def fake_save(frames, path, *, seconds, max_bytes):
        seen["path"], seen["max_bytes"] = path, max_bytes
        path.write_bytes(b"gif")
        return frames[0].width

    monkeypatch.setattr(pipeline, "build_years", fake_build_years)
    monkeypatch.setattr(pipeline, "save_animation", fake_save)

    code = cli.main(["timelapse", "Test Place", "--from", "2024", "--to", "2025", "--max-mb", "10", "--no-cache", "--quiet"])
    assert code == 0
    assert seen["path"].suffix == ".gif" and seen["max_bytes"] == 10_000_000

def test_the_help_says_what_a_name_with_a_center_does_and_what_size_defaults_to(capsys):
    with pytest.raises(SystemExit):
        cli.main(["timelapse", "--help"])
    words = " ".join(capsys.readouterr().out.split())
    assert words.count("only becomes the title") == 3
    assert "fit the place, or 6 km around --center" in words


@pytest.mark.parametrize("option, value", [("--center", "-20.545,-175.393"), ("--center", "-.5,30"), ("--bbox", "-115,36,-114.8,36.2")])
def test_coordinates_can_start_with_a_minus(monkeypatch, option, value):
    asked = []
    monkeypatch.setattr(cli, "run_timelapse", lambda args: asked.append(args) or 0)
    assert cli.main(["timelapse", "Hunga Tonga", option, value, "--size", "6km"]) == 0
    assert (asked[0].place, getattr(asked[0], option[2:]), asked[0].size) == ("Hunga Tonga", value, "6km")


def test_a_forgotten_center_is_still_noticed(capsys):
    with pytest.raises(SystemExit):
        cli.main(["timelapse", "Hunga Tonga", "--center", "--size", "6km"])
    assert "--center: expected one argument" in capsys.readouterr().err


def test_a_name_the_pictures_cant_show_is_said_before_the_downloads(tmp_path):
    def plan(name):
        said = []
        made = pipeline.make_plan(name, "19.07,72.87", None, "6km", 2024, 2025, "1-3", Cache(tmp_path), said.append)
        return made.notes, said

    notes, said = plan("Mumbai मुंबई")
    assert len(notes) == 1 and "can't show" in notes[0] and "म" in notes[0] and notes[0] in said
    assert plan("São Paulo")[0] == []


def test_a_refused_place_search_points_to_center_and_bbox(monkeypatch, capsys):
    def refused(*args, **kwargs):
        raise PlaceSearchFailed("OpenStreetMap's place search turned the request away (HTTP 403 Forbidden).")

    monkeypatch.setattr(pipeline, "resolve_area", refused)
    assert cli.main(["timelapse", "Lake Mead", "--no-cache", "--quiet"]) == 3
    err = capsys.readouterr().err
    assert "--center LAT,LON" in err and "--bbox W,S,E,N" in err and "EARTHLAPSE_NOMINATIM_URL" in err


def test_no_internet_says_what_to_do(monkeypatch, capsys):
    def nothing(*args, **kwargs):
        raise urllib.error.URLError("[Errno 8] nodename nor servname provided, or not known")

    monkeypatch.setattr(pipeline, "resolve_area", nothing)
    assert cli.main(["timelapse", "Lake Mead"]) == 3
    said = capsys.readouterr().err
    assert "Check the internet connection, then run the same command again" in said and "Errno 8" in said


@pytest.mark.parametrize(
    "argv, said",
    [
        (["Lake Mead"], 'earthlapse timelapse "Lake Mead"'),
        (["Lake", "Mead", "--from", "2020"], 'earthlapse timelapse "Lake Mead"'),
        (["timelapse", "Lake", "Mead"], 'earthlapse timelapse "Lake Mead"'),
        (["timelapse", "--from", "2020", "New", "York", "City", "--water"], 'earthlapse timelapse "New York City"'),
        (["timelapse", "“Lake", "Mead”"], 'earthlapse timelapse "Lake Mead"'),  # quotes copied from a chat or a web page
        (["timelaps", "Lake Mead"], 'Did you mean "timelapse"?'),
    ],
)
def test_common_first_mistakes_show_the_right_command(monkeypatch, capsys, argv, said):
    monkeypatch.setattr(cli, "run_timelapse", lambda args: pytest.fail("should stop before looking anything up"))
    assert cli.main(argv) == 2
    message = capsys.readouterr().err
    assert said in message and len(message.splitlines()) == 1


@pytest.mark.parametrize("argv", [["timelapse", "Lake Mead", "--gren"], ["timelapse", "Lake Mead", "lake.mp4"], ["web", "Lake"], ["--nothing"]])
def test_other_mistakes_are_left_to_argparse(capsys, argv):
    with pytest.raises(SystemExit):
        cli.main(argv)
    assert "usage: earthlapse" in capsys.readouterr().err


@pytest.mark.parametrize("name", cli.COMMANDS)
def test_every_command_is_known_by_its_name(capsys, name):
    with pytest.raises(SystemExit) as stop:
        cli.main([name, "--help"])
    assert stop.value.code == 0 and f"earthlapse {name}" in capsys.readouterr().out


def test_a_timeout_is_a_network_problem_not_a_traceback(monkeypatch, capsys):
    def slow(*args, **kwargs):
        raise TimeoutError("timed out")

    monkeypatch.setattr(pipeline, "resolve_area", lambda *a, **k: (Area("Test Place", 13.70, 52.36, 13.76, 52.40), []))
    monkeypatch.setattr(pipeline, "clearest_months", slow)
    assert cli.main(["timelapse", "Test Place", "--no-cache", "--quiet"]) == 3
    said = capsys.readouterr().err
    assert "couldn't reach" in said and "(timed out)" in said


def no_downloads(monkeypatch):
    monkeypatch.setattr(pipeline, "resolve_area", lambda *a, **k: (Area("Test Place", 13.70, 52.36, 13.76, 52.40), []))
    monkeypatch.setattr(pipeline, "clearest_months", lambda *a, **k: (1, 3))
    monkeypatch.setattr(pipeline, "build_years", lambda *a, **k: pytest.fail("should stop before the downloads"))


def test_a_place_that_cant_be_written_is_found_out_before_the_downloads(monkeypatch, tmp_path, capsys):
    no_downloads(monkeypatch)
    (tmp_path / "folder.gif").mkdir()
    (tmp_path / "file").write_text("not a folder")
    argv = ["timelapse", "x", "--from", "2024", "--to", "2025", "--no-cache", "--quiet"]
    for bad in (["--out", "folder.gif"], ["--out", "file/t.gif"], ["--out", "t.gif", "--frames-dir", "file/years"], ["--sheet", "file/years.jpg"]):
        assert cli.main(argv + [str(tmp_path / part) if "." in part or "/" in part else part for part in bad]) == 1
        assert "can't read or write a file" in capsys.readouterr().err


def test_a_box_too_narrow_to_draw_is_refused_before_the_downloads(monkeypatch, tmp_path, capsys):
    no_downloads(monkeypatch)
    monkeypatch.setattr(pipeline, "resolve_area", lambda *a, **k: (Area("Strip", 73.0, 18.0, 73.001, 18.9), []))
    assert cli.main(["timelapse", "x", "--from", "2024", "--to", "2025", "--no-cache", "--out", str(tmp_path / "t.webp")]) == 2
    assert "isn't so narrow" in capsys.readouterr().err


def test_a_write_that_breaks_off_leaves_the_earlier_file_as_it_was(monkeypatch, tmp_path, capsys):
    def full_disk(frames, path, **options):
        path.write_bytes(b"half")
        raise OSError(28, "No space left on device")

    argv = ["timelapse", "Test Place", "--from", "2024", "--to", "2026"]
    _, _, out = run(monkeypatch, tmp_path, argv)
    before = out.read_bytes()
    monkeypatch.setattr(pipeline, "save_animation", full_disk)
    assert run(monkeypatch, tmp_path, argv)[0] == 1
    assert "No space left" in capsys.readouterr().err
    assert out.read_bytes() == before and list(tmp_path.iterdir()) == [out]  # and nothing half-written lies around


def test_a_cache_that_cant_be_written_doesnt_stop_the_work(tmp_path):
    (tmp_path / "file").write_text("not a folder")
    cache = Cache(root=tmp_path / "file")
    cache.put_array("scl", make_key("a"), np.zeros(3))
    assert cache.trouble is not None and cache.get_array("scl", make_key("a")) is None
    # Answers stay in memory: an agent's follow-up calls mustn't ask the shared place search again.
    cache.put_json("geocode", make_key("Patiala"), {"label": "Patiala"})
    assert Cache(root=tmp_path / "file").get_json("geocode", make_key("Patiala")) == {"label": "Patiala"}
