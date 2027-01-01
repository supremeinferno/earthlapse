---
name: earthlapse
description: Show how any place on Earth has changed since 2017 with earthlapse, which makes cloud-free yearly satellite timelapses from free Sentinel-2 images, plus one picture of every year side by side to look at, and can measure the open water or green vegetation each year. Use this skill whenever someone asks how a place changed over the years, or wants to see something being built, growing, drying up, flooding, eroding, mined or cleared, as seen from above. For example "show me how the new airport was built", "how much has this lake shrunk since 2018", "before and after satellite images of the coastal road", "is the glacier retreating", "deforestation near this town", "when was this factory built", "timelapse of my city growing". Use it even when they don't say satellite or timelapse, and when they want a shareable satellite animation (GIF, WebP or MP4) of a place. It also says when earthlapse can't help (single houses, this week's images, before 2015) and how to describe the change honestly.
license: MIT
compatibility: Needs the earthlapse MCP server (its tool is called timelapse) or the earthlapse command, and internet access.
---

# earthlapse: how a place changed, seen from orbit

earthlapse makes one cloud-free picture per year of a square area, from the same months of every year, and saves them as an animation. It also gives you every year side by side in one still picture. That picture is what you look at, because you can't watch an animation. The images come from the European Sentinel-2 satellites: free, public, 10 m pixels. On request it also measures the open water in the area each year, and the green vegetation too. Those two are all it measures.

## Pick the route

1. If a `timelapse` tool from the earthlapse MCP server is available (often listed as something like `mcp__earthlapse__timelapse`), use it.
2. Otherwise, if `earthlapse --version` works in the shell, use the command line (below).
3. Otherwise, tell the user earthlapse isn't set up and point them to the install steps in its README. Don't install it yourself: ask first, because installing software is the user's call.

If the user would rather look through the years themselves, `earthlapse web` (0.1.3 or newer) opens a page in their browser with a search box and a slider for the years. It runs until it's stopped, so give them the command instead of running it for them.

earthlapse makes one picture per year. For what a place looked like around a single day (before and after a flood, a fire or a storm), or for the clouds of the last 24 hours, give the user a link to the website, which makes those in their browser. Put in the center, a size in km and a name:

- around a day: `https://supremeinferno.github.io/earthlapse/#at=39.43,-0.38&size=9&view=days:2024-10-30&place=Valencia`
- the newest clear days: the same with `view=days`
- the last 24 hours: the same with `view=sky`

You can't see those pictures yourself, so don't describe them.

## Choose the area, years and months

- **Area.** A specific name works best: "Navi Mumbai International Airport", "Lake Mead", "Gigafactory Texas". Add the city or country when the name is common. For a feature without a good name, or one part of a big place, give a center as "lat,lon" with a size such as "6km" (6 km is the default for a center). Give a name with it too: with a center or a bbox the name isn't looked up, it only becomes the title. A named place gets a box between 4 and 25 km across. Boxes over 12 km use 20 m pixels, over 24 km 40 m, so stay small when detail matters.
- **Place search refused.** Names are looked up on OpenStreetMap's free search server, which everyone using earthlapse shares. If it turns the search away or doesn't answer, don't retry the same name: give a center or a bbox from coordinates you know, or ask the user for them.
- **Years.** The default runs from 2017 to the latest year whose months are over. 2015 and 2016 have gaps: only one of the two satellites was up, and the archive for those years is patchy. A shorter range downloads faster, so trim it when the user cares about a recent change.
- **Months.** "auto" picks the three clearest months in a row, judged from last year's passes over the place, which usually means the dry season, or the snow-free summer far from the equator. That suits construction, cities, mines, coastlines and lakes. When the question is about something seasonal, choose the months on purpose:
  - floods or monsoon rivers: the wet months (expect more cloud);
  - snow or ice cover: winter;
  - crops or green cover: the growing season.

  Every year uses the same months either way, which is what makes the years comparable.
- **Water.** When the question is about a lake, reservoir, river, flood, wetland or coastline, ask for the water figures: `water=true` in the tool, `--water` on the command line. They cover the box only, so make the box cover the water you mean. A named place's box stops at 25 km, and the result says when it cut a bigger place down. Give a larger size to take in a whole lake: the pixels get coarser, which is fine for water. If a year's figure says part of the box was never seen clearly, that figure may be low; pass that on.

- **Green vegetation.** For questions about green cover, use `green=true` in the tool (0.1.8 and later) or `--green` on the command line (0.1.7 and later). You can ask for both water and green cover at once. The figures count crops, lawns and trees, and may miss sparse plants. Pass on the unmeasured areas and the caveat that a drop by itself does not show that trees were cut down.

## Run it through the MCP tool

- A place that hasn't been fetched before takes one to three minutes, and a desert several, because it needs about three times the download. If the result's status is "running" or "queued", call the tool again with exactly the same arguments, and keep going until it's done. Let the user know it's downloading. Changing any argument, even `out`, `format` or `width`, starts a new job behind the first one.
- A finished result holds the picture of every year, the saved file's path, the place OpenStreetMap matched, and each year's passes and how clearly it was seen. With `water=true` it also lists the open water in the box each year, and the change from the first year to the last. With `green=true` it lists the green vegetation each year and the unmeasured areas.
- Some apps, such as VS Code, also show the user every year in the chat, with a slider (0.1.8 and later). The result says when that can be so. Then name the two years to compare, so that the user can look for themselves. Describe the change all the same.

## Run it from the command line

```sh
earthlapse timelapse "Navi Mumbai International Airport" \
  --out ~/earthlapse/navi-mumbai-airport.webp --sheet ~/earthlapse/navi-mumbai-airport-sheet.jpg
```

- Allow the command up to 10 minutes, or run it in the background. A first run for a place takes two or three minutes, longer than many shells wait by default.
- Always pass `--out`. Without it, the command writes a GIF into the current folder, which may be the user's project.
- Pass `--sheet` and open that image: it's every year side by side.
- Read stderr. The matched place ("Found ..."), one line per year and the credit line are printed there, while stdout holds only the output path. Don't use `--quiet`.
- Other options: `--center LAT,LON`, `--size 8km`, `--bbox W,S,E,N`, `--from YEAR`, `--to YEAR`, `--months 1-4`, `--water`, which prints the open water each year on stderr, and `--green`, which does the same for green vegetation (0.1.7 and later). `earthlapse timelapse --help` lists them all.

## Check before you describe anything

1. **Is it the right place?** Read what OpenStreetMap matched. A name can match the wrong thing, such as a hotel instead of an island or a town in another country. If it's wrong, run again with a fuller name, or with a center if you know where the place is.
2. **Look at the picture of every year.** Base what you say on it, not on what you expect the place to look like.
3. **Read the per-year notes.** A skipped year, a year "seen only through cloud", or a season that isn't over yet weakens what that frame can show.

## Describe what the images show

- Name the years when things change. For example: "A quarry on the east side grows between 2019 and 2022, and a new road crosses the fields by 2024."
- **"When was it built?" or "when did it vanish?"** Find the last picture without the change and the first one with it, and answer with both, months included: "between March to May 2022 and March to May 2023". That is as close as yearly pictures get, so don't narrow it to a month, and don't give the first year that shows it as the year it was built: often the work was done the year before. Cleared ground or laid-out rows aren't the finished thing. Say when the work starts and when the thing itself is there.
- Each frame blends a few passes from the same months of one year. Differences between frames can come from tides, water levels, crop cycles or recent rain, not only lasting change. Say so when it matters.
- A milky or bluish patch over part of one year is usually thin cloud the cloud maps missed. Check the years either side before calling it a change.
- Pixels are 10 m. Airports, roads, bridges, large buildings, quarries, fields, rivers, lakes and coastlines show. Houses, cars, people and single trees don't, so don't describe details smaller than a few pixels.
- The only figures to give are earthlapse's own, for open water and green vegetation. When you quote them:
  - say they are for the box, not the whole lake or river, unless the box clearly holds all of it;
  - keep earthlapse's rounding and call them rough. Each year is a few snapshots, usually three to six, so tides, floods, dry spells and the dates of the passes move them;
  - give a change as a direction and a rough size, such as "about 7 km² more open water than in 2022", and check it against the pictures. If the two disagree, say so. Don't turn it into a percentage: the box isn't the lake, and the figures are too rough for one;
  - on tidal coasts and creeks, treat small differences between years as tide, not change;
  - green counts crops, lawns and trees alike, and harvests and rain move it. A drop alone doesn't show that trees were cut.
- Don't give any other area, length or percentage, such as built-up area, forest cleared or "the coast moved 200 m". earthlapse doesn't measure those, and figures read off a picture are guesses. Describe that change in words, and if the user needs the number, say it needs a measurement earthlapse doesn't make.
- If the change the user asked about isn't visible, say so. The box may be in the wrong place, the months may be wrong for it, or it may be too small for 10 m pixels.
- Facts you know from elsewhere, like an opening date or who built something, are fine to add. Keep them apart from what the images show.

## Share it

- Give the user the path of the saved file.
- Anything shared (a post, a slide, a README, a report) must carry the credit line exactly as earthlapse gives it, for example "Contains modified Copernicus Sentinel data 2017–2026". It's a condition of the free data licence.
- Formats:
  - webp is small and full size, and plays in browsers, on GitHub and in most chats;
  - gif plays everywhere, but shrinks to stay under 3 MB;
  - mp4 suits X, Instagram and LinkedIn.

## When earthlapse can't help

- Images from this week or this month. Each frame is one season of one year, and by default a year appears only once its months are over.
- Anything before 2015.
- Single houses, cars or people, or anything else smaller than about 30 m.
- Something that came and went within one year (a flood, a festival), unless you set the months to that window and accept heavy cloud.
- Night lights, heights, weather, or maps and directions.
- Measuring anything but open water and green vegetation, such as built-up area, forest, crops or lengths. It shows those changes but doesn't measure them.

Say what earthlapse can show instead, if anything. For a house, that could be the whole neighbourhood growing around it.
