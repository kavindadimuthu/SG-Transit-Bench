"""Evaluate a transit route set on an SG-Transit-Bench instance.

Metric definitions follow the transit network design literature (Mandl, Mumford) and
Holliday et al.'s simulator, so numbers are comparable with that code:
  * routes are symmetric (each is run in both directions);
  * a leg between consecutive route stops takes the street shortest-path time
    (plus MEAN_STOP_TIME_S, 0 by default);
  * a passenger takes the fastest itinerary, where every transfer costs
    TRANSFER_PENALTY_S (300 s); no walking between nodes.

Reported metrics:
  ATT_min       average passenger travel time over served demand (minutes, incl. penalties)
  RTT_min       total route time, both directions, summed over routes (minutes)
  d0,d1,d2      % of demand served with exactly 0, 1, 2 transfers
  d_un          % of demand needing more than 2 transfers or not served at all
  unserved_pct  % of demand with no transit connection
  disconnected_pairs  number of OD pairs with demand > 0 and no connection
  node_coverage_pct   % of nodes on at least one route
  constraint violations: route-length bounds, repeated stops, non-adjacent stops

CLI:
  python -m sgtb.evaluate data/instances/SG-S-Yishun --routes my_routes.txt [-w weekday_am_peak] [-w weekday:06-10]
  python -m sgtb.evaluate data/instances/SG-S-Yishun --all-periods
Demand windows are explained in sgtb.od (default: weekday daily, trips per day).
"""
import argparse
import json
import sys
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

from .instance import load_instance, read_routes


TRANSFER_PENALTY_S = 300.0
MEAN_STOP_TIME_S = 0.0


def _transit_graph(n, routes, D, stop_time):
    """Nodes 0..n-1 are stops; each (route, position) gets its own state."""
    rows, cols, w, is_board = [], [], [], []
    state = n
    for r in routes:
        ids = np.arange(state, state + len(r))
        state += len(r)
        for k, v in enumerate(r):
            rows += [v, ids[k]]; cols += [ids[k], v]
            w += [TRANSFER_PENALTY_S, 1e-9]           # board (penalty), alight (free)
            is_board += [True, False]
        for k in range(len(r) - 1):
            a, b = r[k], r[k + 1]
            t_ab, t_ba = D[a, b] + stop_time, D[b, a] + stop_time
            rows += [ids[k], ids[k + 1]]; cols += [ids[k + 1], ids[k]]
            w += [t_ab, t_ba]; is_board += [False, False]
    G = csr_matrix((w, (rows, cols)), shape=(state, state))
    return G, state


def evaluate(inst, routes, window=None, demand=None, min_len=None, max_len=None,
             stop_time=MEAN_STOP_TIME_S, batch=256):
    n = inst.n
    D = inst.drive_times_s
    """window: demand window (period name or 'weekday:06-10'); demand: an n x n matrix
    used instead (then window is only a label)."""
    from .od import window as as_window
    w = as_window(window)
    dem = (inst.demand(w) if demand is None else np.array(demand, float))
    np.fill_diagonal(dem, 0)
    total = dem.sum()
    min_len = inst.meta["recommended"]["min_route_len"] if min_len is None else min_len
    max_len = inst.meta["recommended"]["max_route_len"] if max_len is None else max_len
    adj = np.isfinite(inst.street_times_s)

    viol = {"too_short": 0, "too_long": 0, "repeated_stops": 0, "non_adjacent_legs": 0,
            "bad_node_ids": 0}
    clean = []
    for r in routes:
        if any((v < 0) or (v >= n) for v in r):
            viol["bad_node_ids"] += 1
            continue
        viol["too_short"] += len(r) < min_len
        viol["too_long"] += len(r) > max_len
        viol["repeated_stops"] += len(set(r)) != len(r)
        viol["non_adjacent_legs"] += int(sum(not adj[a, b] for a, b in zip(r[:-1], r[1:])))
        if len(r) >= 2:
            clean.append(list(r))
    rtt = sum(D[a, b] + D[b, a] + 2 * stop_time
              for r in clean for a, b in zip(r[:-1], r[1:]))

    G, n_states = _transit_graph(n, clean, D, stop_time)
    origins = np.where(dem.sum(1) > 0)[0]
    time_sum, served, tr_dem = 0.0, 0.0, np.zeros(4)
    disconnected = 0
    for s in range(0, len(origins), batch):
        o = origins[s:s + batch]
        dist, pred = dijkstra(G, indices=o, return_predecessors=True)
        # boarding edges: stop node -> route state; count them along each path
        board = np.zeros(pred.shape, dtype=np.int64)
        valid = pred >= 0
        is_state = np.broadcast_to(np.arange(n_states) >= n, pred.shape)
        board[valid & is_state] = (pred[valid & is_state] < n)
        acc = _boardings(pred, board, o, n_states)
        t = dist[:, :n] - TRANSFER_PENALTY_S
        b = acc[:, :n]
        d = dem[o]
        reach = np.isfinite(t) & (d > 0)
        unreach = (~np.isfinite(t)) & (d > 0)
        disconnected += int(unreach.sum())
        time_sum += float((t[reach] * d[reach]).sum())
        served += float(d[reach].sum())
        tr = np.clip(b - 1, 0, 3)
        for k in range(3):
            tr_dem[k] += d[reach & (tr == k)].sum()
        tr_dem[3] += d[reach & (tr >= 3)].sum() + d[unreach].sum()
    pct = 100 * tr_dem / max(total, 1e-9)
    on_route = np.zeros(n, bool)
    for r in clean:
        on_route[r] = True
    return {
        "instance": inst.name, "window": w.name,
        "n_routes": len(clean),
        "ATT_min": time_sum / max(served, 1e-9) / 60,
        "RTT_min": rtt / 60,
        "d0": pct[0], "d1": pct[1], "d2": pct[2], "d_un": pct[3],
        "unserved_pct": max(0.0, 100 * (total - served) / max(total, 1e-9)),
        "disconnected_pairs": disconnected,
        "node_coverage_pct": 100 * on_route.mean(),
        "total_demand_per_day": total,
        "route_len_min": min((len(r) for r in clean), default=0),
        "route_len_max": max((len(r) for r in clean), default=0),
        "constraints": {"min_route_len": min_len, "max_route_len": max_len, **viol},
    }


def _boardings(pred, board, origins, n_states):
    """Number of boarding edges on the shortest path from each origin to each state.
    Uses pointer jumping, O(n_states log depth) per origin row, fully vectorised."""
    rowi = np.arange(len(origins))[:, None]
    p = np.where(pred >= 0, pred, -1)
    acc = board.astype(np.int64)
    # sentinel column for "no predecessor": index n_states with acc 0, pointing to itself
    acc = np.concatenate([acc, np.zeros((len(origins), 1), np.int64)], axis=1)
    p = np.concatenate([np.where(p < 0, n_states, p),
                        np.full((len(origins), 1), n_states)], axis=1)
    while True:
        nxt = p[rowi, p]
        done = (p == n_states).all()
        if done:
            break
        acc = acc + np.where(p != n_states, acc[rowi, p], 0)
        p = nxt
    return acc[:, :n_states]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("instance")
    ap.add_argument("--routes", help="route file (default: the instance's LTA baseline)")
    ap.add_argument("-w", "--window", action="append", default=[],
                    help="demand window: period name or <weekday|weekend>:<start>-<end>; repeatable")
    ap.add_argument("--all-periods", action="store_true", help="evaluate on every predefined period")
    ap.add_argument("--min-len", type=int); ap.add_argument("--max-len", type=int)
    a = ap.parse_args(argv)
    inst = load_instance(a.instance)
    routes = read_routes(a.routes) if a.routes else inst.baseline_routes()
    from .od import PERIODS
    wins = (list(PERIODS) if a.all_periods else []) + a.window or [None]
    out = [evaluate(inst, routes, w, min_len=a.min_len, max_len=a.max_len) for w in wins]
    json.dump(out if len(out) > 1 else out[0], sys.stdout, indent=2, default=float)
    print()


if __name__ == "__main__":
    main()
