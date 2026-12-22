# earthlapse

**Watch any place on Earth change since 2017: one cloud-free satellite picture per year, from one command.**

![Navi Mumbai International Airport, 2017 to 2026: mangroves and hills become a runway and terminal](docs/navi-mumbai-airport.webp)

```sh
earthlapse timelapse "Navi Mumbai International Airport"
```

Free Sentinel-2 images. No account, no API key.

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
| `--max-passes` | Most passes blended per year (default 6). |

The first run downloads about 15 MB per year shown, only the parts of each file under your area, so a ten-year timelapse takes two or three minutes on a home connection. Everything is cached in `~/.cache/earthlapse`, so trying another format or width takes seconds.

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
- An MCP server and an agent skill, so Claude Code, Codex and other agents can answer "what changed here?" with pictures as evidence.
- Landsat, for timelapses back to the 1980s.

## License

MIT for the code. The satellite data has its own terms; see above.
