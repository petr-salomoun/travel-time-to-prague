"""Download RÚIAN settlement-part definition points, grouped by municipality.

centres.json maps string municipality codes to lists of candidate points. These
are settlement-part definition points, not municipality definition points.
"""

import json
import math
import os
import tempfile
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen


LAYER = "https://ags.cuzk.cz/arcgis/rest/services/RUIAN/MapServer/11"
OUTPUT = Path(__file__).resolve().parent / "centres.json"
PAGE_SIZE = 1000


def request(url, **params):
    params["f"] = "json"
    with urlopen(url + "?" + urlencode(params), timeout=60) as response:
        result = json.load(response)
    if not isinstance(result, dict):
        raise ValueError("Invalid ArcGIS response")
    if "error" in result:
        raise RuntimeError(f"ArcGIS error: {result['error']}")
    return result


def download():
    metadata = request(LAYER)
    fields = metadata.get("fields", [])
    names = {field["name"].lower(): field["name"] for field in fields}
    if not all(name in names for name in ("kod", "nazev", "obec")):
        raise ValueError("Layer is missing required settlement-part fields")
    oid = next((field["name"] for field in fields
                if field.get("type") == "esriFieldTypeOID"), None)
    order_field = oid or names["kod"]
    out_fields = [names[name] for name in ("kod", "nazev", "obec")]
    if oid and oid not in out_fields:
        out_fields.append(oid)

    query = LAYER + "/query"
    count = request(query, where="1=1", returnCountOnly="true").get("count")
    if not isinstance(count, int) or isinstance(count, bool) or count <= 0:
        raise ValueError(f"Invalid settlement-part count: {count!r}")

    centres = {}
    codes = set()
    offset = 0
    previous_order = None
    while offset < count:
        page = request(
            query, where="1=1", outFields=",".join(out_fields),
            returnGeometry="true", outSR=4326, orderByFields=order_field + " ASC",
            resultOffset=offset, resultRecordCount=min(PAGE_SIZE, count - offset),
        )
        features = page.get("features")
        if not isinstance(features, list) or not features or len(features) > count - offset:
            raise ValueError(f"Invalid page at offset {offset}")
        for feature in features:
            attributes = {key.lower(): value for key, value in feature["attributes"].items()}
            code, parent, name = (attributes.get(key) for key in ("kod", "obec", "nazev"))
            order = attributes.get(order_field.lower())
            if (not isinstance(code, int) or isinstance(code, bool) or code <= 0
                    or not isinstance(parent, int) or isinstance(parent, bool) or parent <= 0
                    or not isinstance(name, str) or not name.strip()
                    or not isinstance(order, int) or isinstance(order, bool)):
                raise ValueError(f"Invalid attributes at offset {offset}")
            if code in codes or (previous_order is not None and order <= previous_order):
                raise ValueError(f"Duplicate code or out-of-order page at offset {offset}")
            geometry = feature.get("geometry") or {}
            lon, lat = geometry.get("x"), geometry.get("y")
            if (not isinstance(lon, (int, float)) or isinstance(lon, bool)
                    or not isinstance(lat, (int, float)) or isinstance(lat, bool)
                    or not math.isfinite(lon) or not math.isfinite(lat)
                    or not -180 <= lon <= 180 or not -90 <= lat <= 90):
                raise ValueError(f"Invalid WGS84 point for settlement part {code}")
            centres.setdefault(str(parent), []).append(
                {"id": str(code), "name": name, "lat": lat, "lon": lon}
            )
            codes.add(code)
            previous_order = order
        offset += len(features)
    if len(codes) != count:
        raise ValueError(f"Expected {count} unique codes, received {len(codes)}")
    return centres, count


def main():
    centres, count = download()
    # Keep an existing output intact if download or serialization fails.
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=OUTPUT.parent,
                                         delete=False) as target:
            temp_path = Path(target.name)
            json.dump(centres, target, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        os.replace(temp_path, OUTPUT)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    print(f"Wrote {count} settlement-part points for {len(centres)} municipalities to {OUTPUT}")


if __name__ == "__main__":
    main()
