// The cities that the website's search suggests while somebody types. They are in cities/, 128 small files that
// site/cities.py makes from GeoNames' and Wikidata's lists; what a line in them means is written there. A browser gets
// the one file that the first two letters lead to, so nobody else hears what is typed. That is also why there are
// suggestions at all: OpenStreetMap's search is shared by everyone here, and must not be asked with every letter.
const PARTS = 128, MOST = 6;
const LETTERS = { "ø": "o", "ł": "l", "đ": "d", "ı": "i", "ß": "ss", "æ": "ae", "œ": "oe" };
const SHORT = { usa: "united states", us: "united states", uk: "united kingdom", uae: "united arab emirates" };
const CLEAR = 100, TIMES = 5; // thousands of people, and how much bigger than the next one of its name: then a name alone will do

// Most visitors are in India, and mean an Indian city more often than a bigger one far away. The clock tells, and stays here.
const NEAR = /\/(Kolkata|Calcutta)$/.test(Intl.DateTimeFormat().resolvedOptions().timeZone) ? "India" : null;

// How a name is compared: without capitals, accents and punctuation. The same as fold() in site/cities.py.
export function fold(name) {
  return name.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[øłđıßæœ]/g, (letter) => LETTERS[letter])
    .replace(/[’‘ʻʼ'`\u200b-\u200d\ufeff]/g, "").replace(/[\s.,;:/()"&+_\u2010-\u2015-]+/g, " ").trim();
}

// The file for names that begin with these two letters. The same as part_of() in site/cities.py.
export function partOf(folded) {
  const [first, second] = [...folded].map((letter) => letter.codePointAt(0));
  return (first * 5 + second * 8) % PARTS;
}

const parts = new Map();

function read(line) {
  const [title, region, lat, lon, people, wiki = "", others = ""] = line.split("\t");
  const names = others ? others.split("|") : [];
  return {
    title, region, lat: Number(lat), lon: Number(lon), people: parseFloat(people), doubtful: people.endsWith("~"), wiki: wiki || null,
    names, key: fold(title), keys: names.map(fold),
  };
}

// The cities in the file that this name leads to; none where it can't be had.
async function around(folded) {
  if ([...folded].length < 2) return [];
  const part = partOf(folded);
  if (!parts.has(part)) {
    parts.set(part, fetch(new URL(`cities/${part}.txt`, import.meta.url)).then(async (response) => {
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return (await response.text()).split("\n").filter((line) => line && !line.startsWith("#")).map(read);
    }));
    parts.get(part).catch(() => parts.delete(part)); // the next letter may have more luck
  }
  try { return await parts.get(part); } catch { return []; }
}

const inside = (region, words) => words.split(" ").every((word) => ` ${region}`.includes(` ${word}`));

// Up to six cities for what has been typed so far, the likeliest first. After a comma comes the state or the country.
export async function suggest(typed) {
  const [name, ...rest] = typed.split(",").map(fold), words = name.split(" ");
  let found = await listed(name, rest);
  for (let first = words.length - 1; first > 0 && !found.length && !rest.length; first--) { // “paris texas”
    found = (await listed(words.slice(0, first).join(" "), [words.slice(first).join(" ")])).filter(({ whole }) => whole);
  }
  return found.sort((a, b) => b.weight - a.weight).slice(0, MOST);
}

async function listed(name, where) {
  const found = [], wanted = where.filter(Boolean).map((words) => SHORT[words] || words);
  for (const city of await around(name)) {
    const first = city.key.startsWith(name), other = first ? -1 : city.keys.findIndex((key) => key.startsWith(name)), later = ` ${city.key}`.includes(` ${name}`);
    if (!first && !later && other < 0) continue;
    if (!wanted.every((words) => inside(fold(city.region), words))) continue;
    const whole = city.key === name || city.keys.includes(name);
    // One more counts as much as ten times the people.
    const weight = Math.log10(city.people) + (city.key === name ? 1.5 : first ? 0.5 : later || whole ? 0.3 : -1) + (NEAR && city.region.endsWith(NEAR) ? 0.7 : 0);
    found.push({ city, weight, whole, called: later ? "" : city.names[other] });
  }
  return found;
}

// The city that a name means beyond doubt, or null: then OpenStreetMap is asked, which knows lakes, airports and villages too.
// It is never one that the list wouldn't show first.
export async function sure(typed) {
  const city = await only(typed);
  return city && (await suggest(typed))[0]?.city === city ? city : null;
}

async function only(typed) {
  const whole = fold(typed);
  const pick = (cities) => {
    const [first, second] = cities.sort((a, b) => b.people - a.people);
    return first && (!second || first.people >= TIMES * second.people) ? first : null;
  };
  const called = (cities, name) => cities.filter((city) => city.key === name || city.keys.includes(name));
  const cities = await around(whole), same = called(cities, whole);
  if (same.length) {
    const city = pick(same);
    return city && city.people >= CLEAR && !city.doubtful ? city : null;
  }
  const words = whole.split(" "); // “Paris, Texas” or “patiala punjab”
  for (let first = words.length - 1; first > 0; first--) {
    const name = words.slice(0, first).join(" "), rest = words.slice(first).join(" ");
    const there = called(cities, name).filter((city) => ` ${fold(city.region)} `.includes(` ${SHORT[rest] || rest} `));
    if (there.length) return pick(there);
  }
  return null;
}

// The region of the city that a link leads to: the link itself has only the name and the point.
export async function regionOf(title, [lat, lon]) {
  const key = fold(title);
  const near = (city) => Math.hypot(city.lat - lat, (city.lon - lon) * Math.cos((lat * Math.PI) / 180)) < 0.1; // degrees, about 11 km
  const city = (await around(key)).find((one) => one.key === key && near(one));
  return city ? city.region : null;
}

// How wide the picture of a city should be, in kilometres. OpenStreetMap's outline would tell; its people come close.
export function sizeOf({ people }) {
  return Math.round(Math.min(25, Math.max(4, 1.5 * Math.sqrt(people / 5))));
}

// ---- the list under the field ----

function row(id, title, note) {
  const item = document.createElement("li"), name = document.createElement("strong"), more = document.createElement("span");
  item.id = id;
  item.setAttribute("role", "option");
  item.setAttribute("aria-selected", "false");
  name.textContent = title;
  more.textContent = note;
  item.append(name, " ", more);
  return item;
}

// Suggests under `field`. `ready` are the places that need no search, `choose` gets one of them, `take` a city, and
// `ask` is for everything else: it sends the form as it is to OpenStreetMap.
export function suggestUnder(field, { ready, choose, take, ask }) {
  const list = document.createElement("ul");
  let actions = [], active = -1, turn = 0;
  Object.assign(list, { id: "suggestions", className: "suggestions", hidden: true });
  list.setAttribute("role", "listbox");
  list.setAttribute("aria-label", "Places");
  field.after(list);
  for (const [name, value] of Object.entries({ role: "combobox", "aria-autocomplete": "list", "aria-controls": list.id, "aria-expanded": "false" })) field.setAttribute(name, value);

  const mark = (index) => {
    active = index;
    [...list.children].forEach((item, i) => item.setAttribute("aria-selected", String(i === index)));
    if (index < 0) return field.removeAttribute("aria-activedescendant");
    field.setAttribute("aria-activedescendant", list.children[index].id);
    list.children[index].scrollIntoView({ block: "nearest" });
  };
  const close = () => {
    turn++;
    list.hidden = true;
    field.setAttribute("aria-expanded", "false");
    mark(-1);
  };
  const fit = () => { // no longer than there is room for, above the keyboard of a phone as well
    const seen = window.visualViewport, bottom = seen ? seen.offsetTop + seen.height : innerHeight;
    const room = () => bottom - list.getBoundingClientRect().top - 10;
    if (room() < 210) scrollBy(0, Math.min(210 - room(), list.parentElement.getBoundingClientRect().top - 8));
    list.style.maxHeight = `${Math.max(150, room())}px`;
  };

  const update = async () => {
    const typed = field.value.trim(), folded = fold(typed), mine = ++turn;
    if ([...folded].length < 2 || !/\p{L}/u.test(folded)) return close();
    const own = ready.filter((place) => [place.title, place.short].some((name) => name && ` ${fold(name)}`.includes(` ${folded}`))).slice(0, 2);
    const cities = await suggest(typed);
    if (mine !== turn || document.activeElement !== field) return;
    const rows = [];
    actions = [];
    for (const place of own) {
      rows.push(row(`suggestion-${rows.length}`, place.title, `Ready, ${place.years[0].year} to ${place.years.at(-1).year}`));
      actions.push(() => choose(place));
    }
    for (const { city, called } of cities.slice(0, MOST - own.length)) {
      rows.push(row(`suggestion-${rows.length}`, city.title, [called, city.region].filter(Boolean).join(" · ")));
      actions.push(() => take(city));
    }
    const last = cities.some(({ city }) => city.doubtful && city.key === folded) ? "unshift" : "push"; // “Goa”: rather the state than a small town far away
    rows[last](row("suggestion-any", `Search for “${typed.length > 40 ? `${typed.slice(0, 40)}…` : typed}”`, "Lakes, airports, villages: all of OpenStreetMap"));
    actions[last](ask);
    list.replaceChildren(...rows);
    list.hidden = false;
    list.scrollTop = 0;
    field.setAttribute("aria-expanded", "true");
    mark(-1);
    fit();
  };

  const pick = (index) => {
    const act = actions[index];
    close();
    act();
  };
  field.addEventListener("input", update);
  field.addEventListener("blur", close);
  field.addEventListener("keydown", (event) => {
    if (event.isComposing) return; // Enter ends a word of another script then, not the search
    const last = list.children.length - 1;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (list.hidden) return void update();
      const down = event.key === "ArrowDown";
      mark(down ? (active === last ? -1 : active + 1) : active === -1 ? last : active - 1);
    } else if (event.key === "Enter" && !list.hidden && active >= 0) {
      event.preventDefault();
      pick(active);
    } else if (event.key === "Escape" && !list.hidden) {
      event.preventDefault();
      close();
    }
  });
  list.addEventListener("pointerdown", (event) => event.preventDefault()); // or the field would lose the focus, and the list close
  list.addEventListener("mousedown", (event) => event.preventDefault());
  list.addEventListener("click", (event) => {
    const item = event.target.closest("li");
    if (item) pick([...list.children].indexOf(item));
  });
  (window.visualViewport || window).addEventListener("resize", () => { if (!list.hidden) fit(); });
  field.form.addEventListener("submit", close);
  return close;
}
