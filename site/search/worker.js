// Makes the timelapse of any place inside the visitor's browser, for the search box of the website. page.js starts
// this worker when somebody searches, sends it the form, and hears how far it is, which place was found, and at
// the end the finished timelapse, in the shape of web.py's place_data.
//
// It goes about it like the earthlapse program does (see src/earthlapse, and the reasons given there), but gets the
// pictures from somewhere else. The program reads the satellite's own files. Those are made of big blocks: ten years
// of one small place are 60 MB and more. Here, Microsoft's Planetary Computer cuts the place out of them first.
//
// A worker follows its own security policy and not the page's, so the page itself still talks to its own site only.
"use strict";

const CATALOGUE = "https://planetarycomputer.microsoft.com/api/stac/v1/search";
const CUTTER = "https://planetarycomputer.microsoft.com/api/data/v1/item/bbox";
const COLLECTION = "sentinel-2-l2a";
const PLACE_SEARCH = "https://nominatim.openstreetmap.org/search";
const ARTICLES = "https://www.wikidata.org/w/api.php";
const EARTH = "https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const RAD = Math.PI / 180;
const DEGREE = 111320;  // metres in a degree of latitude

const AT_ONCE = 24;     // requests under way; with more, each only takes longer
const PATIENCE = 45000; // milliseconds for one of them
const FINEST = 10;      // metres to a pixel: the satellite sees nothing smaller
const WIDEST = 1000;    // pixels to a side; a bigger area gets coarser ones
const SAMPLES = 24;     // points to a side on which to work out how much of the area a pass reaches
const VIEWS = 3;        // clear ones wanted of every pixel, so that the median drops a cloud the cloud map missed
const PASSES = 6;       // blended into a year at most
const ENOUGH = [[3, 0.96], [2, 0.96], [1, 0.97], [1, 0.985], [1, 0.985]]; // see make(): how many clear views, of how much of the area
const UNCLEAR = new Set([0, 1, 3, 8, 9, 10]); // composite.py's NOT_GROUND: no data, defective, shadow, clouds
const AROUND = 8;       // degrees to each side of a place that the globe shows sharper, as in ../globe/globe.js

class Problem extends Error {} // something the visitor should read, in whole sentences

let lacking = null; // the timelapse just made, if some of its pictures never came: `again` gets them
let survey = null;  // only the chosen passes and their maps, in case the visitor asks for water

const unreachable = (order) => new Problem(`Couldn't reach the satellite pictures. Check the internet connection, then ${order.linked ? "reload the page" : "try again"}.`);

onmessage = async ({ data: order }) => {
  try {
    if (order.water) return postMessage({ water: await measureWater() });
    postMessage({ made: await (order.again ? again() : make(order)), canMeasure: true });
  } catch (error) {
    postMessage({ problem: error instanceof Problem ? error.message : `Something went wrong: ${error.message}` });
  }
};

// ---- asking other computers ----

let busy = 0;
const line = [];
const pause = (ms) => new Promise((over) => { setTimeout(over, ms); });

// What `url` answers, as a Blob. Three tries: a busy server says so now and then. One that says nothing for all of
// PATIENCE gets no other: the visitor has the other years to look at, and a button to ask again.
async function get(url, options) {
  if (busy < AT_ONCE) busy++;
  else await new Promise((turn) => { line.push(turn); });
  const began = Date.now();
  try {
    for (let go = 1; ; go++) {
      try {
        const response = await fetch(url, { ...options, signal: AbortSignal.timeout(PATIENCE) });
        if (response.ok) return await response.blob();
        if (response.status < 500 && response.status !== 429) go = 3; // it won't be there later either
        throw new Error(`HTTP ${response.status}`);
      } catch (error) {
        if (go >= 3 || Date.now() - began >= PATIENCE) throw error;
        await pause(1500 * go);
      }
    }
  } finally {
    if (line.length) line.shift()();
    else busy--;
  }
}

async function search(question, wanted) {
  const body = { collections: [COLLECTION], ...question, fields: { include: wanted, exclude: ["assets", "links", "bbox"] } };
  const answer = await get(CATALOGUE, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return JSON.parse(await answer.text()).features;
}

// ---- the place ----

function squareAround([lat, lon], side) {
  const up = side / 2 / DEGREE, across = up / Math.max(Math.cos(lat * RAD), 0.01);
  return [lon - across, lat - up, lon + across, lat + up].map((degrees) => Number(degrees.toFixed(6)));
}

// How wide a match of the place search is on the ground, in metres.
function width({ boundingbox }) {
  const [south, north, west, east] = boundingbox.map(Number);
  return Math.max((east - west) * DEGREE * Math.cos(((south + north) / 2) * RAD), (north - south) * DEGREE);
}

// The first match, unless it is an area too big to show whole and a city or town of the same name lies in it:
// “Patiala” is a district 93 km across before it is a city.
function best([first, ...others]) {
  if (!first || 1.3 * width(first) <= 25000) return first;
  const [south, north, west, east] = first.boundingbox.map(Number);
  const inside = ({ lat, lon }) => Number(lat) >= south && Number(lat) <= north && Number(lon) >= west && Number(lon) <= east;
  return others.find((other) => ["city", "town"].includes(other.addresstype) && other.name === first.name && inside(other) && width(other) < width(first)) || first;
}

async function findPlace(order) {
  const typed = order.place.trim();
  const asked = order.size === "auto" ? 0 : 1000 * parseFloat(order.size);
  const point = /^(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)$/.exec(typed);
  if (point) {
    const center = [Number(point[1]), Number(point[2])];
    if (Math.abs(center[0]) > 90 || Math.abs(center[1]) > 180) throw new Problem("That point is off the map. Latitude comes first, then longitude, for example 18.99, 73.07.");
    return { title: order.title || center.join(", "), matched: null, region: order.region || null, center, side: asked || 6000, notes: [], wiki: order.wiki || null };
  }

  const top = best(await lookUp(typed));
  if (!top) throw new Problem(`OpenStreetMap has no place called “${typed}”. Add the city or country, or type the point as latitude, longitude, for example 18.99, 73.07.`);
  const [south, north, west, east] = top.boundingbox.map(Number);
  const kind = (top.type || "").replaceAll("_", " ");
  const middle = [(south + north) / 2, (west + east) / 2];
  const across = width(top);
  const place = { title: top.name || top.display_name.split(",")[0], matched: top.display_name + (kind && kind !== "yes" ? ` (${kind})` : ""), center: middle, notes: [] };
  place.wiki = /^Q[1-9]\d{0,11}$/.test(top.extratags?.wikidata) ? top.extratags.wikidata : null;
  if (asked) place.side = asked;
  else if (across < 500) place.side = 6000; // as good as a point
  else place.side = Math.min(25000, Math.max(4000, 1.3 * across));
  if (1.3 * across > 25000) { // too big to show whole: rather its centre than the middle of its outline, often open country
    place.center = [Number(top.lat), Number(top.lon)];
    if (!asked) place.notes.push(`The place is about ${Math.round(across / 1000)} km across, so this shows the 25 km around its centre. Choose a size to change that.`);
  }
  return place;
}

// OpenStreetMap's search is free, and all visitors of this site share one question a second on it. So: only when the
// button is pressed, never while typing, and no question twice (operations.osmfoundation.org/policies/nominatim).
async function lookUp(name) {
  const url = `${PLACE_SEARCH}?${new URLSearchParams({ q: name, format: "jsonv2", limit: 5, "accept-language": "en", extratags: 1 })}`;
  let kept = null;
  try {
    kept = await caches.open("places");
    const before = await kept.match(url);
    if (before) return await before.json();
  } catch { /* a private window may refuse to remember */ }
  let response;
  try {
    response = await fetch(url, { signal: AbortSignal.timeout(PATIENCE) });
  } catch {
    throw new Problem("Couldn't reach OpenStreetMap to find the place. Check the internet connection, then try again.");
  }
  if (!response.ok) {
    const why = [403, 429].includes(response.status) ? "is busy: it's a free server that everyone here shares" : "isn't working right now";
    throw new Problem(`OpenStreetMap's place search ${why}. Try again in a minute, or type the point as latitude, longitude, for example 18.99, 73.07: that needs no search.`);
  }
  if (kept) await kept.put(url, response.clone()).catch(() => { /* full: then not */ });
  return response.json();
}

// The title of the English Wikipedia article about a place, or null. OpenStreetMap gives the place's number in Wikidata,
// which knows its articles in all languages. Nothing waits for this for long: without an answer there is just no link.
async function article(wiki) {
  if (!wiki) return null;
  const question = { action: "wbgetentities", ids: wiki, props: "sitelinks", sitefilter: "enwiki", format: "json", origin: "*" };
  try {
    const response = await fetch(`${ARTICLES}?${new URLSearchParams(question)}`, { signal: AbortSignal.timeout(10000) });
    const [item] = Object.values((await response.json()).entities);
    return item.sitelinks.enwiki.title;
  } catch {
    return null;
  }
}

// The ground around the place for the globe, sharper than the globe's own picture.
async function sendGround([lat, lon]) {
  const side = AROUND / Math.cos(lat * RAD);
  if (Math.abs(lat) + AROUND > 90 || Math.abs(lon) + side > 180) return; // the service's picture ends there
  const blob = await get(`${EARTH}?${new URLSearchParams({
    SERVICE: "WMS", VERSION: "1.1.1", REQUEST: "GetMap", SRS: "EPSG:4326", LAYERS: "BlueMarble_ShadedRelief_Bathymetry",
    BBOX: [lon - side, lat - AROUND, lon + side, lat + AROUND].join(), WIDTH: 768, HEIGHT: 768, FORMAT: "image/jpeg",
  })}`);
  const ground = await createImageBitmap(blob);
  postMessage({ ground }, [ground]);
}

// ---- when ----

const lastDay = (year, month) => new Date(Date.UTC(year, month, 0));
const unfinished = (year, months) => lastDay(year, months[1]).toISOString().slice(0, 10) >= new Date().toISOString().slice(0, 10);
const during = (year, [first, last]) => `${year}-${String(first).padStart(2, "0")}-01T00:00:00Z/${lastDay(year, last).toISOString().slice(0, 10)}T23:59:59Z`;
const middle = (values) => { const v = [...values].sort((a, b) => a - b), half = v.length >> 1; return v.length % 2 ? v[half] : (v[half - 1] + v[half]) / 2; };

// The three months in a row with the least cloud, judged by last year. Far from the equator only outside of winter.
async function clearestMonths([lat, lon]) {
  const seen = await search(
    { intersects: { type: "Point", coordinates: [lon, lat] }, datetime: during(new Date().getFullYear() - 1, [1, 12]), limit: 1000 },
    ["properties.datetime", "properties.eo:cloud_cover"],
  );
  const cloud = Array.from({ length: 13 }, () => []);
  for (const { properties } of seen) cloud[Number(properties.datetime.slice(5, 7))].push(properties["eo:cloud_cover"]);
  const typical = cloud.map((values) => (values.length ? middle(values) : 100));
  let best = null, least = Infinity;
  for (let first = 1; first <= 10; first++) {
    if ((lat > 35 && (first < 4 || first > 8)) || (lat < -35 && first !== 1 && first !== 10)) continue;
    const sum = typical[first] + typical[first + 1] + typical[first + 2];
    if (sum < least) [best, least] = [first, sum];
  }
  return [best, best + 2];
}

// ---- which passes ----

// Which points of a grid over the area lie inside a pass's outline.
function reached(outline, [west, south, east, north]) {
  const inside = new Uint8Array(SAMPLES ** 2);
  const shapes = outline.type === "Polygon" ? [outline.coordinates] : outline.coordinates;
  for (let i = 0; i < inside.length; i++) {
    const lon = west + (((i % SAMPLES) + 0.5) * (east - west)) / SAMPLES;
    const lat = south + ((Math.floor(i / SAMPLES) + 0.5) * (north - south)) / SAMPLES;
    inside[i] = shapes.some((rings) => {
      let within = false; // turns over at every line crossed on the way east, those of holes too
      for (const ring of rings) {
        for (let a = 0, b = ring.length - 1; a < ring.length; b = a++) {
          const [xa, ya] = ring[a], [xb, yb] = ring[b];
          if (ya > lat !== yb > lat && lon < ((xb - xa) * (lat - ya)) / (yb - ya) + xa) within = !within;
        }
      }
      return within;
    });
  }
  return inside;
}

const count = (flags) => flags.reduce((sum, flag) => sum + flag, 0);

// What passed over the area in one year's months: one pass for each satellite and day. Its tiles overlap, so they
// belong together: counted as two passes, one moment would be two of three views, and its clouds would win the median.
async function passesOver(box, year, months) {
  const found = await search(
    { bbox: box, datetime: during(year, months), query: { "eo:cloud_cover": { lt: 80 } }, sortby: [{ field: "eo:cloud_cover", direction: "asc" }], limit: 500 },
    ["id", "geometry", "properties.datetime", "properties.eo:cloud_cover", "properties.s2:processing_baseline"],
  );
  const tiles = new Map(); // a tile can be there twice, made again later: the last one counts
  for (const { id, geometry, properties } of found) {
    // Which tile it is stands in its name, as _T43QBB_. The catalogue had it among the properties too, until the end of November 2026.
    const day = properties.datetime.slice(0, 10), key = day + id.split("_").at(-2), made = id.split("_").at(-1);
    if (tiles.has(key) && tiles.get(key).made >= made) continue;
    const reach = reached(geometry, box);
    if (!count(reach)) continue;
    tiles.set(key, { id, made, moment: id.slice(0, 3) + day, reach, clear: 1 - properties["eo:cloud_cover"] / 100, raised: properties["s2:processing_baseline"] >= "04.00" });
  }
  const passes = new Map();
  const [start, end] = during(year, months).split("/").map(Date.parse);
  for (const tile of [...tiles.values()].sort((a, b) => count(b.reach) - count(a.reach))) {
    const off = Math.abs(2 * (Date.parse(tile.moment.slice(3)) - start) / (end - start) - 1); // 0 in the middle of the months, 1 at either end
    const pass = passes.get(tile.moment) || { tiles: [], reach: new Uint8Array(SAMPLES ** 2), clear: 0, fits: 1 - 0.15 * off };
    const adds = tile.reach.map((there, i) => there && !pass.reach[i]);
    if (!count(adds)) continue;
    pass.clear = (pass.clear * count(pass.reach) + tile.clear * count(adds)) / (count(pass.reach) + count(adds));
    pass.reach = pass.reach.map((there, i) => there || adds[i]);
    pass.tiles.push(tile);
    passes.set(tile.moment, pass);
  }
  return inOrder([...passes.values()]);
}

// The most promising first: the ones likely to show the most ground that still lacks clear views, and rather from the middle
// of the months: a field that is green in February and bare in April should be the same every year. `expected` says how
// many clear views a pixel should have once the pass has been added.
function inOrder(passes) {
  const views = new Float32Array(SAMPLES ** 2), order = [], left = [...passes];
  while (left.length) {
    const promise = left.map((pass) => pass.clear * pass.fits * pass.reach.reduce((sum, there, i) => sum + (there ? Math.max(0.05, VIEWS + 1 - views[i]) : 0), 0));
    const [pass] = left.splice(promise.indexOf(Math.max(...promise)), 1);
    pass.reach.forEach((there, i) => { if (there) views[i] += pass.clear; });
    pass.expected = views.reduce((sum, v) => sum + Math.min(v, VIEWS), 0) / views.length;
    order.push(pass);
  }
  return order;
}

// The passes to blend: each time the one that clearly shows the most pixels still short of views, until 99% have enough.
// `share(n)` is how much of the area they show clearly at least n times.
function choose(passes) {
  const seen = new Uint8Array(passes[0].clearly.length), left = [...passes], picks = [];
  const share = (views) => { let enough = 0; for (const s of seen) if (s >= views) enough++; return enough / seen.length; };
  while (left.length && picks.length < PASSES && share(VIEWS) < 0.99) {
    const gains = left.map(({ clearly }) => { let gain = 0; for (let i = 0; i < seen.length; i++) if (clearly[i] && seen[i] < VIEWS) gain++; return gain; });
    const most = Math.max(...gains);
    if (!most) break;
    const [pick] = left.splice(gains.indexOf(most), 1);
    for (let i = 0; i < seen.length; i++) seen[i] += pick.clearly[i];
    picks.push(pick);
  }
  return { picks, share };
}

// ---- pictures ----

async function pixels(area, blob, size) {
  const image = await createImageBitmap(blob, { colorSpaceConversion: "none" }).catch(() => null);
  if (!image || image.width !== size || image.height !== size) {
    image?.close();
    area.lost++; // an unreadable or incomplete picture is missing too
    return null;
  }
  const pen = new OffscreenCanvas(size, size).getContext("2d", { willReadFrequently: true });
  pen.drawImage(image, 0, 0);
  image.close();
  return pen.getImageData(0, 0, size, size).data;
}

// `area.lost` counts the pictures that never came: a year without them says so, and doesn't blame the clouds.
const cut = (area, tile, size, kind, what) =>
  get(`${CUTTER}/${area.box}/${size}x${size}.${kind}?collection=${COLLECTION}&item=${tile.id}&${what}`).catch((error) => { area.lost++; throw error; });

// Fills in `from`, the tile each pixel of the pass comes from, counting from 1 (0: none reaches it), and `clearly`, whether
// it shows the ground there. The map has 11 classes; asked for as 0 to 255, a browser that changes the pixels a script
// reads a little, as Brave does, can't turn one into another.
async function readCloudMap(pass, area) {
  const maps = await Promise.all(pass.tiles.map((tile) =>
    cut(area, tile, area.half, "png", "assets=SCL&resampling=nearest&rescale=0,12").then((blob) => pixels(area, blob, area.half)).catch(() => null)));
  const side = area.half, from = new Uint8Array(side ** 2), bad = new Uint8Array(side ** 2).fill(1);
  pass.snow = null;
  maps.forEach((map, t) => {
    if (!map) return;
    for (let i = 0; i < from.length; i++) {
      const kind = Math.round((map[4 * i] * 12) / 255);
      if (from[i] || !kind) continue;
      from[i] = t + 1;
      bad[i] = UNCLEAR.has(kind) ? 1 : 0;
      if (kind === 11) (pass.snow ??= new Uint8Array(from.length))[i] = 1;
    }
  });
  // A cloud's rim is hazy, and the map is coarse: leave out one more pixel all round.
  pass.clearly = bad.map((is, i) => (is || (i % side && bad[i - 1]) || ((i + 1) % side && bad[i + 1]) || bad[i - side] || bad[i + side] ? 0 : 1));
  pass.from = from;
}

// ---- open water, only on request ----

// Compare the two bands before the service turns them into a picture. Equal readings stay dry,
// and the 1000 added to both bands in newer files makes no difference. Transparent means no data.
const WATER = "expression=where(B03>B08,1,0)&asset_as_band=true&rescale=0,1";

async function waterIn(row) {
  const { box, half, side } = survey, area = { box, lost: 0 };
  const seen = new Uint8Array(half ** 2), wet = new Uint8Array(seen.length);
  await Promise.all(row.picks.flatMap((pass) => pass.tiles.map(async (tile, t) => {
    if (!pass.from.some((source, i) => source === t + 1 && pass.clearly[i])) return;
    // Keep the small, packed maps if one fails, so a retry only asks for the missing ones.
    const blob = tile.water || await cut(area, tile, half, "png", WATER).catch(() => null);
    if (!blob) return;
    const map = await pixels(area, blob, half);
    if (!map) return;
    tile.water = blob;
    for (let i = 0; i < seen.length; i++) {
      // The same tile as in the picture wins an overlap. Snow is a clear view of dry ground.
      if (pass.from[i] !== t + 1 || !pass.clearly[i] || map[4 * i + 3] < 128) continue;
      seen[i]++;
      if (!pass.snow?.[i] && map[4 * i] >= 128) wet[i]++;
    }
  })));
  if (area.lost) return { year: row.year, why: "Missing water pictures", retry: true };

  // As in composite.py's water_area, two wet views out of three count as two thirds of a pixel.
  let total = 0, unseen = 0;
  for (let i = 0; i < seen.length; i++) {
    if (seen[i]) total += wet[i] / seen[i];
    else unseen++;
  }
  if (unseen === seen.length) return { year: row.year, why: "No clear view" };
  return { year: row.year, km2: total * (side / half / 1000) ** 2, unseen: unseen / seen.length };
}

function waterRows() {
  return survey.years.map(({ year, reading }) => reading || { year, why: "Not measured yet", retry: true });
}

async function measureWater() {
  survey.asked = true;
  // Unpack one year's maps at a time, even on a phone looking at ten years.
  for (const row of survey.years) {
    if (!row.picks) continue;
    postMessage({ measuring: row.year });
    row.reading = await waterIn(row);
    if (!row.reading.retry) delete row.picks;
  }
  return waterRows();
}

// Desert sand is brighter than the ready-made pictures can show, and turns yellow in them. Then the same is made from the
// red, green and blue light itself, with room for twice as bright. Newer files have 1000 added to every value.
const RANGE = 5000;
const colours = (tile, bright) => bright
  ? `assets=B04&assets=B03&assets=B02&rescale=${tile.raised ? `1000,${1000 + RANGE}` : `0,${RANGE}`}`
  : "assets=visual&asset_bidx=visual|1,2,3";

// Is this such a place? A small picture from three of the years tells: see composite.py's lost_colour. Null if none came.
async function tooBright(area, tiles) {
  const lost = await Promise.all(tiles.map(async (tile) => {
    try {
      const small = await pixels(area, await cut(area, tile, 100, "webp", colours(tile, false)), 100);
      if (!small) return null;
      let cut_off = 0, there = 0;
      for (let i = 0; i < small.length; i += 4) {
        const high = [0, 1, 2].filter((c) => small[i + c] >= 250).length;
        if (small[i] + small[i + 1] + small[i + 2] > 6) there++;
        if (high === 1 || high === 2) cut_off++;
      }
      return there ? cut_off / there : 0;
    } catch {
      return null;
    }
  }));
  const told = lost.filter((part) => part !== null);
  return told.length ? middle(told) > 0.1 : null;
}

let unpacking = Promise.resolve();

// One year's picture: for every pixel the median of its clear views, or of all if none is clear. Pictures stay packed until
// it is this year's turn, because unpacked, all of them at once would be too much for a phone.
async function blend(picks, area, bright) {
  const packed = await Promise.all(picks.map((pass) => Promise.all(pass.tiles.map((tile) =>
    cut(area, tile, area.size, "webp", colours(tile, bright)).catch(() => null).finally(area.step)))));
  const mine = unpacking.then(async () => {
    const views = [];
    for (const [p, pass] of picks.entries()) {
      const layers = [];
      for (const blob of packed[p]) layers.push(blob && await pixels(area, blob, area.size));
      if (layers.some(Boolean)) views.push({ ...pass, layers });
    }
    return views.length ? median(views, area, bright) : null;
  });
  unpacking = mine.catch(() => { /* its own year says so */ });
  return mine;
}

function median(views, { size, half }, bright) {
  const levels = new Uint16Array(3 * size ** 2), valid = new Uint8Array(size ** 2);
  const use = new Array(views.length), values = new Array(views.length);
  let unclear = 0;
  for (let y = 0, i = 0; y < size; y++) {
    for (let x = 0; x < size; x++, i++) {
      const m = (y >> 1) * half + (x >> 1);
      let clear = 0, any = 0;
      for (const view of views) {
        const layer = view.from[m] && view.layers[view.from[m] - 1];
        if (!layer) continue;
        if (view.clearly[m]) { if (!clear) any = 0; clear++; } else if (clear) continue;
        use[any++] = layer;
      }
      if (!any) continue;
      valid[i] = 1;
      if (!clear) unclear++;
      for (let c = 0; c < 3; c++) {
        for (let v = 0; v < any; v++) { // sorted as they come: there are six at most
          const value = use[v][4 * i + c];
          let at = v;
          while (at && values[at - 1] > value) { values[at] = values[at - 1]; at--; }
          values[at] = value;
        }
        const level = any % 2 ? values[any >> 1] : (values[any / 2 - 1] + values[any / 2]) / 2;
        levels[3 * i + c] = Math.round(bright ? 1 + (level * RANGE * 254) / (255 * 2500) : level); // on the ready-made pictures' scale
      }
    }
  }
  return { levels, valid, passes: views.length, cloudy: unclear / valid.length, empty: 1 - count(valid) / valid.length };
}

// ---- colours: render.py's haze_offsets, white_point and apply_stretch ----

// The level that `percent` of the pixels lie below. `levels` go up; `counts` says how many pixels each has.
function percentile(levels, counts, percent) {
  const rank = (percent / 100) * (counts.reduce((sum, n) => sum + n, 0) - 1);
  let passed = 0, low = null;
  for (let l = 0; l < counts.length; l++) {
    passed += counts[l];
    if (low === null && passed > Math.floor(rank)) low = levels[l];
    if (passed > Math.floor(rank) + 1) return low + (levels[l] - low) * (rank % 1);
  }
  return low ?? 0;
}

const LEVELS = 512; // up to twice as bright as the ready-made pictures' 255
const all = Array.from({ length: LEVELS }, (_, level) => level);

// How many pixels of a picture have each level, for red, green and blue: of single pixels, or of the average in blocks.
function histogram({ levels, valid }, size, block) {
  const counts = [0, 1, 2].map(() => new Array(LEVELS).fill(0));
  for (let y = 0; y + block <= size; y += block) {
    for (let x = 0; x + block <= size; x += block) {
      const sum = [0, 0, 0];
      let there = 0;
      for (let i = y * size + x, row = 0; row < block; row++, i += size) {
        for (let j = i; j < i + block; j++) {
          there += valid[j];
          for (let c = 0; c < 3; c++) sum[c] += levels[3 * j + c];
        }
      }
      if (there === block ** 2) for (let c = 0; c < 3; c++) counts[c][Math.round(sum[c] / there)]++;
    }
  }
  return counts;
}

// The same for every year: what is haze goes, and one brightness scale serves all, so that a change of colour is one on the
// ground. The darkest level is measured in blocks: packing a picture small leaves single pixels darker than anything there.
function correct(years, bright, size) {
  const counts = years.map((year) => histogram(year, size, 1));
  const dark = years.map((year) => histogram(year, size, 4).map((n) => percentile(all, n, 0.5)));
  const typical = [0, 1, 2].map((c) => middle(dark.map((d) => d[c])));
  const base = bright ? [0, 1, 2].map((c) => Math.min(50, ...dark.map((d) => d[c]))) : typical;
  const haze = dark.map((d) => {
    const [red, green, blue] = [0, 1, 2].map((c) => Math.max(0, d[c] - typical[c]));
    return [Math.min(red, green, blue), Math.min(green, blue), blue].map((more, c) => Math.min(d[c], base[c] + more)); // least in red, most in blue
  });
  let white = [0, 1, 2].map((c) => {
    const pairs = counts.flatMap((mine, y) => mine[c].map((n, l) => [Math.max(0, l - haze[y][c]), n])).filter(([, n]) => n).sort((a, b) => a[0] - b[0]);
    return percentile(pairs.map(([level]) => level), pairs.map(([, n]) => n), 99.5);
  });
  if (bright) white = white.map(() => Math.max(...white));
  return haze.map((offset) => offset.map((from, c) => all.map((l) => Math.floor(Math.min(1, Math.max(0, l - from) / Math.max(1, white[c])) ** 0.8 * 255 + 0.5))));
}

async function picture({ levels, valid }, tables, size) {
  const pen = new OffscreenCanvas(size, size).getContext("2d");
  const image = pen.createImageData(size, size);
  for (let i = 0; i < valid.length; i++) {
    for (let c = 0; c < 3; c++) image.data[4 * i + c] = valid[i] ? tables[c][levels[3 * i + c]] : 0;
    image.data[4 * i + 3] = 255;
  }
  pen.putImageData(image, 0, 0);
  return new FileReaderSync().readAsDataURL(await pen.canvas.convertToBlob({ type: "image/jpeg", quality: 0.88 }));
}

// ---- all of it ----

function teller() { // tells the page how far it is, which only ever goes up
  let far = 0;
  return (stage, percent) => { far = Math.max(far, Math.min(99, Math.round(percent))); postMessage({ stage, percent: far }); };
}

async function make(order) {
  const tell = teller();
  tell("finding the place", 1);
  const place = await findPlace(order);
  // Rounded before anything is made, so that the link to it and the command for the terminal show exactly the same.
  const center = place.center = place.center.map((degrees) => Number(degrees.toFixed(5)));
  const side = place.side = Math.round(place.side / 100) * 100;
  const box = squareAround(center, side);
  if (box[0] < -180 || box[2] > 180) throw new Problem("That place is right on the date line, where the satellite's map ends. Try a point a little to the east or west of it.");
  const known = { id: `search-${order.private ? "my-location" : center.join(",")}`, searched: true, title: place.title, matched: place.matched, region: place.region || null, center };
  postMessage({ found: known });
  sendGround(center).catch(() => { /* then the globe is just less sharp there */ });
  const wikipedia = article(place.wiki);

  tell("looking for the clearest months", 3);
  const reach = () => { throw unreachable(order); };
  const months = order.months === "auto" ? await clearestMonths(center).catch(reach) : order.months.split("-").map(Number);
  const now = new Date().getFullYear();
  const last = order.to || (unfinished(now, months) ? now - 1 : now);
  if (order.from > last) throw new Problem(`The first year, ${order.from}, is after the last finished one, ${last}. Choose an earlier first year.`);
  const wanted = Array.from({ length: last - order.from + 1 }, (_, i) => order.from + i);

  const half = Math.round(Math.min(WIDEST, side / FINEST) / 2);
  const job = { order, place, known, wikipedia, box, side, half, months, wanted, found: new Map(), results: new Map(), brightness: null };
  await fill(job, wanted, tell);
  return finish(job, tell);
}

// The years that lack pictures once more, and only those: the others are still here. All years share one scale of
// colours, so they are drawn again together.
async function again() {
  const job = lacking, tell = teller();
  if (await job.brightness === null) {
    job.brightness = measure(job);
    if (await job.brightness) job.results.clear(); // they were taken for ordinary ground
  }
  const years = job.wanted.filter((year) => !job.results.has(year) || job.results.get(year).lost);
  if (years.length) await fill(job, years, tell);
  return finish(job, tell);
}

function measure({ box, wanted, found }) {
  const there = wanted.filter((year) => found.has(year) && found.get(year).length);
  const three = [...new Set([there[0], there[there.length >> 1], there.at(-1)])];
  return tooBright({ box, lost: 0 }, three.map((year) => found.get(year)[0].tiles[0]));
}

// Makes these years of a timelapse. One that fails doesn't stop the others.
async function fill(job, years, tell) {
  const { order, box, half, months, wanted, found, results } = job;
  const done = new Map(years.map((year) => [year, 0])); // how far each year is, from 0 to 1
  const report = () => {
    const ready = [...results.values()].filter(({ lost, levels }) => levels || !lost).length;
    const stage = ready ? `blending clear days, ${ready} of ${wanted.length} years ready` : "looking for days without clouds";
    tell(stage, 5 + (91 * [...done.values()].reduce((sum, part) => sum + part, 0)) / years.length);
  };
  report();

  await Promise.all(years.filter((year) => !found.has(year)).map((year) =>
    passesOver(box, year, months).then((passes) => found.set(year, passes), () => { /* it isn't in the list then */ })));
  if (![...found.values()].some((passes) => passes.length)) {
    if (found.size < wanted.length) throw unreachable(order);
    throw new Problem("The satellite has no pictures of this place. It covers land and coasts, but not the open sea or the poles.");
  }
  job.brightness ??= measure(job);

  await Promise.all(years.map(async (year) => {
    const made = await makeYear(year), before = results.get(year);
    if (!before || !before.levels || (made.levels && made.lost < before.lost)) results.set(year, made);
    done.set(year, 1);
    report();
  }));

  async function makeYear(year) {
    const passes = found.get(year), looked = [];
    const area = { box, half, size: 2 * half, lost: passes ? 0 : 1 };
    const skip = (why) => ({ year, lost: area.lost, why: area.lost ? "its pictures didn't arrive" : why });
    if (!passes || !passes.length) return skip("no Sentinel-2 passes found");
    // First as many cloud maps as should do for three clear views; then, while the year is short of those, three more at a time,
    // and content with fewer views.
    const began = Date.now();
    let next = Math.max(VIEWS, 1 + passes.findIndex((pass) => pass.expected > VIEWS - 0.15) || 6), chosen = null;
    for (const [round, [views, share]] of ENOUGH.entries()) {
      const batch = passes.slice(looked.length, looked.length + next), before = area.lost;
      let read = 0;
      await Promise.all(batch.map(async (pass) => {
        await readCloudMap(pass, area);
        done.set(year, Math.max(done.get(year), 0.1 + (0.4 * ++read) / batch.length - 0.1 * round));
        report();
      }));
      looked.push(...batch);
      chosen = choose(looked);
      if (chosen.share(views) >= share || looked.length === passes.length) break;
      // Not more of them from a service that is down or stuck: the other years are waiting, and this one can be asked for again.
      const none = area.lost - before === batch.reduce((sum, pass) => sum + pass.tiles.length, 0);
      if (none || (area.lost && Date.now() - began >= PATIENCE)) break;
      next = 3;
    }
    let got = 0;
    const pictures = chosen.picks.reduce((sum, pass) => sum + pass.tiles.length, 0);
    area.step = () => { done.set(year, Math.max(done.get(year), 0.5 + (0.45 * ++got) / pictures)); report(); };
    const blended = pictures ? await blend(chosen.picks, area, await job.brightness) : null;
    if (!blended) return skip("no clear view in any pass");
    if (blended.empty > 0.5) return skip("mostly outside the satellite's coverage");
    return { year, lost: area.lost, ...blended, maps: looked.length, water: { year, picks: chosen.picks } };
  }
}

// The timelapse of the years that are there, for the page.
async function finish(job, tell) {
  const { order, place, known, wikipedia, side, half, months, wanted } = job, { center } = place;
  const results = wanted.map((year) => job.results.get(year)), bright = await job.brightness;
  const shown = results.filter((result) => result.levels), lost = bright === null || results.some((result) => result.lost);
  if (!shown.length) throw lost ? unreachable(order) : new Problem("No year had a usable picture of this place. Try other months, or a later first year.");
  lacking = lost ? job : null;
  // A complete timelapse can let go of all the unchosen maps and the full-size pictures.
  // On a retry, unchanged years keep their readings. A partial year must never look drier.
  survey = {
    box: job.box, half, side, asked: survey?.asked,
    years: results.map(({ year, lost, why, water }) => lost || why
      ? { year, reading: { year, why: lost ? "Missing pictures" : why } }
      : water),
  };
  const poorer = shown.filter((result) => result.lost).map((result) => result.year);
  const worse = poorer.length > 1 ? "those years may look worse than they should" : "that year may look worse than it should";
  const notes = [...place.notes];
  if (poorer.length) notes.push(`Not all pictures of ${poorer.join(", ")} arrived, so ${worse}.`);
  if (bright === null) notes.push("The pictures that show how bright the ground is didn't arrive, so sand may look yellow and washed out.");
  tell("matching the colours", 97);
  const tables = correct(shown, bright, 2 * half);
  const years = [];
  for (const [i, result] of shown.entries()) {
    years.push({
      year: result.year, picture: await picture(result, tables[i], 2 * half), passes: result.passes, maps: result.maps,
      cloudy: Number(result.cloudy.toFixed(3)), unfinished: unfinished(result.year, months),
    });
  }
  const names = months.map((month) => MONTHS[month - 1]), kilometres = side / 1000;
  const [first, latest] = [years[0].year, years.at(-1).year];
  // The name may be from a link that anybody could have written, and this is for pasting into a terminal: plain characters only.
  const plain = place.title.replace(/[\u2010-\u2015]/g, "-").replace(/[\u2018\u2019]/g, "'").replace(/[^\p{L}\p{M}\p{N} .,'()-]/gu, "").replace(/^[\s-]+/, "").trim();
  return {
    ...known,
    wikipedia: await wikipedia,
    used: { place: center.join(", "), size: `${kilometres}km`, months: months.join("-"), wiki: place.wiki }, // all that a link to it needs, with the years
    lost,
    again: lost, // this worker can get the rest
    ...(survey.asked && { water: waterRows() }),
    size_km: [kilometres, kilometres],
    pixel_m: side / (2 * half),
    shape: [2 * half, 2 * half],
    months: names[0] === names[1] ? names[0] : names.join("–"),
    years,
    skipped: results.filter((result) => result.why).map(({ year, why }) => ({ year, why: unfinished(year, months) ? `${names.join("–")} ${year} isn't over yet` : why })),
    notes,
    credit: `Contains modified Copernicus Sentinel data ${first === latest ? first : `${first}–${latest}`}`,
    command: `uvx earthlapse@latest timelapse "${plain || center.join(", ")}" --center=${center.join(",")} --size ${kilometres}km --months ${months.join("-")} --from ${wanted[0]} --to ${wanted.at(-1)}`,
  };
}
