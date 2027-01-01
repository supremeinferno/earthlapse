# Contributing

Bug reports, ideas and pull requests are all welcome, and so is your first one ever. If you get stuck, write in the issue and I'll help.

## Pick something

- [Good first issues](https://github.com/supremeinferno/earthlapse/issues?q=is%3Aopen+label%3A%22good+first+issue%22) are small and say where to start.
- [Help wanted](https://github.com/supremeinferno/earthlapse/issues?q=is%3Aopen+label%3A%22help+wanted%22) are bigger.
- Something of your own? For a small fix, just open a pull request. For anything bigger, open an issue first, so that no work is lost.

Write a comment on the issue before you start, so that two people don't do the same thing. `earthlapse compare`, a before and after of two years, is taken: I'm writing it myself.

## Set it up

You need [git](https://git-scm.com/downloads) and [uv](https://docs.astral.sh/uv/getting-started/installation/), which brings Python along. Fork the repository, then:

```sh
git clone https://github.com/YOUR-NAME/earthlapse
cd earthlapse
uv run pytest
uv run earthlapse timelapse --center 18.99,73.07 --size 4km --from 2024
```

The tests take about half a minute and need no internet. The last line makes a real timelapse from the code in front of you.

For changes to the web page, run its separate Chromium tests. Install the browser once, then the tests use the local server with invented pictures:

```sh
uv run --locked --group browser playwright install --with-deps --only-shell chromium
uv run --locked --group browser pytest -m browser
```

## Where things are

| Path | What it does |
|---|---|
| `src/earthlapse/cli.py` | The commands and their options |
| `src/earthlapse/place.py`, `stac.py` | Finds the place, then the satellite passes over it |
| `src/earthlapse/composite.py` | Blends the passes of a year into one picture without clouds |
| `src/earthlapse/render.py` | Draws the year, the scale and the credit, and writes the GIF, WebP or MP4 |
| `src/earthlapse/fonts/` | The font for names with accents, its licence and how it was made |
| `src/earthlapse/mcp_server.py` | The tool that AI agents use |
| `src/earthlapse/chat.py`, `chat.html` | The page with a slider that some chat apps show with its answer |
| `src/earthlapse/page/`, `web.py` | The page of `earthlapse web`, which is also the website's |
| `site/` | The website's places, globe and other pages |

## Before you open a pull request

- Run `uv run pytest`. If you changed what the code does, add a test for it.
- If a picture looks different, put a before and after in the pull request.
- Keep it to one thing. Two small pull requests are easier than one big one.
- AI tools are fine; Claude Code wrote most of this project. Read and run what you send, and be ready to explain it.
- Go easy on the free services behind this. Use `--center` while you try things, because OpenStreetMap's place search allows one request a second for all users of earthlapse together.
- Only use pictures whose licence allows it, and keep their credit line.

What you send is published under the [MIT licence](LICENSE).
