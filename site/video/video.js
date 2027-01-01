// Makes the website's video or a single picture, inside the visitor's browser: what the earthlapse program
// saves, drawn and timed as render.py's annotate and save_mp4 do it. page.js loads this when the button is pressed.
//
// The browser's own encoder packs the pictures (WebCodecs). The MP4 file around them is written here.

const FPS = 30, HOLD_S = 0.9, FADE_S = 0.5, LAST_HOLD_S = 2.5; // as in save_mp4
const BITS = 6e6;    // a second, for a video of a few years
const BYTES = 10e6;  // to stay near with many years: a chat app takes a small file sooner
const BLOCK = 16;    // H.264 works in blocks of this size, and encoders in phones may cut off what doesn't fill one
const TRIES = [[1088, "avc1.640028"], [1088, "avc1.4d0028"], [1088, "avc1.42e028"], [720, "avc1.42e01f"]]; // width in whole blocks, and kind of H.264, best first
const BAR = "#141414", LABEL = "#ebebeb", FAINT = "#969696";
const COLOURS = { primaries: "bt709", transfer: "bt709", matrix: "bt709", fullRange: false }; // the standard for video

// `film` has the pictures (images that have loaded), and what to write around them: title, years, months, credit,
// address, font, and the scale bar as { part, label }, part of the picture's width. `hold` and `fade` are seconds, where the
// pictures follow each other faster than years do. `tell` hears how far it is, 0 to 1.
export async function makeVideo(film, tell, signal) {
  let failure = new Error("no encoder for H.264");
  for (const [width, codec] of TRIES) {
    const last = film.years.length - 1, seconds = last * ((film.hold ?? HOLD_S) + (film.fade ?? FADE_S)) + LAST_HOLD_S;
    const size = measure(film.pictures[0], width);
    const config = {
      codec, width, height: size.height, framerate: FPS, bitrate: Math.min(BITS, (8 * BYTES) / seconds), latencyMode: "quality", avc: { format: "avc" },
    };
    try {
      if ((await VideoEncoder.isConfigSupported(config)).supported) return await encode(film, size, config, tell, signal);
    } catch (error) {
      signal.throwIfAborted();
      failure = error; // it said yes, but couldn't
    }
  }
  throw failure;
}

async function encode(film, size, config, tell, signal) {
  const { width, height } = size, last = film.years.length - 1;
  const [hold, fade, end] = [film.hold ?? HOLD_S, film.fade ?? FADE_S, LAST_HOLD_S].map((seconds) => Math.round(seconds * FPS));
  const total = last * (hold + fade) + end, samples = [];
  let sent = 0, setup = null, failure = null, wake = () => {};
  const encoder = new VideoEncoder({
    output(chunk, about) {
      if (about && about.decoderConfig && about.decoderConfig.description) setup = bytes(about.decoderConfig.description);
      const data = new Uint8Array(chunk.byteLength);
      chunk.copyTo(data);
      samples.push({ data, key: chunk.type === "key", shows: Math.round((chunk.timestamp * FPS) / 1e6) });
      wake();
    },
    error(error) { failure = error; wake(); },
  });
  const put = async (planes, key) => {
    while (encoder.encodeQueueSize > 4 && !failure && !signal.aborted) await new Promise((more) => { wake = more; setTimeout(more, 50); });
    signal.throwIfAborted();
    if (failure) throw failure;
    const frame = new VideoFrame(planes, {
      format: "I420", codedWidth: width, codedHeight: height, colorSpace: COLOURS, timestamp: Math.round((sent * 1e6) / FPS), duration: Math.round(1e6 / FPS),
    });
    encoder.encode(frame, { keyFrame: key }); // one at the start of each year, for whoever jumps to it in a player. Fewer where pictures are short
    frame.close();
    tell(++sent / total);
  };
  try {
    encoder.configure(config);
    const canvas = Object.assign(document.createElement("canvas"), { width, height });
    const pen = canvas.getContext("2d", { willReadFrequently: true });
    const year = (i) => { draw(pen, film, size, i); return toYuv(pen.getImageData(0, 0, width, height).data, width, height); };
    const between = new Uint8Array(1.5 * width * height);
    for (let i = 0, now = year(0); ; i++) {
      for (let n = 0; n < (i < last ? hold : end); n++) await put(now, n === 0 && (hold >= FPS / 2 || i % 10 === 0));
      if (i === last) break;
      const next = year(i + 1);
      for (let step = 1; step <= fade; step++) await put(mix(now, next, step / (fade + 1), between), false);
      now = next;
    }
    await encoder.flush();
  } finally {
    if (encoder.state !== "closed") encoder.close();
  }
  if (!setup || samples.length !== total) throw new Error(`${samples.length} of ${total} pictures came back`);
  return new Blob(mp4(samples, setup, width, height), { type: "video/mp4" });
}

// ---- drawing: render.py's label_bars and annotate ----

// Keep all the detail that's there, but give the words at least as much room as in a 720 px video.
export function makePicture(film, i) {
  const picture = film.pictures[i], size = measure(picture, Math.max(720, picture.naturalWidth));
  const canvas = Object.assign(document.createElement("canvas"), { width: size.width, height: size.height });
  draw(canvas.getContext("2d"), film, size, i);
  return new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
}

function measure(picture, width) {
  const s = width / 720, px = (n) => Math.round(n * s); // everything is sized for a 720 px wide frame, then scaled
  const top = px(14) + px(24) + px(50) + px(8), tall = Math.round((width * picture.naturalHeight) / picture.naturalWidth);
  return { width, top, tall, px, height: BLOCK * Math.ceil((top + tall + px(26)) / BLOCK) };
}

// A bar above with the place, the year and the months, the picture, and a bar below with the scale and the credit.
// Nothing is written on the picture itself, so no part of it is hidden.
function draw(pen, film, { width, height, top, tall, px }, i) {
  const pad = px(14), write = (text, x, y, size, colour, weight = 400) => {
    pen.font = `${weight} ${px(size)}px ${film.font}`;
    pen.fillStyle = colour;
    pen.fillText(text, x, y);
    return pen.measureText(text).width;
  };
  pen.fillStyle = BAR;
  pen.fillRect(0, 0, width, height);
  pen.imageSmoothingQuality = "high";
  pen.drawImage(film.pictures[i], 0, top, width, tall);

  pen.textAlign = "left";
  pen.font = `600 ${px(20)}px ${film.font}`;
  write(shorten(pen, film.title, width - 2 * pad), pad, pad + px(16), 20, "#ffffff", 600);
  const line = top - px(14), after = pad + write(film.years[i], pad, line, 50, "#ffffff", 700) + px(10);
  write(film.when ? film.when[i] : film.months, after, line, 20, "#ffffff"); // photos from a plane have a day each
  pen.textAlign = "right";
  write(film.address, width - pad, line, 16, FAINT);

  const middle = (top + tall + height) / 2;
  write(film.credit, width - pad, middle + px(4.5), 13, LABEL);
  pen.textAlign = "left";
  pen.fillStyle = "#ffffff";
  pen.fillRect(pad, middle - px(2), Math.round(film.scale.part * width), px(4));
  write(film.scale.label, pad + film.scale.part * width + px(8), middle + px(4.5), 13, LABEL);
}

function shorten(pen, text, room) {
  const letters = [...text];
  while (letters.length > 1 && pen.measureText(letters.join("")).width > room) letters.splice(-2, 2, "…");
  return letters.join("");
}

// Red, green and blue turned into what H.264 packs: how bright each pixel is, then two differences in colour for each
// block of four pixels. Left to the browsers, each does it in its own way, and the colours differ from one to the next.
function toYuv(rgba, width, height) {
  const pixels = width * height, out = new Uint8Array(1.5 * pixels);
  for (let y = 0, block = pixels; y < height; y += 2) {
    for (let x = 0; x < width; x += 2, block++) {
      let red = 0, green = 0, blue = 0;
      for (let n = 0; n < 4; n++) {
        const at = (y + (n >> 1)) * width + x + (n & 1), r = rgba[4 * at], g = rgba[4 * at + 1], b = rgba[4 * at + 2];
        out[at] = 16.5 + (219 / 255) * (0.2126 * r + 0.7152 * g + 0.0722 * b);
        red += r; green += g; blue += b;
      }
      const bright = 0.2126 * red + 0.7152 * green + 0.0722 * blue; // of all four
      out[block] = 128.5 + (224 / 255 / 4 / 1.8556) * (blue - bright);
      out[block + pixels / 4] = 128.5 + (224 / 255 / 4 / 1.5748) * (red - bright);
    }
  }
  return out;
}

function mix(from, to, part, out) {
  const share = Math.round(256 * part);
  for (let i = 0; i < out.length; i++) out[i] = (from[i] * (256 - share) + to[i] * share + 128) >> 8;
  return out;
}

// ---- the MP4 file: boxes inside boxes, each with its length and a name of four letters ----

const TICKS = 600; // a second

const bytes = (data) => (ArrayBuffer.isView(data) ? new Uint8Array(data.buffer, data.byteOffset, data.byteLength) : new Uint8Array(data));
const long = (...numbers) => numbers.flatMap((n) => [n >>> 24, (n >>> 16) & 255, (n >>> 8) & 255, n & 255]);
const short = (...numbers) => numbers.flatMap((n) => [(n >>> 8) & 255, n & 255]);
const letters = (text) => [...text].map((letter) => letter.charCodeAt(0));

function box(name, ...inside) {
  const body = inside.flat();
  return [...long(body.length + 8), ...letters(name), ...body];
}

function mp4(samples, setup, width, height) {
  const tick = TICKS / FPS, lasts = samples.length * tick;
  const unturned = long(0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000);
  const kind = box("ftyp", letters("isom"), long(512), letters("isomiso2avc1mp41"));
  // Pictures are stored in the order they are unpacked in. An encoder may choose another one than they are shown in.
  const early = Math.max(...samples.map(({ shows }, i) => i - shows));
  const turns = samples.some(({ shows }, i) => shows !== i);
  const index = (start) => box("moov",
    box("mvhd", long(0, 0, 0, TICKS, lasts, 0x10000), short(0x100, 0), long(0, 0), unturned, long(0, 0, 0, 0, 0, 0, 2)),
    box("trak",
      box("tkhd", long(3, 0, 0, 1, 0, lasts, 0, 0, 0, 0), unturned, long(width * 0x10000, height * 0x10000)),
      turns ? box("edts", box("elst", long(0, 1, lasts, early * tick, 0x10000))) : [],
      box("mdia",
        box("mdhd", long(0, 0, 0, TICKS, lasts), short(0x55c4, 0)),
        box("hdlr", long(0, 0), letters("vide"), long(0, 0, 0), letters("earthlapse\0")),
        box("minf",
          box("vmhd", long(1, 0, 0)),
          box("dinf", box("dref", long(0, 1), box("url ", long(1)))),
          box("stbl",
            box("stsd", long(0, 1), box("avc1",
              short(0, 0, 0, 1), long(0, 0, 0, 0), short(width, height), long(0x480000, 0x480000, 0), short(1), new Array(32).fill(0), short(24, 0xffff),
              box("avcC", [...setup]), box("colr", letters("nclx"), short(1, 1, 1), [0]))),
            box("stts", long(0, 1, samples.length, tick)),
            turns ? box("ctts", long(0, samples.length, ...samples.flatMap(({ shows }, i) => [1, (shows - i + early) * tick]))) : [],
            box("stss", long(0, samples.filter(({ key }) => key).length, ...samples.flatMap(({ key }, i) => (key ? [i + 1] : [])))),
            box("stsc", long(0, 1, 1, samples.length, 1)),
            box("stsz", long(0, 0, samples.length, ...samples.map(({ data }) => data.length))),
            box("stco", long(0, 1, start)))))));
  const start = kind.length + index(0).length + 8;
  return [new Uint8Array([...kind, ...index(start), ...long(8 + samples.reduce((sum, { data }) => sum + data.length, 0)), ...letters("mdat")]), ...samples.map(({ data }) => data)];
}
