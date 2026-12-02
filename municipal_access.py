"""Access from municipality origins to boardable stops in original boundaries."""

import numpy as np
from shapely.geometry import Point, shape
from shapely.strtree import STRtree

try:
    from . import municipalities
except ImportError:
    import municipalities


def municipal_access(ids, origin_xy, stops_xy, boardable):
    """Return (ptr, stop, seconds) CSR rows in the input municipality order.

    Coordinates are EPSG:5514. Stops are sorted by their full stop index in
    each row; a boundary stop may appear in more than one municipality.
    The requested IDs must match the source IDs exactly and uniquely.
    """
    ids = np.asarray(ids)
    origins = np.asarray(origin_xy, dtype=np.float64)
    stops = np.asarray(stops_xy, dtype=np.float64)
    boardable = np.asarray(boardable)
    if ids.ndim != 1:
        raise ValueError("ids must be one-dimensional")
    if origins.shape != (len(ids), 2) or not np.isfinite(origins).all():
        raise ValueError("origin_xy must contain finite coordinates with shape (len(ids), 2)")
    if stops.ndim != 2 or stops.shape[1] != 2 or not np.isfinite(stops).all():
        raise ValueError("stops_xy must contain finite coordinates with shape (n, 2)")
    if boardable.ndim != 1 or not np.issubdtype(boardable.dtype, np.integer):
        raise ValueError("boardable must be a one-dimensional integer array")
    if len(boardable) and (np.any(boardable < 0) or np.any(boardable >= len(stops))
                           or np.any(boardable > np.iinfo(np.int32).max)):
        raise ValueError("boardable contains an out-of-range stop index")

    keys = [str(value) for value in ids]
    rows_by_id = {key: i for i, key in enumerate(keys)}
    if len(rows_by_id) != len(keys):
        raise ValueError("duplicate municipality IDs")

    # Query the unsimplified WGS84 geometry directly: projecting only the
    # points avoids changing polygon edges through a nonlinear transformation.
    indices = np.unique(boardable).astype(np.int32)
    lon, lat = municipalities.TO_WGS84.transform(stops[indices, 0], stops[indices, 1])
    if not (np.isfinite(lon).all() and np.isfinite(lat).all()):
        raise ValueError("boardable stop coordinates cannot be transformed to WGS84")
    points = [Point(x, y) for x, y in zip(lon, lat)]
    tree = STRtree(points) if points else None
    # Shapely 1 returns the original geometry objects rather than indices.
    point_indices = {id(point): i for i, point in enumerate(points)}
    rows = [None] * len(keys)
    seen = set()
    for feature in municipalities._features(municipalities.SOURCE):
        key = str(feature["properties"]["kod"])
        if key in seen:
            raise ValueError(f"duplicate source municipality ID: {key}")
        seen.add(key)
        if key not in rows_by_id:
            raise ValueError(f"source municipality ID missing from ids: {key}")
        polygon = shape(feature["geometry"])
        if polygon.is_empty or polygon.geom_type not in ("Polygon", "MultiPolygon"):
            raise ValueError(f"invalid municipality polygon: {key}")
        if tree is None:
            selected = np.empty(0, dtype=np.int32)
        else:
            try:
                candidates = tree.query(polygon, predicate="covers")
                selected = indices[np.asarray(candidates, dtype=np.intp)]
            except TypeError:  # Shapely 1.x
                candidates = tree.query(polygon)
                selected = indices[[point_indices[id(point)] for point in candidates
                                    if polygon.covers(point)]]
        rows[rows_by_id[key]] = np.sort(selected)

    missing = set(keys) - seen
    if missing:
        raise ValueError(f"municipality IDs missing from source: {sorted(missing)}")
    counts = np.asarray([len(row) for row in rows], dtype=np.int64)
    ptr = np.empty(len(keys) + 1, dtype=np.int64)
    ptr[0] = 0
    np.cumsum(counts, out=ptr[1:])
    stop = np.concatenate(rows).astype(np.int32, copy=False) if rows else np.empty(0, dtype=np.int32)
    distances = np.linalg.norm(stops[stop] - origins[np.repeat(np.arange(len(keys)), counts)], axis=1)
    seconds = np.ceil(distances)
    if np.any(seconds > np.iinfo(np.int32).max):
        raise ValueError("walking seconds exceed int32 range")
    return ptr, stop, seconds.astype(np.int32)
