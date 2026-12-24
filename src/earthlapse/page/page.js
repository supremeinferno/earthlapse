// The page of `earthlapse web`, and of the website. Both read places.json and picture files from
// beside this page; only `earthlapse web` can also make new timelapses.
"use strict";

const $ = (id) => document.getElementById(id);
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const FRAME_MS = 900, LAST_MS = 2400;
const still = matchMedia("(prefers-reduced-motion: reduce)");

let places = [];     // finished timelapses, as web.py's place_data describes them
let shown = null;    // the one on screen
let images = [];     // its pictures, in order of year
let at = 0;          // which of them is showing
let timer = 0;       // set while playing

function text(id, value) { $(id).textContent = value; }

function option(value, label) {
  const o = document.createElement("option");
  o.value = value;
  o.textContent = label;
  return o;
}

// ---- white or black ----

function theme() { return document.documentElement.dataset.theme || "light"; }

function drawTheme() {
  $("theme").classList.toggle("dark", theme() === "dark");
  $("theme").setAttribute("aria-label", theme() === "dark" ? "Switch to white" : "Switch to black");
}

try { // a browser can refuse to remember
  const kept = localStorage.getItem("theme");
  if (kept === "light" || kept === "dark") document.documentElement.dataset.theme = kept;
} catch { /* then it starts white */ }
drawTheme();
$("theme").addEventListener("click", () => {
  const next = theme() === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem("theme", next); } catch { /* only until the page closes */ }
  drawTheme();
});

// ---- looking at a timelapse ----

function show(place, focus) {
  pause();
  shown = place;
  const [width, height] = place.shape;
  text("title", place.title);
  text("about", place.story || about(place));
  text("credit", place.credit);
  $("stage-box").style.aspectRatio = `${width} / ${height}`;
  $("viewer").style.setProperty("--ratio", width / height); // the page keeps the whole picture on screen
  drawScale(place);

  $("pictures").replaceChildren();
  images = place.years.map((y) => {
    const img = new Image();
    img.alt = `${place.title} from above, ${place.months} ${y.year}`;
    img.src = y.picture;
    $("pictures").append(img);
    return img;
  });
  const last = place.years.length - 1;
  $("when").max = last;
  $("when").disabled = $("play").disabled = last === 0;
  $("ticks").classList.toggle("many", last > 6);
  $("ticks").replaceChildren(...place.years.map((y, i) => {
    const tick = document.createElement("span");
    tick.textContent = y.year;
    tick.style.left = last ? `${(100 * i) / last}%` : "0";
    return tick;
  }));
  for (const [id, chosen] of [["year-a", 0], ["year-b", last]]) {
    $(id).replaceChildren(...place.years.map((y, i) => option(i, y.year)));
    $(id).value = chosen;
  }
  $("mode-pair").disabled = last === 0;

  $("take").hidden = !place.file;
  if (place.file) {
    $("download").href = place.file.url;
    $("download").download = place.file.name;
    text("download", `Download ${place.file.name.split(".").pop().toUpperCase()} (${place.file.megabytes} MB)`);
    text("folder", place.file.folder);
  }
  text("command", place.command || "");

  $("viewer").hidden = false;
  $("empty").hidden = true;
  for (const card of document.querySelectorAll(".card")) card.setAttribute("aria-current", String(card.dataset.id === place.id));
  setMode("years");
  go(0);
  if (focus) {
    $("title").focus({ preventScroll: true });
    $("viewer").scrollIntoView({ behavior: still.matches ? "auto" : "smooth", block: "start" });
  }

  $("loading").hidden = false;
  text("loading", "Loading the pictures…");
  Promise.allSettled(images.map((img) => img.decode())).then((loaded) => {
    if (shown !== place) return; // another place was opened meanwhile
    if (loaded.some((l) => l.status === "rejected")) return text("loading", "Some pictures couldn't be loaded. Reload the page to try again.");
    $("loading").hidden = true;
    if (!still.matches && last > 0 && !$("pictures").hidden) play();
  });
}

function about(place) {
  const [w, h] = place.size_km.map((km) => (km < 10 ? km.toFixed(1) : Math.round(km)));
  const where = place.matched ? `${place.matched}. ` : "";
  return `${where}${w} × ${h} km around ${place.center.join(", ")}.`;
}

function detail(y) {
  const parts = [`${y.year}: blended from ${y.passes} clear satellite ${y.passes === 1 ? "pass" : "passes"} in ${shown.months}.`];
  if (y.cloudy >= 0.005) parts.push(`${Math.round(100 * y.cloudy)}% of it was only ever seen through cloud.`);
  if (y.unfinished) parts.push("These months aren't over yet.");
  return parts.join(" ");
}

function whole(place) {
  const left = place.skipped.map((s) => `${s.year} (${s.why})`);
  return [...(left.length ? [`Left out: ${left.join(", ")}.`] : []), ...place.notes].join(" ");
}

function go(index) {
  at = index;
  const y = shown.years[at];
  // Every picture up to this one stays opaque, so the next fades in over it and never over black.
  images.forEach((img, i) => { img.classList.toggle("on", i <= at); img.setAttribute("aria-hidden", String(i !== at)); });
  $("when").value = at;
  $("when").setAttribute("aria-valuetext", y.year);
  [...$("ticks").children].forEach((tick, i) => tick.classList.toggle("on", i === at));
  text("year", y.year);
  text("season", shown.months);
  text("detail", `${detail(y)} ${whole(shown)}`.trim());
}

function play() {
  const last = shown.years.length - 1;
  $("play").classList.add("on");
  $("play").setAttribute("aria-label", "Pause");
  const next = () => {
    go(at === last ? 0 : at + 1);
    timer = setTimeout(next, at === last ? LAST_MS : FRAME_MS);
  };
  timer = setTimeout(next, FRAME_MS);
}

function pause() {
  clearTimeout(timer);
  timer = 0;
  $("play").classList.remove("on");
  $("play").setAttribute("aria-label", "Play");
}

function drawScale(place) {
  const across = place.size_km[0];
  let best = 0.1;
  for (const km of [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100]) if (km <= across / 5) best = km;
  $("scale-line").style.width = `${(100 * best) / across}%`;
  text("scale-text", best < 1 ? `${best * 1000} m` : `${best} km`);
}

// ---- before and after ----

function setMode(mode) {
  const pair = mode === "pair";
  pause();
  $("mode-years").setAttribute("aria-pressed", String(!pair));
  $("mode-pair").setAttribute("aria-pressed", String(pair));
  $("pictures").hidden = $("years-controls").hidden = pair;
  $("pair").hidden = $("pair-controls").hidden = !pair;
  $("viewer").classList.toggle("two", pair);
  if (pair) drawPair(); else if (shown) go(at);
}

function drawPair() {
  const [a, b] = ["year-a", "year-b"].map((id) => shown.years[$(id).value]);
  for (const [id, y] of [["before", a], ["after", b]]) {
    $(id).src = y.picture;
    $(id).alt = `${shown.title} from above, ${shown.months} ${y.year}`;
  }
  text("year", `${a.year} | ${b.year}`);
  text("season", shown.months);
  text("detail", `Drag the line: ${a.year} is on its left, ${b.year} on its right. ${whole(shown)}`.trim());
  cutAt(50);
}

function cutAt(percent) {
  const p = Math.min(100, Math.max(0, percent));
  $("before").style.clipPath = `inset(0 ${100 - p}% 0 0)`;
  $("cut").style.left = `${p}%`;
  $("cut").setAttribute("aria-valuenow", Math.round(p));
}

function dragCut(event) {
  const box = $("pair").getBoundingClientRect();
  cutAt((100 * (event.clientX - box.left)) / box.width);
}

$("pair").addEventListener("pointerdown", (event) => {
  event.preventDefault();
  $("pair").setPointerCapture(event.pointerId);
  $("cut").focus({ preventScroll: true });
  dragCut(event);
});
$("pair").addEventListener("pointermove", (event) => { if ($("pair").hasPointerCapture(event.pointerId)) dragCut(event); });
$("cut").addEventListener("keydown", (event) => {
  const now = Number($("cut").getAttribute("aria-valuenow"));
  const to = { ArrowLeft: now - 5, ArrowDown: now - 5, ArrowRight: now + 5, ArrowUp: now + 5, Home: 0, End: 100 }[event.key];
  if (to === undefined) return;
  event.preventDefault();
  cutAt(to);
});
$("mode-years").addEventListener("click", () => setMode("years"));
$("mode-pair").addEventListener("click", () => setMode("pair"));
$("year-a").addEventListener("change", drawPair);
$("year-b").addEventListener("change", drawPair);
$("play").addEventListener("click", () => (timer ? pause() : play()));
$("when").addEventListener("input", () => { pause(); go(Number($("when").value)); });

for (const button of document.querySelectorAll(".copy")) {
  button.addEventListener("click", async () => {
    const code = button.parentElement.querySelector("code");
    try {
      await navigator.clipboard.writeText(code.textContent);
      button.textContent = "Copied";
    } catch { // not allowed here: select it, so that Ctrl+C works
      getSelection().selectAllChildren(code);
      button.textContent = "Selected";
    }
    setTimeout(() => { button.textContent = "Copy"; }, 1500);
  });
}

// ---- the list of places ----

function drawCards() {
  $("places").hidden = places.length === 0;
  $("cards").replaceChildren(...places.map((place) => {
    const years = place.years.map((y) => y.year);
    const card = document.createElement("button");
    card.type = "button";
    card.className = "card";
    card.dataset.id = place.id;
    card.setAttribute("aria-current", String(shown !== null && shown.id === place.id));
    const img = new Image();
    img.alt = "";
    img.loading = "lazy";
    img.src = place.thumb || place.years[place.years.length - 1].picture;
    const what = document.createElement("span");
    what.className = "what";
    what.textContent = place.title;
    const span = document.createElement("span");
    span.className = "span";
    span.textContent = `${years.length > 1 ? `${years[0]} to ${years[years.length - 1]}` : years[0]}, ${place.months}`;
    card.append(img, what, span);
    card.addEventListener("click", () => { history.replaceState(null, "", `#${place.id}`); show(place, true); });
    const item = document.createElement("li");
    item.append(card);
    return item;
  }));
}

// ---- making a new one (only in `earthlapse web`) ----

const STOPPED = "earthlapse isn't answering. Start it again in the terminal with: earthlapse web";

function problem(message) {
  $("problem").hidden = !message;
  text("problem", message || "");
  if (message) working(null);
}

function working(job) {
  $("working").hidden = !job;
  $("go").disabled = Boolean(job);
  text("go", job ? "Working…" : "Make timelapse");
  if (!job) return;
  const stage = job.stage.charAt(0).toUpperCase() + job.stage.slice(1);
  text("stage", job.matched ? `${job.matched}: ${job.stage}` : stage);
  $("bar").value = job.percent;
}

async function answer(response) {
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

async function follow(job) {
  let missed = 0;
  while (job.status === "queued" || job.status === "running") {
    working(job);
    await new Promise((wake) => setTimeout(wake, 700));
    let response;
    try {
      response = await fetch(`timelapses/${job.id}`);
    } catch {
      if (++missed < 4) continue;
      return problem(STOPPED);
    }
    missed = 0;
    try {
      job = await answer(response);
    } catch (error) {
      return problem(error.message);
    }
  }
  if (job.status === "failed") return problem(job.error);
  working(null);
  places = [job.place, ...places.filter((p) => p.id !== job.place.id)];
  drawCards();
  show(job.place, true);
}

$("form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if ($("go").disabled) return;
  problem("");
  const form = new FormData($("form"));
  const order = Object.fromEntries(form);
  order.from = Number(order.from);
  order.to = order.to ? Number(order.to) : null;
  working({ stage: "starting", percent: 0 });
  let job;
  try {
    const response = await fetch("timelapses", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(order) });
    job = await answer(response);
  } catch (error) {
    return problem(error instanceof TypeError ? STOPPED : error.message);
  }
  history.replaceState(null, "", `#${job.id}`); // reloading the page picks the work up again
  follow(job);
});

for (const button of document.querySelectorAll(".try")) {
  button.addEventListener("click", () => { $("place").value = button.textContent; $("place").focus(); });
}

function fillForm() {
  const now = new Date().getFullYear();
  for (let year = 2015; year <= now; year++) {
    $("from").append(option(year, year));
    $("to").append(option(year, year));
  }
  $("from").value = 2017;
  for (let m = 1; m <= 10; m++) $("months").append(option(`${m}-${m + 2}`, `${MONTHS[m - 1]} to ${MONTHS[m + 1]}`));
}

// ---- start ----

async function start() {
  let data;
  try {
    data = await (await fetch("places.json")).json();
  } catch {
    $("hello").hidden = false;
    return text("hello", "The list of places couldn't be loaded. Reload the page to try again.");
  }
  places = data.app ? [...data.places].reverse() : data.places;
  $("ask").hidden = $("osm").hidden = !data.app;
  $("hello").hidden = $("install").hidden = data.app;
  text("places-title", data.app ? "Made since you started earthlapse" : "Places");
  if (data.app) fillForm();
  $("empty").hidden = !data.app;
  drawCards();
  const wanted = decodeURIComponent(location.hash.slice(1));
  const place = places.find((p) => p.id === wanted) || (data.app ? null : places[0]);
  if (place) return show(place, false);
  if (data.app && wanted) { // reloaded while it was being made
    const response = await fetch(`timelapses/${encodeURIComponent(wanted)}`);
    if (response.ok) return follow(await response.json());
    history.replaceState(null, "", location.pathname);
  }
  if (data.app) $("place").focus();
}

addEventListener("hashchange", () => {
  const place = places.find((p) => p.id === decodeURIComponent(location.hash.slice(1)));
  if (place && place !== shown) show(place, false);
});
start();
