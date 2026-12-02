#!/usr/bin/env python3
"""Normalize the local rail and PID GTFS ZIPs into network.npz/network.json.

Run without arguments. Times are seconds relative to local midnight on
2026-11-30; connections columns are documented in the JSON metadata.
"""

import csv
import gzip
import hashlib
import io
import json
import math
from array import array
from datetime import date, timedelta
from pathlib import Path
from zipfile import ZipFile

import numpy as np


ROOT = Path(__file__).resolve().parent
MONDAY = date(2026, 11, 30)
DATES = [MONDAY + timedelta(days=i) for i in range(-1, 14)]
DATE_KEYS = [d.strftime("%Y%m%d") for d in DATES]


def rows(zf, name, optional=False, prefix=None):
    """Stream a GTFS CSV member, including optionally gzip-compressed members."""
    candidates = [n for n in zf.namelist()
                  if n.rsplit("/", 1)[-1] in (name, name + ".gz")
                  and (prefix is None or n.startswith(prefix))]
    if not candidates:
        if optional:
            return
        raise ValueError(f"{zf.filename}: missing {name}")
    if len(candidates) != 1:
        raise ValueError(f"{zf.filename}: ambiguous {name}")
    with zf.open(candidates[0]) as raw:
        binary = gzip.GzipFile(fileobj=raw) if candidates[0].endswith(".gz") else raw
        with io.TextIOWrapper(binary, encoding="utf-8-sig", newline="") as text:
            yield from csv.DictReader(text)


def date_key(value):
    return (value or "").strip().replace("-", "")


def seconds(value):
    parts = (value or "").split(":")
    if len(parts) != 3:
        raise ValueError("missing or malformed time")
    h, m, s = map(int, parts)
    if h < 0 or not 0 <= m < 60 or not 0 <= s < 60:
        raise ValueError("invalid time")
    return h * 3600 + m * 60 + s


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def process_feed(feed, lat, lon, names, connections, next_run):
    national_bus = feed == "national_bus"
    path = ROOT / (feed + ".zip")
    day_stats = {d.isoformat(): {"active_trips": 0, "emitted_trips": 0,
                                 "rejected_trips": 0, "connections": 0}
                 for d in DATES}
    audit = {"sha256": sha256(path), "service_dates": day_stats,
              "invalid_stops": 0, "excluded_routes": 0,
              "rejected_trip_reasons": {},
              "boarding_restrictions": {"pickup_disallowed": 0, "dropoff_disallowed": 0},
              "skipped_timed_stops": 0,
              "time_adjustments": {"values": 0, "seconds": 0}}
    with ZipFile(path) as zf:
        feed_rows = lambda name, optional=False: rows(
            zf, name, optional, prefix="data/merged/" if national_bus else None)
        stops = {}
        for row in feed_rows("stops.txt"):
            try:
                stop_id, name = row["stop_id"], row["stop_name"].strip()
                y, x = float(row["stop_lat"]), float(row["stop_lon"])
                if not stop_id or not name or not (math.isfinite(y) and math.isfinite(x)):
                    raise ValueError
                if not (-90 <= y <= 90 and -180 <= x <= 180):
                    raise ValueError
                if national_bus and y == 0 and x == 0:
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                audit["invalid_stops"] += 1
                if national_bus and row.get("stop_id"):
                    stop_id = row["stop_id"]
                    if stop_id in stops:
                        raise ValueError(f"{feed}: duplicate stop_id {stop_id!r}")
                    stops[stop_id] = None
                continue
            if stop_id in stops:
                raise ValueError(f"{feed}: duplicate stop_id {stop_id!r}")
            stops[stop_id] = len(names)
            names.append(name)
            lat.append(y)
            lon.append(x)

        excluded_routes = set()
        if national_bus:
            excluded_routes = {
                r["route_id"] for r in feed_rows("routes.txt")
                if r.get("route_type", "").strip() != "3"
            }
        elif feed in ("pid", "jmk"):
            allowed_jmk_types = {"0", "2", "3", "800"}
            excluded_routes = {
                r["route_id"] for r in rows(zf, "routes.txt")
                if r.get("route_type", "").strip() == "2"
                or (feed == "jmk" and r.get("route_type", "").strip() not in allowed_jmk_types)
            }
        audit["excluded_routes"] = len(excluded_routes)

        trips = {}
        services = set()
        for row in feed_rows("trips.txt"):
            if row["route_id"] in excluded_routes:
                continue
            trip_id, service_id = row["trip_id"], row["service_id"]
            if trip_id in trips:
                raise ValueError(f"{feed}: duplicate trip_id {trip_id!r}")
            trips[trip_id] = service_id
            services.add(service_id)

        # A bit per sample date; exceptions override the weekly calendar.
        masks = {service: 0 for service in services}
        weekdays = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
        for row in feed_rows("calendar.txt", optional=True):
            service = row["service_id"]
            if service not in masks:
                continue
            start, end = date_key(row["start_date"]), date_key(row["end_date"])
            for i, d in enumerate(DATES):
                if start <= DATE_KEYS[i] <= end and row[weekdays[d.weekday()]] == "1":
                    masks[service] |= 1 << i
        for row in feed_rows("calendar_dates.txt", optional=True):
            key = date_key(row.get("date"))
            if key not in DATE_KEYS:
                continue
            service = row["service_id"]
            if service not in masks:
                continue
            bit = 1 << DATE_KEYS.index(key)
            if row["exception_type"] == "1":
                masks[service] |= bit
            elif row["exception_type"] == "2":
                masks[service] &= ~bit
            else:
                raise ValueError(f"{feed}: invalid calendar exception {row['exception_type']!r}")

        if national_bus:
            candidate_dates = sum(1 << i for i, d in enumerate(DATES)
                                  if d <= date(2026, 12, 10))
            masks = {service: mask & candidate_dates for service, mask in masks.items()}
        active = {trip: masks[service] for trip, service in trips.items() if masks[service]}
        del trips, services, masks
        for mask in active.values():
            for i, d in enumerate(DATES):
                if mask & (1 << i):
                    day_stats[d.isoformat()]["active_trips"] += 1

        # stop_times need not be grouped or sorted by trip. Keep only active rows.
        trip_stops = {}
        rejected = {}
        for row in feed_rows("stop_times.txt"):
            trip = row["trip_id"]
            if trip not in active or trip in rejected:
                continue
            if national_bus and not row.get("arrival_time", "").strip() and not row.get("departure_time", "").strip():
                continue
            try:
                stop = stops[row["stop_id"]]
            except KeyError:
                if national_bus:
                    audit["skipped_timed_stops"] += 1
                    continue
                rejected[trip] = "missing_or_invalid_stop"
                trip_stops.pop(trip, None)
                continue
            try:
                sequence = int(row["stop_sequence"])
                arrival, departure = seconds(row.get("arrival_time")), seconds(row.get("departure_time"))
                pickup = int(row.get("pickup_type") or 0)
                dropoff = int(row.get("drop_off_type") or 0)
                if sequence < 0 or pickup < 0 or dropoff < 0:
                    raise ValueError
            except (TypeError, ValueError):
                rejected[trip] = "invalid_stop_time"
                trip_stops.pop(trip, None)
                continue
            if national_bus and stop is None:
                audit["skipped_timed_stops"] += 1
                continue
            trip_stops.setdefault(trip, []).append((sequence, stop, arrival, departure,
                                                     int(pickup == 0), int(dropoff == 0)))

        for trip, mask in active.items():
            items = trip_stops.pop(trip, [])
            reason = rejected.get(trip)
            if not reason:
                items.sort(key=lambda item: item[0])
                if len(items) < 2:
                    reason = "fewer_than_two_stop_times"
                elif any(a[0] == b[0] for a, b in zip(items, items[1:])):
                    reason = "duplicate_stop_sequence"
            if reason:
                for i, d in enumerate(DATES):
                    if mask & (1 << i):
                        day_stats[d.isoformat()]["rejected_trips"] += 1
                        counts = audit["rejected_trip_reasons"]
                        counts[reason] = counts.get(reason, 0) + 1
                continue

            # Repair at stops, not legs, so the next departure cannot precede
            # the adjusted arrival. Do not shift later times unnecessarily.
            fixed = []
            previous_departure = None
            adjustments = adjustment_seconds = 0
            for _, stop, arrival, departure, pickup, dropoff in items:
                effective_arrival = max(arrival, previous_departure + 1) if previous_departure is not None else arrival
                effective_departure = max(departure, effective_arrival)
                adjustments += (effective_arrival != arrival) + (effective_departure != departure)
                adjustment_seconds += effective_arrival - arrival + effective_departure - departure
                fixed.append((stop, effective_arrival, effective_departure, pickup, dropoff))
                previous_departure = effective_departure

            for i, d in enumerate(DATES):
                if not mask & (1 << i):
                    continue
                stats = day_stats[d.isoformat()]
                stats["emitted_trips"] += 1
                stats["connections"] += len(fixed) - 1
                audit["time_adjustments"]["values"] += adjustments
                audit["time_adjustments"]["seconds"] += adjustment_seconds
                audit["boarding_restrictions"]["pickup_disallowed"] += sum(not s[3] for s in fixed)
                audit["boarding_restrictions"]["dropoff_disallowed"] += sum(not s[4] for s in fixed)
                offset = (d - MONDAY).days * 86400
                for seq, (a, b) in enumerate(zip(fixed, fixed[1:])):
                    connections.extend((offset + a[2], offset + b[1], a[0], b[0],
                                        next_run, seq, a[3], b[4]))
                next_run += 1
    return audit, next_run


def main():
    lat, lon, names = [], [], []
    connections = array("i")
    if connections.itemsize != 4:
        raise RuntimeError("platform does not provide 32-bit array('i')")
    metadata = {
        "reference_local_midnight": MONDAY.isoformat(),
        "timezone": "Europe/Prague",
        "service_dates": [d.isoformat() for d in DATES],
        "connection_columns": ["departure", "arrival", "from_stop", "to_stop", "run", "sequence", "pickup", "dropoff"],
        "policy": {
            "feeds": "rail.zip, pid.zip, archived jmk.zip, and national_bus.zip (data/merged/ only, route_type 3 only); bus.zip omitted because reliable PID deduplication is unavailable; national_bus may overlap PID/JMK and is not deduplicated; PID and JMK route_type 2 excluded for national-rail deduplication; JMK route types limited to 0, 2, 3, and 800 before that exclusion",
            "stops": "per-feed stop IDs remain distinct; all stops with valid names and coordinates are retained, including unused or non-boardable stops; national_bus rejects (0,0) coordinates and skips timed stops at stops with invalid/missing coordinates; access benchmarks can filter pickup permission separately",
            "invalid_stop_times": "reject the entire dated trip for missing/invalid stops or times, duplicate sequences, or fewer than two stop times; never bridge gaps; national_bus omits blank-both placeholder rows and skips timed stops with missing/invalid coordinates, preserving the trip only with at least two usable times",
            "restrictions": "blank or 0 allows boarding/alighting; all nonzero pickup_type and drop_off_type values disallow it; counts are dated stop-time rows; national_bus has no boarding restriction fields, so emitted permissions use the existing blank/default-allowed policy",
            "national_bus_dates": "candidate runs are limited through 2026-12-10 inclusive due to steep coverage collapse on Dec 11-13; other feeds retain the full service date range",
            "time_adjustments": "arrival is at least one second after the preceding departure; departure is at least its arrival; only deficient values are raised",
        },
        "feeds": {},
    }
    next_run = 0
    for feed in ("rail", "pid", "jmk", "national_bus"):
        metadata["feeds"][feed], next_run = process_feed(feed, lat, lon, names, connections, next_run)
    metadata["stop_count"] = len(names)
    metadata["run_count"] = next_run
    metadata["connection_count"] = len(connections) // 8
    np.savez_compressed(ROOT / "network.npz", lat=np.asarray(lat, dtype=np.float64),
                        lon=np.asarray(lon, dtype=np.float64), names=np.asarray(names, dtype=str),
                        connections=np.frombuffer(connections, dtype=np.int32).reshape(-1, 8))
    with (ROOT / "network.json").open("w", encoding="utf-8") as f:
        json.dump(metadata, f, ensure_ascii=False, indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
