# How long does it take to get to Prague?

A place can be closer to Prague on a map and still take longer to reach it by public transport. Catch the right connection and a smaller town can compete with a big city. Leave at a less convenient time and the gap opens up.

I used published train, bus and city transit timetables to model journeys from **6,258 Czech municipalities** to Prague’s Old Town Square. For every half-hour from 30 November to 6 December 2026, I asked: if I’m ready to leave now, when is the earliest I can arrive? The maps show the **best, average and worst** of those travel times, including walks, waits and changes.

**[Interactive map file](index.html)** · **[Results CSV](results.csv)** · **[Technical guide](guide.md)**

GitHub shows the HTML as a file. Download it and open it in a browser to zoom, explore municipalities and switch between weekday, weekend and morning departures.

## Static maps

These previews use all 336 half-hourly ready-to-leave times from 30 Nov–6 Dec (all week, all day). All three use the same legend; best, average and worst use starts with a route.

**Best**

![Best travel time to Prague from Czech municipalities](data/map-best.png)

**Average**

![Average travel time to Prague from Czech municipalities](data/map-average.png)

**Worst**

![Worst travel time to Prague from Czech municipalities](data/map-worst.png)

## The advantage of starting at a hub

In the morning sample, **Přibyslav is nearly 80 km closer to Prague than Brno**, yet its best time is almost identical, its average is half an hour longer, and its worst is about an hour longer. Likewise, Libina is much closer to Prague than Ostrava, but takes longer on all three measures in this window.

| Starting point | Straight-line distance | Best | Average | Worst |
| --- | ---: | ---: | ---: | ---: |
| Brno | 190 km | 1h 52m | 2h 07m | 2h 54m |
| Přibyslav | 110 km | 1h 51m | 2h 37m | 3h 57m |
| Ostrava | 270 km | 2h 37m | 3h 30m | 4h 29m |
| Libina | 192 km | 2h 43m | 3h 44m | 5h 07m |

*Ready-to-leave times from 06:00 to 09:30 every day of the benchmark week; all 56 starts had a route in each example.*

This is the advantage of a well-connected hub. From a smaller place, the fastest way to Prague can be to head toward a hub first, even if that means initially going away from Prague. These maps show the resulting travel times, not which individual journeys took that detour. Across municipalities served at every morning start, distance was more closely associated with the **best** time than with the **average** or **worst** time (rank correlations of 0.52, 0.29 and 0.19). More frequent service may help explain average and worst times, where waits and missed or poor connections matter more; larger populations tend to support more frequent service, though this benchmark did not test a causal link between population and frequency.

**What the maps don’t show:** these are scheduled journeys, not observed commutes. The model found a route from **6,058 municipalities**. The other 200 had no eligible stop inside the municipality in the included data; a blank does not mean there’s no real-world connection. Overnight waits can make some departures very slow. Sources, assumptions and offline reproduction steps are in the [technical guide](guide.md).

Reuse: [project license](LICENSE) · [data sources and terms](DATA_LICENSE.md)
