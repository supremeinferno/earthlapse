// Single days of a place, inside the visitor's browser: the newest clear ones, or those around a day that somebody asks for.
// page.js starts this worker when "Any day" is pressed, and hears how far it is and then the pictures, in the shape of a
// place's own years.
//
// A year's picture is blended from several passes, so that clouds drop out. Here each picture is one pass and one moment:
// clouds stay where they were, and days with many of them are left out.
"use strict";

importScripts("worker.js"); // how to ask for pictures, read the map of clouds and match the colours is the same as for the years

const NEWEST = 6;      // days to show when nobody asks for a particular one
const EACH_SIDE = 3;   // or before a day and after it
const CLEAR = 0.15;    // of the area under cloud at most
const HAZY = 0.5;      // or so much, if there is nothing better. Around a day that somebody asks for, too: the first look after a flood counts
const REACHED = 0.97;  // of the area that a pass has to show
const MONTHS_BACK = 6; // how far to look
const MONTHS_ASIDE = 3;
const A_BATCH = 6;     // passes whose map of clouds is read at a time

onmessage = async ({ data: order }) => {
  try {
    postMessage({ made: await days(order) });
  } catch (error) {
    postMessage({ problem: error instanceof Problem ? error.message : `Something went wrong: ${error.message}` });
  }
};

const told = (day) => { const [year, month, date] = day.split("-").map(Number); return `${date} ${MONTHS[month - 1]} ${year}`; };
const shift = (year, month, by) => { const m = 12 * year + month - 1 + by; return [Math.floor(m / 12), (m % 12) + 1]; };

async function days({ center, side, day }) {
  side = Math.round(side / 100) * 100;
  const box = squareAround(center.map((degrees) => Number(degrees.toFixed(5))), side), half = Math.round(Math.min(WIDEST, side / FINEST) / 2);
  const area = { box, half, size: 2 * half, lost: 0, step() {} };
  const tell = (stage, percent) => postMessage({ stage, percent: Math.round(percent) });
  tell("Looking for clear days", 5);

  const today = new Date().toISOString().slice(0, 10), [year, month] = (day || today).split("-").map(Number);
  const asked = new Map();
  let failed = 0;
  // The passes of a month, oldest first. `day` is when: the same for all tiles that a satellite took on one way across.
  const inMonth = (by) => {
    const [y, m] = shift(year, month, by), key = `${y}-${m}`;
    if (key > "2015-06" && !asked.has(key)) {
      asked.set(key, `${y}-${String(m).padStart(2, "0")}` > today.slice(0, 7) ? [] : passesOver(box, y, [m, m]).then(
        (passes) => passes.map((pass) => ({ ...pass, day: pass.tiles[0].moment.slice(3), clock: pass.tiles[0].id.split("_")[2].slice(9, 13) })).sort((a, b) => (a.day < b.day ? -1 : 1)),
        () => { failed++; return []; },
      ));
    }
    return asked.get(key) || [];
  };

  // Goes through the passes away from the day, and stops once enough of them are clear, or at the first clear one if it has enough others.
  const looked = [];
  let read = 0;
  async function walk(way, wanted) {
    const found = [], clear = (pass) => pass.cloudy <= CLEAR, done = () => found.length >= wanted && found.some(clear);
    for (let step = 0; step <= (day ? MONTHS_ASIDE : MONTHS_BACK) && !done(); step++) {
      const passes = (await inMonth(way * step)).filter((pass) => (way < 0 ? !day || pass.day <= day : pass.day > day) && count(pass.reach) >= REACHED * pass.reach.length);
      if (way < 0) passes.reverse();
      while (passes.length && !done()) {
        const batch = passes.splice(0, A_BATCH);
        await Promise.all(batch.map(async (pass) => {
          await readCloudMap(pass, area);
          const there = count(pass.from.map((tile) => (tile ? 1 : 0)));
          pass.cloudy = there ? 1 - count(pass.clearly) / there : 1;
          pass.there = there / pass.from.length;
          tell("Looking for clear days", Math.min(50, 8 + 2 * ++read));
        }));
        looked.push(...batch.filter((pass) => pass.there >= REACHED));
        found.push(...batch.filter((pass) => pass.there >= REACHED && pass.cloudy <= (day ? HAZY : CLEAR)));
      }
    }
    // The nearest ones, and the first clear one even if it is further away.
    const near = found.slice(0, wanted), first = found.find(clear);
    return first && !near.includes(first) ? [...near.slice(0, wanted - 1), first] : near;
  }

  const sides = await Promise.all(day ? [walk(-1, EACH_SIDE), walk(1, EACH_SIDE)] : [walk(-1, NEWEST)]);
  const picks = new Set(sides.flat());
  if (!day && picks.size < 2) { // hardly anything is clear: then the least cloudy, and it says how cloudy
    for (const pass of looked.filter((one) => !picks.has(one) && one.cloudy <= HAZY).sort((a, b) => a.cloudy - b.cloudy).slice(0, 2 - picks.size)) picks.add(pass);
  }
  if (!picks.size) {
    if (failed || area.lost) throw new Problem("Couldn't reach the satellite pictures. Check the internet connection, then try again.");
    throw new Problem(day
      ? `There is no clear picture within ${MONTHS_ASIDE} months of ${told(day)}. Try another day, or the years.`
      : `Clouds covered this place on every pass of the last ${MONTHS_BACK} months. Try a day from a drier season.`);
  }

  const chosen = [...picks].sort((a, b) => (a.day < b.day ? -1 : 1));
  tell("Getting the pictures", 55);
  const bright = await tooBright({ box, lost: 0 }, [...new Set([chosen[0], chosen[chosen.length >> 1], chosen.at(-1)])].map((pass) => pass.tiles[0]));
  let got = 0;
  const blended = (await Promise.all(chosen.map(async (pass) => {
    const result = await blend([pass], area, bright);
    tell("Getting the pictures", 55 + (40 * ++got) / chosen.length);
    return result && result.empty < 0.5 ? { pass, ...result } : null;
  }))).filter(Boolean);
  if (!blended.length) throw new Problem("Couldn't reach the satellite pictures. Check the internet connection, then try again.");

  // The colours are matched by the ground that can be seen: a white cloud would make everything else darker.
  const ground = blended.map(({ pass, levels, valid }) => ({ levels, valid: valid.map((there, i) => (there && pass.clearly[(Math.floor(i / area.size) >> 1) * half + ((i % area.size) >> 1)] ? 1 : 0)) }));
  const tables = correct(ground, bright, area.size), years = [];
  for (const [i, { pass, ...result }] of blended.entries()) {
    const [y, m, d] = pass.day.split("-").map(Number), percent = Math.round(100 * pass.cloudy);
    years.push({
      year: y, taken: pass.day, label: told(pass.day), tick: `${d} ${MONTHS[m - 1]}`, cloudy: pass.cloudy,
      when: `${pass.clock.slice(0, 2)}:${pass.clock.slice(2)} UTC${percent > 100 * CLEAR ? `, ${percent}% cloud` : ""}`, picture: await picture(result, tables[i], area.size),
    });
  }

  const before = years.filter((one) => day && one.taken <= day).length, [first, last] = [years[0], years.at(-1)];
  const clearest = (from, to) => { // of those on one side of the day: the nearest clear one, else the nearest. `from` is next to the day
    const way = Math.sign(to - from) || 1;
    for (let i = from; i !== to + way; i += way) if (years[i].cloudy <= CLEAR) return i;
    return from;
  };
  const pair = day && before && before < years.length ? [clearest(before - 1, 0), clearest(before, years.length - 1)] : [0, years.length - 1];
  const age = Math.round((Date.parse(today) - Date.parse(last.taken)) / 86400000), ago = age < 1 ? "today" : age === 1 ? "yesterday" : `${age} days ago`;
  return {
    view: "days", day, size_km: [side / 1000, side / 1000], pixel_m: side / area.size, shape: [area.size, area.size], years, pace: 1500, hold: 2400, pair,
    note: [
      !day ? `The newest clear picture is from ${last.label}, ${ago}.` : before === years.length ? `There is no clear day after ${told(day)} yet.` : !before ? `There is no clear day shortly before ${told(day)}.` : `${years[pair[0]].label} and ${years[pair[1]].label} are the nearest ${pair.every((i) => years[i].cloudy <= CLEAR) ? "clear" : "usable"} days before and after ${told(day)}.`,
      day && years.some((one) => one.cloudy > CLEAR) ? "Day by day also shows cloudier ones." : "The satellite comes by every few days at the same hour. Days with too many clouds are left out.",
      area.lost ? "Some pictures didn't come, so a day may be missing." : "",
    ].filter(Boolean).join(" "),
    detail: `Each picture is one pass of the Sentinel-2 satellites, not a blend of several. Each pixel is ${Number((side / area.size).toFixed(1))} m wide.`,
    credit: `Contains modified Copernicus Sentinel data ${first.year === last.year ? first.year : `${first.year}–${last.year}`}`,
  };
}
