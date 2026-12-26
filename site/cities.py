"""Make the list of cities that the website's search suggests from: `python3 site/cities.py <folder>`.

The folder keeps what this downloads, about 220 MB: the cities and their names from GeoNames, and from Wikidata each
city's number there and, for India, its name in the country's languages. Run again, it downloads only what isn't there.

What it writes is in search/cities/: 128 small files, of which a browser gets only those that it needs. A city is in every
file that one of its names leads to: fold() the name, take its first two letters, and part_of() says which file that is.
search/cities.js finds it there with the same two functions. A line has, with tabs between them: name, region, latitude,
longitude, thousands of people, number in Wikidata, other names that lead to this file. The biggest city comes first.
A ~ after the people says that the name is also a state's or a country's, somewhere else: Goa is a town in the Philippines.
"""

import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).parent / "search" / "cities"
GEONAMES = "https://download.geonames.org/export/dump/"
WIKIDATA = "https://query.wikidata.org/sparql"
ARTICLES = "https://www.wikidata.org/w/api.php"
AGENT = {"User-Agent": "city-names/1.0"}
CREDIT = "# Cities and their names: GeoNames, https://www.geonames.org, CC BY 4.0, shortened and sorted anew by site/cities.py; names and numbers from Wikidata, CC0"

PARTS = 128
SMALLEST = {"IN": 5000}  # people
ELSEWHERE = 15000
QUARTER = 50000  # a part of a city (PPLX) is listed from this many
NO_ARTICLE = 50000  # and at most this many without a Wikipedia article: GeoNames gives some villages the people of their district
WORDS_FROM = 100000  # “Mumbai” also finds Navi Mumbai: later words count for cities of this many
GONE = {"PPLQ", "PPLH", "PPLW", "PPLCH"}  # places nobody lives in any more
INDIAN = ["hi", "pa", "bn", "mr", "te", "ta", "gu", "kn", "ml", "or", "as", "ur"]
WRITTEN_WITH_MACRONS = {"LV", "LT", "NZ"}  # elsewhere they only show how a name is said: Patiāla
NO_NAME = {"link", "post", "iata", "icao", "faac", "tcid", "unlc", "abbr", "wkdt", "piny", "phon"}
CONTINENTS = {"AF": "Africa", "AS": "Asia", "EU": "Europe", "NA": "North America", "OC": "Oceania", "SA": "South America"}
COMMON = {"city", "del", "des", "las", "los", "der", "den", "dos", "das", "and", "the", "sur", "upon", "new", "old", "town"}
LETTERS = str.maketrans({"ø": "o", "ł": "l", "đ": "d", "ı": "i", "ß": "ss", "æ": "ae", "œ": "oe", "’": "", "‘": "", "ʻ": "", "ʼ": "", "'": "", "`": "", "\u200b": "", "\u200c": "", "\u200d": "", "\ufeff": ""})


def fold(name: str) -> str:
    """How a name is compared: without capitals, accents and punctuation. The same as fold() in search/cities.js."""
    plain = re.sub("[\u0300-\u036f]", "", unicodedata.normalize("NFD", name.lower())).translate(LETTERS)
    return re.sub(r"[\s.,;:/()\"&+_\u2010-\u2015-]+", " ", plain).strip()


def part_of(folded: str) -> int:
    """The file for names that begin with these two letters. The same as partOf() in search/cities.js."""
    first, second = (ord(letter) for letter in folded[:2])
    return (first * 5 + second * 8) % PARTS


def download(folder: Path) -> None:
    for name in ("cities5000.zip", "alternateNamesV2.zip", "admin1CodesASCII.txt", "admin2Codes.txt", "countryInfo.txt"):
        if not (folder / name).exists():
            print("downloading", name)
            urllib.request.urlretrieve(GEONAMES + name, folder / f"{name}.part")
            (folder / f"{name}.part").rename(folder / name)


def lines(path: Path, inside: str = ""):
    if inside:
        with zipfile.ZipFile(path).open(inside) as file:
            for line in file:
                yield line.decode("utf-8").rstrip("\r\n").split("\t")
    else:
        for line in path.read_text("utf-8").split("\n"):
            if line and not line.startswith("#"):
                yield line.split("\t")


def asked(request: urllib.request.Request) -> dict:
    """Wikidata's answer. It is a free service that everybody shares: never in a hurry, and it says when to come back."""
    for go in range(1, 7):
        try:
            with urllib.request.urlopen(request, timeout=70) as answer:
                time.sleep(8)
                return json.load(answer)
        except urllib.error.HTTPError as error:
            if error.code != 429 or go == 6:
                raise
            pause = max(60 * go, int(error.headers.get("Retry-After") or 0)) + 5
            print("Wikidata asks to wait,", pause, "seconds", flush=True)
            time.sleep(pause)


def ask_wikidata(folder: Path, cities: list[list[str]]) -> dict:
    """The items with a city's GeoNames number, asked for a few hundred at a time and never two questions at once."""
    kept = folder / "wikidata.json"
    known = json.loads(kept.read_text("utf-8")) if kept.exists() else {}
    for indian, size in ((True, 300), (False, 700)):
        todo = [city[0] for city in cities if (city[8] == "IN") == indian and city[0] not in known]
        labels = "OPTIONAL { ?item rdfs:label ?l. FILTER(LANG(?l) IN (%s)) }" % ",".join(f'"{code}"' for code in ["en", *INDIAN])
        for start in range(0, len(todo), size):
            some = todo[start:start + size]
            print("asking Wikidata,", len(todo) - start, "cities left")
            numbers = " ".join(f'"{number}"' for number in some)
            query = (
                f"SELECT ?g ?item ?a {'?l' if indian else ''} WHERE {{ VALUES ?g {{ {numbers} }} ?item wdt:P1566 ?g. "
                f"OPTIONAL {{ ?a schema:about ?item; schema:isPartOf <https://en.wikipedia.org/>. }} {labels if indian else ''} }}"
            )
            request = urllib.request.Request(
                WIKIDATA, urllib.parse.urlencode({"query": query}).encode(), {"Accept": "application/sparql-results+json", **AGENT}
            )
            rows = asked(request)["results"]["bindings"]
            known.update((number, {}) for number in some)
            for row in rows:
                item = known[row["g"]["value"]].setdefault(row["item"]["value"].rsplit("/", 1)[1], {"wiki": "a" in row, "names": {}})
                if "l" in row:
                    item["names"][row["l"]["xml:lang"]] = row["l"]["value"]
            kept.write_text(json.dumps(known, ensure_ascii=False), "utf-8")
    return known


def ask_articles(folder: Path, titles: dict[str, str]) -> dict[str, str]:
    """The numbers of the articles that GeoNames names for cities (number: title), 50 to a question."""
    kept = folder / "articles.json"
    known = json.loads(kept.read_text("utf-8")) if kept.exists() else {}
    todo = sorted(set(titles.values()) - known.keys())
    for start in range(0, len(todo), 50):
        some = todo[start:start + 50]
        print("asking for articles,", len(todo) - start, "left", flush=True)
        question = {"action": "wbgetentities", "sites": "enwiki", "titles": "|".join(some), "props": "sitelinks", "sitefilter": "enwiki", "format": "json"}
        found = asked(urllib.request.Request(f"{ARTICLES}?{urllib.parse.urlencode(question)}", headers=AGENT)).get("entities", {})
        known.update((title, "") for title in some)
        known.update((item["sitelinks"]["enwiki"]["title"], number) for number, item in found.items() if "enwiki" in item.get("sitelinks", {}))
        kept.write_text(json.dumps(known, ensure_ascii=False), "utf-8")
    return {number: known[title] for number, title in titles.items() if known.get(title)}


def how_it_is_said(name: str) -> bool:
    return bool(re.search("[\u0304\u0323]", unicodedata.normalize("NFD", name)))


def shown_name(city: list[str], english: list[tuple[str, str]]) -> str:
    """The name as an English map has it. GeoNames' own is often the local one, or shows how it is said."""
    today = [(name, marks) for name, marks in english if "H" not in marks and "C" not in marks]
    best = [name for name, _ in today if name in city[1:3]] or [name for name, marks in today if "P" in marks]  # without either: not every other name is a good one
    for name in [*best, city[1]]:
        if city[8] in WRITTEN_WITH_MACRONS or not how_it_is_said(name):
            return name
    return city[2]


def number_of(items: dict, given: str, name: str) -> str:
    """Which item is the city: GeoNames' own choice, or one with an article, rather of the same name, rather an old one."""
    if not items or given in items and (items[given]["wiki"] or not any(item["wiki"] for item in items.values())):
        return given
    return min(items, key=lambda q: (not items[q]["wiki"], bool(items[q]["names"]) and fold(items[q]["names"].get("en", "")) != fold(name), int(q[1:])))


def main(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    download(folder)
    cities = [c for c in lines(folder / "cities5000.zip", "cities5000.txt") if c[7] not in GONE and int(c[14]) >= (QUARTER if c[7] == "PPLX" else SMALLEST.get(c[8], ELSEWHERE))]
    wanted = {city[0] for city in cities}
    countries = {row[0]: (row[4], CONTINENTS.get(row[8], ""), [code.split("-")[0] for code in row[15].split(",")]) for row in lines(folder / "countryInfo.txt")}
    region = {}
    for name in ("admin1CodesASCII.txt", "admin2Codes.txt"):
        for code, called, plain, _ in lines(folder / name):
            region[code] = re.sub("^District | District$", "", called if code[:2] in WRITTEN_WITH_MACRONS or not how_it_is_said(called) else plain)
    areas = defaultdict(set)  # what else a name could mean
    for code, called in region.items():
        if code.count(".") == 1:
            areas[fold(called)].add(code)
    for code, (called, _, _) in countries.items():
        areas[fold(called)].add(code)
    names, numbers, titles = defaultdict(list), {}, {}
    for row in lines(folder / "alternateNamesV2.zip", "alternateNamesV2.txt"):
        if row[1] in wanted:
            if row[2] == "wkdt":
                numbers[row[1]] = row[3]
            elif row[2] == "link" and "//en.wikipedia.org/wiki/" in row[3]:
                titles[row[1]] = urllib.parse.unquote(row[3].partition("/wiki/")[2]).replace("_", " ")
            elif row[2] not in NO_NAME:
                names[row[1]].append((row[2], row[3], "".join(mark for mark, on in zip("PSCH", row[4:8]) if on == "1")))
    items = ask_wikidata(folder, cities)
    # A few big ones have an item without an article there, next to the one of the country or the province: Singapore.
    without = {city[0] for city in cities if int(city[14]) >= WORDS_FROM and not any(item["wiki"] for item in items[city[0]].values())}
    articles = ask_articles(folder, {number: title for number, title in titles.items() if number in without})

    made = []
    for city in cities:
        number, country = city[0], city[8]
        title = shown_name(city, [(name, marks) for language, name, marks in names[number] if language == "en"])
        wiki = articles.get(number) or number_of(items[number], numbers.get(number, ""), title)
        spoken = {"en", "", *countries[country][2]}
        others = [name for language, name, _ in names[number] if language in spoken]
        has_article = number in articles or items[number].get(wiki, {}).get("wiki")
        label = items[number].get(wiki, {}).get("names", {}).get("en", "").partition(",")[0].strip()
        if label and has_article and title == city[2] != city[1]:  # GeoNames has no English name: Chānda is Chandrapur
            title = label
        people = int(city[14]) if has_article else min(int(city[14]), NO_ARTICLE)
        others += [city[1], city[2], *(name.partition(",")[0].strip() for name in items[number].get(wiki, {}).get("names", {}).values())]
        own = {country, f"{country}.{city[10]}"}
        made.append({
            "title": title, "in": [region.get(f"{country}.{city[10]}", ""), countries[country][0]], "smaller": region.get(f"{country}.{city[10]}.{city[11]}", ""),
            "larger": countries[country][1],
            "lat": round(float(city[4]), 3), "lon": round(float(city[5]), 3), "people": people, "wiki": wiki, "others": others,
            "doubtful": bool(areas[fold(title)] - own) and not areas[fold(title)] & own,
        })
    made.sort(key=lambda city: (-city["people"], city["title"], city["lat"], city["lon"]))

    twins = Counter((fold(city["title"]), *city["in"]) for city in made)
    parts = defaultdict(list)
    for city in made:
        key, places = fold(city["title"]), city["in"]
        if twins[key, *places] > 1:
            places = [city["smaller"], *places]  # its district tells it from the other one
        text = ", ".join(dict.fromkeys(place for place in places if place and fold(place) != key)) or city["larger"]  # Singapore
        leads = defaultdict(dict)
        if len(key) > 1:
            leads[part_of(key)] = {}
        for other in dict.fromkeys(city["others"]):
            folded = fold(other)
            if folded in areas:  # “Goa” is the state, though GeoNames has it as another name of its harbour as well
                continue
            if len(folded) > 1 and not folded.startswith(key) and "\t" not in other and "|" not in other and len(other) < 60:
                leads[part_of(folded)].setdefault(folded, other)
        if city["people"] >= WORDS_FROM:
            for word in key.split()[1:]:
                if len(word) > 2 and word not in COMMON:
                    leads[part_of(word)]
        people = f"{city['people'] / 1000:.{0 if city['people'] >= 10000 else 1}f}{'~' if city['doubtful'] else ''}"
        for part, others in leads.items():
            parts[part].append("\t".join([
                city["title"], text, f"{city['lat']:g}", f"{city['lon']:g}", people, city["wiki"], "|".join(others.values()),
            ]).rstrip("\t"))

    HERE.mkdir(parents=True, exist_ok=True)
    for part in range(PARTS):
        (HERE / f"{part}.txt").write_text("\n".join([CREDIT, *parts[part]]) + "\n", "utf-8")
    print(len(made), "cities")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
