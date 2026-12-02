"""Build and sample a municipality-to-Prague public-transport benchmark."""

from __future__ import annotations

import csv
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
from pyproj import Transformer
from scipy.spatial import cKDTree

try:
    from . import municipal_access
    from . import profile as transit_profile
except ImportError:
    import municipal_access
    import profile as transit_profile


HERE = Path(__file__).resolve().parent
WALK_SPEED_MPS = 4500.0 / 3600.0
WALK_MULTIPLIER = 1.25
TRANSFER_RADIUS_M = 400.0
EGRESS_RADIUS_M = 1500.0
BOARDING_CHANGE_SECONDS = 120
DESTINATION = (50.0870, 14.4212)
WINDOWS = (
    ("week_all", "All week", frozenset(range(7)), 0, 24),
    ("weekday_all", "Weekdays", frozenset(range(5)), 0, 24),
    ("sat_all", "Saturday", frozenset({5}), 0, 24),
    ("sun_all", "Sunday", frozenset({6}), 0, 24),
    ("week_am", "All week", frozenset(range(7)), 6, 10),
    ("weekday_am", "Weekdays", frozenset(range(5)), 6, 10),
    ("sat_am", "Saturday", frozenset({5}), 6, 10),
    ("sun_am", "Sunday", frozenset({6}), 6, 10),
)


def _csr_for_radius(tree: cKDTree, points: np.ndarray, radius: float,
                    *, transfer: bool = False) -> tuple[np.ndarray, ...]:
    """Return sorted CSR neighbors and approximated walking seconds."""
    neighbors = tree.query_ball_point(points, radius)
    counts = np.fromiter((len(row) for row in neighbors), dtype=np.int64,
                         count=len(neighbors))
    ptr = np.empty(len(points) + 1, dtype=np.int64)
    ptr[0] = 0
    np.cumsum(counts, out=ptr[1:])
    stop = np.fromiter((item for row in neighbors for item in row),
                        dtype=np.int32, count=int(ptr[-1]))
    if len(stop):
        distances = np.linalg.norm(points[np.repeat(np.arange(len(points)), counts)] - tree.data[stop], axis=1)
        seconds = np.ceil(distances * WALK_MULTIPLIER / WALK_SPEED_MPS).astype(np.int32)
        if transfer:
            seconds += BOARDING_CHANGE_SECONDS
    else:
        seconds = np.empty(0, dtype=np.int32)
    return ptr, stop, seconds


def _load_data() -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray,
                          np.ndarray, np.ndarray]:
    network = np.load(HERE / "network.npz")
    lat = np.asarray(network["lat"], dtype=np.float64)
    lon = np.asarray(network["lon"], dtype=np.float64)
    names = np.asarray(network["names"])
    connections = np.asarray(network["connections"], dtype=np.int32)
    if connections.ndim != 2 or connections.shape[1] != 8:
        raise ValueError("network connections must have shape (n, 8)")
    transformer = Transformer.from_crs("EPSG:4326", "EPSG:5514", always_xy=True)
    x, y = transformer.transform(lon, lat)
    stops = np.column_stack((x, y))

    with (HERE / "municipalities.geojson").open(encoding="utf-8") as source:
        geojson = json.load(source)
    features = geojson["features"]
    ids = np.asarray([str(item["properties"]["id"]) for item in features])
    municipality_names = np.asarray([str(item["properties"]["name"]) for item in features])
    mlat = np.asarray([item["properties"]["lat"] for item in features], dtype=np.float64)
    mlon = np.asarray([item["properties"]["lon"] for item in features], dtype=np.float64)
    mx, my = transformer.transform(mlon, mlat)
    origins = np.column_stack((mx, my))
    return ids, municipality_names, names, stops, origins, connections


def _starts_and_groups() -> tuple[np.ndarray, dict[str, np.ndarray]]:
    first = date(2026, 11, 30)
    starts: list[int] = []
    start_dates: list[date] = []
    seconds_from_midnight: list[int] = []
    for day in range(7):
        current = first + timedelta(days=day)
        for minute in range(0, 24 * 60, 30):
            starts.append((current - first).days * 86400 + minute * 60)
            start_dates.append(current)
            seconds_from_midnight.append(minute * 60)
    starts_array = np.asarray(starts, dtype=np.int64)
    groups: dict[str, np.ndarray] = {}
    for key, _label, weekdays, begin, end in WINDOWS:
        groups[key] = np.asarray([
            i for i, (day, seconds) in enumerate(zip(start_dates, seconds_from_midnight))
            if day.weekday() in weekdays and begin * 3600 <= seconds < end * 3600
        ], dtype=np.int64)
    return starts_array, groups


def main() -> None:
    print("Loading network and municipalities...")
    ids, municipality_names, _stop_names, stop_points, origins, connections = _load_data()
    transformer = Transformer.from_crs("EPSG:4326", "EPSG:5514", always_xy=True)
    destination_x, destination_y = transformer.transform(DESTINATION[1], DESTINATION[0])
    destination = np.asarray([[destination_x, destination_y]], dtype=np.float64)
    tree = cKDTree(stop_points)
    boardable_stops = np.unique(connections[connections[:, 6] != 0, 2])

    print("Building access, transfer, and egress walking CSR...")
    access_ptr, access_stop, access_seconds = municipal_access.municipal_access(
        ids, origins, stop_points, boardable_stops)
    walk_ptr, walk_stop, walk_seconds = _csr_for_radius(
        tree, stop_points, TRANSFER_RADIUS_M, transfer=True)
    egress = np.full(len(stop_points), -1, dtype=np.int32)
    destination_distances = np.linalg.norm(stop_points - destination, axis=1)
    eligible = destination_distances <= EGRESS_RADIUS_M
    egress[eligible] = np.ceil(
        destination_distances[eligible] * WALK_MULTIPLIER / WALK_SPEED_MPS
    ).astype(np.int32)

    print(f"Building profile for {len(connections):,} connections...")
    profile = transit_profile.build_profile(
        connections, walk_ptr, walk_stop, walk_seconds, egress)
    starts, groups = _starts_and_groups()
    print(f"Sampling {len(starts)} departures...")
    horizon = np.iinfo(np.int32).max
    durations = transit_profile.sample_profile(
        profile, access_ptr, access_stop, access_seconds, starts, horizon=horizon,
        walk_only=False)

    np.savez_compressed(HERE / "samples.npz", ids=ids, starts=starts,
                        durations=durations)
    print("Writing results...")
    with (HERE / "results.csv").open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(("id", "name", "window", "best_min", "worst_min",
                         "mean_min", "served", "total", "access_stops"))
        for origin, (municipality_id, name) in enumerate(zip(ids, municipality_names)):
            for key, _label, _days, _begin, _end in WINDOWS:
                selected = durations[origin, groups[key]]
                valid = selected[selected >= 0]
                if len(valid):
                    best = f"{valid.min() / 60:.2f}"
                    worst = f"{valid.max() / 60:.2f}"
                    mean = f"{valid.mean() / 60:.2f}"
                else:
                    best = worst = mean = ""
                writer.writerow((municipality_id, name, key, best, worst, mean,
                                 len(valid), len(selected),
                                 access_ptr[origin + 1] - access_ptr[origin]))

    coverage = {
        key: {"served": int(np.count_nonzero(durations[:, indices] >= 0)),
              "total": int(durations.shape[0] * len(indices))}
        for key, indices in groups.items()
    }
    with (HERE / "network.json").open(encoding="utf-8") as source:
        service_dates = json.load(source)["service_dates"]
    settings: dict[str, Any] = {
        "date_start": "2026-11-30", "date_end": max(service_dates),
        "sample_interval_minutes": 30, "horizon_seconds": None,
        "walking_route_multiplier": WALK_MULTIPLIER,
        "walking_speed_kmh": 4.5,
        "access_definition": "all boardable stops within municipality boundaries",
        "origin_distance_limit_m": None,
        "municipalities_without_in_boundary_boardable_stops":
            "unavailable on the included network",
        "transfer_radius_m": TRANSFER_RADIUS_M,
        "egress_radius_m": EGRESS_RADIUS_M,
        "boarding_change_seconds": BOARDING_CHANGE_SECONDS,
        "destination_lat_lon": list(DESTINATION),
        "walking_distance": "EPSG:5514 straight-line distance",
        "direct_walking_excluded": True,
        "municipalities": len(ids), "stops": len(stop_points),
        "access_stops": int(len(boardable_stops)),
        "connections": len(connections),
        "access_candidates": int(len(access_stop)),
        "transfer_candidates": int(len(walk_stop)),
        "egress_stops": int(np.count_nonzero(egress >= 0)),
        "coverage": coverage,
    }
    with (HERE / "benchmark.json").open("w", encoding="utf-8") as output:
        json.dump(settings, output, ensure_ascii=False, indent=2)
        output.write("\n")
    print("Wrote results.csv, samples.npz, and benchmark.json")


if __name__ == "__main__":
    main()
