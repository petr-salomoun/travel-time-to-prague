"""Backward connection profiles with direct transfers and walking access/egress."""

import numpy as np
from numba import njit


_INF = 1 << 62
_INT32_MAX = (1 << 31) - 1


@njit
def _query(ptr, used, departures, arrivals, stop, ready):
    """Find the last (best) entry whose decreasing departure is >= ready."""
    base = ptr[stop]
    lo = 0
    hi = used[stop]
    while lo < hi:
        mid = (lo + hi) // 2
        if departures[base + mid] >= ready:
            lo = mid + 1
        else:
            hi = mid
    if lo == 0:
        return _INF
    return arrivals[base + lo - 1]


@njit
def _scan(connections, runs, walk_ptr, walk_stop, walk_seconds, egress,
          ptr, used, departures, arrivals, run_arrival, run_seq):
    for i in range(len(connections)):
        leg = connections[i]
        dep = np.int64(leg[0])
        arr = np.int64(leg[1])
        source = leg[2]
        target = leg[3]
        run = runs[i]
        seq = np.int64(leg[5])
        best = _INF

        # Staying aboard does not require either pickup or dropoff permission.
        if run_seq[run] == seq + 1:
            best = run_arrival[run]

        if leg[7] != 0:
            if egress[target] >= 0:
                best = min(best, arr + np.int64(egress[target]))
            for j in range(walk_ptr[target], walk_ptr[target + 1]):
                ready = arr + np.int64(walk_seconds[j])
                candidate = _query(ptr, used, departures, arrivals,
                                   walk_stop[j], ready)
                best = min(best, candidate)

        run_seq[run] = seq
        run_arrival[run] = best
        if leg[6] != 0 and best < _INF:
            count = used[source]
            if count == 0 or best < arrivals[ptr[source] + count - 1]:
                index = ptr[source] + count
                departures[index] = dep
                arrivals[index] = best
                used[source] = count + 1


def build_profile(connections, walk_ptr, walk_stop, walk_seconds, egress):
    """Build a profile; return an opaque tuple for :func:`sample_profile`.

    Stop IDs index ``egress``. Run IDs need not be dense. CSR indices and
    stop IDs must be valid; walking times must be nonnegative and egress is
    nonnegative or -1. All input times are assumed to fit in signed int32.
    """
    connections = np.asarray(connections, dtype=np.int32)
    if connections.ndim != 2 or connections.shape[1] != 8:
        raise ValueError("connections must have shape (n, 8)")
    walk_ptr = np.asarray(walk_ptr, dtype=np.int64)
    walk_stop = np.asarray(walk_stop, dtype=np.int32)
    walk_seconds = np.asarray(walk_seconds, dtype=np.int32)
    egress = np.asarray(egress, dtype=np.int32)

    if len(connections) > 1 and np.any(connections[:-1, 0] < connections[1:, 0]):
        order = np.argsort(-connections[:, 0].astype(np.int64), kind="stable")
        connections = connections[order]
    _, runs = np.unique(connections[:, 4], return_inverse=True)
    counts = np.bincount(connections[connections[:, 6] != 0, 2],
                         minlength=len(egress))
    ptr = np.empty(len(egress) + 1, dtype=np.int64)
    ptr[0] = 0
    np.cumsum(counts, out=ptr[1:])
    used = np.zeros(len(egress), dtype=np.int64)
    departures = np.empty(ptr[-1], dtype=np.int32)
    arrivals = np.empty(ptr[-1], dtype=np.int64)
    run_arrival = np.full(len(np.unique(runs)), _INF, dtype=np.int64)
    run_seq = np.full(len(run_arrival), -1, dtype=np.int64)
    _scan(connections, runs, walk_ptr, walk_stop, walk_seconds, egress,
          ptr, used, departures, arrivals, run_arrival, run_seq)
    return ptr, used, departures, arrivals, egress


@njit
def _sample(ptr, used, departures, arrivals, egress, access_ptr, access_stop,
            access_seconds, starts, horizon, walk_only):
    result = np.full((len(access_ptr) - 1, len(starts)), -1, dtype=np.int32)
    for origin in range(len(access_ptr) - 1):
        for s in range(len(starts)):
            start = np.int64(starts[s])
            best = _INF
            for j in range(access_ptr[origin], access_ptr[origin + 1]):
                stop = access_stop[j]
                ready = start + np.int64(access_seconds[j])
                candidate = _query(ptr, used, departures, arrivals, stop, ready)
                best = min(best, candidate)
                # Access followed by direct egress is also a valid walk-only trip.
                if walk_only and egress[stop] >= 0:
                    best = min(best, ready + np.int64(egress[stop]))
            if best < _INF:
                duration = best - start
                if 0 <= duration <= horizon and duration <= _INT32_MAX:
                    result[origin, s] = duration
    return result


def sample_profile(profile, access_ptr, access_stop, access_seconds, starts,
                   horizon=43200, *, walk_only=False):
    """Return int32 durations, or -1 if unreachable or beyond the horizon.

    The horizon is inclusive. Durations too large for int32 are also -1.
    Access times must be nonnegative; starts may be negative. By default
    at least one transit ride is required.
    """
    ptr, used, departures, arrivals, egress = profile
    return _sample(ptr, used, departures, arrivals, egress,
                   np.asarray(access_ptr, dtype=np.int64),
                   np.asarray(access_stop, dtype=np.int32),
                   np.asarray(access_seconds, dtype=np.int32),
                   np.asarray(starts, dtype=np.int64), horizon, walk_only)
