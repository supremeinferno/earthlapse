"""Turn yearly pictures into frames worth sharing: the same colours every year, a label, a scale bar,
and the credit line the Copernicus licence asks for."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# The Copernicus Sentinel data licence asks for this line on anything made from the data.
ATTRIBUTION = "Contains modified Copernicus Sentinel data {year}"

GIF_MAX_BYTES = 3_000_000  # small enough for a README or a chat message


def remove_haze(image: np.ndarray, low: float = 0.5) -> np.ndarray:
    """Subtract each colour's darkest level in this frame ("dark-object subtraction").

    Haze adds an even glow to every pixel, strongest in blue, and it changes from year to year:
    Mumbai's winter smog lifted the darkest pixels by about 20 levels in most years but not in 2018,
    which made 2018 flash darker in the timelapse. Water and shadows should be nearly black, so the
    level the darkest pixels sit at is haze, and only that offset is removed frame by frame. The
    brightness scale stays shared (see `white_point`), so a lake drying up still shows.
    """
    valid = image.max(axis=0) > 0
    out = image.astype(np.float32)
    if valid.any():
        dark = np.percentile(out[:, valid], low, axis=1)
        out = np.clip(out - dark[:, None, None], 0.0, None)
    out[:, ~valid] = 0.0
    return out


def white_point(images: list[np.ndarray], valids: list[np.ndarray], high: float = 99.5) -> np.ndarray:
    """One brightness scale for the whole stack, from all the years together.

    Scaling each frame on its own would make a dry year and a green year look alike, and colours
    would jump between frames. With one scale, colour changes come from the ground, not from our
    settings. (The exception is in `remove_haze`: if the darkest surface itself changes, say a lake
    dries out completely, its offset step can mute part of that change.)
    """
    samples = []
    for image, valid in zip(images, valids):
        pixels = image[:, valid]  # (3, n) real pixels only
        samples.append(pixels[:, :: max(1, pixels.shape[1] // 200_000)])
    return np.percentile(np.concatenate(samples, axis=1), high, axis=1)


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


def annotate(rgb: np.ndarray, title: str, year: int, period: str, metres_per_px: float) -> Image.Image:
    """Write the place, the year, a scale bar and the data credit onto a frame."""
    image = Image.fromarray(rgb)
    width, height = image.size
    s = width / 720  # everything is sized for a 720 px wide frame, then scaled
    draw = ImageDraw.Draw(image, "RGBA")
    pad = round(14 * s)
    stroke = max(1, round(2 * s))
    shadow = (0, 0, 0, 170)

    title_font, year_font, period_font, small = _font(round(20 * s)), _font(round(50 * s)), _font(round(20 * s)), _font(round(13 * s))
    draw.text((pad, pad), title[:48], font=title_font, fill="white", stroke_width=stroke, stroke_fill=shadow)
    year_y = pad + round(24 * s)
    draw.text((pad, year_y), str(year), font=year_font, fill="white", stroke_width=stroke, stroke_fill=shadow)
    year_width = draw.textlength(str(year), font=year_font)
    period = period.replace("–", "-")  # Pillow's built-in font has no en dash
    draw.text((pad + year_width + round(10 * s), year_y + round(26 * s)), period, font=period_font, fill="white", stroke_width=stroke, stroke_fill=shadow)

    band = round(26 * s)
    draw.rectangle([0, height - band, width, height], fill=(0, 0, 0, 120))
    credit = ATTRIBUTION.format(year=year)
    credit_width = draw.textlength(credit, font=small)
    text_y = height - band + (band - round(13 * s)) // 2 - 1
    draw.text((width - pad - credit_width, text_y), credit, font=small, fill=(235, 235, 235))

    length_m = nice_scale(width * metres_per_px)
    bar = round(length_m / metres_per_px)
    bar_y = height - band // 2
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
    pictures: list[np.ndarray], years: list[int], title: str, credit_line: str, max_width: int = 1200
) -> Image.Image:
    """Every year side by side in one still picture. An AI agent can't watch an animation, but it can
    look at this and say what changed and when. About 1200 px wide, the size vision models read best."""
    count = len(pictures)
    cols = count if count <= 3 else math.ceil(math.sqrt(count)) if count <= 9 else 4 if count <= 12 else 5
    rows = math.ceil(count / cols)
    gap, header, footer = 4, 30, 22
    height, width = pictures[0].shape[:2]
    tile_w = max(64, (max_width - gap * (cols - 1)) // cols)
    tile_h = max(1, round(height * tile_w / width))
    size = (cols * tile_w + gap * (cols - 1), header + rows * tile_h + gap * (rows - 1) + footer)
    sheet = Image.new("RGB", size, (20, 20, 20))
    draw = ImageDraw.Draw(sheet)
    draw.text((8, 7), title.replace("–", "-"), font=_font(17), fill=(255, 255, 255))
    year_font = _font(max(16, min(44, tile_w // 9)))
    for i, (rgb, year) in enumerate(zip(pictures, years)):
        x, y = (i % cols) * (tile_w + gap), header + (i // cols) * (tile_h + gap)
        sheet.paste(Image.fromarray(rgb).resize((tile_w, tile_h), Image.Resampling.LANCZOS), (x, y))
        right, bottom = draw.textbbox((x + 6, y + 4), str(year), font=year_font)[2:]
        draw.rectangle((x, y, right + 6, bottom + 5), fill=(0, 0, 0))
        draw.text((x + 6, y + 4), str(year), font=year_font, fill=(255, 255, 255))
    draw.text((8, size[1] - footer + 4), credit_line.replace("–", "-"), font=_font(13), fill=(190, 190, 190))
    return sheet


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


def save_gif(frames: list[Image.Image], path: Path, max_bytes: int = GIF_MAX_BYTES) -> int:
    """GIF under max_bytes: fewer colours first, then smaller frames, until it fits.
    Satellite pictures are full of fine texture that GIF compresses badly: ten 720 px frames come
    to about 5 MB, so long timelapses end up near 600 px. Returns the width it settled on."""
    durations = frame_durations(len(frames))
    attempts = [(1.0, 256), (1.0, 128), (0.89, 128), (0.83, 128), (0.72, 128), (0.6, 96), (0.5, 64)]
    for scale, colors in attempts:
        sized = frames if scale == 1.0 else [f.resize((round(f.width * scale), round(f.height * scale)), Image.Resampling.LANCZOS) for f in frames]
        palette = _shared_palette(sized, colors)
        indexed = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in sized]
        indexed[0].save(path, save_all=True, append_images=indexed[1:], duration=durations, loop=0, optimize=False)
        if path.stat().st_size <= max_bytes:
            break
    return sized[0].width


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
