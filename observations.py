"""Print reproducible README statistics from the municipality benchmark."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from pyproj import Geod
from scipy.stats import spearmanr


HERE = Path(__file__).resolve().parent
DESTINATION_LAT_LON = (50.0870, 14.4212)  # Staroměstské náměstí
FOCAL_MUNICIPALITIES = (
    ("582786", "Brno"),
    ("569321", "Přibyslav"),
    ("554821", "Ostrava"),
    ("539961", "Libina"),
)
METRICS = ("best_min", "mean_min", "worst_min")


def main() -> None:
    with (HERE / "municipalities.geojson").open(encoding="utf-8") as source:
        geojson = json.load(source)
    municipalities = {
        str(item["id"]): (str(item["name"]),
            float(item["lon"]),
            float(item["lat"]),
        )
        for feature in geojson["features"]
        for item in (feature["properties"],)
    }

    with (HERE / "results.csv").open(encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source))
    week_am = {row["id"]: row for row in rows if row["window"] == "week_am"}
    week_all = [row for row in rows if row["window"] == "week_all"]

    geod = Geod(ellps="WGS84")
    destination_lat, destination_lon = DESTINATION_LAT_LON

    print("### week_am municipality statistics")
    print("Distance is WGS84 geodesic distance to Staroměstské náměstí.")
    print("| Municipality | Distance (km) | Best (min) | Mean (min) | Worst (min) | Served / total |")
    print("|---|---:|---:|---:|---:|---:|")
    for municipality_id, name in FOCAL_MUNICIPALITIES:
        _geo_name, lon, lat = municipalities[municipality_id]
        distance_km = abs(geod.inv(destination_lon, destination_lat, lon, lat)[2]) / 1000
        row = week_am[municipality_id]
        print(
            f"| {name} | {distance_km:.2f} | {float(row['best_min']):.2f} | "
            f"{float(row['mean_min']):.2f} | {float(row['worst_min']):.2f} | "
            f"{row['served']} / {row['total']} |"
        )

    complete_rows = [
        row for row in rows
        if row["window"] == "week_am" and int(row["served"]) == int(row["total"])
    ]
    distances = []
    for row in complete_rows:
        _name, lon, lat = municipalities[row["id"]]
        distances.append(abs(geod.inv(destination_lon, destination_lat, lon, lat)[2]))
    print(f"\n### Spearman correlations (fully served week_am municipalities, n={len(complete_rows):,})")
    print("| Metric | rho |")
    print("|---|---:|")
    for metric in METRICS:
        values = [float(row[metric]) for row in complete_rows]
        result = spearmanr(distances, values)
        print(f"| {metric} | {result.statistic:.4f} |")

    served_all = sum(int(row["served"]) for row in week_all)
    total_all = sum(int(row["total"]) for row in week_all)
    municipalities_served = sum(int(row["served"]) > 0 for row in week_all)
    print(
        f"\n### week_all counts\n"
        f"{municipalities_served:,} / {len(week_all):,} municipalities served; "
        f"{served_all:,} / {total_all:,} departures served."
    )


if __name__ == "__main__":
    main()
