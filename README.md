# earthlapse

**Watch any place on Earth change since 2017: one cloud-free satellite picture per year, from one command.**

![Navi Mumbai International Airport, 2017 to 2026: mangroves and hills become a runway and terminal](docs/navi-mumbai-airport.webp)

```sh
earthlapse timelapse "Navi Mumbai International Airport"
```

Free Sentinel-2 images. No account, no API key. Also works [from an AI agent](#use-it-from-an-ai-agent) (MCP): ask Claude Code, Codex or Cursor what changed somewhere, and it looks for itself.

## In plain words

- **What you get.** Name a place. earthlapse finds every pass of the European Sentinel-2 satellites over it, picks the clear views, removes the clouds and writes a timelapse: GIF, WebP or MP4, one frame per year, each frame labelled and credited.
- **Clouds.** Each pass comes with a map of which pixels are cloud or cloud shadow. earthlapse drops those pixels and takes the median of the clear views from several passes, so a wisp the map missed drops out as well.
- **Same colours every year.** Haze changes from year to year, so it is removed frame by frame by treating each frame's darkest pixels (water, shadows) as black. The brightness scale is shared across all frames, so colour changes on screen come from the ground, not from the settings. The exception: if the darkest surface itself changes, like a lake drying out completely, part of that change can be muted.
- **What it is not.** A high-resolution camera. Pixels are 10 m: airports, roads, factories, floods, coastlines, mines and forests show clearly; houses and cars don't.

## More examples

Tesla's Gigafactory near Berlin, built in pine forest from 2020:

![Tesla Gigafactory Berlin-Brandenburg, 2018 to 2026](docs/giga-berlin.webp)

```sh
earthlapse timelapse "Gigafactory Berlin-Brandenburg" --from 2018 --out giga-berlin.webp
```

## Install

You need Python 3.11 or newer. From a clone of this repository:

```sh
uv tool install .        # or: pipx install .
earthlapse timelapse "Lake Mead" --out lake-mead.mp4
```

## Usage

```sh
earthlapse timelapse "Gigafactory Texas"                          # a place name, looked up in OpenStreetMap
earthlapse timelapse --center 18.99,73.07 --size 8km              # a point and a box size
earthlapse timelapse --bbox 73.02,18.95,73.12,19.03 --months 1-4  # an exact box, January to April
```

| Option | What it does |
|---|---|
| `--from`, `--to` | Years to show. Default: 2017 to the last year whose months are over. |
| `--months` | Months of each year to use, like `1-3` or `jan-mar`. Default: the three clearest months, found from a year of passes. Far from the equator it avoids winter snow and long shadows. |
| `--size` | Side of the square area, like `8km`. Default: fits the place's outline, between 4 and 25 km. |
| `--out` | `.gif` (default, kept under 3 MB), `.webp` (full size, small) or `.mp4` (crossfades, for social media). |
| `--frames-dir` | Also save every year as a full-size PNG. |
| `--sheet` | Also save every year side by side in one picture (`.jpg` or `.png`). |
| `--max-passes` | Most passes blended per year (default 6). |

The first run downloads about 15 MB per year shown, only the parts of each file under your area, so a ten-year timelapse takes two or three minutes on a home connection. Everything is cached in `~/.cache/earthlapse`, so trying another format or width takes seconds.

## Use it from an AI agent

`earthlapse mcp` runs earthlapse as an [MCP](https://modelcontextprotocol.io) server, so an AI agent can make timelapses for you. Ask "how was Navi Mumbai's new airport built?" and the agent gets back every year side by side in one picture, which it can look at and describe, along with the saved animation, the place OpenStreetMap matched, and how clear each year was.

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

Cursor, Claude Desktop and other apps, in their MCP settings:

```json
{ "mcpServers": { "earthlapse": { "command": "earthlapse", "args": ["mcp"] } } }
```

If an app can't find the command, use the full path that `which earthlapse` prints.

- Animations are saved in `~/earthlapse`, or in the folder named by `$EARTHLAPSE_OUT`, never in your project.
- A place that hasn't been fetched before takes a minute or more, and some agents stop waiting for a tool after about a minute. So earthlapse answers within 40 seconds with "still working", and the agent calls again. The download carries on in between and nothing is fetched twice. If your agent waits longer (Claude Code's `MCP_TOOL_TIMEOUT`, Codex's `tool_timeout_sec`), set `EARTHLAPSE_MCP_WAIT` to a higher number of seconds to get the result in one call.

### The agent skill

[`skills/earthlapse`](skills/earthlapse/SKILL.md) is an agent skill: it tells an agent when to reach for earthlapse and how to read what comes back. It tells the agent to check that the right place was matched, to look at every year before describing anything, not to make up numbers, and to pass on the credit line. It also covers using the command line when the MCP server isn't connected.

For Claude Code, copy it into your skills folder:

```sh
mkdir -p ~/.claude/skills/earthlapse && cp skills/earthlapse/SKILL.md ~/.claude/skills/earthlapse/
```

Codex and other agents that read `SKILL.md` files keep skills in their own folder; for Codex, see [its skills docs](https://developers.openai.com/codex/skills).

## How it works

1. **Where.** The place name goes to OpenStreetMap's Nominatim. Its outline becomes a square on a 10 m grid in the local UTM zone. Every frame is drawn on this same grid, so frames line up exactly.
2. **Which passes.** One query per year to the [Earth Search](https://element84.com/earth-search/) catalogue of Sentinel-2 Level-2A data on AWS. Passes are ranked by how much of the area they cover times how clear they are.
3. **Cloud maps first.** The small 20 m scene classification map of each candidate pass is read. It labels every pixel ground, water, cloud, shadow and so on. Cloud areas are grown by about 20 m, because cloud edges are soft.
4. **Fewest passes that do the job.** Passes are picked until 99% of pixels have been seen clearly three times. Only those pictures, the big downloads, are fetched. Only the parts of each file that cover the area are read, using HTTP range requests on cloud-optimised GeoTIFFs.
5. **Median.** For each pixel, the median of its clear views. Pixels that were never seen clearly fall back to the median of all their views, and the run reports how many there were.
6. **Frames.** Haze is removed per frame, one brightness scale is set for all frames, then labels, a scale bar and the data credit are added.

The code is small and commented. Start with [`composite.py`](src/earthlapse/composite.py).

## Limits

- **Resolution.** 10 m pixels: see above.
- **Years.** Sentinel-2 started in mid-2015, and its processed colour data mostly starts in 2017. Earlier years are skipped with a note.
- **Persistent cloud.** In places that are cloudy all year, some pixels are only ever seen through cloud. The run says how many.
- **Large areas.** Past about 12 km, pixels become 20 m or coarser so runs stay quick.

## Data and credit

Images are Copernicus Sentinel-2 data from ESA, served free by Element 84's Earth Search on the AWS Open Data registry. Every frame carries the credit line that the [Copernicus data licence](https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice) asks for: *Contains modified Copernicus Sentinel data [year]*. Keep it on anything you share. Place search: © OpenStreetMap contributors.

## Coming next

- `earthlapse compare`: two years side by side, with how much area changed.
- Water and vegetation numbers (NDWI, NDVI), e.g. "the lake lost 23% of its area".
- Landsat, for timelapses back to the 1980s.

## License

MIT for the code. The satellite data has its own terms; see above.
