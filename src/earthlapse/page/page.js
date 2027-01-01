// The page of `earthlapse web`, and of the website. Both read places.json and picture files from
// beside this script. A new timelapse is made by the program behind `earthlapse web`, or on the website
// by a worker in the browser itself.
"use strict";

const HOME = new URL(".", document.currentScript.src).href; // where the files are: the address bar may show a folder in it
const TITLE = "earthlapse: watch any place on Earth change";
const WEBSITE = "supremeinferno.github.io/earthlapse"; // written on the videos it makes

const $ = (id) => document.getElementById(id);
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const FRAME_MS = 900, PHOTO_MS = 1800, LAST_MS = 2400; // a photo from up close has more to look at
const still = matchMedia("(prefers-reduced-motion: reduce)");

let places = [];     // finished timelapses, as web.py's place_data describes them
let shown = null;    // the one on screen
let seen = null;     // its pictures on the stage: its own, or those of `shown.close`
let diving = null;   // the way from one to the other, while it is on screen
let fresh = null;    // the one just made, until something else is looked at: the tab says that it's ready
let images = [];     // its pictures, in order of year
let at = 0;          // which of them is showing
let timer = 0;       // set while playing
let website = false; // or the page of `earthlapse web`
let globeFile = "";  // only the website has a globe to pick a place from: its site/globe/globe.js
let globe = null;    // that globe, once it was needed
let searchFile = ""; // and it makes new timelapses with its site/search/worker.js
let search = null;   // the one it is making: { worker, found, linked }
let rest = null;     // a finished search whose worker can still get missing pictures or measure water
let photosFile = ""; // and it gets photos from a plane for them with the site/search/photos.js beside it
let photos = null;   // those of the place on screen: { place, worker, part, at, asked, going }
let aim = null;      // the part of it that a link leads to: { link, at }
let viewFiles = null; // and it shows other views of a place with the site/search/days.js and sky.js beside it
let views = null;    // those of the place on screen: { place, made, worker, wanted, failed }, see "other views of a place"
let goal = null;     // the view that a link leads to: { link, view }
let videoFile = "";  // and it saves videos with its site/video/video.js, where the browser can make them
let video = null;    // the one of the place on screen, being made or finished: { stop, file }

function text(id, value) { $(id).textContent = value; }

function say(button, words) { (button.querySelector("span") || button).textContent = words; } // beside its icon

function option(value, label) {
  const o = document.createElement("option");
  o.value = value;
  o.textContent = label;
  return o;
}

// The address bar changes without the page being loaded again, and then a link such as ./places/ would lead somewhere else.
for (const link of document.links) link.href = String(link.href);
for (const img of document.querySelectorAll("img[loading=lazy][src]")) img.src = String(img.src); // or they load from the wrong folder later

// ---- looking at a timelapse ----

function show(place, focus, close) {
  pause();
  endDive();
  dropVideo();
  shown = place;
  const [width, height] = place.shape;
  text("title", place.title);
  offerArticle(place);
  if (rest && rest.place !== place) dropRest();
  else offerRest();
  $("stage-box").style.aspectRatio = `${width} / ${height}`;
  $("viewer").style.setProperty("--ratio", width / height); // the page keeps the whole picture on screen

  $("download").hidden = $("saved").hidden = !place.file;
  $("share").hidden = Boolean(place.file || isOwn(place)); // where there is an address that others can open
  if (place.file) {
    $("download").href = place.file.url;
    $("download").download = place.file.name;
    $("download").title = `${place.file.name}, ${place.file.megabytes} MB`;
    text("folder", place.file.folder);
  }
  offerProfile();
  offerNext(place);
  thanks.hidden = !website || place !== fresh;
  tellHistory(place);

  if (globe) globe.hide();
  $("viewer").hidden = false;
  $("own").hidden = !website || !place.command;
  setView();
  $("empty").hidden = true;
  markCard(place);
  setMode("years");
  offerClose(place);
  offerViews(place);
  look(close && place.close ? place.close : place, 0);
  offerPhotos(place);
  if (goal && goal.link == place.link) openView(goal.view); // somebody's own location has no link
  goal = null;
  if (!search) nameTab();
  if (focus) {
    $("title").focus({ preventScroll: true });
    $("viewer").scrollIntoView({ behavior: still.matches ? "auto" : "smooth", block: "start" });
  }
}

function tellAbout(set) { // in the column beside the picture
  text("detail", set.detail || detail(shown));
  const missing = set.view ? "" : leftOut(shown);
  text("left-out", missing);
  $("left-out").hidden = !missing;
}

// What a set of pictures is: the place's "years", a part of it from "close", single "days" of it, or the "sky" over its region.
function kindOf(set) { return set.view || (set === shown ? "years" : "close"); }

function nameOf(y) { return String(y.label ?? y.year); } // what a picture is called: its year, its day or its time

// Puts a set of pictures on the stage: the place's own, those from up close, or those of another view.
function look(set, index, moving = true) {
  pause();
  dropVideo();
  zoomOut();
  seen = set;
  const kind = kindOf(set), close = kind === "close", last = set.years.length - 1;
  $("viewer").dataset.kind = kind;
  tellAbout(set);
  offerWater();
  text("about", (close && set.story) || shown.story || about(shown));
  text("credit", set.credit);
  drawScale(set);
  $("pictures").replaceChildren();
  images = set.years.map((y) => {
    const img = new Image();
    img.alt = altOf(y);
    img.src = y.picture;
    $("pictures").append(img);
    return img;
  });
  $("when").max = last;
  $("when").disabled = $("play").disabled = last === 0;
  $("ticks").classList.toggle("many", last > 6 && kind !== "sky");
  $("ticks").replaceChildren(...set.years.map((y, i) => {
    const tick = document.createElement("span");
    tick.textContent = y.tick ?? y.year;
    tick.style.left = last ? `${(100 * i) / last}%` : "0";
    return tick;
  }));
  const [first, second] = set.pair || [0, last];
  for (const [id, chosen] of [["year-a", first], ["year-b", second]]) {
    $(id).replaceChildren(...set.years.map((y, i) => option(i, nameOf(y))));
    $(id).value = chosen;
  }
  $("mode-pair").disabled = last === 0;
  text("mode-years", kind === "days" ? "Day by day" : "Every year");
  offerCloser();
  if ($("closer")) {
    $("closer").classList.toggle("on", close);
    text("closer-text", close ? "Zoom out" : "Up close");
  }
  offerVideo();
  go(index);
  setMode($("pair").hidden ? "years" : "pair");
  tellView();

  $("loading").hidden = false;
  text("loading", "Loading the pictures…");
  return Promise.allSettled(images.map((img) => img.decode())).then((loaded) => {
    if (seen !== set) return; // something else was opened meanwhile
    if (loaded.some((l) => l.status === "rejected")) return text("loading", "Some pictures couldn't be loaded. Reload the page to try again.");
    $("loading").hidden = true;
    if (moving && !still.matches && last > 0 && !$("pictures").hidden) play();
  });
}

function altOf(y) {
  const kind = kindOf(seen);
  if (kind === "sky") return `The clouds around ${shown.title} at ${y.label}`;
  return `${shown.title} from ${kind === "close" ? "up close" : "above"}, ${kind === "days" ? y.label : [whenOf(seen, y), y.year].filter(Boolean).join(" ")}`;
}

// Beside the year: the months that a picture is made from, or the day of a photo, where that is known.
function whenOf(set, y) {
  if (y.when !== undefined) return y.when;
  if (!y.taken) return set.months;
  const [, month, day] = y.taken.split("-").map(Number);
  return day ? `${day} ${MONTHS[month - 1]}` : "";
}

// ---- up close ----

// Some of the website's own places have a second set of pictures, of a part of the first: photos from a plane, or the
// satellite's finest. The frame on the picture is where they lie, and going there is a dive through it. site/close.py makes them.
function offerClose({ close }) {
  if (!$("closer")) return; // for ten minutes after an update the page may still be the one from before
  $("spot").classList.remove("moves");
  say($("spot"), "Up close");
  if (close) frameAt(close.box);
}

function offerCloser() { // the button: not from the days and the clouds
  if ($("closer")) $("closer").hidden = Boolean(seen.view) || !(shown.close || (photos && photos.place === shown && photos.part));
}

function frameAt([left, top, width, height]) {
  Object.assign($("spot").style, { left: `${100 * left}%`, top: `${100 * top}%`, width: `${100 * width}%`, height: `${100 * height}%` });
  $("spot").classList.toggle("low", top + height > 0.88); // then its words go above it
  $("spot").classList.toggle("left", left + width / 2 < 0.25);
  $("spot").classList.toggle("right", left + width / 2 > 0.75);
}

// Some countries give away the photos they take from planes. For a place there that somebody searched for, another worker
// gets those of any part of it: the frame can be moved, by dragging it or with the arrow keys.
function offerPhotos(place) {
  dropPhotos();
  if (!photosFile || !place.searched || !$("closer")) return;
  const wanted = aim && aim.link === place.link && aim.at;
  aim = null;
  let worker;
  try { worker = new Worker(photosFile); } catch { return; }
  const mine = photos = { place, worker, part: 0, at: null, asked: false, going: false };
  worker.onmessage = ({ data }) => {
    if (photos !== mine) return;
    if (data.part) {
      mine.part = data.part;
      offerCloser();
      $("spot").classList.add("moves");
      $("spot").hidden = $("pictures").hidden || seen !== place;
      aimAt(wanted || (place.close ? place.close.at : [0.5, 0.5]));
      if (place.close) return;
      say($("spot"), "Drag, then press");
      if (wanted) getPhotos();
    } else if (String(data.close ? data.close.at : data.at) !== String(mine.at)) {
      return; // of where the frame was before
    } else if (data.close) {
      mine.asked = false;
      place.close = data.close;
      say($("spot"), "Up close");
      tellAbout(seen);
      if (!data.close.lost) keepAgain(place);
      if (mine.going && seen === place) dive();
    } else if (data.none) {
      mine.asked = mine.going = false;
      say($("spot"), data.none);
    } else {
      say($("spot"), data.got ? `Getting photos, ${data.got} of ${data.of}` : "Getting photos…");
    }
  };
  worker.postMessage({ center: place.center, across: 1000 * place.size_km[0], sure: Boolean(place.close) });
}

function dropPhotos() {
  if (photos) photos.worker.terminate();
  photos = null;
}

// Puts the frame there: its middle, in parts of the picture from the left and from the top.
function aimAt(middle) {
  const { place, part } = photos, at = middle.map((one) => Number(Math.min(1 - part / 2, Math.max(part / 2, one)).toFixed(3)));
  if (String(at) !== String(photos.at)) Object.assign(photos, { at, asked: false, going: false });
  if (place.close && String(place.close.at) !== String(at)) delete place.close; // those photos are of another part
  frameAt([at[0] - part / 2, at[1] - part / 2, part, part]);
}

function getPhotos() {
  photos.going = true;
  if (photos.asked) return; // they are on their way
  photos.asked = true;
  say($("spot"), "Getting photos…");
  photos.worker.postMessage({ at: photos.at });
}

function goCloser() {
  if (shown.close || !photos) return dive();
  if ($("pictures").hidden) { // from before and after: the frame is on the picture of a year
    at = Number($("year-b").value);
    setMode("years");
  }
  getPhotos();
}

let drag = null, dragged = false;
if ($("spot")) {
  $("spot").addEventListener("pointerdown", (event) => {
    dragged = false;
    if (!photos || !photos.part || event.button) return;
    drag = { x: event.clientX, y: event.clientY, at: photos.at };
    $("spot").setPointerCapture(event.pointerId);
  });
  $("spot").addEventListener("pointermove", (event) => {
    if (!drag || !photos) return;
    const [right, down] = [event.clientX - drag.x, event.clientY - drag.y], stage = $("stage-box").getBoundingClientRect();
    if (!dragged && Math.hypot(right, down) < 6) return; // a finger is never quite still
    dragged = true;
    aimAt([drag.at[0] + right / stage.width, drag.at[1] + down / stage.height]);
    say($("spot"), "Press to see it up close");
  });
  for (const over of ["pointerup", "pointercancel"]) $("spot").addEventListener(over, () => { drag = null; });
  $("spot").addEventListener("keydown", (event) => {
    const step = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key];
    if (!step || !photos || !photos.part) return;
    event.preventDefault();
    aimAt(photos.at.map((one, i) => one + (step[i] * photos.part) / 4));
    say($("spot"), "Press to see it up close");
  });
}

// The picture for a year that the other set has: that year's or the next, since what was built or buried by then is on it.
function matching(set, year) {
  const index = set.years.findIndex((y) => y.year >= year);
  return index < 0 ? set.years.length - 1 : index;
}

async function dive() {
  if ($("pictures").hidden) at = Number($("year-b").value); // from before and after it goes on with the later one
  const place = shown, inward = seen === place, to = inward ? place.close : place, index = matching(to, seen.years[at].year);
  const wide = inward ? place.years[at] : place.years[index], close = inward ? place.close.years[index] : seen.years[at];
  endDive();
  zoomOut();
  setAddress(addressOf(place, inward ? to : null));
  $("closer").focus({ preventScroll: true }); // the frame, if that was pressed, is about to go
  if (still.matches || !document.body.animate) return look(to, index);

  pause();
  const mine = diving = document.createElement("div");
  mine.className = "dive";
  const [far, near] = [wide, close].map((y) => { const img = new Image(); img.alt = ""; img.src = y.picture; return img; });
  const [left, top, width, height] = place.close.box;
  Object.assign(near.style, { left: `${100 * left}%`, top: `${100 * top}%`, width: `${100 * width}%`, height: `${100 * height}%` });
  mine.append(far, near);
  await Promise.allSettled([far.decode(), near.decode()]);
  if (diving !== mine) return; // another place was opened meanwhile
  $("stage-box").insertBefore(mine, document.querySelector(".year"));
  const how = { duration: 1300, easing: "cubic-bezier(0.6, 0, 0.2, 1)", direction: inward ? "normal" : "reverse", fill: "both" };
  near.animate({ opacity: [0, 0, 1, 1], offset: [0, 0.25, 0.75, 1] }, { ...how, easing: "linear" });
  const way = mine.animate({ transform: ["none", `translate(${(-100 * left) / width}%, ${(-100 * top) / height}%) scale(${1 / width}, ${1 / height})`] }, how);
  await way.finished.catch(() => { /* taken away */ });
  if (diving !== mine) return;
  await look(to, index); // under it, until the pictures are there
  if (diving === mine) endDive();
}

function endDive() {
  if (diving) diving.remove();
  diving = null;
}

for (const id of ["closer", "spot"]) {
  if (!$(id)) continue;
  $(id).addEventListener("click", (event) => {
    if (dragged && event.detail && id === "spot") return; // that was the end of moving it
    goCloser();
  });
  $(id).addEventListener("pointerenter", () => { // so that it is there by the time it is pressed
    if (seen === shown && shown.close) new Image().src = shown.close.years[matching(shown.close, shown.years[at].year)].picture;
  });
}

// OpenStreetMap's full match, shortened to what tells one place from another: "Dubai, United Arab Emirates".
function about(place) {
  if (place.region) return place.region; // from the website's list of cities
  if (!place.matched) return `Around ${place.center.map((degrees) => degrees.toFixed(3)).join(", ")}`;
  const parts = place.matched.replace(/ \([^()]*\)$/, "").split(", ").filter((part) => part !== place.title && !/^[\d\s-]+$/.test(part));
  return parts.slice(-2).join(", ");
}

// To the Wikipedia article about a place somebody searched for. Its title shows it when that is another place of the name.
function offerArticle({ wikipedia }) {
  if (!$("article")) return; // for ten minutes after an update the page may still be the one from before
  $("article").hidden = !wikipedia;
  if (!wikipedia) return;
  $("article").href = `https://en.wikipedia.org/wiki/${encodeURIComponent(wikipedia.replaceAll(" ", "_"))}`;
  text("article", `${wikipedia} on Wikipedia`);
}

function detail(place) {
  const [w, h] = place.size_km.map((km) => (km < 10 ? km.toFixed(1) : Math.round(km)));
  const passes = place.years.map((y) => `${y.passes} in ${y.year}${y.cloudy >= 0.005 ? ` (${Math.round(100 * y.cloudy)}% of it seen only through cloud)` : ""}`);
  return [
    `${w} × ${h} km around ${place.center.join(", ")}, taken in ${place.months} of each year.`,
    place.matched ? `OpenStreetMap calls it: ${place.matched}.` : "",
    place.region ? `The place is from GeoNames' list of cities: ${place.title}, ${place.region}.` : "",
    `Each picture is made from several satellite passes, so that clouds drop out. It took ${passes.join(", ")}.`,
    place.close ? `Up close: ${place.close.story} ${place.close.credit}.` : "",
  ].filter(Boolean).join(" ");
}

function leftOut(place) {
  const years = place.skipped.map((s) => `${s.year} is missing: ${s.why}.`);
  const early = place.years.filter((y) => y.unfinished).map((y) => `${y.year}'s months aren't over yet.`);
  return [...years, ...early, ...place.notes].join(" ");
}

// Below the years that are missing, if their worker is still there to get them.
const getRest = document.createElement("button");
getRest.type = "button";
getRest.className = "plain";
getRest.id = "get-rest";
$("left-out").after(getRest);
getRest.addEventListener("click", () => {
  if (!rest?.again || rest.asked || rest.measuring) return;
  rest.asked = true;
  offerRest();
  offerWater();
  rest.worker.postMessage({ again: true });
});

function offerRest() {
  getRest.hidden = !rest?.again;
  if (getRest.hidden) return;
  getRest.setAttribute("aria-disabled", String(Boolean(rest.asked || rest.measuring)));
  getRest.textContent = rest.asked ? `Getting them${rest.percent ? `, ${rest.percent}%` : "…"}` : rest.failed ? "They didn't come. Try again" : "Get the missing pictures";
}

function dropRest() {
  if (rest) {
    rest.worker.terminate();
    if (rest.again || rest.canMeasure) delete rest.place.water; // cannot retry these results from Recent
  }
  rest = null;
  offerRest();
  offerWater();
}

// Only a live website search has the passes. Recent can show a finished table without another download.
const measure = $("measure-water");
measure?.addEventListener("click", () => {
  if (!rest?.canMeasure || rest.asked || rest.measuring) return;
  rest.measuring = true;
  offerRest();
  offerWater();
  rest.worker.postMessage({ water: true });
});

function offerWater() {
  const rows = shown?.water;
  text("command", (shown?.command || "") + (rows ? " --water" : ""));
  if (!measure) return; // the page from before the update
  const can = rest?.place === shown && rest.canMeasure;
  $("water").hidden = !shown || seen !== shown || (!can && !rows);
  measure.hidden = !can;
  measure.setAttribute("aria-disabled", String(Boolean(rest?.asked || rest?.measuring)));
  measure.textContent = rows ? "Measure the remaining years" : "Measure the water";
  $("water-cost").hidden = !can || Boolean(rows || rest.measuring);
  text("water-status", rest?.measuring ? "Measuring water…" : "");
  $("water-results").hidden = !rows;
  if (rows) drawWater(rows);
  else $("water-years").replaceChildren();
}

function drawWater(rows) {
  const [width, height] = shown.size_km;
  $("water-years").replaceChildren(...rows.map(({ year, km2, unseen, why }) => {
    const row = document.createElement("tr"), label = document.createElement("th");
    label.scope = "row";
    label.textContent = year;
    row.append(label);
    const area = row.insertCell();
    if (why) {
      area.colSpan = 2;
      area.textContent = why;
      return row;
    }
    // Same precision as the program's rough_km2. Keep a small positive reading distinct from zero.
    const number = km2 > 0 && km2 < 0.01 ? "<0.01" : km2.toFixed(km2 >= 9.95 ? 0 : km2 >= 0.995 ? 1 : 2);
    const value = document.createElement("span"), track = document.createElement("span");
    value.className = "water-value";
    track.className = "water-track";
    track.setAttribute("aria-hidden", "true");
    const bar = document.createElement("span");
    bar.style.width = `${100 * km2 / (width * height)}%`;
    track.append(bar);
    value.append(track, number);
    area.append(value);
    row.insertCell().textContent = unseen > 0 && unseen < 0.01 ? "<1%" : unseen > 0.99 ? ">99%" : `${Math.round(100 * unseen)}%`;
    return row;
  }));
}

function measured(rows) {
  const pressed = document.activeElement === measure, { place } = rest;
  place.water = rows;
  rest.measuring = false;
  rest.canMeasure = rows.some((row) => row.retry);
  if (!rest.again && !rest.canMeasure) {
    rest.saved?.then(() => keepAgain(place)); // the timelapse may still be going into Recent
    dropRest();
  } else {
    offerRest();
    offerWater();
  }
  if (pressed && measure.hidden) $("water-title").focus();
  else text("water-status", rest?.canMeasure ? "Some water pictures didn't arrive. Try again." : "Water results ready.");
}

function go(index) {
  at = index;
  const y = seen.years[at];
  // Every picture up to this one stays opaque, so the next fades in over it and never over black.
  images.forEach((img, i) => { img.classList.toggle("on", i <= at); img.setAttribute("aria-hidden", String(i !== at)); });
  $("when").value = at;
  $("when").setAttribute("aria-valuetext", nameOf(y));
  savePicture.title = `Save ${nameOf(y)} as PNG`;
  savePicture.setAttribute("aria-label", savePicture.title);
  [...$("ticks").children].forEach((tick, i) => tick.classList.toggle("on", i === at));
  markHistory(y.year);
  text("year", nameOf(y));
  text("season", whenOf(seen, y));
}

// ---- what happened, year by year ----

// What is behind the pictures of a place that the website has ready, with links to where it was read. Each line belongs to
// the first picture that shows it: what happened after a year's months is in the next one.
function tellHistory(place) {
  if (!$("history")) return; // for ten minutes after an update the page may still be the one from before
  const lines = place.history || [];
  $("history").hidden = !lines.length;
  $("history-years").replaceChildren(...lines.map(({ year, text: told, source, url }) => {
    const line = document.createElement("li"), button = document.createElement("button"), words = document.createElement("p");
    line.dataset.year = year;
    button.type = "button";
    button.textContent = year;
    button.title = `Show ${year}`;
    button.addEventListener("click", () => {
      setMode("years");
      endDive();
      const index = seen.years.findIndex((y) => y.year === year);
      if (index >= 0) go(index);
      else { // there is no photo from up close of that year
        setAddress(addressOf(place));
        look(place, place.years.findIndex((y) => y.year === year)).then(pause);
      }
      $("stage-box").scrollIntoView({ behavior: still.matches ? "auto" : "smooth", block: "nearest" }); // on a phone it is further up
    });
    words.append(told);
    if (url) {
      const link = document.createElement("a");
      Object.assign(link, { href: url, target: "_blank", rel: "noopener", textContent: source });
      words.append(" ", link);
    }
    line.append(button, words);
    return line;
  }));
}

function markHistory(year) {
  const single = $("pair").hidden; // Before and after shows two years, so none of these is the one on screen
  for (const line of document.querySelectorAll("#history-years li")) {
    const on = single && line.dataset.year === String(year);
    line.classList.toggle("on", on);
    line.querySelector("button").setAttribute("aria-pressed", String(on)); // the colour, for those who don't see it
  }
}

function play() {
  clearTimeout(timer); // pressed while the pictures were still loading, it may already be playing
  const last = seen.years.length - 1, pace = seen.pace || (seen.years[0].taken ? PHOTO_MS : FRAME_MS), end = seen.hold || LAST_MS;
  $("play").classList.add("on");
  $("play").setAttribute("aria-label", "Pause");
  const next = () => {
    go(at === last ? 0 : at + 1);
    timer = setTimeout(next, at === last ? end : pace);
  };
  timer = setTimeout(next, pace);
}

function pause() {
  clearTimeout(timer);
  timer = 0;
  $("play").classList.remove("on");
  $("play").setAttribute("aria-label", "Play");
}

function scaleOf(place) { // a round length, about a fifth of the picture's width
  const across = place.size_km[0];
  let best = 0.1;
  for (const km of [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200]) if (km <= across / 5) best = km;
  return { part: best / across, label: best < 1 ? `${best * 1000} m` : `${best} km` };
}

function drawScale(place) {
  const { part, label } = scaleOf(place);
  $("scale-line").style.width = `${100 * part}%`;
  text("scale-text", label);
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
  if ($("spot")) $("spot").hidden = pair || !shown || seen !== shown || !(shown.close || (photos && photos.place === shown && photos.part));
  if (pair) {
    markHistory();
    drawPair();
  } else if (seen) go(at);
}

function drawPair() {
  const [a, b] = ["year-a", "year-b"].map((id) => seen.years[$(id).value]);
  for (const [id, y] of [["before", a], ["after", b]]) {
    $(id).src = y.picture;
    $(id).alt = altOf(y);
  }
  text("year", nameOf(a));
  text("season", "");
  text("year-later", nameOf(b));
  $("cut").setAttribute("aria-label", `How much of the ${nameOf(a)} picture shows`);
  cutAt(50);
}

function cutAt(percent) {
  const p = Math.min(100, Math.max(0, percent));
  const width = $("stage-box").clientWidth, over = ((p / 100) * width - zoom.x) / (zoom.k * width); // the same line on the picture, which may be zoomed
  $("before").style.clipPath = `inset(0 ${100 - 100 * Math.min(1, Math.max(0, over))}% 0 0)`;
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
$("pair").addEventListener("pointermove", (event) => { if ($("pair").hasPointerCapture(event.pointerId) && fingers.size < 2) dragCut(event); });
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
  else if (["+", "=", "-", "0"].includes(event.key)) zoomBy(event.key === "-" ? 1 / 1.5 : event.key === "0" ? 0 : 1.5);
  else if (step && seen.years[at + step]) { pause(); go(at + step); }
  else return;
  event.preventDefault();
});
$("share").addEventListener("click", async () => {
  const url = addressOf(shown, kindOf(seen) === "close" ? seen : null, viewOf(seen));
  if (navigator.share && matchMedia("(pointer: coarse)").matches) { // a phone's own share menu
    try { await navigator.share({ title: `${shown.title} from space`, url }); } catch { /* closed without sharing */ }
    return;
  }
  try {
    await navigator.clipboard.writeText(url);
    say($("share"), "Copied");
  } catch { // not allowed here: put it where it can be copied by hand
    setAddress(url);
    say($("share"), "Copy it from the address bar");
  }
  setTimeout(() => say($("share"), "Share"), 2000);
});
$("when").addEventListener("input", () => { pause(); go(Number($("when").value)); });

// ---- going closer to the picture on screen ----

// The same picture, larger: with the buttons, the wheel, two fingers, or + and -. It ends where one of its pixels is four on
// the screen, because there is nothing finer in it. Where the satellite saw more than the picture shows, a button gets that.
const MOST = 4, SHARP = 10.5; // pixels on the screen, and metres to a pixel
const zoom = { k: 1, x: 0, y: 0 }; // how many times, and where the picture's top left corner is then, in pixels of the stage
const fingers = new Map(); // on the stage, by their number
let moving = null, moved = false; // what a finger or the mouse is doing to it

function mostZoom() { return Math.max(1.5, (MOST * ((images[0] && images[0].naturalWidth) || 0)) / $("stage-box").clientWidth); }

// Makes it `k` times as large, and leaves the point of the stage at [x, y] where it is.
function zoomTo(k, [x, y]) {
  if (!$("zoom")) return; // for ten minutes after an update the page may still be the one from before
  const { clientWidth: width, clientHeight: height } = $("stage-box"), most = mostZoom();
  k = Math.min(most, Math.max(1, k));
  const inside = (corner, room) => Math.min(0, Math.max(room - k * room, corner));
  Object.assign(zoom, { x: inside(x - ((x - zoom.x) * k) / zoom.k, width), y: inside(y - ((y - zoom.y) * k) / zoom.k, height), k });
  drawZoom(most);
}

function zoomBy(times) { zoomTo(times ? zoom.k * times : 1, [$("stage-box").clientWidth / 2, $("stage-box").clientHeight / 2]); }

function zoomOut() {
  Object.assign(zoom, { k: 1, x: 0, y: 0 });
  moving = null;
  if (seen && $("zoom")) drawZoom(2);
}

function drawZoom(most) {
  for (const id of ["pictures", "before", "after"]) $(id).style.transform = zoom.k > 1 ? `translate(${zoom.x}px, ${zoom.y}px) scale(${zoom.k})` : "";
  $("stage-box").classList.toggle("zoomed", zoom.k > 1);
  $("zoom-out").disabled = zoom.k === 1;
  $("zoom-in").disabled = zoom.k >= most;
  $("sharper").hidden = !searchFile || zoom.k < 1.6 || seen.view === "sky" || kindOf(seen) === "close" || !(seen.pixel_m > SHARP);
  drawScale({ size_km: [seen.size_km[0] / zoom.k] });
  if (!$("pair").hidden) cutAt(Number($("cut").getAttribute("aria-valuenow")));
}

if ($("zoom")) {
  const stage = $("stage-box"), at = (event) => { const box = stage.getBoundingClientRect(); return [event.clientX - box.left, event.clientY - box.top]; };
  $("zoom-in").addEventListener("click", () => zoomBy(1.6));
  $("zoom-out").addEventListener("click", () => zoomBy(1 / 1.6));
  // On a wide screen the picture stands still and the wheel has nothing else to do there. On others it scrolls the page.
  stage.addEventListener("wheel", (event) => {
    if (!event.ctrlKey && !matchMedia("(min-width: 900px)").matches) return;
    event.preventDefault();
    zoomTo(zoom.k * Math.exp(-event.deltaY * (event.ctrlKey ? 0.01 : 0.002)), at(event));
  }, { passive: false });
  // One finger scrolls the page past the picture. With two, the browser would scroll as well, and tell nothing more about them.
  for (const touch of ["touchstart", "touchmove"]) stage.addEventListener(touch, (event) => { if (event.touches.length > 1 && event.cancelable) event.preventDefault(); }, { passive: false });
  const middle = () => { const [a, b] = [...fingers.values()]; return { at: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], apart: Math.hypot(a[0] - b[0], a[1] - b[1]) || 1 }; };
  stage.addEventListener("pointerdown", (event) => {
    if (event.button) return;
    fingers.set(event.pointerId, at(event)); // also on the frame for up close, which lies in the way of two fingers
    moved = false;
    if (fingers.size === 2) moving = { ...middle(), k: zoom.k };
    else {
      const cut = $("pair").hidden ? Infinity : Math.abs(at(event)[0] - ($("cut").offsetLeft + 22));
      moving = zoom.k > 1 && cut > 30 && !event.target.closest("button") ? { from: at(event), x: zoom.x, y: zoom.y } : null; // near the line, it is the line that moves
      if (moving) stage.setPointerCapture(event.pointerId);
      if (moving && cut < Infinity) event.stopPropagation();
    }
  }, true);
  stage.addEventListener("pointermove", (event) => {
    if (!fingers.has(event.pointerId)) return;
    fingers.set(event.pointerId, at(event));
    if (!moving) return;
    if (fingers.size === 2 && moving.apart) {
      const now = middle();
      moved = true;
      zoomTo((moving.k * now.apart) / moving.apart, now.at);
      const [right, down] = [now.at[0] - moving.at[0], now.at[1] - moving.at[1]];
      moving.at = now.at;
      pan(zoom.x + right, zoom.y + down);
    } else if (moving.from) {
      const [x, y] = at(event), [right, down] = [x - moving.from[0], y - moving.from[1]];
      if (!moved && Math.hypot(right, down) < 5) return;
      moved = true;
      pan(moving.x + right, moving.y + down);
    }
  });
  const pan = (x, y) => { Object.assign(zoom, { x, y }); zoomTo(zoom.k, [0, 0]); };
  for (const over of ["pointerup", "pointercancel"]) addEventListener(over, (event) => { fingers.delete(event.pointerId); moving = null; }); // wherever that is
  stage.addEventListener("click", (event) => { // that was the end of moving it, and not a press
    if (moved && !event.target.closest("button")) event.stopPropagation();
    moved = false;
  }, true);
  addEventListener("resize", () => { if (seen && zoom.k > 1) zoomBy(1); });

  // A wide area's picture has coarser pixels than the satellite. The part on screen, made on its own, has all there is.
  $("sharper").addEventListener("click", () => {
    const { clientWidth: width, clientHeight: height } = stage, [across, down] = seen.size_km, [lat, lon] = shown.center;
    const east = ((width / 2 - zoom.x) / (zoom.k * width) - 0.5) * across, north = (0.5 - (height / 2 - zoom.y) / (zoom.k * height)) * down;
    const place = [lat + north / 111.32, lon + east / (111.32 * Math.cos((lat * Math.PI) / 180))].map((degrees) => degrees.toFixed(5)).join(", ");
    const used = (shown.link && readLink(shown.link)) || { months: monthsOf(shown.months), from: shown.years[0].year, to: shown.years.at(-1).year };
    fresh = null;
    problem("");
    make({
      place, title: shown.title, region: shown.region, size: `${Math.max(2, across / zoom.k).toFixed(1)}km`, months: used.months, from: used.from, to: used.to, wiki: used.wiki,
      private: isOwn(shown), goal: viewOf(seen),
    });
  });
}

function monthsOf(words) { // "Jan–Apr" as the search wants it: 1-4
  const ends = words.split("–").map((name) => MONTHS.indexOf(name) + 1);
  return ends[0] && ends.at(-1) ? `${ends[0]}-${ends.at(-1)}` : "auto";
}

// ---- other views of a place ----

// One place, three things to see: a picture for every year, single days of it, and the last 24 hours of clouds over its region.
// The last two are made when they are asked for, by a worker each, and are kept until another place is opened.
const SKY_MS = 30 * 60000; // then there is a newer picture

function viewOf(set) { return set.view ? `${set.view}${set.day ? `:${set.day}` : ""}` : ""; }

function offerViews(place) {
  dropViews();
  if (!$("views")) return; // for ten minutes after an update the page may still be the one from before
  $("views").hidden = !viewFiles;
  if (!viewFiles) return;
  const [first, last] = [place.years[0].year, place.years.at(-1).year];
  views = { place, made: new Map(), worker: null, wanted: null, failed: null };
  text("years-span", first === last ? first : `${first} to ${last}`);
  $("day").max = new Date().toISOString().slice(0, 10);
  $("day").value = "";
}

function dropViews() {
  endGetting();
  views = null;
}

function endGetting(why) { // a worker is done, or what it makes isn't wanted any more
  if (views && views.worker) views.worker.terminate();
  if (views) Object.assign(views, { worker: null, wanted: null, failed: why ? views.wanted : null });
  if (!$("getting")) return;
  $("getting").hidden = !why;
  $("getting-bar").hidden = Boolean(why);
  text("getting-text", why || "");
  tellView();
}

function tellView() { // which of them is on screen, on its way, or couldn't be made: then another day can still be picked
  if (!views || !seen) return;
  const other = views.wanted ?? views.failed, now = other ?? viewOf(seen), days = now.startsWith("days");
  for (const [id, is] of [["view-years", !now], ["view-days", days], ["view-sky", now === "sky"]]) $(id).setAttribute("aria-pressed", String(is));
  $("day-form").hidden = !days;
  $("newest").hidden = !now.includes(":");
  $("view-note").hidden = other !== null || !seen.note;
  text("view-note", seen.note || "");
}

function openView(view) {
  if (!views) return;
  endGetting();
  if (!view) {
    if (seen.view) {
      if (!isOwn(shown)) setAddress(addressOf(shown));
      look(shown, 0);
      setMode("years");
    }
    return tellView();
  }
  const ready = views.made.get(view);
  if (ready && !(view === "sky" && Date.now() - ready.got > SKY_MS)) return showView(ready);
  const mine = views, [kind, day = ""] = view.split(":"), { place } = mine;
  let worker;
  mine.wanted = view;
  try { worker = new Worker(viewFiles[kind]); } catch { return endGetting("This browser can't show that. Try a newer one."); }
  mine.worker = worker;
  if (day) $("day").value = day;
  $("getting").hidden = $("getting-bar").hidden = false;
  text("getting-text", "Starting");
  $("getting-bar").value = 0;
  tellView();
  worker.onerror = () => { if (mine.worker === worker) endGetting("Couldn't load that. Check the internet connection, then try again."); };
  worker.onmessage = ({ data }) => {
    if (mine.worker !== worker) return;
    if (data.stage) {
      text("getting-text", data.stage);
      $("getting-bar").value = data.percent;
    } else if (data.problem) {
      endGetting(data.problem);
    } else if (data.made) {
      const made = { ...data.made, got: Date.now() };
      mine.made.set(view, made);
      endGetting();
      showView(made);
    }
  };
  worker.postMessage({ center: place.center, side: 1000 * place.size_km[0], shape: place.shape, title: isOwn(place) ? "your location" : place.title, day });
}

function showView(set) {
  endDive();
  if (!isOwn(shown)) setAddress(addressOf(shown, null, viewOf(set)));
  const sky = set.view === "sky";
  look(set, sky ? 0 : set.years.length - 1, sky);
  setMode(set.day && set.years.length > 1 ? "pair" : "years"); // around a day that was asked for: what it was like before, and after
  tellView();
}

if ($("views")) {
  for (const [id, view] of [["view-years", ""], ["view-days", "days"], ["view-sky", "sky"], ["newest", "days"]]) $(id).addEventListener("click", () => openView(view));
  $("day-form").addEventListener("submit", (event) => {
    event.preventDefault();
    openView(`days:${$("day").value}`);
  });
}

// ---- a picture or video to keep ----

// The program behind `earthlapse web` has saved a file already: there, the Download link has it. On the website the browser
// makes the files. The camera goes with the year slider, so it disappears in Before and after too.
const savePicture = extra("button", "save-picture", "plain", "", "M3 7.5h4L9 4h6l2 3.5h4v12H3zM16 13a4 4 0 1 1-8 0 4 4 0 1 1 8 0");
$("years-controls").append(savePicture);
const saveVideo = extra("button", "save-video", "plain", "Save video", "M12 3.5v10M7.5 9.5l4.5 4.5 4.5-4.5M5 15v4a1.5 1.5 0 0 0 1.5 1.5h11A1.5 1.5 0 0 0 19 19v-4");
const shareVideo = extra("button", "share-video", "plain", "Share video", "M4 6.5h11v11H4zM15 11l5-3v8l-5-3");
const videoNote = extra("p", "video-note", "help", "");
videoNote.setAttribute("role", "status");
$("share").after(saveVideo, shareVideo, videoNote);

function extra(kind, id, look, words, icon) {
  const element = document.createElement(kind);
  element.id = id;
  element.className = look;
  element.hidden = true;
  if (!icon) return element;
  const [svg, path] = ["svg", "path"].map((name) => document.createElementNS("http://www.w3.org/2000/svg", name));
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  path.setAttribute("d", icon);
  svg.append(path);
  element.append(svg, document.createElement("span"));
  say(element, words);
  return element;
}

// Not every browser can pack H.264, the kind of video that all phones and chat apps play.
async function canFilm() {
  try { return (await VideoEncoder.isConfigSupported({ codec: "avc1.42e01f", width: 720, height: 848 })).supported; } catch { return false; }
}

function offerVideo() {
  saveVideo.hidden = !videoFile || !shown || Boolean(shown.file) || seen.years.length < 2;
}

function dropVideo() { // another place, or none, is on screen now
  if (video) video.stop.abort();
  video = null;
  say(saveVideo, "Save video");
  shareVideo.hidden = saveVideo.hidden = true;
  noteVideo("");
}

function noteVideo(message) {
  videoNote.hidden = !message;
  videoNote.textContent = message;
}

function filmOf(place) { // the pictures on screen, and what site/video/video.js writes around them
  return {
    pictures: images, title: seen.view === "sky" ? `Clouds over ${place.title}` : place.title, years: seen.years.map(nameOf), months: seen.months, ...(seen.view === "sky" && { hold: seen.pace / 1000, fade: 0 }), when: seen.years.map((y) => whenOf(seen, y)), credit: seen.credit, scale: scaleOf(seen),
    address: WEBSITE, font: getComputedStyle(document.body).fontFamily,
  };
}

async function saveYear(module) {
  pause();
  // Take the year now: the slider can move while the picture is loading.
  const set = seen, index = at, film = filmOf(shown), name = fileName(shown, set, film.years[index]);
  try {
    const { makePicture } = await import(module);
    await film.pictures[index].decode();
    const made = await makePicture(film, index);
    if (!made) throw new Error("No PNG");
    if (seen === set) download(new File([made], name, { type: "image/png" }));
  } catch {
    if (seen === set) noteVideo("The picture couldn't be saved. Reload the page to try again.");
  }
}

saveVideo.addEventListener("click", async () => {
  if (video) return video.file && download(video.file); // or else it is being made
  const place = shown, name = fileName(place, seen), film = filmOf(place), mine = video = { stop: new AbortController(), file: null };
  const tell = (part) => { if (video === mine) say(saveVideo, `Making… ${Math.floor(100 * part)}%`); };
  noteVideo("");
  tell(0);
  try {
    const { makeVideo } = await import(videoFile);
    await Promise.all(film.pictures.map((img) => img.decode()));
    const made = await makeVideo(film, tell, mine.stop.signal);
    if (video !== mine) return;
    mine.file = new File([made], name, { type: "video/mp4" });
  } catch {
    if (video !== mine) return;
    dropVideo();
    offerVideo();
    return noteVideo("The video couldn't be made. Reload the page to try again, or open it in another browser.");
  }
  say(saveVideo, "Save video");
  // A phone has a menu that hands files to chat apps. It opens only for a press, and the one that began this is long ago: so
  // that is a button of its own. Somebody's own location is theirs to keep, and nothing here suggests to share it.
  const menu = !isOwn(place) && matchMedia("(pointer: coarse)").matches && navigator.canShare && navigator.canShare({ files: [mine.file] });
  if (!menu) return download(mine.file);
  shareVideo.hidden = false;
  thanks.hidden = !website;
  noteVideo(`The video is ready, ${megabytes(mine.file)}.`);
});

shareVideo.addEventListener("click", async () => {
  try { await navigator.share({ files: [video.file] }); } catch { /* closed without sharing */ }
});

function download(file) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(file);
  link.download = file.name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 60000); // once it has been read
  thanks.hidden = !website;
  noteVideo(`Your browser is saving ${file.name}, ${megabytes(file)}.`);
}

function megabytes(file) { return `${(file.size / 1e6).toFixed(1)} MB`; }

// Named as the program does it: navi-mumbai-international-airport_2017-2026_jan-apr_8.1km.mp4
function fileName(place, set, year) {
  const name = place.title.toLowerCase().replace(/[^\p{L}\p{M}\p{N}]+/gu, "-").replace(/^-|-$/g, "");
  const plain = (words) => words.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "-"), ends = [set.years[0], set.years.at(-1)];
  const years = year !== undefined ? plain(String(year)) : set.view === "days" ? ends.map((y) => y.taken).join("_") : set.view === "sky" ? new Date(ends[1].time).toISOString().slice(0, 10) : `${ends[0].year}-${ends[1].year}`;
  const when = { days: "days", sky: "last-24-hours" }[set.view] || (set === place ? place.months.toLowerCase().replace("–", "-") : "up-close");
  return `${[...name].slice(0, 60).join("")}_${years}_${when}_${Number(set.size_km[0].toFixed(1))}km.${year ? "png" : "mp4"}`;
}

// ---- more to do with it, on the website ----

// One quiet line below the buttons, for somebody who has just made a timelapse or saved a video or picture.
const thanks = extra("p", "thanks", "help", "");
thanks.append("Free and open source. If you like it, ", Object.assign(document.createElement("a"), {
  href: "https://github.com/supremeinferno/earthlapse", target: "_blank", rel: "noopener", textContent: "star it on GitHub",
}), ".");
$("share").parentElement.after(thanks);

// Another page there, profile/, puts the timelapse on somebody's GitHub profile.
function offerProfile() {
  if (!$("to-profile")) return; // for ten minutes after an update the page may still be the one from before
  $("to-profile").hidden = !website || isOwn(shown);
  $("to-profile").href = new URL(`profile/#${shown.page ? shown.id : shown.link}`, HOME).href;
}

function offerNext(place) {
  if (!$("next")) return;
  const pages = places.filter((one) => one.page), next = pages[(pages.indexOf(place) + 1) % pages.length];
  $("next").hidden = !place.page;
  if (!place.page) return;
  $("next").href = addressOf(next);
  $("next-picture").src = next.thumb;
  text("next-name", next.title);
}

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
  if (place !== fresh) fresh = goal = null;
  endSearch();
  problem("");
  nameTab();
  const leaving = globeFile && !shown; // the globe is up: the Back button should lead to it again
  setAddress(addressOf(place), leaving && !asked() ? "pushState" : "replaceState");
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
  endDive();
  dropVideo();
  shown = seen = fresh = null;
  dropPhotos();
  dropViews();
  if (!search) nameTab();
  markCard(null);
  $("viewer").hidden = true;
  setView();
  listRecent();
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
    setView();
    invite(false);
    if (!shown) withoutGlobe(from);
  }
}

function withoutGlobe(from) {
  if (searchFile && readLink(asked())) $("empty").hidden = false; // no other place than the one the link leads to
  else show(from || places[0], false);
}

function has3d() { // and a graphics chip to draw it: without one the globe would crawl
  try { return Boolean(document.createElement("canvas").getContext("webgl2", { failIfMajorPerformanceCaveat: true })); } catch { return false; }
}

function toGlobe() {
  if (!globeFile) return location.assign(HOME);
  setAddress(HOME, "pushState");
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
    const card = document.createElement(isOwn(place) ? "button" : "a");
    if (isOwn(place)) card.type = "button";
    else card.href = addressOf(place); // so that it opens in a new tab as well, and search engines find it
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
    card.addEventListener("click", (event) => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return; // the browser's own ways to open a link
      event.preventDefault();
      choose(place);
    });
    const item = document.createElement("li");
    item.append(card);
    return item;
  }));
}

// The website shows one thing at a time: the globe with the search, or a place. Its site.css does the rest.
function setView() {
  const alone = Boolean(website && shown && asked()); // where there is no globe, the first page shows a place as well
  $("to-globe").hidden = !globeFile && !alone;
  if ($("to-globe-text")) text("to-globe-text", globeFile ? "Back to the globe" : "Search another place");
  if (!document.body.dataset.view) return;
  document.body.dataset.view = alone ? "place" : "home";
  $("title").setAttribute("aria-level", alone ? "1" : "2"); // the page's main heading, once the one above the search is gone
  document.body.classList.toggle("flat", !globeFile);
}

// ---- the address bar ----

// The globe is at HOME. Each of the website's own places has a page there, which site/pages.py makes: HOME/the-line/. A
// place somebody searched for has a link, HOME/#at=…, and a timelapse of the program its id, HOME/#…. With `close`, its
// pictures from up close, the address leads to those.
// `view` is another view of the place, as viewOf() names it.
function addressOf(place, close, view) {
  if (place.page) return new URL(`${place.id}/${close ? "#close" : view ? `#${view}` : ""}`, HOME).href;
  return new URL(`#${(close || view) && place.link ? linkTo(readLink(place.link), close && close.at, view) : place.link || place.id}`, HOME).href;
}

function isOwn(place) { return Boolean(place.searched && !place.link); } // somebody's own location: no address leads to it

let address = location.href; // of what is on screen, or on its way

function setAddress(url, how = "replaceState") {
  history[how](null, "", url);
  address = location.href;
}

// What the address bar asks for: a place's id, a link, or nothing.
function asked() {
  const page = /^([^/]+)\//.exec(location.pathname.slice(new URL(HOME).pathname.length));
  return (page && (closeAsked() || VIEW.test(location.hash.slice(1))) ? "" : location.hash.slice(1)) || (page ? page[1] : "");
}

const VIEW = /^(sky|days(:20\d\d-[01]\d-[0-3]\d)?)$/; // what viewOf() gives; on a place's own page: HOME/la-palma/#days:2021-09-25
function viewAsked() {
  const wanted = location.hash.slice(1), view = VIEW.test(wanted) ? wanted : (readLink(wanted) || {}).view;
  return (viewFiles && view) || "";
}

function closeAsked() { return location.hash === "#close"; } // on a place's own page: HOME/la-palma/#close

// The place that it names, if it is in the list.
function atAddress() {
  const wanted = asked(), order = readLink(wanted);
  return places.find((place) => (place.link || place.id) === (order ? linkTo(order) : wanted));
}

function openPlace(place) {
  if (!place.page && place.link) return openAgain(place, readLink(asked()));
  const close = Boolean(place.close && $("closer") && closeAsked()), view = viewAsked();
  if (place.page) setAddress(addressOf(place, close, view)); // it may have been an old link, HOME/#the-line, or one that an app added to
  if (place !== shown) show(place, false, close);
  else if (seen.view && !view) openView("");
  if (view) openView(view);
  else if (close !== (seen !== place)) dive();
}

// The same for a place that somebody searched for, whose link may lead to a part of it from up close.
function openAgain(place, { close, view }) {
  const there = Boolean(place.close) && String(close) === String(place.close.at);
  if (place !== shown) {
    aim = close && !there ? { link: place.link, at: close } : null;
    goal = view ? { link: place.link, view } : null;
    return show(place, false, there);
  }
  if (view || seen.view) openView(view);
  if (view) return;
  if (close ? there && seen !== place : seen === place) return; // it is on screen
  if (!close || there) return dive();
  if (seen !== place) look(place, at);
  if (!photos || !photos.part) return;
  aimAt(close);
  getPhotos();
}

// The tab's title: how far the work is, what has just been made, or the place whose page is open.
function nameTab(job) {
  if (job) document.title = `${job.percent}% · earthlapse`;
  else if (fresh) document.title = `Ready: ${fresh.title}`;
  else document.title = shown && shown.page ? `${shown.page} · earthlapse` : TITLE;
}

// ---- the link of a place somebody searched for ----

// It holds all it takes to make the timelapse again, in the browser of whoever opens it. The name comes last: where an
// app cuts a long link short, it still leads to the right place. Before it, the place's number in Wikidata, for its article.
const POINT = /^(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)$/;
const FIRST_YEAR = 2017;

function linkTo({ place, size, months, from, to, title, wiki }, close, view) {
  const link = new URLSearchParams({ at: place.replace(" ", ""), size: parseFloat(size), months });
  if (from !== FIRST_YEAR) link.set("from", from);
  if (to) link.set("to", to);
  if (wiki) link.set("wiki", wiki);
  if (close) link.set("close", close); // the middle of a part that is seen from up close, in parts of the picture
  if (view) link.set("view", view);
  if (title !== place) link.set("place", title);
  return link.toString().replaceAll("%2C", ",").replaceAll("%3A", ":");
}

// What a link asks for, in the form's own terms, or null. Anybody can write one, and apps rewrite them: a part that makes
// no sense counts as left out.
function readLink(address) {
  const link = new URLSearchParams(address), point = POINT.exec(link.get("at"));
  if (!point || Math.abs(point[1]) > 90 || Math.abs(point[2]) > 180) return null;
  const place = point.slice(1).map((degrees) => Number(Number(degrees).toFixed(5))).join(", ");
  const size = Math.round(10 * parseFloat(link.get("size"))) / 10;
  const months = (/^\d+-\d+$/.exec(link.get("months")) || [""])[0].split("-").map(Number);
  const year = (name, first, otherwise) => {
    const wanted = Number(link.get(name));
    return Number.isInteger(wanted) && wanted >= first && wanted <= new Date().getFullYear() ? wanted : otherwise;
  };
  const from = year("from", 2015, FIRST_YEAR);
  return {
    place,
    title: cleanName(link.get("place")) || place,
    size: `${size >= 1 && size <= 50 ? size : 6}km`,
    months: months[0] >= 1 && months[0] <= months[1] && months[1] <= 12 ? months.join("-") : "auto",
    from,
    to: year("to", from, null),
    wiki: (/^Q[1-9]\d{0,11}$/.exec(link.get("wiki")) || [null])[0],
    close: /^[01](\.\d+)?,[01](\.\d+)?$/.test(link.get("close")) ? link.get("close").split(",").map(Number) : null,
    view: VIEW.test(link.get("view")) ? link.get("view") : "",
    linked: true,
  };
}

function cleanName(name) { // without what can't be seen, turns the text after it around, or is left of a letter cut in half
  const letters = (name || "").replace(/%[0-9a-f]?$/i, "").replace(/[\p{Cc}\ufffd\u202a-\u202e\u2066-\u2069]/gu, " ").replace(/\s+/g, " ").trim();
  return /[\p{L}\p{N}]/u.test(letters) ? [...letters].slice(0, 80).join("").trim() : "";
}

// Finished timelapses stay in this browser for a week: a reload shows them again, and costs nothing.
const KEPT = "timelapses-1", KEPT_MOST = 10, KEPT_MS = 7 * 24 * 3600 * 1000;
const keptAs = (link) => new URL(`made?${link}`, HOME).href;

async function keep(place) {
  try {
    if (place.water?.some((row) => row.retry)) place = { ...place, water: undefined };
    const kept = await caches.open(KEPT);
    const until = Date.now() + KEPT_MS;
    await kept.put(keptAs(place.link), new Response(JSON.stringify({ place, until }), { headers: { until } }));
    for (const old of (await kept.keys()).slice(0, -KEPT_MOST)) await kept.delete(old);
  } catch { /* a private window may refuse, or there is no room: then it is made again */ }
}

// With the photos or measurements that have come for it since, unless Recent was cleared.
async function keepAgain({ ground, ...place }) {
  if (place.link && await recall(place.link)) keep(place);
}

async function recall(link) {
  try {
    const { place, until } = await (await (await caches.open(KEPT)).match(keptAs(link))).json();
    return until > Date.now() ? place : null;
  } catch {
    return null;
  }
}

// The latest of them, for who comes back from another of the website's pages. Each name stands there once: a place
// that was made again, in another size or for other months, opens as it was made last.
const RECENT_MOST = 3;
let listing = 0;
async function listRecent() {
  if (!$("recent")) return;
  const mine = ++listing, latest = new Map();
  try {
    const kept = await caches.open(KEPT);
    for (const request of (await kept.keys()).reverse()) {
      if (latest.size === RECENT_MOST) break;
      const until = (await kept.match(request)).headers.get("until"); // not there on those from before 27 December 2026
      if (until && until < Date.now()) { await kept.delete(request); continue; }
      const link = new URL(request.url).search.slice(1), { title } = readLink(link) || {};
      if (title && !latest.has(title.toLowerCase())) latest.set(title.toLowerCase(), { title, link });
    }
  } catch { /* then there are none */ }
  if (mine !== listing) return; // it was asked for again in the meantime
  $("recent").hidden = !latest.size;
  $("recent").replaceChildren("Recent:", ...[...latest.values()].map(({ title, link }) => {
    const made = document.createElement("a");
    made.href = addressOf({ link });
    made.textContent = title;
    return made;
  }), clearRecent);
}

const clearRecent = document.createElement("button");
clearRecent.type = "button";
clearRecent.textContent = "Clear";
clearRecent.setAttribute("aria-label", "Clear the recent places");
clearRecent.addEventListener("click", async (event) => {
  try { await caches.delete(KEPT); } catch { /* then there was nothing to clear */ }
  await listRecent();
  if (!event.detail) $("place").focus(); // pressed with a key: the button is gone, and the keyboard needs a place to be
});

async function openLink(order) {
  const link = linkTo(order);
  setAddress(addressOf({ link }, order.close && { at: order.close }, order.view)); // as Share writes it, whatever an app has made of it
  const { href } = location, kept = await recall(link);
  if (location.href !== href) return; // it is another one's turn by now
  endSearch();
  problem("");
  if (kept) {
    list(kept);
    return openAgain(kept, order);
  }
  aim = order.close && { link, at: order.close };
  goal = order.view ? { link, view: order.view } : null;
  if (globeFile) home(); // it loads while the timelapse is being made
  working({ stage: "starting", percent: 0 });
  const mine = looking = { linked: true };
  const region = await inCities((cities) => cities.regionOf(order.title, POINT.exec(order.place).slice(1).map(Number)));
  if (looking !== mine) return;
  make({ ...order, region });
  if (!globeFile && !shown) withoutGlobe();
}

// Says so if the address is a link that can't be opened here.
function explainLink() {
  if (!website || !/[#&](at|place)=/.test(location.hash)) return;
  problem(searchFile
    ? "This link isn't complete. Type the place's name instead."
    : "This browser is too old to make the timelapse that this link leads to. Open the link in a newer one.");
  $("place").value = cleanName(new URLSearchParams(location.hash.slice(1)).get("place"));
  $("form").hidden = !searchFile;
  $("ask").hidden = false;
}

// ---- making a new one ----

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
  nameTab(job);
  text("go", searchFile ? "Search" : job ? "Working…" : "Make timelapse");
  if (!job) return;
  const stage = job.stage.charAt(0).toUpperCase() + job.stage.slice(1);
  text("stage", `${stage} (${job.percent}%)`);
  $("bar").value = job.percent;
  $("matched").hidden = !job.matched && !job.name; // early enough to stop when it's the wrong place of that name
  text("matched", job.matched ? `Found: ${job.matched}` : job.name || "");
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
  looking = null;
  dropRest();
  let worker;
  if (!order.linked) goal = order.goal ? { link: null, view: order.goal } : null;
  const failed = (why) => { giveUp(); problem(why); };
  const tooOld = "This browser can't make timelapses. Try a newer one.";
  try { worker = new Worker(searchFile); } catch { return failed(tooOld); }
  const mine = search = { worker, found: null, linked: order.linked };
  let job = order.linked || order.region ? { name: [order.title, order.region].filter(Boolean).join(", ") } : {};
  const named = order.guessed || (!order.linked && !POINT.test(order.place.trim()));
  text("wait", `${named ? "Another place of that name? Stop, and add the city or country." : "Your browser is making it now."} It takes about half a minute and 3 to 30 MB of data.`);
  worker.onerror = async ({ message }) => {
    // With a message, the script began and broke. Without one it never came, or this browser can't read it.
    const came = message || await fetch(searchFile, { method: "HEAD", cache: "no-store" }).then(({ ok }) => ok, () => false);
    if (search !== mine) return; // stopped in the meantime
    failed(came ? tooOld : `Couldn't load the search. Check the internet connection, then ${order.linked ? "reload the page" : "try again"}.`);
  };
  worker.onmessage = ({ data }) => {
    if (search !== mine && rest?.worker !== worker) return; // left this place
    if (rest?.worker === worker && rest.measuring) {
      if (data.measuring) text("water-status", `Measuring water in ${data.measuring}…`);
      if (data.water) measured(data.water);
      if (data.problem) {
        rest.measuring = false;
        offerRest();
        offerWater();
        text("water-status", "Couldn't measure the water. Try again.");
      }
    } else if (rest && rest.worker === worker && !data.made) { // it gets what was missing, while the rest is on screen
      if (data.stage) rest.percent = data.percent;
      if (data.problem) {
        Object.assign(rest, { asked: false, failed: true, percent: 0 });
        offerWater();
      }
      offerRest();
    } else if (data.problem) {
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
      const { used, lost, again, ...made } = data.made, before = rest && rest.place;
      let saved;
      if (used && !order.private) { // for ten minutes after an update the worker may still be the one from before, without it
        made.link = linkTo(readLink(linkTo({ ...order, ...used, title: made.title })));
        if (!lost) saved = keep(before && before.close && !before.close.lost ? { ...made, close: before.close } : made);
        if (order.linked && aim) aim.link = made.link; // it may have named fewer things
        if (goal && (order.linked || order.goal)) goal.link = made.link;
      }
      const place = before || { ...made, ground: mine.found.ground };
      const canMeasure = measure && data.canMeasure && (!made.water || made.water.some((row) => row.retry));
      rest = again || canMeasure ? { worker, place, again, canMeasure, saved, failed: Boolean(before) } : null;
      if (rest && !before) working(search = null); // over, but its worker stays
      if (before) complete(place, made);
      else add(place);
      if (!rest) worker.terminate();
    }
  };
  if (globeFile && shown) toGlobe();
  $("working").focus({ preventScroll: true }); // the field it was typed in is gone
  worker.postMessage(order);
}

// A search is over: its timelapse is there, something else is on screen, or nothing came of it.
function endSearch() {
  if (looking) working(looking = null);
  if (!search) return;
  search.worker.terminate();
  search = null;
  working(null);
}

function giveUp() {
  endSearch();
  if (shown) return;
  if (globe) globe.rise();
  else if (!globeFile) withoutGlobe();
}

$("stop").addEventListener("click", () => {
  if (!search || search.linked) setAddress(HOME); // a link: a reload shouldn't start it again
  giveUp();
  $("place").focus();
});

function list(place) {
  places = [place, ...places.filter((p) => p.id !== place.id)];
  drawCards();
}

function add(place) {
  fresh = place;
  list(place);
  if (searchFile) choose(place);
  else show(place, true);
}

// The same timelapse with more of its pictures. Whoever is looking at it stays at the same year, and up close if they are.
function complete(place, made) {
  const above = shown === place && seen === place, yearAt = (index) => above && place.years[index].year;
  const year = yearAt(at), pair = ["year-a", "year-b"].map((id) => [id, yearAt($(id).value)]);
  const playing = timer !== 0, pressed = document.activeElement === getRest;
  Object.assign(place, made);
  drawCards();
  if (shown !== place) return;
  tellAbout(seen);
  offerWater();
  offerRest();
  if (pressed && getRest.hidden) $("title").focus({ preventScroll: true }); // the button is gone
  if (!above) return;
  look(place, matching(place, year), playing);
  for (const [id, chosen] of pair) $(id).value = matching(place, chosen);
  if (!$("pair").hidden) drawPair();
}

// ---- the website's list of cities ----

// site/search/cities.js: what it finds needs no question to OpenStreetMap's search, which all visitors share.
let citiesFile = "", cities = null, looking = null; // the last is a search that hasn't gone to its worker yet

// Asks the list something. It is a help and no more: without it, or when it takes long, the answer is null.
async function inCities(question) {
  if (!citiesFile) return null;
  const late = new Promise((over) => { setTimeout(over, 2500, null); });
  return Promise.race([cities.then(question).catch(() => null), late]);
}

const normal = new Map(); // what the form's options are before anybody changes them

const ofCity = (order, city, size) => ({
  ...order, place: `${city.lat}, ${city.lon}`, title: city.title, region: city.region, wiki: city.wiki, size: order.size === "auto" ? `${size}km` : order.size,
});

// The form was sent: a place that is ready, a city that the name leaves no doubt about, or something for OpenStreetMap.
async function find(order) {
  if (order.place === here) return make({ ...order, private: true }); // nobody's own location goes into a link
  const mine = looking = {};
  const found = await inCities(async ({ fold, sure, sizeOf }) => {
    const name = fold(order.place), usual = [...$("form").querySelectorAll("select")].every((select) => select.value === normal.get(select));
    const ready = usual && places.find((place) => place.page && [place.title, place.short].some((title) => title && fold(title) === name));
    if (ready) return { ready };
    const city = await sure(order.place);
    return city && { city, size: sizeOf(city) };
  });
  if (looking !== mine) return; // stopped, or another place was opened
  if (found && found.ready) return choose(found.ready);
  make(found ? { ...ofCity(order, found.city, found.size), guessed: true } : order);
}

function readForm() {
  const order = Object.fromEntries(new FormData($("form")));
  order.from = Number(order.from);
  order.to = order.to ? Number(order.to) : null;
  if (order.place === here) order.title = "My location";
  return order;
}

function helpWithCities({ suggestUnder, sizeOf }) {
  const start = (search) => {
    problem("");
    working({ stage: "starting", percent: 0 });
    search(readForm());
  };
  suggestUnder($("place"), {
    ready: places.filter((place) => place.page),
    choose(place) { $("place").value = ""; choose(place); },
    take(city) { $("place").value = city.title; start((order) => make(ofCity(order, city, sizeOf(city)))); },
    ask() { start(make); },
  });
}

$("form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if ($("go").disabled) return;
  problem("");
  const order = readForm();
  working({ stage: "starting", percent: 0 });
  if (searchFile) return find(order);
  let job;
  try {
    const response = await fetch("timelapses", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(order) });
    job = await answer(response);
  } catch (error) {
    return problem(error instanceof TypeError ? STOPPED : error.message);
  }
  setAddress(`${HOME}#${job.id}`); // reloading the page picks the work up again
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
  $("from").value = FIRST_YEAR;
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
    data = await (await fetch(new URL("places.json", HOME))).json();
  } catch {
    $("hello").hidden = false;
    return text("hello", "The list of places couldn't be loaded. Reload the page to try again.");
  }
  for (const place of data.places) {
    for (const y of [...place.years, ...(place.close ? place.close.years : [])]) y.picture = new URL(y.picture, HOME).href;
    if (place.thumb) place.thumb = new URL(place.thumb, HOME).href;
  }
  website = !data.app;
  places = website ? data.places : [...data.places].reverse();
  if (data.search && window.Worker && window.OffscreenCanvas) searchFile = new URL(data.search, HOME).href;
  if (searchFile) photosFile = new URL("photos.js", searchFile).href;
  if (searchFile && data.views) viewFiles = { days: new URL("days.js", searchFile).href, sky: new URL("sky.js", searchFile).href };
  $("ask").hidden = $("osm").hidden = !data.app && !searchFile;
  $("hello").hidden = data.app;
  if ($("all")) $("all").hidden = data.app;
  text("places-title", data.app ? "Made since you started earthlapse" : "Places");
  invite(false);
  if (data.app || searchFile) fillForm();
  if (website) { // the title above the form is the website's own, and there is no file to save
    $("ask").classList.add("short");
    $("ask-title").hidden = $("ask-lead").hidden = $("place-help").hidden = $("file-kind").hidden = true;
  }
  if (searchFile && data.cities) {
    citiesFile = new URL(data.cities, HOME).href;
    for (const select of $("form").querySelectorAll("select")) normal.set(select, select.value);
    cities = import(citiesFile);
    cities.then(helpWithCities).catch(() => { citiesFile = ""; }); // then every name goes to OpenStreetMap, as before
  }
  if (searchFile) {
    $("stop").hidden = $("cutter").hidden = false;
    $("place").placeholder = "City, lake or airport";
    text("go", "Search");
  }
  if (data.video) {
    savePicture.hidden = false; // drawing one year doesn't need a video encoder
    savePicture.addEventListener("click", () => saveYear(data.video));
    canFilm().then((can) => {
      videoFile = can ? data.video : "";
      offerVideo();
    });
  }
  $("empty").hidden = !data.app;
  drawCards();
  if (data.globe && has3d()) globeFile = data.globe;
  const wanted = asked(), place = atAddress(), order = searchFile && readLink(wanted);
  if (place) return openPlace(place);
  if (order) return openLink(order);
  if (website) {
    explainLink();
    return globeFile ? home() : show(places[0], false);
  }
  if (wanted) { // reloaded while it was being made
    const response = await fetch(`timelapses/${encodeURIComponent(wanted)}`);
    if (response.ok) return follow(await response.json());
    setAddress(HOME);
  }
  $("place").focus();
}

addEventListener("popstate", () => { // Back, Forward, or an address that was typed or pasted
  if (location.href === address) return;
  address = location.href;
  fresh = null;
  problem("");
  if ((search || looking || {}).linked) giveUp(); // the link that started it is gone from the address bar
  const place = atAddress(), order = searchFile && readLink(asked());
  if (place) {
    if (place !== shown) endSearch();
    openPlace(place);
    setView(); // without a globe, home kept the place, and Forward leads to the same one
  } else if (order) {
    openLink(order);
  } else {
    if (globeFile) home();
    else setView();
    explainLink();
  }
});
// The website's first button for the keyboard. A link to #main would change the address, which says what is on screen.
if ($("skip")) $("skip").addEventListener("click", () => {
  const main = document.querySelector("main");
  main.tabIndex = -1;
  main.focus();
});
start();
