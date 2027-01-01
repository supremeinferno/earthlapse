# earthlapse

earthlapse turns free Sentinel-2 satellite images into a timelapse of any place on Earth: one cloud-free picture for every year since 2017. There is no account, no API key and no server of ours. It comes as a command line tool, an MCP server for AI agents, a page on your own computer (`earthlapse web`), a website and a GitHub action.

[README.md](README.md) is for users. [CONTRIBUTING.md](CONTRIBUTING.md) says how to set up and pick an issue. This file is what an AI agent should know before it changes anything.

## Where things live

`cli.py`, `mcp_server.py` and `web.py` take a request and hand back the result. All of them call `pipeline.make_plan` and `pipeline.make_timelapse`, then `timelapse.build_years`, then `render.py`.

| Path | What it does |
|---|---|
| `src/earthlapse/place.py`, `grid.py` | A name, point or box becomes an area, and one pixel grid for all years |
| `src/earthlapse/stac.py`, `cache.py` | Finds the satellite passes, and keeps downloads on disk |
| `src/earthlapse/composite.py` | Picks clear passes, blends them, measures water and vegetation |
| `src/earthlapse/render.py`, `fonts/` | Colours, year, scale bar, credit line, and the GIF, WebP or MP4 |
| `src/earthlapse/page/` | The page of `earthlapse web`, and also the website's main page |
| `src/earthlapse/chat.py`, `chat.html` | The page with a slider that chat apps such as VS Code show for the MCP server's answer. Apps that can't show pages never hear of it |
| `site/search/` | The website's own search, in the visitor's browser: `worker.js` makes the timelapse, `days.js` shows single days and `sky.js` the last 24 hours of clouds, `photos.js` gets photos taken from a plane, `cities.js` suggests names |
| `site/build.py`, `close.py`, `globe.py`, `cities.py` | Make `site/places.json`, the pictures in `site/places/` and `site/globe/`, and the lists in `site/search/cities/`. Change the script, not what it made |
| `site/history.json` | What happened at each place, written by hand, with sources |
| `site/pages.py`, `site/pages/` | The website's other pages, put together when it is published |
| `action.yml`, `action/run.py` | The GitHub action |
| `skills/earthlapse/SKILL.md` | Tells an agent when and how to use earthlapse |

`site/search/worker.js` does in JavaScript what `composite.py` and `render.py` do in Python. If you change how clear views are picked or how colours are matched, change both, or say why not. They also read from different catalogues: the Python code from Earth Search on AWS, and from Microsoft's Planetary Computer only when that is down; the website always from the Planetary Computer.

## How to test

```sh
uv run pytest                                  # everything but the browser tests, no internet needed
uv run pytest tests/test_render.py -k accents  # one file, one subject
uv run --locked --group browser playwright install --with-deps --only-shell chromium  # once
uv run --locked --group browser pytest -m browser  # after a change to page/, chat.html or site/
```

- A bug fix needs a test that fails without it. Tests use invented pictures and pretend services, never the real ones. Only `tests/test_network.py` does, once a week on GitHub.
- GitHub runs the tests on Python 3.11 to 3.15 on Linux, and on 3.15 on macOS and Windows. `argparse` behaves differently between those versions. To try another one: `UV_PROJECT_ENVIRONMENT=/tmp/earthlapse-3.11 uv run --python 3.11 pytest`.
- To see the whole website, copy the steps in `.github/workflows/website.yml` into a new folder outside the repository, then run `python3 -m http.server` in it.
- Look at what you made. No test sees that a picture is ugly or a button is in the way. Check pages in light and dark, 1280 and 390 pixels wide.
- Report what you ran and what it said. If you didn't run something, say so.

## Rules

**Pictures and numbers are honest**
- Never invent pixels, and no AI upscaling. Ground that no pass saw clearly shows the satellite's own cloudy view, and the result says how much was seen clearly. If a year is missing or poor, say which one and why.
- "Not measured" is not zero. Clouds, shadows and gaps count as unmeasured, and the result says how much that was.
- All years share one grid and one colour scale, so that a change in the picture is a change on the ground.
- The credit line stays on every picture. Other sources need a licence that allows it, and their own credit.
- A cause, date or number on the website needs a source. Without one, write only what can be seen.

**The services behind this are free and shared**
- Use `--center` for test runs. OpenStreetMap's place search allows one request a second for all users of earthlapse together.
- Never ask EUMETSAT for a picture younger than an hour. From that age on they are free for any use, and before it a website needs a paid licence.
- Never load-test the satellite catalogues. If a request fails, keep what arrived and ask only for the rest.

**Every option has a place**
- For every new option, say which of CLI, MCP, web page and GitHub action get it, and why. Then update the README, SKILL.md and `site/pages/install.html`, so that they agree.
- An option that isn't supported somewhere is refused there with a clear message, never ignored.

**Keep it small and safe**
- No new dependency without a strong reason. The website has no build step, no framework, no tracking, and loads no scripts from elsewhere.
- Nothing in `pipeline.py` prints: the MCP server talks to the agent over stdout.
- The MCP tool never writes over a file that earthlapse didn't make. `earthlapse web` answers only this computer unless `--host` and `--allowed-host` say otherwise.
- GitHub Pages caches files for 10 minutes, so a new `page.js` can meet an old `worker.js`. Both must cope with that.
- Do one thing per change, and leave working code alone. Write in plain words. An error says what went wrong and what to do next.

**Publishing is the maintainer's decision**
- Don't commit, push, tag, publish or write on GitHub unless you were asked to. A push to `main` that touches `site/` or `src/earthlapse/page/` is live on the website within minutes.
- The README and website must not promise something that the version on PyPI can't do yet, unless they say so.
- The version is in `pyproject.toml`, `uv.lock` and twice in `server.json`.
- A commit message is one plain sentence about what changes for the user. No co-author lines for AI tools.
- `earthlapse compare` is taken: the maintainer is writing it.
