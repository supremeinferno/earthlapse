"""Turn yearly pictures into frames worth sharing: the same colours every year, a label, a scale bar,
and the credit line the Copernicus licence asks for."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# The Copernicus Sentinel data licence asks for this line on anything made from the data.
ATTRIBUTION = "Contains modified Copernicus Sentinel data {year}"

# Written small at the right of the bar above each frame, and in a contact sheet's footer, so a copy
# passed around without its post still says where it came from. --no-watermark leaves it out.
WATERMARK = "earthlapse"
WATERMARK_FILL = (150, 150, 150)  # dimmer than the labels and the credit

GIF_MAX_BYTES = 3_000_000  # small enough for a README or a chat message
GIF_MIN_WIDTH = 120  # narrower than this a GIF is no use, so it stops shrinking even if still too big
HAZE_MAX = 50  # in a desert, the most of the years' shared dark level taken for haze: see `haze_offsets`
BAR = (20, 20, 20)  # the bars above and below a frame that hold its labels


def dark_level(image: np.ndarray, low: float = 0.5) -> np.ndarray:
    """Each colour's darkest level in one frame: where its darkest `low` % of real pixels sit."""
    valid = image.max(axis=0) > 0
    if not valid.any():
        return np.zeros(image.shape[0], np.float32)
    return np.percentile(image[:, valid].astype(np.float32), low, axis=1)


def haze_offsets(levels: list[np.ndarray], desert: bool = False) -> list[np.ndarray]:
    """How much to subtract from each frame, from every frame's `dark_level` (colours in red,
    green, blue order).

    Haze adds an even glow to every pixel, and it changes from year to year: Mumbai's winter smog
    lifted the darkest pixels by about 20 levels in most years but not in 2018, which made 2018
    flash darker in the timelapse. Water and shadows should be nearly black, so the level the
    darkest pixels sit at is mostly haze, and each frame's own is subtracted.

    Unless the darkest pixels aren't dark. Before a dam filled there was no water, the darkest
    pixels were red soil, and subtracting their colour turned the frame purple; where a year's
    darkest pixels were a plantation's deep green, subtracting that turned the frame magenta.
    Haze scatters blue light most and red least, so it lifts blue at least as much as green, and
    green at least as much as red. Above the typical frame's level (the median over frames), only
    an excess shaped like that is taken as haze; the rest is the colour of the ground, and stays.
    No frame loses more than its own darkest level, so a clear year like Mumbai's 2018 keeps its own.

    In a `desert` most years have nothing dark: the typical level is sand too, 145 in red and 87 in
    blue around Egypt's new capital, and subtracting it turned the sand green. So there no more than
    50 of it is subtracted, and no more than the darkest year has: a year with a flooded salt flat
    would otherwise lose less than the dry ones, and its sand would change colour.
    """
    typical = np.median(np.stack(levels), axis=0)
    base = np.minimum(np.min(np.stack(levels), axis=0), HAZE_MAX) if desert else typical
    offsets = []
    for level in levels:
        excess = np.maximum(level - typical, 0.0)
        haze = np.minimum.accumulate(excess[::-1])[::-1]  # no more in red than green, or green than blue
        offsets.append(np.minimum(level, base + haze))
    return offsets


def remove_haze(images: list[np.ndarray], low: float = 0.5, desert: bool = False) -> list[np.ndarray]:
    """Every frame with its haze subtracted (see `haze_offsets`). "No data" stays 0."""
    offsets = haze_offsets([dark_level(image, low) for image in images], desert)
    out = []
    for image, offset in zip(images, offsets):
        valid = image.max(axis=0) > 0
        clean = np.clip(image.astype(np.float32) - offset[:, None, None], 0.0, None)
        clean[:, ~valid] = 0.0
        out.append(clean)
    return out


def white_point(
    images: list[np.ndarray], valids: list[np.ndarray], high: float = 99.5, desert: bool = False
) -> np.ndarray:
    """One brightness scale for the whole stack, from all the years together.

    Scaling each frame on its own would make a dry year and a green year look alike, and colours
    would jump between frames. With one scale, colour changes come from the ground, not from our
    settings. (The exception is in `remove_haze`: if the darkest surface turns lighter but stays
    grey, say a lake dries to grey mud, the offset step takes that for haze and mutes part of it.)

    Each colour gets its own scale, as something white is among the brightest pixels of most places.
    In a `desert` the brightest pixels are sand, and that would turn sand grey: there, one scale
    serves all three.
    """
    samples = []
    for image, valid in zip(images, valids):
        pixels = image[:, valid]  # (3, n) real pixels only
        samples.append(pixels[:, :: max(1, pixels.shape[1] // 200_000)])
    white = np.percentile(np.concatenate(samples, axis=1), high, axis=1)
    return np.full_like(white, white.max()) if desert else white


def apply_stretch(image: np.ndarray, white: np.ndarray, valid: np.ndarray, gamma: float = 1.25) -> np.ndarray:
    """(3, h, w) haze-free picture -> (h, w, 3) display-ready uint8. Gamma lifts the shadows a little."""
    scaled = np.clip(image / np.maximum(white, 1.0)[:, None, None], 0.0, 1.0)
    out = (scaled ** (1.0 / gamma) * 255.0 + 0.5).astype(np.uint8)
    out[:, ~valid] = 0  # keep "no data" black
    return out.transpose(1, 2, 0)


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except (TypeError, OSError):  # Pillow without FreeType: small bitmap font
        return ImageFont.load_default()


def _ascent(font: ImageFont.FreeTypeFont | ImageFont.ImageFont) -> int:
    """Height from the top of a line of text to its baseline."""
    try:
        return font.getmetrics()[0]
    except AttributeError:  # the bitmap font has no metrics: lines then share their tops
        return 0


def _watermark(
    draw: ImageDraw.ImageDraw,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    right: float,
    top: float,
    clear_of: float,
    gap: float,
) -> None:
    """Write WATERMARK ending at `right`, unless that would bring it within `gap` of `clear_of`,
    where the text before it ends: the labels matter more."""
    x = right - draw.textlength(WATERMARK, font=font)
    if x >= clear_of + gap:
        draw.text((x, top), WATERMARK, font=font, fill=WATERMARK_FILL)


def nice_scale(width_m: float) -> float:
    """A round length (100 m, 200 m, 500 m, 1 km...) about a fifth of the frame wide."""
    goal = width_m / 5
    best = 100.0
    for exponent in range(2, 6):
        for step in (1, 2, 5):
            length = step * 10.0**exponent
            if length <= goal:
                best = length
    return best


def scale_label(length_m: float) -> str:
    return f"{length_m / 1000:g} km" if length_m >= 1000 else f"{length_m:g} m"


def label_bars(width: int) -> tuple[int, int]:
    """Heights of the bars above and below a frame `width` px wide."""
    s = width / 720
    return round(14 * s) + round(24 * s) + round(50 * s) + round(8 * s), round(26 * s)


def annotate(
    rgb: np.ndarray, title: str, year: int, period: str, metres_per_px: float, watermark: bool = True
) -> Image.Image:
    """The frame: a bar above with the place, the year and the months (and, with `watermark`, the
    tool's name small at its right), the picture, and a bar below with a scale bar and the data
    credit. Nothing is written on the picture itself, so no part of it is hidden: written on it,
    the labels hid its top-left corner."""
    picture = Image.fromarray(rgb)
    width, height = picture.size
    s = width / 720  # everything is sized for a 720 px wide frame, then scaled
    top, bottom = label_bars(width)
    image = Image.new("RGB", (width, top + height + bottom), BAR)
    image.paste(picture, (0, top))
    draw = ImageDraw.Draw(image)
    pad = round(14 * s)

    title_font, year_font, period_font, small = _font(round(20 * s)), _font(round(50 * s)), _font(round(20 * s)), _font(round(13 * s))
    draw.text((pad, pad), title[:48], font=title_font, fill="white")
    year_y = pad + round(24 * s)
    draw.text((pad, year_y), str(year), font=year_font, fill="white")
    year_width = draw.textlength(str(year), font=year_font)
    period = period.replace("–", "-")  # Pillow's built-in font has no en dash
    period_x, period_y = pad + year_width + round(10 * s), year_y + round(26 * s)
    draw.text((period_x, period_y), period, font=period_font, fill="white")
    if watermark:  # on the months' line, which has room to spare at its right
        mark_font = _font(round(16 * s))
        mark_y = period_y + _ascent(period_font) - _ascent(mark_font)  # on the months' baseline
        period_end = period_x + draw.textlength(period, font=period_font)
        _watermark(draw, mark_font, right=width - pad, top=mark_y, clear_of=period_end, gap=round(20 * s))

    below = top + height
    credit = ATTRIBUTION.format(year=year)
    credit_width = draw.textlength(credit, font=small)
    text_y = below + (bottom - round(13 * s)) // 2 - 1
    draw.text((width - pad - credit_width, text_y), credit, font=small, fill=(235, 235, 235))

    length_m = nice_scale(width * metres_per_px)
    bar = round(length_m / metres_per_px)
    bar_y = below + bottom // 2
    draw.rectangle([pad, bar_y - max(1, round(2 * s)), pad + bar, bar_y + max(1, round(2 * s))], fill="white")
    draw.text((pad + bar + round(8 * s), text_y), scale_label(length_m), font=small, fill=(235, 235, 235))
    return image


def resize(rgb: np.ndarray, width: int) -> np.ndarray:
    h, w = rgb.shape[:2]
    if w == width:
        return rgb
    height = max(1, round(h * width / w))
    return np.asarray(Image.fromarray(rgb).resize((width, height), Image.Resampling.LANCZOS))



def contact_sheet(
    pictures: list[np.ndarray],
    years: list[int],
    title: str,
    credit_line: str,
    max_width: int = 1200,
    watermark: bool = True,
) -> Image.Image:
    """Every year side by side in one still picture. An AI agent can't watch an animation, but it can
    look at this and say what changed and when. About 1200 px wide, the size vision models read best.
    Each year is written in a strip above its picture, not on it, so nothing is hidden. With
    `watermark`, the tool's name goes small at the right of the credit's line."""
    count = len(pictures)
    cols = count if count <= 3 else math.ceil(math.sqrt(count)) if count <= 9 else 4 if count <= 12 else 5
    rows = math.ceil(count / cols)
    gap, header, footer = 4, 30, 22
    height, width = pictures[0].shape[:2]
    tile_w = max(64, (max_width - gap * (cols - 1)) // cols)
    tile_h = max(1, round(height * tile_w / width))
    year_font = _font(max(16, min(44, tile_w // 9)))
    strip = year_strip(year_font)
    size = (cols * tile_w + gap * (cols - 1), header + rows * (strip + tile_h) + gap * (rows - 1) + footer)
    sheet = Image.new("RGB", size, BAR)
    draw = ImageDraw.Draw(sheet)
    draw.text((8, 7), title.replace("–", "-"), font=_font(17), fill=(255, 255, 255))
    for i, (rgb, year) in enumerate(zip(pictures, years)):
        x, y = (i % cols) * (tile_w + gap), header + (i // cols) * (strip + tile_h + gap)
        draw.text((x + 4, y + 2), str(year), font=year_font, fill=(255, 255, 255))
        sheet.paste(Image.fromarray(rgb).resize((tile_w, tile_h), Image.Resampling.LANCZOS), (x, y + strip))
    small, credit, foot_y = _font(13), credit_line.replace("–", "-"), size[1] - footer + 4
    draw.text((8, foot_y), credit, font=small, fill=(190, 190, 190))
    if watermark:
        _watermark(draw, small, right=size[0] - 8, top=foot_y, clear_of=8 + draw.textlength(credit, font=small), gap=20)
    return sheet


def year_strip(font: ImageFont.FreeTypeFont | ImageFont.ImageFont) -> int:
    """Height of the strip a contact sheet writes each year in."""
    return ImageDraw.Draw(Image.new("RGB", (1, 1))).textbbox((0, 0), "2026", font=font)[3] + 8


# --- writers --------------------------------------------------------------------------------------


def frame_durations(count: int, each_ms: int = 800, last_ms: int = 2200) -> list[int]:
    return [each_ms] * (count - 1) + [last_ms]


def _shared_palette(frames: list[Image.Image], colors: int) -> Image.Image:
    """One palette for every frame, so colours don't flicker from year to year."""
    thumbs = [f.convert("RGB").resize((max(1, f.width // 2), max(1, f.height // 2))) for f in frames]
    sheet = Image.new("RGB", (thumbs[0].width, thumbs[0].height * len(thumbs)))
    for i, thumb in enumerate(thumbs):
        sheet.paste(thumb, (0, i * thumb.height))
    return sheet.quantize(colors=colors, method=Image.Quantize.MEDIANCUT)


def _gif_tries():
    """Scale and number of colours to try, in order: fewer colours first, then smaller frames."""
    yield from [(1.0, 256), (1.0, 128), (0.89, 128), (0.83, 128), (0.72, 128), (0.6, 96), (0.5, 64)]
    scale = 0.5
    while True:  # very wide frames need more: keep going
        scale *= 0.85
        yield scale, 64


def save_gif(frames: list[Image.Image], path: Path, max_bytes: int = GIF_MAX_BYTES) -> int:
    """GIF under max_bytes: fewer colours first, then smaller frames, until it fits.
    Satellite pictures are full of fine texture that GIF compresses badly: ten 720 px frames come
    to about 5 MB, so long timelapses end up near 600 px. Only below GIF_MIN_WIDTH does it give up
    and keep its last try. Returns the width it settled on."""
    durations = frame_durations(len(frames))
    written = 0
    for scale, colors in _gif_tries():
        if written and round(frames[0].width * scale) < GIF_MIN_WIDTH:
            break
        sized = frames if scale == 1.0 else [f.resize((round(f.width * scale), round(f.height * scale)), Image.Resampling.LANCZOS) for f in frames]
        palette = _shared_palette(sized, colors)
        indexed = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in sized]
        indexed[0].save(path, save_all=True, append_images=indexed[1:], duration=durations, loop=0, optimize=False)
        written = sized[0].width
        if path.stat().st_size <= max_bytes:
            break
    return written


def save_webp(frames: list[Image.Image], path: Path) -> None:
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=frame_durations(len(frames)), loop=0, quality=82, method=4)


def save_mp4(frames: list[Image.Image], path: Path, fps: int = 30, hold_s: float = 0.9, fade_s: float = 0.5, last_hold_s: float = 2.5) -> None:
    """H.264 video with a short crossfade between years. Uses the ffmpeg that ships with imageio-ffmpeg."""
    import imageio_ffmpeg

    width, height = frames[0].width // 2 * 2, frames[0].height // 2 * 2  # H.264 needs even sizes
    rgb = [np.ascontiguousarray(np.asarray(f.convert("RGB"))[:height, :width]) for f in frames]
    writer = imageio_ffmpeg.write_frames(
        str(path),
        (width, height),
        fps=fps,
        codec="libx264",
        quality=None,
        macro_block_size=2,
        ffmpeg_log_level="error",
        output_params=["-crf", "20", "-preset", "medium", "-movflags", "+faststart"],
    )
    writer.send(None)  # start the encoder
    fade_steps = max(1, round(fade_s * fps))
    for i, frame in enumerate(rgb):
        for _ in range(round((last_hold_s if i == len(rgb) - 1 else hold_s) * fps)):
            writer.send(frame)
        if i + 1 < len(rgb):
            nxt = rgb[i + 1].astype(np.float32)
            cur = frame.astype(np.float32)
            for step in range(1, fade_steps + 1):
                t = step / (fade_steps + 1)
                writer.send(np.ascontiguousarray((cur * (1 - t) + nxt * t + 0.5).astype(np.uint8)))
    writer.close()


def save_animation(frames: list[Image.Image], path: Path) -> int:
    """Write the frames in the format the file name asks for. Returns the width actually written."""
    suffix = path.suffix.lower()
    if suffix == ".gif":
        return save_gif(frames, path)
    if suffix == ".webp":
        save_webp(frames, path)
    elif suffix == ".mp4":
        save_mp4(frames, path)
    else:
        raise ValueError(f"can't write {suffix or 'files without an extension'}: use .gif, .webp or .mp4")
    return frames[0].width
