"""Build a lightweight GeoJSON map of Czech municipalities."""

import json
import csv
import gzip
import re
import unicodedata
from pathlib import Path

from pyproj import Transformer
from shapely.geometry import GeometryCollection, MultiPolygon, Polygon, mapping, shape
from shapely.ops import transform


SCRIPT_DIR = Path(__file__).resolve().parent
SOURCE = SCRIPT_DIR / "data/ruian_obec.geojson.gz.part-00"
OUTPUT = SCRIPT_DIR / "municipalities.geojson"
CENTRES = SCRIPT_DIR / "centres.json"
CENSUS_PARTS = SCRIPT_DIR / "census_parts.csv"
TO_METRIC = Transformer.from_crs("EPSG:4326", "EPSG:5514", always_xy=True)
TO_WGS84 = Transformer.from_crs("EPSG:5514", "EPSG:4326", always_xy=True)
CENTRAL_PARTS = {
    "582786": "Brno-město",
    "554821": "Moravská Ostrava",
    "554782": "Staré Město",
}


def _raw_features(source):
    """Stream the known top-level features array without loading the file."""
    header = source.read(65536)
    match = re.search(r'"features"\s*:\s*\[', header)
    if match is None:
        raise ValueError("Input GeoJSON has no top-level features array")

    decoder = json.JSONDecoder()
    buffer = header[match.end():]
    first = True
    while True:
        buffer = buffer.lstrip()
        while not buffer:
            buffer = source.read(1024 * 1024)
            if not buffer:
                raise ValueError("Unexpected end of GeoJSON features array")
            buffer = buffer.lstrip()
        if buffer[0] == ']':
            return
        if not first:
            if buffer[0] != ',':
                raise ValueError("Expected comma between GeoJSON features")
            buffer = buffer[1:]
            while not buffer.lstrip():
                chunk = source.read(1024 * 1024)
                if not chunk:
                    raise ValueError("Unexpected end of GeoJSON features array")
                buffer += chunk
            buffer = buffer.lstrip()

        while True:
            try:
                feature, end = decoder.raw_decode(buffer)
                break
            except json.JSONDecodeError:
                chunk = source.read(1024 * 1024)
                if not chunk:
                    raise
                buffer += chunk
        yield feature
        buffer = buffer[end:]
        first = False


def _features(path):
    try:
        import ijson
    except ImportError:
        with gzip.open(path, "rt", encoding="utf-8") as source:
            yield from _raw_features(source)
    else:
        with gzip.open(path, "rb") as source:
            yield from ijson.items(source, "features.item", use_float=True)


def _polygonal(geometry):
    if isinstance(geometry, Polygon):
        return geometry
    if isinstance(geometry, MultiPolygon):
        return geometry
    polygons = []
    pending = [geometry]
    while pending:
        part = pending.pop()
        if isinstance(part, Polygon):
            polygons.append(part)
        elif isinstance(part, (MultiPolygon, GeometryCollection)):
            pending.extend(part.geoms)
    if not polygons:
        raise ValueError("Municipality geometry contains no polygon")
    return MultiPolygon(polygons)


def _repair(geometry):
    if geometry.is_valid:
        return geometry
    try:
        from shapely import make_valid
    except ImportError:
        try:
            from shapely.validation import make_valid
        except ImportError:
            make_valid = None
    repaired = make_valid(geometry) if make_valid is not None else geometry.buffer(0)
    return _polygonal(repaired)


def _rounded(value, digits=5):
    if isinstance(value, (tuple, list)):
        return [_rounded(item, digits) for item in value]
    if isinstance(value, float):
        return round(value, digits)
    return value


def _name_key(name):
    return "".join(
        character
        for character in unicodedata.normalize("NFD", name.casefold())
        if not unicodedata.combining(character)
    )


def _census_populations():
    populations = {}
    with CENSUS_PARTS.open(encoding="utf-8-sig", newline="") as source:
        rows = csv.DictReader(source)
        for row in rows:
            if (
                row["sldb_rok"] == "2021"
                and row["uzemi_cis"] == "42"
                and row["ukaz_kod"] == "3162"
                and row["uzemi_typ"] == "část obce"
            ):
                populations[int(row["uzemi_kod"])] = int(row["hodnota"])
    if len(populations) < 10000:
        raise ValueError(f"Census parts data looks incomplete: found only {len(populations)} records")
    return populations


def _part_id(part):
    try:
        return int(part["id"])
    except (KeyError, TypeError, ValueError):
        return None


def _feature(source_feature, centres=None, census=None):
    original = shape(source_feature["geometry"])
    try:
        centroid = original.centroid
        origin = centroid if original.covers(centroid) else original.representative_point()
    except Exception:
        origin = _repair(original).representative_point()

    if centres is None:
        with CENTRES.open(encoding="utf-8") as source:
            centres = json.load(source)
    if census is None:
        census = _census_populations()
    properties = source_feature["properties"]
    municipality_id = str(properties["kod"])
    municipality_name = properties["nazev"]
    candidates = centres.get(municipality_id, [])
    ranked = [
        (census[part_id], part_id, part)
        for part in candidates
        if (part_id := _part_id(part)) in census
    ]
    unranked_candidate_parts = len(candidates) - len(ranked)
    if ranked:
        population, selected_id, selected = min(ranked, key=lambda item: (-item[0], item[1]))
        origin_method = "census_population"
    else:
        matching = next(
            (part for part in candidates if _name_key(part["name"]) == _name_key(municipality_name)),
            None,
        )
        if matching is not None:
            selected, origin_method = matching, "named_part"
        elif candidates:
            central_name = CENTRAL_PARTS.get(municipality_id)
            selected = next((part for part in candidates if part["name"] == central_name), None)
            if selected is not None:
                origin_method = "central_part"
            else:
                origin_metric = TO_METRIC.transform(origin.x, origin.y)
                selected = min(
                    candidates,
                    key=lambda part: (
                        (TO_METRIC.transform(part["lon"], part["lat"])[0] - origin_metric[0]) ** 2
                        + (TO_METRIC.transform(part["lon"], part["lat"])[1] - origin_metric[1]) ** 2
                    ),
                )
                origin_method = "nearest_part"
        else:
            selected = None
            origin_method = "polygon_fallback"
        selected_id = _part_id(selected) if selected is not None else None
        population = None

    if selected is not None:
        origin_lat, origin_lon = selected["lat"], selected["lon"]
        origin_part = selected["name"]
    else:
        origin_lon, origin_lat = origin.x, origin.y
        origin_part = None

    polygon = _repair(original)
    projected = transform(TO_METRIC.transform, polygon)
    simplified = projected.simplify(90, preserve_topology=True)
    geographic = transform(TO_WGS84.transform, simplified)
    return {
        "type": "Feature",
        "properties": {
            "id": municipality_id,
            "name": municipality_name,
            "lat": round(origin_lat, 5),
            "lon": round(origin_lon, 5),
            "origin_part": origin_part,
            "origin_part_id": selected_id,
            "origin_population": population,
            "unranked_candidate_parts": unranked_candidate_parts,
            "origin_method": origin_method,
        },
        "geometry": {
            "type": mapping(geographic)["type"],
            "coordinates": _rounded(mapping(geographic)["coordinates"]),
        },
    }


def main():
    with CENTRES.open(encoding="utf-8") as source:
        centres = json.load(source)
    if not any(_part_id(part) is not None for candidates in centres.values() for part in candidates):
        raise ValueError("centres.json is outdated: candidate parts have no IDs")
    census = _census_populations()
    with OUTPUT.open("w", encoding="utf-8") as destination:
        destination.write('{"type":"FeatureCollection","features":[')
        first = True
        for source_feature in _features(SOURCE):
            if not first:
                destination.write(",")
            json.dump(_feature(source_feature, centres, census), destination, ensure_ascii=False, separators=(",", ":"))
            first = False
        destination.write("]}")


if __name__ == "__main__":
    main()
