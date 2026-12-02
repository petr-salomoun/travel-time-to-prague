# Technical guide

## 1. Reproduce the maps offline

The repository includes the frozen bus, census and geography inputs; the exact rail snapshot is fetched from its publisher below. Do not substitute current feeds when reproducing this week. The HTML works offline. From the repository root, using Python 3.11:

```sh
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
curl -fL https://data.jr.ggu.cz/results/2026-11-30/CZPTT_GTFS.zip -o rail.zip
sha256sum -c SHA256SUMS
python -B municipalities.py
python -B normalize.py
python -B benchmark.py
python -B render.py
python -B observations.py
sha256sum -c SHA256SUMS
```

Package installation requires access to a package index unless wheels are already available. Fetch the rail feed before checking the manifest; the subsequent rebuild commands run offline. Allow several GB of RAM and at least 1 GB of additional disk space; the generated `network.npz` alone is about 323 MB and is intentionally not tracked. The full rebuild was verified with Python 3.11.7: all six published outputs reproduced byte-for-byte. Checksums are for the tested environment; other platforms or dependency versions may serialize or simplify geometry differently.

`centres.py` documents the live ArcGIS acquisition but is **not** part of the frozen run. `municipalities.py` streams the bundled gzip geometry directly. The `.part-00` file is the only part and contains a complete gzip stream; no manual extraction is needed.

## 2. Inputs and outputs

| File(s) | Role |
| --- | --- |
| `rail.zip`, `pid.zip`, `jmk.zip`, `national_bus.zip` | Frozen GTFS snapshots; `rail.zip` is intentionally untracked and fetched as above; see [sources and terms](DATA_LICENSE.md). |
| `census_parts.csv`, `centres.json` | Census population by settlement-part code and RÚIAN reference points. |
| `data/ruian_obec.geojson.gz.part-00` | Original unsimplified municipality boundaries, losslessly compressed. |
| `municipalities.geojson` | Selected origin per municipality and simplified display geometry. |
| `network.json`, `benchmark.json` | Timetable input hashes, service days and processing audit; routing settings and coverage. |
| `results.csv`, `samples.npz` | Municipality/window summaries and underlying sample durations. |
| `index.html` | Standalone, zoomable choropleth for best, worst and average. |

`results.csv` contains 50,064 rows (6,258 municipalities × eight windows). Join by `id`, not by name. `best_min`, `worst_min` and `mean_min` are blank if no sample had a route. `served` and `total` count sampled starts; `access_stops` counts eligible local boarding stops in the model. In `samples.npz`, `ids` provides the row order, `starts` is in seconds from midnight on 30 November 2026 in local timetable time, and `durations` stores seconds or `-1` for no route found. The windows are all week, weekdays, Saturday and Sunday, each as all day or 06:00–10:00 (end excluded).

## 3. Routing assumptions and interpretation

- **Origins and destination:** Use the RÚIAN reference point of the most populous census-matched settlement part in each municipality, joined by stable part code using 2021 usual-residence population. The destination is Staroměstské náměstí (50.0870° N, 14.4212° E). Polygon colours show results for one origin point, not for every address.
- **Initial boarding:** Consider all mapped stops within the origin’s unsimplified municipality boundary that permit boarding. There is no initial walking-distance cap, but a stop just across the boundary does not qualify. Walking time is approximated using straight-line distance × 1.25 at 4.5 km/h, not a pedestrian network. Stop-to-stop transfers allow up to 400 m plus two minutes for changing; the final walk allows up to 1.5 km.
- **Timetables:** The reverse timetable scan finds the earliest scheduled arrival for each start using at least one ride. It can switch across feeds and modes (e.g. bus → train → bus). The bus overlay uses services through 10 December; the other feeds use service dates through 13 December. After-midnight times on included services are retained. There is no separate journey-duration cutoff.
- **Feed compromises:** PID and JMK trains are excluded to avoid overlap with nationwide rail. Buses can overlap across feeds and schedules may differ. The national bus conversion does not encode pickup/drop-off restrictions; timed, geocoded calls are treated as eligible, and unmapped or untimed calls are skipped. The other feeds use the encoded eligibility rules. Individual journeys were not validated against IDOS.
- **Statistics:** Best and worst are the smallest and largest *earliest-arrival durations* among starts with a route, and the mean weights those starts equally. These are not observed travel times or traveller-weighted averages. The maps do not expose itineraries, so the detour explanation is an interpretation, not a count of backtracking journeys. `observations.py` reproduces the four examples and descriptive distance correlations for the 6,052 municipalities with all 56 morning samples served.
