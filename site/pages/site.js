// The website's pages around the globe: places/, profile/, install/ and about/. The globe and the places have page.js.
"use strict";

const HOME = new URL(".", document.currentScript.src).href; // where the website's files are, one folder up from its pages

const $ = (id) => document.getElementById(id);
function text(id, value) { $(id).textContent = value; }

function make(tag, attributes, ...inside) {
  const made = Object.assign(document.createElement(tag), attributes);
  made.append(...inside);
  return made;
}

// ---- white or black, as in page.js ----

function theme() { return document.documentElement.dataset.theme || "light"; }

function drawTheme() {
  $("theme").classList.toggle("dark", theme() === "dark");
  $("theme").setAttribute("aria-label", theme() === "dark" ? "Switch to white" : "Switch to black");
}

drawTheme();
$("theme").addEventListener("click", () => {
  const next = theme() === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem("theme", next); } catch { /* only until the page closes */ }
  drawTheme();
});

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

// ---- profile/: a place on somebody's GitHub profile ----

// The file that makes a timelapse in the repository of a GitHub profile, with the action in action.yml.
function workflowFor({ name, center, size, months, from }) {
  return `# Puts a satellite timelapse of ${name} into README.md, with https://github.com/supremeinferno/earthlapse
# To add the newest year later: Actions, earthlapse, Run workflow.
name: earthlapse
on:
  push:
    paths: [.github/workflows/earthlapse.yml]
  workflow_dispatch:
permissions:
  contents: write
jobs:
  timelapse:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: supremeinferno/earthlapse@v0
        with:
          place: "${name}"
          center: "${center}"
          size: "${size}"
${months ? `          months: "${months}"\n` : ""}          from: "${from}"
`;
}

// The place that a link to this page names, profile/#at=…&place=…, the same as the link of its timelapse. Anybody can write
// one, and what it says ends up in a file that runs on GitHub. So nothing goes in as it came: a number is read as a number,
// and a name keeps only letters, digits and a few signs that mean nothing to YAML or to GitHub, as in site/search/worker.js.
function readPlace(address) {
  const link = new URLSearchParams(address), at = /^(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)$/.exec(link.get("at"));
  if (!at || Math.abs(at[1]) > 90 || Math.abs(at[2]) > 180) return null;
  const center = at.slice(1).map((degrees) => Number(Number(degrees).toFixed(5)));
  const size = Math.round(10 * parseFloat(link.get("size"))) / 10, from = Number(link.get("from"));
  const months = (/^\d+-\d+$/.exec(link.get("months")) || [""])[0].split("-").map(Number);
  const name = (link.get("place") || "").replace(/[\u2010-\u2015]/g, "-").replace(/[\u2018\u2019]/g, "'").replace(/[^\p{L}\p{M}\p{N} .,'()-]/gu, "").replace(/^[\s-]+/, "");
  return {
    name: [...name].slice(0, 80).join("").trim() || center.join(", "),
    center: center.join(","),
    size: `${size >= 1 && size <= 50 ? size : 6}km`,
    months: months[0] >= 1 && months[0] <= months[1] && months[1] <= 12 ? months.join("-") : "",
    from: Number.isInteger(from) && from >= 2015 && from <= new Date().getFullYear() ? from : 2017,
  };
}

// One that the website has ready: its command for the terminal says it all.
function readCommand(command) {
  const [, name, center, size, months, from] = /timelapse "(.+)" --center=(\S+) --size (\S+) --months (\S+) --from (\d+)$/.exec(command);
  return { name, center, size, months, from };
}

// The last picture of a timelapse that this browser made, which page.js keeps for a week.
async function lastPicture(link) {
  try {
    const { place } = await (await (await caches.open("timelapses-1")).match(new URL(`made?${link}`, HOME))).json();
    return place.years.at(-1).picture;
  } catch {
    return "";
  }
}

function profilePage() {
  let place = null;   // what readPlace says of the one picked
  let user = null;    // { name, branch }, once GitHub was asked: the branch is null where there is no profile yet, "" if GitHub didn't say
  const ready = fetch(new URL("places.json", HOME)).then((answer) => answer.json()).then((data) => data.places, () => []);

  function draw() {
    $("picked").hidden = !place;
    $("choices").hidden = Boolean(place);
    $("file-fold").hidden = !place;
    const name = user ? user.name : "", repository = `https://github.com/${name}/${name}`, found = $("found");
    found.hidden = !user;
    found.classList.toggle("bad", Boolean(user) && user.branch === null);
    $("open").replaceChildren();
    if (place) text("file", workflowFor(place));
    if (!user) return;
    const create = (look, label) => make("a", { className: look, href: `https://github.com/new?name=${name}&visibility=public`, target: "_blank", rel: "noopener", id: "create" }, label);
    if (user.branch === null) {
      found.replaceChildren(
        `You have no profile README yet. It belongs in a public repository with your own name, ${name}/${name}.`,
        create("plain", "Create it on GitHub"),
        make("small", { className: "help" }, "Switch on Add README there. Then come back to this tab: it looks again by itself."),
      );
      return;
    }
    if (user.branch) found.replaceChildren(`Found ${name}/${name}.`);
    else found.replaceChildren("GitHub didn't say which branch your README is on. Most have main, and some older ones master. If GitHub shows 404 for both, you have no profile README yet: ", create("", "create it first"), ".");
    if (!place) return found.append(" Pick a place above, and the last step is ready.");
    for (const branch of user.branch ? [user.branch] : ["main", "master"]) {
      const file = `filename=.github/workflows/earthlapse.yml&value=${encodeURIComponent(workflowFor(place))}`;
      const href = `${repository}/new/${branch.split("/").map(encodeURIComponent).join("/")}?${file}`;
      $("open").append(make("a", { className: "main", href, target: "_blank", rel: "noopener" }, user.branch ? "Open GitHub" : `Open GitHub (${branch})`));
    }
  }

  async function pick(link) {
    const own = (await ready).find((one) => one.id === link);
    place = own ? readCommand(own.command) : readPlace(link);
    if (place) {
      const picture = own ? new URL(own.thumb, HOME).href : await lastPicture(link);
      text("picked-name", place.name);
      text("picked-what", `${place.size.replace("km", "\u00a0km")} across, from ${place.from}`);
      $("picked-picture").hidden = !picture;
      if (picture) $("picked-picture").src = picture;
    }
    draw();
  }

  // GitHub says which branch the README of a profile is on, or that there is no profile yet. It wants no login for that, but
  // answers only 60 questions an hour.
  async function lookUp(name) {
    let branch = "";
    try {
      const answer = await fetch(`https://api.github.com/repos/${name}/${name}`, { cache: "no-store", signal: AbortSignal.timeout(8000) });
      if (answer.status === 404) branch = null;
      else if (answer.ok) branch = (await answer.json()).default_branch;
    } catch { /* then both names are offered */ }
    user = { name, branch };
    draw();
  }

  $("who").addEventListener("submit", async (event) => {
    event.preventDefault();
    const name = $("name").value.trim().replace(/^@|^(https?:\/\/)?(www\.)?github\.com\//i, "").split("/")[0];
    $("next-step").disabled = true;
    await lookUp(name);
    $("next-step").disabled = false;
    const link = $("open").querySelector("a") || $("create");
    if (link) link.focus({ preventScroll: true });
    if (link) link.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "nearest" });
  });
  $("name").addEventListener("input", () => {
    user = null; // of the name before
    draw();
    text("sample-name", $("name").validity.valid ? $("name").value.trim().replace(/^@/, "") : "octocat");
  });
  document.addEventListener("visibilitychange", () => { // back from creating the repository
    if (!document.hidden && user && user.branch === null) lookUp(user.name);
  });
  $("change").addEventListener("click", () => {
    history.replaceState(null, "", location.pathname);
    pick("");
  });
  addEventListener("hashchange", () => pick(location.hash.slice(1)));

  ready.then((places) => {
    $("tiles").replaceChildren(...places.map((one) => {
      const button = make("button", { type: "button" }, make("img", { src: new URL(one.thumb, HOME).href, alt: "", loading: "lazy" }), make("span", {}, one.short));
      button.addEventListener("click", () => {
        history.replaceState(null, "", `#${one.id}`);
        pick(one.id);
        $("name").focus({ preventScroll: true });
      });
      return make("li", {}, button);
    }));
  });
  pick(location.hash.slice(1));
}

if ($("who")) profilePage();
