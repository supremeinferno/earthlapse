// The last 24 hours over the region of a place, from the weather satellites, inside the visitor's browser. page.js starts this
// worker when "Last 24 hours" is pressed, and hears how far it is and then the pictures, in the shape of a place's own.
//
// These satellites stand still above the equator and take a picture every 10 or 15 minutes. They see clouds, smoke and dust,
// but a pixel is one to three kilometres wide: a town is a dot. So this shows some 1,600 km around the place.
//
// Nothing here is younger than an hour. EUMETSAT gives Meteosat's pictures away from that age on, for any use; for younger
// ones a website needs a licence (EUMETSAT Data Policy, January 2026, Article 14). One rule for all the satellites is simplest.
//
// A worker follows its own security policy and not the page's, so the page itself still talks to its own site only.
"use strict";

const EUMETSAT = "https://view.eumetsat.int/geoserver/ows";
const GIBS = "https://gibs.earthdata.nasa.gov/wms/epsg3857/best/wms.cgi";
const COAST = "backgrounds:ne_10m_coastline"; // EUMETSAT's, from Natural Earth: in the public domain, and it covers all the world

const RAD = Math.PI / 180;
const MINUTE = 60000;
const AGE = 60 * MINUTE;    // of the youngest picture, see above
const DAY = 24 * 60 * MINUTE;
const ACROSS = 1600;        // kilometres
const WIDE = 720;           // pixels
const FARTHEST = 64;        // degrees from the equator: beyond it the satellites only see the ground at a very low angle
const AT_ONCE = 8;          // requests under way
const PATIENCE = 30000;     // milliseconds for one of them
const ENOUGH = 0.4;         // of the pictures, if the others don't come
const DARK = 4, BRIGHT = 20; // degrees of the sun above the horizon: from night to day. Below that the sun lights the ground too little

// `day` is the layer with colours or brightness, which needs the sun, and `night` the warmth, which doesn't. With one layer
// for both, the service has put them together. `west` and `east` say for which places a satellite is the best one, and `step`
// how many minutes lie between two pictures: EUMETSAT's service needs a few seconds for each. None of them sees a city's lights.
// NOAA's guide to GeoColor says that those of GOES never change; about Meteosat's it's only known that another satellite saw them.
const FIXED = "City lights at night are a fixed map under the clouds, not the lights of that night.";
const SATELLITES = [
  { name: "NOAA's GOES-West", west: -180, east: -106, service: GIBS, step: 30, both: "GOES-West_ABI_GeoColor", lights: FIXED, credit: () => "Contains modified NOAA GOES-West data, NASA GIBS" },
  { name: "NOAA's GOES-East", west: -106, east: -30, service: GIBS, step: 30, both: "GOES-East_ABI_GeoColor", lights: FIXED, credit: () => "Contains modified NOAA GOES-East data, NASA GIBS" },
  { name: "Europe's Meteosat", west: -30, east: 50, service: EUMETSAT, step: 60, both: "mtg_fd:rgb_geocolour", lights: "City lights at night are put in from another satellite's map.", credit: (year) => `Contains modified EUMETSAT Meteosat data ${year}` },
  { name: "Europe's Meteosat over the Indian Ocean", west: 50, east: 105, service: EUMETSAT, step: 60, day: "msg_iodc:rgb_naturalenhncd", night: "msg_iodc:ir108", credit: (year) => `Contains modified EUMETSAT Meteosat data ${year}` },
  { name: "Japan's Himawari", west: 105, east: 180, service: GIBS, step: 30, day: "Himawari_AHI_Band3_Red_Visible_1km", night: "Himawari_AHI_Band13_Clean_Infrared", grey: true, credit: () => "Contains modified JMA Himawari data, NASA GIBS" },
];

class Problem extends Error {} // something the visitor should read, in whole sentences

onmessage = async ({ data: order }) => {
  try {
    postMessage({ made: await lastDay(order) });
  } catch (error) {
    postMessage({ problem: error instanceof Problem ? error.message : `Something went wrong: ${error.message}` });
  }
};

let busy = 0;
const line = [];
async function get(url) {
  if (busy < AT_ONCE) busy++;
  else await new Promise((turn) => { line.push(turn); });
  try {
    for (let go = 1; ; go++) {
      try {
        const response = await fetch(url, { signal: AbortSignal.timeout(PATIENCE) });
        const blob = await response.blob();
        if (response.ok && blob.type.startsWith("image/")) return blob; // a time that isn't there is answered with a message
        if (response.ok || response.status < 500) return null;
        throw new Error(`HTTP ${response.status}`);
      } catch (error) {
        if (go === 2) return null;
        await new Promise((over) => { setTimeout(over, 1500); });
      }
    }
  } finally {
    if (line.length) line.shift()();
    else busy--;
  }
}

// How high the sun stands at a moment, in degrees above the horizon: good to about half a degree.
function sunOver(lat, lon, time) {
  const days = time / 86400000 - 10957.5; // since noon of 1 January 2000
  const mean = (357.529 + 0.98560028 * days) * RAD;
  const along = (280.459 + 0.98564736 * days + 1.915 * Math.sin(mean) + 0.02 * Math.sin(2 * mean)) * RAD;
  const tilt = 23.439 * RAD, down = Math.asin(Math.sin(tilt) * Math.sin(along));
  const right = Math.atan2(Math.cos(tilt) * Math.sin(along), Math.cos(along)) / RAD;
  const turned = (280.46062 + 360.98564737 * days + lon - right) * RAD;
  return Math.asin(Math.sin(lat * RAD) * Math.sin(down) + Math.cos(lat * RAD) * Math.cos(down) * Math.cos(turned)) / RAD;
}

const METRES = 20037508.342789244; // from the middle of the web's usual map to its edge
const eastOf = (lon) => (lon / 180) * METRES;
const northOf = (lat) => (Math.log(Math.tan((45 + lat / 2) * RAD)) / Math.PI) * METRES;
const latAt = (north) => (2 * Math.atan(Math.exp((north / METRES) * Math.PI)) - Math.PI / 2) / RAD;

function around({ center: [lat, lon], shape }) {
  const middle = [lat, lon].map((degrees) => Math.round(2 * degrees) / 2); // to half a degree: the services don't learn the place itself
  const half = (ACROSS * 500) / Math.cos(middle[0] * RAD), ratio = shape[1] / shape[0];
  let x = eastOf(middle[1]);
  x = Math.min(METRES - half, Math.max(half - METRES, x)); // the map ends at the date line
  const y = northOf(middle[0]), size = [WIDE, 2 * Math.round((WIDE * ratio) / 2)];
  const box = [x - half, y - half * ratio, x + half, y + half * ratio];
  return { box, size, at: [(size[0] * (eastOf(lon) - box[0])) / (box[2] - box[0]), (size[1] * (box[3] - northOf(lat))) / (box[3] - box[1])] };
}

const two = (number) => String(number).padStart(2, "0");
// In the visitor's own time, because that is how long ago it was for them. With how far that is from UTC, for whoever gets the video.
function clock(time, step) {
  const then = new Date(time), off = -then.getTimezoneOffset(), far = Math.abs(off);
  return {
    label: `${two(then.getHours())}:${two(then.getMinutes())}`,
    when: `${then.toLocaleDateString("en-GB", { day: "numeric", month: "short" })}, UTC${off ? `${off < 0 ? "−" : "+"}${Math.floor(far / 60)}${far % 60 ? `:${two(far % 60)}` : ""}` : ""}`,
    tick: then.getHours() % 6 === 0 && then.getMinutes() * MINUTE < step ? `${two(then.getHours())}:${two(then.getMinutes())}` : "",
  };
}

async function lastDay(order) {
  const { center } = order;
  if (Math.abs(center[0]) > FARTHEST) throw new Problem("The weather satellites stand above the equator, and can't see a place this close to a pole.");
  const satellite = SATELLITES.find(({ west, east }) => center[1] >= west && center[1] < east) || SATELLITES.at(-1);
  const { box, size, at } = around(order), [width, height] = size;
  const url = (layer, time) => `${satellite.service}?${new URLSearchParams({
    service: "WMS", version: "1.1.1", request: "GetMap", layers: layer, styles: "", srs: "EPSG:3857", bbox: box.map(Math.round).join(), width, height, format: "image/jpeg", time: `${new Date(time).toISOString().slice(0, 19)}Z`,
  })}`;
  const coast = get(`${EUMETSAT}?${new URLSearchParams({
    service: "WMS", version: "1.1.1", request: "GetMap", layers: COAST, styles: "", srs: "EPSG:3857", bbox: box.map(Math.round).join(), width, height, format: "image/png", transparent: true,
  })}`).then((blob) => blob && createImageBitmap(blob)).catch(() => null);

  // On the full hour where the visitor is, also in India, where that is half past in UTC. All the satellites have a picture then.
  const step = satellite.step * MINUTE, half = Math.abs(new Date().getTimezoneOffset() % 60) === 30 ? 30 * MINUTE : 0;
  const latest = Math.floor((Date.now() - AGE - half) / step) * step + half, frames = DAY / step + 1;
  const times = Array.from({ length: frames }, (_, i) => latest - (frames - 1 - i) * step);
  let done = 0;
  const tell = () => postMessage({ stage: `Getting the last 24 hours, ${done} of ${frames}`, percent: Math.round((100 * done) / frames) });
  tell();
  const corners = [[box[3], box[0]], [box[3], box[2]], [box[1], box[0]], [box[1], box[2]]].map(([north, east]) => [latAt(north), (180 * east) / METRES]);
  const got = await Promise.all(times.map(async (time) => {
    let layers = [];
    if (satellite.both) layers = [await get(url(satellite.both, time))];
    else {
      const heights = corners.map(([lat, lon]) => sunOver(lat, lon, time));
      const [day, night] = [Math.max(...heights) > DARK, Math.min(...heights) < BRIGHT];
      layers = await Promise.all([day ? get(url(satellite.day, time)) : undefined, night ? get(url(satellite.night, time)) : undefined]);
    }
    done++;
    tell();
    return { time, layers };
  }));

  const pen = new OffscreenCanvas(width, height).getContext("2d", { willReadFrequently: true }), edge = await coast, years = [];
  let before = "";
  for (const { time, layers } of got) {
    if (layers.includes(null)) continue; // it never came
    const same = (await Promise.all(layers.map(async (blob) => blob && crypto.subtle.digest("SHA-1", await blob.arrayBuffer())))).map((sum) => sum && new Uint8Array(sum).join()).join("/");
    if (same === before) continue; // in place of a picture that is missing, a service may send the last one that it has
    before = same;
    const pictures = await Promise.all(layers.map((blob) => blob && createImageBitmap(blob).catch(() => null)));
    if (pictures.includes(null) || !drawSky(pen, pictures, { time, box, size })) continue;
    if (edge) {
      pen.globalAlpha = 0.55;
      pen.drawImage(edge, 0, 0);
      pen.globalAlpha = 1;
    }
    ring(pen, at);
    const picture = new FileReaderSync().readAsDataURL(await pen.canvas.convertToBlob({ type: "image/jpeg", quality: 0.85 }));
    years.push({ year: new Date(time).getFullYear(), time, ...clock(time, step), picture });
  }
  if (years.length < ENOUGH * frames) throw new Problem("The weather satellite's pictures didn't come. Try again in a few minutes.");

  const last = years.at(-1), missing = frames - years.length;
  const notes = [
    `The ring is ${order.title}. The latest picture is from ${last.label} your time: each is shown an hour after it was taken, or later.`,
    satellite.both ? satellite.lights : `At night it shows warmth instead of light: ${satellite.grey ? "the coldest, highest clouds are in colour" : "the colder a cloud, the brighter"}.`,
    missing ? `The service lacks ${missing} of the ${frames} pictures.` : "",
  ];
  return {
    view: "sky", size_km: [ACROSS, (ACROSS * height) / width], shape: size, years, pace: satellite.step === 60 ? 190 : 110, hold: 1500,
    note: notes.filter(Boolean).join(" "),
    detail: [
      `Taken by ${satellite.name}, one picture every ${satellite.step === 60 ? "hour" : "half hour"}, about ${ACROSS.toLocaleString("en")} km across. Each pixel is one to three kilometres wide, so a town is a dot.`,
      satellite.grey ? "By day this satellite's free pictures are black and white." : satellite.both ? "" : "By day the colours bring out plants and bare ground, and aren't quite what an eye would see.",
    ].filter(Boolean).join(" "),
    credit: satellite.credit(new Date(last.time).getUTCFullYear()),
  };
}

// Puts a moment on the canvas: by day what the sun shows, by night the warmth, and where one turns into the other a mix of
// both by the height of the sun. False if there is nothing on it.
function drawSky(pen, [day, night], { time, box, size: [width, height] }) {
  const read = (picture) => { pen.drawImage(picture, 0, 0, width, height); picture.close(); return pen.getImageData(0, 0, width, height); };
  const one = day || night, other = day && night ? night : null;
  const image = read(one), pixels = image.data;
  let light = 0;
  for (let i = 0; i < pixels.length; i += 4 * 97) light += pixels[i] + pixels[i + 1] + pixels[i + 2];
  if (light / (pixels.length / (4 * 97)) < 3 && !other) return false; // black from edge to edge
  if (!other) return true;
  const dark = read(other).data, CELL = 8; // the sun's height changes slowly: once for each 8 × 8 pixels
  for (let top = 0; top < height; top += CELL) {
    const lat = latAt(box[3] - ((top + CELL / 2) / height) * (box[3] - box[1]));
    for (let left = 0; left < width; left += CELL) {
      const lon = (180 * (box[0] + ((left + CELL / 2) / width) * (box[2] - box[0]))) / METRES;
      const part = Math.min(1, Math.max(0, (sunOver(lat, lon, time) - DARK) / (BRIGHT - DARK)));
      for (let y = top; y < Math.min(height, top + CELL); y++) {
        for (let x = left, i = 4 * (y * width + left); x < Math.min(width, left + CELL); x++, i += 4) {
          for (let c = 0; c < 3; c++) pixels[i + c] = part * pixels[i + c] + (1 - part) * dark[i + c];
        }
      }
    }
  }
  pen.putImageData(image, 0, 0);
  return true;
}

function ring(pen, [x, y]) {
  for (const [colour, wide] of [["rgb(0 0 0 / 0.7)", 5], ["#ffb454", 2.5]]) {
    pen.beginPath();
    pen.arc(x, y, 9, 0, 2 * Math.PI);
    pen.lineWidth = wide;
    pen.strokeStyle = colour;
    pen.stroke();
  }
}
