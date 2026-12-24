// The page of `earthlapse web`, and of the website. Both read places.json and picture files from
// beside this page. A new timelapse is made by the program behind `earthlapse web`, or on the website
// by a worker in the browser itself.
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
let globeFile = "";  // only the website has a globe to pick a place from: its site/globe/globe.js
let globe = null;    // that globe, once it was needed
let searchFile = ""; // and it makes new timelapses with its site/search/worker.js
let search = null;   // the one it is making: { worker, found }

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
  at = 0; // the place before may have had more years than this one
  const [width, height] = place.shape;
  text("title", place.title);
  text("about", place.story || about(place));
  text("credit", place.credit);
  text("detail", detail(place));
  text("left-out", leftOut(place));
  $("left-out").hidden = !leftOut(place);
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

  $("download").hidden = $("saved").hidden = !place.file;
  $("share").hidden = Boolean(place.file || place.searched); // only the website's own places have an address others can open
  if (place.file) {
    $("download").href = place.file.url;
    $("download").download = place.file.name;
    $("download").title = `${place.file.name}, ${place.file.megabytes} MB`;
    text("folder", place.file.folder);
  }
  text("command", place.command || "");

  if (globe) globe.hide();
  $("viewer").hidden = $("own").hidden = false;
  $("to-globe").hidden = !globeFile;
  $("empty").hidden = true;
  markCard(place);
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

// OpenStreetMap's full match, shortened to what tells one place from another: "Dubai, United Arab Emirates".
function about(place) {
  if (!place.matched) return `Around ${place.center.map((degrees) => degrees.toFixed(3)).join(", ")}`;
  const parts = place.matched.replace(/ \([^()]*\)$/, "").split(", ").filter((part) => part !== place.title && !/^[\d\s-]+$/.test(part));
  return parts.slice(-2).join(", ");
}

function detail(place) {
  const [w, h] = place.size_km.map((km) => (km < 10 ? km.toFixed(1) : Math.round(km)));
  const passes = place.years.map((y) => `${y.passes} in ${y.year}${y.cloudy >= 0.005 ? ` (${Math.round(100 * y.cloudy)}% of it seen only through cloud)` : ""}`);
  return [
    `${w} × ${h} km around ${place.center.join(", ")}, taken in ${place.months} of each year.`,
    place.matched ? `OpenStreetMap calls it: ${place.matched}.` : "",
    `Each picture is made from several satellite passes, so that clouds drop out. It took ${passes.join(", ")}.`,
  ].join(" ");
}

function leftOut(place) {
  const years = place.skipped.map((s) => `${s.year} is missing: ${s.why}.`);
  const early = place.years.filter((y) => y.unfinished).map((y) => `${y.year}'s months aren't over yet.`);
  return [...years, ...early, ...place.notes].join(" ");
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
}

function play() {
  clearTimeout(timer); // pressed while the pictures were still loading, it may already be playing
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
  $("later").hidden = !pair;
  if (pair) drawPair(); else if (shown) go(at);
}

function drawPair() {
  const [a, b] = ["year-a", "year-b"].map((id) => shown.years[$(id).value]);
  for (const [id, y] of [["before", a], ["after", b]]) {
    $(id).src = y.picture;
    $(id).alt = `${shown.title} from above, ${shown.months} ${y.year}`;
  }
  text("year", a.year);
  text("season", "");
  text("year-later", b.year);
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
$("pictures").addEventListener("click", () => $("play").click());
document.addEventListener("keydown", (event) => { // anywhere but in a field or on a button, which use these keys themselves
  if ($("viewer").hidden || $("pictures").hidden || event.altKey || event.ctrlKey || event.metaKey) return;
  if (event.target.closest("input, select, button, a, summary")) return;
  const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
  if (event.key === " ") $("play").click();
  else if (step && shown.years[at + step]) { pause(); go(at + step); }
  else return;
  event.preventDefault();
});
$("share").addEventListener("click", async () => {
  const url = `${location.origin}${location.pathname}#${shown.id}`;
  if (navigator.share && matchMedia("(pointer: coarse)").matches) { // a phone's own share menu
    try { await navigator.share({ title: `${shown.title}, year by year from space`, url }); } catch { /* closed without sharing */ }
    return;
  }
  try {
    await navigator.clipboard.writeText(url);
    text("share", "Copied");
  } catch { // not allowed here: put it where it can be copied by hand
    history.replaceState(null, "", url);
    text("share", "Copy it from the address bar");
  }
  setTimeout(() => text("share", "Share"), 2000);
});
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

function markCard(place) {
  for (const card of document.querySelectorAll(".card")) card.setAttribute("aria-current", String(place !== null && card.dataset.id === place.id));
}

// Somebody chose this place, in the list or on the globe.
async function choose(place) {
  endSearch();
  document.title = TITLE;
  const leaving = globeFile && !shown; // the globe is up: the Back button should lead to it again
  history[leaving && !location.hash ? "pushState" : "replaceState"](null, "", `#${place.id}`);
  if (leaving && globe) {
    markCard(place);
    const pictures = place.years.map((y) => { const img = new Image(); img.src = y.picture; return img; });
    const arrived = await globe.fly(place, pictures[0].decode().catch(() => { /* show() says so */ }));
    if (!arrived) return; // another place was chosen on the way, or Back was pressed
  }
  show(place, true);
}

// The website before a place is chosen: the globe. Where there can't be one, the first place.
async function home() {
  const from = shown;
  pause();
  shown = null;
  if (!search) document.title = TITLE;
  markCard(null);
  $("viewer").hidden = $("own").hidden = true;
  invite(true);
  try {
    if (!globe) {
      const { makeGlobe } = await import(globeFile);
      if (!globe) globe = makeGlobe(places, choose, $("viewer"));
    }
    if (!shown) globe.show(from); // unless a place was opened before it had loaded
    await globe.ready;
    if (search && search.found) globe.look(search.found); // found before the globe was there
  } catch {
    if (globe) globe.hide();
    globe = null;
    globeFile = "";
    $("to-globe").hidden = true;
    invite(false);
    if (!shown) show(from || places[0], false);
  }
}

function has3d() { // and a graphics chip to draw it: without one the globe would crawl
  try { return Boolean(document.createElement("canvas").getContext("webgl2", { failIfMajorPerformanceCaveat: true })); } catch { return false; }
}

function toGlobe() {
  history.pushState(null, "", location.pathname + location.search);
  return home();
}

$("to-globe").addEventListener("click", () => {
  toGlobe();
  $("hello-title").focus({ preventScroll: true });
  for (const scrolled of [document.scrollingElement, document.querySelector("main")]) scrolled.scrollTop = 0;
});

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
    card.addEventListener("click", () => choose(place));
    const item = document.createElement("li");
    item.append(card);
    return item;
  }));
}

// ---- making a new one ----

const TITLE = document.title;
const STOPPED = "earthlapse isn't answering. Start it again in the terminal with: earthlapse web";

function problem(message) {
  $("problem").hidden = !message;
  text("problem", message || "");
  if (message) working(null);
}

function working(job) {
  $("working").hidden = !job;
  $("form").hidden = Boolean(job && searchFile); // there, the progress takes its place, and the globe stays in sight
  $("go").disabled = $("here").disabled = Boolean(job);
  $("examples").hidden = Boolean(job);
  text("empty-text", job ? "Your timelapse is on its way." : "Your timelapse will show up here. Try one of these:");
  document.title = job ? `${job.percent}% · earthlapse` : TITLE;
  text("go", searchFile ? "Search" : job ? "Working…" : "Make timelapse");
  if (!job) return;
  const stage = job.stage.charAt(0).toUpperCase() + job.stage.slice(1);
  text("stage", `${stage} (${job.percent}%)`);
  $("bar").value = job.percent;
  $("matched").hidden = !job.matched; // early enough to stop when it's the wrong place of that name
  text("matched", job.matched ? `Found: ${job.matched}` : "");
}

async function answer(response) {
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

async function follow(job) {
  let missed = 0, first = true;
  while (job.status === "queued" || job.status === "running") {
    // A moment after the button is pressed nothing has begun yet: that isn't waiting in line.
    working(first && job.status === "queued" ? { stage: "starting", percent: 0 } : job);
    first = false;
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
  add(job.place);
}

// The website's way: a worker makes it here in the browser, while the globe goes to the place and waits.
function make(order) {
  let worker;
  const failed = () => { giveUp(); problem("This browser can't make timelapses. Try a newer one."); };
  try { worker = new Worker(searchFile); } catch { return failed(); }
  const mine = search = { worker, found: null };
  let job = {};
  worker.onerror = failed;
  worker.onmessage = ({ data }) => {
    if (data.problem) {
      giveUp();
      problem(data.problem);
    } else if (data.found) {
      mine.found = data.found;
      if (data.found.matched) job.matched = [data.found.title, about(data.found)].filter(Boolean).join(", ");
      if (globe) globe.look(mine.found);
    } else if (data.ground) {
      mine.found.ground = data.ground;
      if (globe) globe.sharpen(mine.found);
    } else if (data.stage) {
      job = { ...job, ...data };
      working(job);
    } else if (data.made) {
      add({ ...data.made, ground: mine.found.ground });
    }
  };
  if (globeFile && shown) toGlobe();
  $("working").focus({ preventScroll: true }); // the field it was typed in is gone
  worker.postMessage(order);
}

// A search is over: its timelapse is there, something else is on screen, or nothing came of it.
function endSearch() {
  if (!search) return;
  search.worker.terminate();
  search = null;
  working(null);
}

function giveUp() {
  endSearch();
  if (globe && !shown) globe.rise();
}

$("stop").addEventListener("click", () => { giveUp(); $("place").focus(); });

function add(place) {
  places = [place, ...places.filter((p) => p.id !== place.id)];
  drawCards();
  if (searchFile) choose(place);
  else show(place, true);
  document.title = `Ready: ${place.title}`;
}

$("form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if ($("go").disabled) return;
  problem("");
  const form = new FormData($("form"));
  const order = Object.fromEntries(form);
  order.from = Number(order.from);
  order.to = order.to ? Number(order.to) : null;
  if (order.place === here) order.title = "My location";
  working({ stage: "starting", percent: 0 });
  if (searchFile) return make(order);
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

for (const button of document.querySelectorAll("#examples button")) {
  button.addEventListener("click", () => { $("place").value = button.dataset.place; $("form").requestSubmit(); });
}

let here = null; // what "Use my location" typed
$("here").addEventListener("click", () => {
  problem("");
  const wanted = () => { // not any more if another timelapse was started meanwhile
    text("here-text", "Use my location");
    $("here").disabled = $("go").disabled;
    return !$("go").disabled;
  };
  const failed = () => { if (wanted()) problem("Your browser didn't give your location. Type the place's name instead."); };
  if (!navigator.geolocation) return failed();
  $("here").disabled = true;
  text("here-text", "Finding your location…");
  navigator.geolocation.getCurrentPosition(({ coords }) => {
    if (!wanted()) return;
    here = `${coords.latitude.toFixed(3)}, ${coords.longitude.toFixed(3)}`; // to about 100 m, plenty for 6 km
    $("place").value = here;
    $("form").requestSubmit();
  }, failed, { timeout: 15000, maximumAge: 600000 });
});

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

// The line under the website's title: what there is to pick a place with.
function invite(onGlobe) {
  text("lead", `One satellite picture for every year. ${searchFile ? "Type a place, or pick one" : "Pick a place"} ${onGlobe ? "on the globe" : "below"}.`);
}

async function start() {
  let data;
  try {
    data = await (await fetch("places.json")).json();
  } catch {
    $("hello").hidden = false;
    return text("hello", "The list of places couldn't be loaded. Reload the page to try again.");
  }
  places = data.app ? [...data.places].reverse() : data.places;
  if (data.search && window.Worker && window.OffscreenCanvas) searchFile = data.search;
  $("ask").hidden = $("osm").hidden = !data.app && !searchFile;
  $("hello").hidden = $("install").hidden = data.app;
  text("places-title", data.app ? "Made since you started earthlapse" : "Places");
  invite(false);
  if (data.app || searchFile) fillForm();
  if (searchFile) { // the title above the form is the website's own, and there is no file to save
    $("ask").classList.add("short");
    $("ask-title").hidden = $("ask-lead").hidden = $("place-help").hidden = $("file-kind").hidden = true;
    $("stop").hidden = $("cutter").hidden = false;
    $("place").placeholder = "Your city, a lake, an airport";
    text("go", "Search");
    text("wait", "Another place of that name? Stop, and add the city or country. It takes about half a minute and 3 to 30 MB of data.");
    text("install-title", "On your own computer");
    text("install-why", "The earthlapse program makes the same from the satellite's full files, and saves a video to share.");
  }
  $("empty").hidden = !data.app;
  drawCards();
  const wanted = decodeURIComponent(location.hash.slice(1));
  if (data.globe && has3d()) globeFile = data.globe;
  const place = places.find((p) => p.id === wanted) || (data.app || globeFile ? null : places[0]);
  if (place) return show(place, false);
  if (globeFile) return home();
  if (data.app && wanted) { // reloaded while it was being made
    const response = await fetch(`timelapses/${encodeURIComponent(wanted)}`);
    if (response.ok) return follow(await response.json());
    history.replaceState(null, "", location.pathname);
  }
  if (data.app) $("place").focus();
}

addEventListener("hashchange", () => {
  const place = places.find((p) => p.id === decodeURIComponent(location.hash.slice(1)));
  if (place && place !== shown) {
    endSearch();
    show(place, false);
  } else if (!place && globeFile) {
    home();
  }
});
start();
