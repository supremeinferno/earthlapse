# When was it built? A test on ten solar farms

earthlapse gives you one picture a year, so it can't name the day something was built. But looking through the years, you can find the two pictures it was built between. Claude, an AI model, did that for ten solar farms picked at random and was right for **nine of them**. Luck alone would get about two.

[![A solar farm in Rajasthan, India, every year from 2017 to 2026: bare ground up to 2022, dark rows of panels from 2023](https://github.com/supremeinferno/earthlapse/raw/main/docs/when-solar-farm.webp)](https://supremeinferno.github.io/earthlapse/#at=27.6006,72.257&size=2&months=3-5&to=2026&place=Solar+farm+6)

Farm 6, in Rajasthan, India. There are no panels in March to May 2022, and in March to May 2023 there are. The list says July to September 2022.

The replay in the [README](https://github.com/supremeinferno/earthlapse#readme) asks about the same farm, but its pictures are from September to November: there are no panels in 2021, and most are in place in 2022. That fits the list too.

## How it was done

1. [Global Renewables Watch](https://github.com/microsoft/global-renewables-watch) lists commercial solar farms around the world and the quarter each was built in, going by high-resolution satellite pictures from every quarter. From the farms it lists as built since 2019 that are 0.5 to 3 km across and less than 60° from the equator, ten were drawn at random.
2. earthlapse made a picture of each with every year side by side, from 2017 to 2026.
3. Claude read those ten pictures without seeing the listed dates. For each farm it named the last picture without the finished farm and the first one with it.
4. An answer is right if the listed quarter falls between those two pictures, or in the same quarter as one of them.

## The ten farms

The coordinates open the same place on the website, so you can look for yourself. The farm is in the middle of the picture. Around some there are others, built in other years.

| | Where | Last picture without it | First picture with it | Listed as built | Right? |
|---|---|---|---|---|---|
| 1 | [32.6463, 119.7531](https://supremeinferno.github.io/earthlapse/#at=32.6463,119.7531&size=2&months=10-12&to=2026&place=Solar+farm+1), China | Oct–Dec 2019, ground cleared | Oct–Dec 2020 | Oct–Dec 2020 | yes |
| 2 | [41.7481, 69.0348](https://supremeinferno.github.io/earthlapse/#at=41.7481,69.0348&size=3.9&months=7-9&to=2026&place=Solar+farm+2), Kazakhstan | Jul–Sep 2018 | Jul–Sep 2019 | Jul–Sep 2019 | yes |
| 3 | [37.3089, 105.5017](https://supremeinferno.github.io/earthlapse/#at=37.3089,105.5017&size=4.3&months=4-6&to=2026&place=Solar+farm+3), China | Apr–Jun 2020 | Apr–Jun 2021 | Jul–Sep 2020 | yes |
| 4 | [25.1922, -111.7492](https://supremeinferno.github.io/earthlapse/#at=25.1922,-111.7492&size=2&months=2-4&to=2026&place=Solar+farm+4), Mexico | Feb–Apr 2020, ground cleared | Feb–Apr 2021 | Oct–Dec 2022 | **no** |
| 5 | [28.6507, 112.3765](https://supremeinferno.github.io/earthlapse/#at=28.6507,112.3765&size=2.3&months=7-9&to=2026&place=Solar+farm+5), China | Jul–Sep 2021 | Jul–Sep 2022 | Apr–Jun 2022 | yes |
| 6 | [27.6006, 72.2570](https://supremeinferno.github.io/earthlapse/#at=27.6006,72.257&size=2&months=3-5&to=2026&place=Solar+farm+6), India | Mar–May 2022, roads and clearing | Mar–May 2023 | Jul–Sep 2022 | yes |
| 7 | [37.7263, 114.2066](https://supremeinferno.github.io/earthlapse/#at=37.7263,114.2066&size=2&months=4-6&to=2026&place=Solar+farm+7), China | Apr–Jun 2022, being built | Apr–Jun 2023, dark slopes in the middle | Jul–Sep 2022 | yes |
| 8 | [51.2058, 19.2338](https://supremeinferno.github.io/earthlapse/#at=51.2058,19.2338&size=2&months=6-8&to=2026&place=Solar+farm+8), Poland | Jun–Aug 2020 | Jun–Aug 2021, a narrow strip in the middle | Jan–Mar 2021 | yes |
| 9 | [33.8205, 112.9805](https://supremeinferno.github.io/earthlapse/#at=33.8205,112.9805&size=3.3&months=5-7&to=2026&place=Solar+farm+9), China | May–Jul 2021, ground cleared | May–Jul 2022, dark slopes in the middle | Jul–Sep 2021 | yes |
| 10 | [10.8344, 77.6859](https://supremeinferno.github.io/earthlapse/#at=10.8344,77.6859&size=2&months=1-3&to=2026&place=Solar+farm+10), India | Jan–Mar 2021, ground cleared | Jan–Mar 2022 | Apr–Jun 2021 | yes |

Farm 4 went wrong because its rows were already laid out in 2021, and were taken for panels. The panels came later: they're missing in 2022 and there in 2023, which fits the list.

## What to keep in mind

- **Give both pictures, not one year.** The first picture that showed the farm was from the listed year only four times in ten. Often the work was done the year before.
- **Ten farms are few.** The true rate could be anywhere from about 55% to nearly 100%. The list was made from satellite pictures too, so its dates can be off as well.
- **Only solar farms were tested.** One pixel is 10 m wide, so expect less for small buildings.
- **Exact weeks don't work.** A trial program tried to find the two satellite passes that 11 events with a known date fell between. It was wrong for 9 of them, and for the other 2 the passes were more than three months apart.

## Do it yourself

```sh
uvx earthlapse timelapse "Solar farm, Rajasthan" --center 27.6006,72.2570 --size 2km --months 3-5 --to 2026 --sheet farm.jpg
```

`farm.jpg` has every year side by side. An AI agent gets the same picture [over MCP](https://github.com/supremeinferno/earthlapse#use-it-from-an-ai-agent).

Contains modified Copernicus Sentinel data 2017–2026.
