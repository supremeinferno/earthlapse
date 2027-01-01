# earthlapse

[![tests](https://github.com/supremeinferno/earthlapse/actions/workflows/tests.yml/badge.svg)](https://github.com/supremeinferno/earthlapse/actions/workflows/tests.yml)
[![earthlapse on Glama: MCP server score](https://glama.ai/mcp/servers/supremeinferno/earthlapse/badges/score.svg)](https://glama.ai/mcp/servers/supremeinferno/earthlapse)

**When was it built? When did it vanish? Name a place, and compare a clear satellite picture from every year since 2017.**

**[Try it in your browser](https://supremeinferno.github.io/earthlapse/)** · [Install](#install) · [Examples](#more-examples) · [For AI agents](#use-it-from-an-ai-agent) · [On your GitHub profile](#on-your-github-profile) · [How it works](#how-it-works)

<table>
<tr>
<th width="33%">When did most of this island vanish?</th>
<th width="33%">When did work start on this AI data center?</th>
<th width="33%">When did this river become a lake?</th>
</tr>
<tr>
<td><a href="https://supremeinferno.github.io/earthlapse/hunga-tonga/"><img src="https://github.com/supremeinferno/earthlapse/raw/main/docs/when-hunga-tonga.webp" alt="Hunga Tonga-Hunga Ha'apai: a whole island in July to September 2021, two small pieces a year later" width="100%"></a></td>
<td><a href="https://supremeinferno.github.io/earthlapse/stargate-abilene/"><img src="https://github.com/supremeinferno/earthlapse/raw/main/docs/when-stargate-abilene.webp" alt="Abilene, Texas: open land in August to October 2023, a building site with the first halls a year later" width="100%"></a></td>
<td><a href="https://supremeinferno.github.io/earthlapse/gerd/"><img src="https://github.com/supremeinferno/earthlapse/raw/main/docs/when-gerd.webp" alt="The Blue Nile in Ethiopia: a river in January to March 2020, a lake a year later" width="100%"></a></td>
</tr>
<tr>
<td><b>Between Jul–Sep 2021 and Jul–Sep 2022.</b> The volcano exploded on <a href="https://science.nasa.gov/earth/earth-observatory/dramatic-changes-at-hunga-tonga-hunga-haapai-149367/">15 January 2022</a>.</td>
<td><b>Between Aug–Oct 2023 and Aug–Oct 2024.</b> Crusoe began building in <a href="https://www.crusoe.ai/resources/newsroom/crusoe-expands-ai-data-center-campus-in-abilene-to-1-2-gigawatts">June 2024</a>.</td>
<td><b>Between Jan–Mar 2020 and Jan–Mar 2021.</b> The reservoir of a new dam began to fill in <a href="https://eros.usgs.gov/earthshots/grand-ethiopian-renaissance-dam-ethiopia">summer 2020</a>.</td>
</tr>
</table>

Look through the years, and you can find the two pictures a change happened between, though not the exact day. Claude did that for [ten solar farms picked at random](https://github.com/supremeinferno/earthlapse/blob/main/docs/when-was-it-built.md), each 0.5 to 3 km across, and was right nine times.

[![A real Claude Code session, replayed. Asked when a solar farm in Rajasthan was built, Claude gets a picture of every year from earthlapse and answers: between late November 2021 and autumn 2022](https://github.com/supremeinferno/earthlapse/raw/main/docs/agent-replay.webp)](#use-it-from-an-ai-agent)

One of those farms, asked about again in Claude Code. This is a real session, with the waits and the answer shortened. [Add earthlapse to your agent](#use-it-from-an-ai-agent) and ask about any place.

earthlapse is free and open source, with no account and no API key. The pictures come from Europe's Sentinel-2 satellites.

| Where | What you do |
|---|---|
| **On the website** | [Type a place](https://supremeinferno.github.io/earthlapse/) or pick one on the globe. See it [year by year, on any day, or under the clouds of the last 24 hours](#three-views-of-a-place). Zoom in, compare before and after, share the link or save a video. Nothing to install. |
| **On the command line** | `uvx earthlapse timelapse "Lake Mead"` writes a GIF, WebP or MP4. |
| **In an AI agent** | Ask Claude Code, Codex, Cursor or VS Code "When was the solar farm at 27.6006, 72.2570 built? Use a 2 km box." Over [MCP](#use-it-from-an-ai-agent) it looks at every year before it answers. |
| **On your GitHub profile** | [An action](#on-your-github-profile) puts the timelapse of your city on it. |

[![Navi Mumbai International Airport, 2017 to 2026: mangroves and hills become a runway and terminal](https://github.com/supremeinferno/earthlapse/raw/main/docs/navi-mumbai-airport.webp)](https://supremeinferno.github.io/earthlapse/navi-mumbai-airport/)

Hills and mangroves become Navi Mumbai's airport. With [uv](https://docs.astral.sh/uv/getting-started/installation/) installed, one command makes this:

```sh
uvx earthlapse timelapse "Navi Mumbai International Airport" --months 1-4
```

[![The website: a search box, beside a globe with places marked on it](https://github.com/supremeinferno/earthlapse/raw/main/docs/globe.webp)](https://supremeinferno.github.io/earthlapse/)

## Up close

[![From the satellite's picture of La Palma down to photos from a plane: a village in 2021, and lava in its place in 2024](https://github.com/supremeinferno/earthlapse/raw/main/docs/up-close.webp)](https://supremeinferno.github.io/earthlapse/la-palma/#close)

A village on La Palma in 2021, and the lava that covers it in 2024. The satellite's pixels are 10 m wide. Photos taken from a plane show cars, and some countries give theirs away.

- **Any place in the United States or the Netherlands.** [Search for it](https://supremeinferno.github.io/earthlapse/), drag the frame to a building, a street or a harbour, and press it. You get about 1 km from every year there are photos of: every two or three years since about 2010 in the United States, and every year since 2016 in the Netherlands. Alaska and Hawaii have none.
- **Four places that are ready.** Press **Up close** at [La Palma](https://supremeinferno.github.io/earthlapse/la-palma/), [Stargate](https://supremeinferno.github.io/earthlapse/stargate-abilene/), [the Nile dam](https://supremeinferno.github.io/earthlapse/gerd/) or [Egypt's new capital](https://supremeinferno.github.io/earthlapse/egypt-new-capital/). The first two are photos from a plane, the others the satellite's finest.

Everywhere else, and in everything you make with the program, a pixel is 10 m at best.

## In plain words

- **What you get.** Name a place. earthlapse finds the passes of the European Sentinel-2 satellites over it, picks the clear views, removes the clouds and writes a timelapse: GIF, WebP or MP4, one frame per year, each frame labelled and credited.
- **What shows.** Pixels are 10 m: airports, roads, factories, floods, coastlines, mines and forests show clearly; houses and cars don't. It is not a high-resolution camera.
- **Water and vegetation.** Add [`--water`](#water) for open water or [`--green`](#green-vegetation) for green vegetation inside the box each year, in km². You can use both together. The MCP tool accepts water too. In 0.1.8 and later it also accepts green vegetation, alone or with water. The website can measure water after a search. The local `earthlapse web` page and the GitHub action have neither option.

<details>
<summary>How it treats clouds, colours and deserts</summary>

- **Clouds.** Each pass comes with a map of which pixels are cloud or cloud shadow. earthlapse drops those pixels and takes the median of the clear views from several passes, so a wisp the map missed in one pass drops out as well.
- **Same colours every year.** Haze changes from year to year, so it is removed frame by frame by treating each frame's darkest pixels (water, shadows) as black. When a year's darkest pixels sit above the usual level (the median over the years), only as much of that extra is removed as looks like haze, which lifts blue at least as much as green, and green at least as much as red. The rest is the colour of the ground, such as red soil before a reservoir filled, and stays. The brightness scale is shared across all frames, so colour changes on screen come from the ground, not from the settings. The exception: if the darkest surface turns lighter but stays grey, like a lake drying to grey mud, part of that change can be muted.
- **Deserts too.** The ready-made satellite picture stops at 25% of light reflected. Desert sand reflects more than that in red and green, so in that picture it turns a flat yellow. Where more than a tenth of a typical year's picture is cut off like this, earthlapse makes every year from the satellite's red, green and blue bands instead, and sand looks like sand.

</details>

## More examples

Click a picture to go through its years on the website, and to read what happened in each one, with a link to the source.

| | |
|---|---|
| [![Hunga Tonga-Hunga Ha'apai, 2017 to 2026: a volcanic island that mostly vanished in 2022](https://github.com/supremeinferno/earthlapse/raw/main/docs/hunga-tonga.webp)](https://supremeinferno.github.io/earthlapse/hunga-tonga/) | [![Grand Ethiopian Renaissance Dam, 2019 to 2026: a reservoir fills a river valley](https://github.com/supremeinferno/earthlapse/raw/main/docs/gerd.webp)](https://supremeinferno.github.io/earthlapse/gerd/) |
| **An island that vanished.** Hunga Tonga-Hunga Ha'apai, until the eruption of January 2022 left two fragments. | **A river becomes a lake.** The Blue Nile fills the reservoir behind the Grand Ethiopian Renaissance Dam, Africa's largest hydroelectric dam. |
| [![La Palma, 2020 to 2026: lava from the 2021 eruption](https://github.com/supremeinferno/earthlapse/raw/main/docs/la-palma.webp)](https://supremeinferno.github.io/earthlapse/la-palma/) | [![Tesla Gigafactory Berlin-Brandenburg, 2018 to 2026](https://github.com/supremeinferno/earthlapse/raw/main/docs/giga-berlin.webp)](https://supremeinferno.github.io/earthlapse/giga-berlin/) |
| **A new lava field.** The 2021 eruption's lava across the west side of La Palma, in the Canary Islands. | **A factory in a forest.** Tesla's Gigafactory near Berlin, built in pine forest from 2020. |

<details>
<summary>The commands for these</summary>

```sh
earthlapse timelapse "Hunga Tonga-Hunga Ha'apai" --center -20.545,-175.393 --size 6km --months 7-9
earthlapse timelapse "Grand Ethiopian Renaissance Dam" --center 11.190,35.150 --size 30km --months 1-3 --from 2019
earthlapse timelapse "La Palma, Canary Islands" --center 28.610,-17.900 --size 9km --from 2020 --months 6-8
earthlapse timelapse "Gigafactory Berlin-Brandenburg" --from 2018
```

</details>

Prefer a notebook? [Open the example in Google Colab](https://colab.research.google.com/github/supremeinferno/earthlapse/blob/main/examples/earthlapse.ipynb): it makes a timelapse and a chart of a lake's water, with nothing to install on your computer.

## Three views of a place

On the [website](https://supremeinferno.github.io/earthlapse/), a place has three buttons:

- **Every year**: one picture without clouds for each year since 2017, as everywhere in earthlapse.
- **Any day**: pick a date, and see the nearest clear days before and after it, such as before and after a flood, a fire or a storm. Without a date it shows the newest clear pictures, often only a few days old. Each is a single pass of Sentinel-2, with its day and time, and 10 m to a pixel for a place up to 10 km across.
- **Last 24 hours**: the clouds over the region, some 1,600 km across, from the weather satellites Meteosat, GOES and Himawari. There is a picture for every hour or half hour. They are shown an hour after they were taken, or later, because EUMETSAT gives them away free from that age on. A pixel is one to three kilometres wide: you see a cyclone or a front, and a town is a dot.

Each view has its own link and its own video. Zoom with the wheel, two fingers, or **+** and **-**. In a wide area, **See this part sharper** makes a new timelapse of the part on your screen, with all the detail the satellite has.

The days and the clouds are on the website only so far. The command line, the MCP tool, `earthlapse web` and the GitHub action make pictures of years.

## Install

You need Python 3.11 or newer.

```sh
uv tool install earthlapse        # or: pipx install earthlapse
earthlapse timelapse "Lake Mead" --out lake-mead.mp4
```

To try it without installing anything: `uvx earthlapse timelapse "Lake Mead"`.

## In your browser

```sh
earthlapse web        # or, without installing: uvx earthlapse@latest web
```

This opens a page on your own computer where you type a place, watch the download, step through the years, drag a line between any two of them, and download the MP4, GIF or WebP.

By default, only this computer can reach the page. To serve it on a trusted
home network, use the server's IPv4 address and the name you type in your browser.
For example, if `nas.local` points to `192.168.1.20`, run

```sh
earthlapse web --host 192.168.1.20 --allowed-host nas.local --port 8765 --no-browser
```

Open `http://nas.local:8765/`. Use the IP address as `--allowed-host` instead
if you browse by IP. **There is no login.** Anyone who can reach the server
can start downloads and see the timelapses. Keep it off the public internet.

![The page of earthlapse web: a search box, and Navi Mumbai's airport in 2026 above a slider for the years](https://github.com/supremeinferno/earthlapse/raw/main/docs/web.webp)

The page runs on your computer, and your timelapses stay there, in `~/earthlapse`. Only the place name goes to OpenStreetMap, and the area to the satellite catalogue. If you know the point, type it as `18.99, 73.07` and nothing is looked up by name. **Use my location** does the same with the spot you are at, rounded to about 100 m, once your browser has asked you. `--port` picks the port, and `--no-browser` only prints the address. Ctrl+C in the terminal stops it.

### Run the page in Docker

From a checkout of this repository, build the image and open
`http://localhost:8765/` after the server starts.

```sh
docker build -t earthlapse .
docker run --rm -p 127.0.0.1:8765:8765 -v earthlapse:/data earthlapse
```

The named volume keeps downloaded data in `/data/cache` and finished
timelapses in `/data/timelapses` when you replace the container. The page
lists only jobs from the current session.

For a NAS, replace the address and name below with the server's LAN address
and the name you use in your browser. Keep port 8765 on both sides.
**There is no login.** Anyone who can reach the server can start downloads
and see timelapses. Use a trusted network only.

```sh
docker run --rm -p 192.168.1.20:8765:8765 -v earthlapse:/data earthlapse --allowed-host nas.local
```

## On your GitHub profile

A GitHub Action makes the timelapse of your city and puts it at the end of your profile's README. The [website](https://supremeinferno.github.io/earthlapse/) can fill in the file it needs: search for your city there, press **GitHub profile** beside the timelapse and type your username. GitHub opens with the file ready, and you press **Commit changes**.

To do it by hand, add this file as `.github/workflows/earthlapse.yml` to the repository named after your username, with your own place in its last line:

```yaml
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
          place: Patiala
```

Committing it starts the first run, which takes about a minute. Then move the picture's line wherever you like in the README: later runs leave it there. To add the newest year once it is over, press **Run workflow** on the Actions tab.

| Input | What it does |
|---|---|
| `place` | The place, looked up in OpenStreetMap. With a `center` it is only the title. |
| `center`, `size`, `months`, `from` | The same as [on the command line](#usage), for example `center: 30.33,76.40` and `size: 12km`. |
| `file` | Where to save the timelapse in the repository, a `.webp` or `.gif`. Default: `earthlapse.webp`. |
| `width` | Its width in pixels. Default: 480. |
| `commit` | `false` leaves the timelapse and the README uncommitted, for a step of your own. |

## Usage

```sh
earthlapse timelapse "Gigafactory Texas"                          # a place name, looked up in OpenStreetMap
earthlapse timelapse --center 18.99,73.07 --size 8km              # a point and a box size
earthlapse timelapse --bbox 73.02,18.95,73.12,19.03 --months 1-4  # an exact box, January to April
earthlapse timelapse "Lake Mead" --geotiff-dir years              # one map per year for QGIS
```

| Option | What it does |
|---|---|
| `--center`, `--bbox` | The area as a point, `LAT,LON` (with `--size`), or as an exact box in degrees, `W,S,E,N`. A name given as well isn't looked up: it only becomes the title. |
| `--from`, `--to` | Years to show. Default: 2017 to the last year whose months are over. |
| `--months` | Months of each year to use, like `1-3` or `jan-mar`. Default: the three clearest months in a row, judged from last year's passes over the middle of the area. Far from the equator it avoids winter snow and long shadows. |
| `--size` | Side of the square area, like `8km`. Default: fits the place's outline, between 4 and 25 km, or 6 km around `--center`. At most 192 km. |
| `--out` | `.gif` (default, kept under 3 MB), `.webp` (full size, small) or `.mp4` (crossfades, for social media). |
| `--width` | Width of the animation in pixels. Default: 720. |
| `--max-mb` | Biggest size allowed for a GIF, in MB (1,000,000 bytes). Default: 3. GIF only (errors with .webp or .mp4). |
| `--seconds` | Seconds per year, for example `--seconds 1.5`. Defaults to 0.8 for GIF and WebP, 0.9 for MP4. The last year stays longer. |
| `--frames-dir` | Also save every year as a full-size PNG. |
| `--geotiff-dir` | Also save each year as a full-size GeoTIFF without labels or bars. A mask shows which pixels no pass covered. The credit is in the file's tags. |
| `--sheet` | Also save every year side by side in one picture (`.jpg` or `.png`). |
| `--no-watermark` | Leave out the small "earthlapse" at the right of the bar above each picture. The data credit stays. |
| `--water` | Also measure the open water in the area each year, in km². Downloads two more bands per pass, about a third more for an 8 km area. See [Water](#water). |
| `--green` | Estimate green vegetation in the box each year, in km². Reads the red and near-infrared bands. See [Green vegetation](#green-vegetation). |
| `--max-passes` | Most passes blended per year (default 6). A big area can get a few more, for parts that no chosen pass covers at all, such as a strip only a neighbouring tile reaches. |
| `--quiet` | Print only the path of the finished file, for use in scripts. |
| `--no-cache` | Download everything again and keep no copy. |

The first run downloads about 15 MB per year shown, only the parts of each file under your area, so a ten-year timelapse takes two or three minutes on a home connection. A desert needs about three times as much, because its colour bands are read as well. Everything is cached in `~/.cache/earthlapse`, or in the folder named by `$EARTHLAPSE_CACHE`, so trying another format or width takes seconds. You can delete that folder at any time.

Run `earthlapse cache` to see the folder and how much space the downloads use. `earthlapse cache --clear` removes only files that earthlapse put there and reports the space freed.

## Water

On the website, search for a place and choose **Measure the water** below the timelapse. Only then does the browser ask for extra pictures from the same passes. The bars and figures show open water each year. **Unseen** is the part of the box with no clear view. If pictures are missing, try the button to get them before comparing years.

Recent keeps finished measurements with the timelapse. For a saved place without figures, or one of the ready places, make a fresh search to measure it. The command under the timelapse includes `--water` once you ask for water. The program and website use different catalogues and pixel grids, so the figures can differ.

```sh
earthlapse timelapse "Lake Mead" --months 6-8 --water --out lake-mead.webp
```

After the frames, earthlapse prints the open water it found inside the box each year:

```
Open water inside the 25.7 × 25.6 km box (the box, not the whole place), on 40 m pixels:
  2017  134 km²
  2018  135 km²
  2019  138 km²
  2020  139 km²
  2021  131 km²
  2022  121 km²
  2023  128 km²
  2024  128 km²
  2025  125 km²
  2026  119 km²
  2017 to 2026: down about 10 km²
  Least in 2026 (119 km²), most in 2020 (139 km²)
```

Lake Mead fell to a record low in July 2022, then [broke that record in August 2026](https://www.pbs.org/newshour/nation/lake-mead-hits-historic-low-water-level-as-colorado-river-struggles). Those are the two years with the least water here.

- **How.** A pixel counts as water in a pass when it reflects more green light than near-infrared (the normalized difference water index is above 0). Each pixel then counts by the share of its clear views that showed water, using the same passes as the picture. The test compares the two bands at exactly zero: newer files add the same 1000 to every value in both bands, and a comparison at zero is the only one that offset doesn't move.
- **The box, not the place.** Lake Mead is about 67 km across, and a named place's box stops at 25 km, so these figures cover the middle of the lake. `--size 70km` takes in the whole lake, on 80 m pixels, which is fine for water. If more than 5% of the box was never seen clearly, the report says so next to the year, and that year's figure may be low.
- **Rough.** Each year is a few snapshots, usually three to six. Tides, floods, dry spells and the dates of the passes all move the figure: on a tidal creek near Mumbai, it moved by about a fifth from one year to the next. So the change from the first year to the last is given to one figure, with no percentage. Trust big, lasting changes.

## Green vegetation

```sh
earthlapse timelapse --center 30.75,30.94 --size 3 --from 2024 --to 2025 --months 7 --green --out delta.webp
```

This compares July with July in the Nile Delta. Each picture pixel counts by the share of its clear views that look green. If it looks green in two of three, two-thirds of its area counts. Clouds, shadows and missing data give no vote. Snow and ice count as non-green.

The test is NDVI (near-infrared minus red, divided by their sum) of at least 0.30 and near-infrared reflectance of at least 3%. Deep water can give a high ratio from a tiny difference between two very dark readings. The second check keeps it out. These cutoffs can miss sparse plants. Crops, lawns and trees all count. Rain, harvest dates and which days are clear can move the figure even in the same month, so a drop alone is no evidence of deforestation.

Some files add 1000 to both bands. Each tile's red band is checked against its own ready-made picture before tiles are joined. Where the picture cannot settle the offset, only pixels that give the same answer either way count. Gaps can make the estimate low.

## Use it from an AI agent

<!-- mcp-name: io.github.supremeinferno/earthlapse -->

`earthlapse mcp` runs earthlapse as an [MCP](https://modelcontextprotocol.io) server, so an AI agent can make timelapses for you. Ask "how was Navi Mumbai's new airport built?" and the agent gets back every year side by side in one picture, which it can look at and describe, along with the saved animation, the place OpenStreetMap matched, and how clear each year was. For questions about lakes, rivers or coasts it can ask for the water figures too (`water: true`); for green cover, use `green: true` (0.1.8 and later). They can be combined.

In VS Code you see the years too, right in the chat (0.1.8 and later). There is a progress bar while they download, then a slider, a before and after, and a full screen. This uses [MCP Apps](https://modelcontextprotocol.io/extensions/apps/overview), which other apps support as well, but so far it has only been tried in VS Code. Where an app can't show it, as in Claude Code, nothing changes.

After installing (above), add it to your agent. Claude Code:

```sh
claude mcp add earthlapse -- earthlapse mcp
```

Codex, in `~/.codex/config.toml`:

```toml
[mcp_servers.earthlapse]
command = "earthlapse"
args = ["mcp"]
```

VS Code, Cursor, Claude Desktop and other apps. In VS Code this goes into a file called `.mcp.json` at the top of your project, in the others into their MCP settings:

```json
{ "mcpServers": { "earthlapse": { "command": "earthlapse", "args": ["mcp"] } } }
```

If an app can't find the command, use the full path that `which earthlapse` prints. earthlapse is also in the [official MCP registry](https://registry.modelcontextprotocol.io/), as `io.github.supremeinferno/earthlapse`.

- Animations are saved in `~/earthlapse`, or in the folder named by `$EARTHLAPSE_OUT`, not in your project, unless the agent names a full path. Outside that folder, an agent can't write over a file that earthlapse didn't make.
- A place that hasn't been fetched before takes a minute or more, and some agents stop waiting for a tool after about a minute. So earthlapse answers within 40 seconds with "still working", and the agent calls again. The download carries on in between and nothing is fetched twice. If your agent waits longer (Claude Code's `MCP_TOOL_TIMEOUT`, Codex's `tool_timeout_sec`), set `EARTHLAPSE_MCP_WAIT` to a higher number of seconds to get the result in one call.

### The agent skill

[`skills/earthlapse`](https://github.com/supremeinferno/earthlapse/blob/main/skills/earthlapse/SKILL.md) is an agent skill: it tells an agent when to reach for earthlapse and how to read what comes back. It tells the agent to check that the right place was matched, to look at every year before describing anything, to quote no figures but earthlapse's own, for open water and green vegetation (as rough, and for the box), and to pass on the credit line. It also covers using the command line when the MCP server isn't connected.

For Claude Code, download it into your skills folder:

```sh
mkdir -p ~/.claude/skills/earthlapse
curl -fsSL https://raw.githubusercontent.com/supremeinferno/earthlapse/main/skills/earthlapse/SKILL.md -o ~/.claude/skills/earthlapse/SKILL.md
```

Codex and other agents that read `SKILL.md` files keep skills in their own folder; for Codex, see [its skills docs](https://developers.openai.com/codex/skills).

## How it works

1. **Where.** The place name goes to OpenStreetMap's Nominatim, and its outline becomes a square. If the first match is a whole district or state, and a city of the same name lies in it, the city is taken: that's how `Patiala` works. `--center` or `--bbox` gives the area directly, with no lookup. The area is laid on a 10 m grid in the local UTM zone. Every frame is drawn on this same grid, so frames line up exactly.
2. **Which passes.** For each year, the [Earth Search](https://element84.com/earth-search/) catalogue of Sentinel-2 Level-2A data on AWS is asked for every pass over the area, leaving out those more than 80% cloudy over their whole tile. If Earth Search is down after three tries, earthlapse sends the area to [Microsoft's Planetary Computer](https://planetarycomputer.microsoft.com/) and uses its passes for every year. Passes are ranked by how much of the area they cover times how clear they are. The best 16 go on to the next step, plus more for any part of the area that fewer than 8 of them reach, so on a big area a strip that only a neighbouring tile covers isn't skipped.
3. **Cloud maps first.** The small 20 m scene classification map of each candidate pass is read. It labels every pixel ground, water, cloud, shadow and so on. Cloud areas are grown by about 20 m (one pixel on coarser grids), because cloud edges are soft. One satellite pass is filed once for each tile it covers, so where the area crosses a tile edge, those tiles are laid together into one pass first: counted twice, a wisp of cloud the map missed could win the median.
4. **Fewest passes that do the job.** Passes are picked until 99% of pixels have been seen clearly three times, or until 6 passes. Past that limit, a pass is still added for any part that no chosen pass covers at all, one view each. Only those pictures, the big downloads, are fetched. Only the parts of each file that cover the area are read, using HTTP range requests on cloud-optimised GeoTIFFs.
5. **Median.** For each pixel, the median of its clear views. Pixels that were never seen clearly fall back to the median of all their views, and the run reports how many there were.
6. **Bright ground.** If more than 10% of the median year's picture has red, green or blue cut off at the top, but not all three (snow and cloud are white anyway), the same passes' red, green and blue bands are read, and all years are blended again from those. Most files have 1000 added to every value and some don't; comparing the bands with the ready-made picture shows which.
7. **Frames.** Haze is removed per frame (see [In plain words](#in-plain-words)) and one brightness scale is set for all frames (one for each colour, or in a desert one for all three, so that sand doesn't turn grey). The place, year and months go in a bar above the picture, with a small "earthlapse" at its right, and a scale bar and the data credit in a bar below it, so no label covers the ground.
8. **Water, if asked.** The same passes' green and near-infrared bands are read on 20 m pixels, or the frame's own pixel size if that is coarser, and measured as described under [Water](#water).
9. **Green vegetation, if asked.** The same passes' red and near-infrared bands are read on the frame's own pixels, and measured as described under [Green vegetation](#green-vegetation).

The code is small and commented. Start with [`composite.py`](https://github.com/supremeinferno/earthlapse/blob/main/src/earthlapse/composite.py).

## Limits

- **Resolution.** 10 m pixels: see above.
- **Years.** Sentinel-2 started in mid-2015, so the first year you can ask for is 2015. Its processed colour data mostly starts in 2017: a year with no passes, or no clear view, is skipped with a note.
- **Persistent cloud.** In places that are cloudy all year, some pixels are only ever seen through cloud. The run says what share of the area, once it is 0.5% or more.
- **Thin cloud.** The cloud maps miss some thin cloud and haze. The median drops it when few of a year's views have it; when most do, it shows as a milky patch on that year's frame.
- **Large areas.** Past about 12 km, pixels become 20 m or coarser so runs stay quick.
- **Water figures.** Open water only, inside the box, from a few snapshots a year (see [Water](#water)). Water under floating plants, and very muddy water, can be missed.
- **Vegetation figures.** Everything green inside the box together: crops, lawns and trees (see [Green vegetation](#green-vegetation)). Sparse plants can be missed.
- **Nothing else is measured.** Built-up area, forest on its own and single crops are there to see, not to count.

## Data and credit

Images are Copernicus Sentinel-2 data from ESA, served free by Element 84's Earth Search on the AWS Open Data registry. If Earth Search is down, earthlapse sends your area to Microsoft's Planetary Computer and gets the images there instead. Every frame carries the credit line that the [Copernicus data licence](https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice) asks for: *Contains modified Copernicus Sentinel data [year]*. Keep it on anything you share.

Place names are looked up with Nominatim, OpenStreetMap's free search server (© OpenStreetMap contributors). Its [usage policy](https://operations.osmfoundation.org/policies/nominatim/) allows at most one search a second for everyone using earthlapse together, so earthlapse remembers each answer and asks about a name only once on each computer. If the server turns earthlapse away, give the area with `--center` or `--bbox`, which needs no search, or set `EARTHLAPSE_NOMINATIM_URL` to the search address of another Nominatim server. The website suggests cities from a list of its own, made from [GeoNames](https://www.geonames.org) (CC BY 4.0) and Wikidata, so finding a city there takes no search.

The photos from a plane that the website shows [up close](#up-close) are Spain's [PNOA](https://pnoa.ign.es/) (CC BY 4.0 scne.es), the Netherlands' [Beeldmateriaal.nl](https://www.beeldmateriaal.nl/) (CC BY 4.0, served by [PDOK](https://www.pdok.nl/)) and the United States' [NAIP](https://catalog.data.gov/dataset/national-agriculture-imagery-program-naip-imagery) (USDA, public domain), cut out and made smaller.

On the website, the pictures of a place you search for are cut out of the same Copernicus data by [Microsoft's Planetary Computer](https://planetarycomputer.microsoft.com/), and your browser makes the timelapse and the video from them. The link to the place's Wikipedia article comes from [Wikidata](https://www.wikidata.org/).

The last 24 hours on the website are from EUMETSAT's Meteosat (contains modified EUMETSAT Meteosat data, served by [EUMETView](https://view.eumetsat.int/)), NOAA's GOES and the Japan Meteorological Agency's Himawari (contains modified NOAA GOES or JMA Himawari data, both served by NASA's GIBS), with coastlines from [Natural Earth](https://www.naturalearthdata.com/). Keep the credit line under the picture on those too.

The globe on the website is NASA's Blue Marble (NASA Earth Observatory) under the clouds of 22 September 2026, drawn with [three.js](https://threejs.org) (MIT). We acknowledge the use of imagery provided by services from NASA's Global Imagery Browse Services (GIBS), part of NASA's Earth Science Data and Information System (ESDIS).

Names with accents are drawn in [Inter](https://rsms.me/inter/) (SIL Open Font License).

## Coming next

- `earthlapse compare`: two years side by side, with how much area changed.
- Landsat, for timelapses back to the 1980s.

## Contributing

Pull requests are welcome, first ones too. [CONTRIBUTING.md](https://github.com/supremeinferno/earthlapse/blob/main/CONTRIBUTING.md) shows how to set it up, and the [good first issues](https://github.com/supremeinferno/earthlapse/issues?q=is%3Aopen+label%3A%22good+first+issue%22) are small jobs that say where to start.

If you like earthlapse, a star helps other people find it.

## License

MIT for the code. The satellite data has its own terms; see above.
