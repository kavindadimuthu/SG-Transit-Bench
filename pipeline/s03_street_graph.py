"""Step 3: build the node-level (undirected) street graph with road travel times.

Candidate links between nodes come from (a) a Delaunay triangulation of node positions
and (b) every pair of nodes that are consecutive on some LTA service. Each candidate
gets the free-flow road time in both directions (Dijkstra on the densified OSM graph,
from any member stop of the origin node to any member stop of the destination node).
Delaunay links are then pruned if the road path is very circuitous or if another node
lies on (or close to) the way, so the remaining graph looks like a street network
between stops. LTA links are always kept so that every existing route is feasible.

Outputs (data/work): street_edges.parquet, edge_geometry.json, road_times_limited.npy
"""
import json
import os
from multiprocessing import get_context
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra, connected_components
from scipy.spatial import Delaunay
from common import (WORK, CAND_MAX_M, DETOUR_RATIO, CIRCUITY_MAX, DIJKSTRA_LIMIT_S,
                    MIN_LINK_S, ASYM_MAX,
                    load_routes, to_latlon, write_json)

G = None; NODE_V = None; V2NODE = None; XY = None; LEN = None; CAND = None


def _init():
    global G, NODE_V, V2NODE, XY, LEN, CAND
    z = np.load(WORK / "road_graph.npz")
    XY = z["xy"]
    n = len(XY)
    G = csr_matrix((z["t"], (z["a"], z["b"])), shape=(n, n))
    LEN = csr_matrix((z["l"], (z["a"], z["b"])), shape=(n, n))
    nd = pd.read_parquet(WORK / "nodes.parquet")
    NODE_V = [np.array(list(map(int, s.split(";")))) for s in nd.road_vertices]
    V2NODE = np.full(n, -1)
    for i, vs in enumerate(NODE_V):
        V2NODE[vs] = i
    CAND = json.loads((WORK / "_candidates.json").read_text())


def _run(i):
    """Dijkstra from node i; return node-level times within the limit and paths to candidates."""
    src = NODE_V[i]
    targets = CAND[str(i)]
    dist, pred, srcs = dijkstra(G, indices=src, min_only=True, limit=DIJKSTRA_LIMIT_S,
                                return_predecessors=True)
    need = [j for j in targets if not np.isfinite(dist[NODE_V[j]].min())]
    if need:   # long LTA hops (e.g. express services on expressways): run without a limit
        dist, pred, srcs = dijkstra(G, indices=src, min_only=True, return_predecessors=True)
    reach = np.where(np.isfinite(dist) & (V2NODE >= 0))[0]
    times = pd.Series(dist[reach]).groupby(V2NODE[reach]).min()
    paths = {}
    for j in targets:
        vs = NODE_V[j]
        t = vs[np.argmin(dist[vs])]
        if not np.isfinite(dist[t]):
            continue
        p = [t]
        while pred[p[-1]] >= 0:
            p.append(pred[p[-1]])
        p = p[::-1]
        length = float(sum(LEN[a, b] for a, b in zip(p[:-1], p[1:])))
        paths[j] = (float(dist[t]), length, p)
    return i, times.index.values.astype(np.int32), times.values.astype(np.float32), paths


def sym_time(tab, tba):
    """Undirected link time: the mean of both directions on ordinary two-way streets.
    When one direction is much slower (one-way systems, no U-turn) the slow direction
    is a detour that a real opposite-direction service avoids by using its own stop on
    another road, so the faster direction is used instead."""
    lo, hi = min(tab, tba), max(tab, tba)
    return lo if hi > ASYM_MAX * lo else (tab + tba) / 2


def lta_pairs(nd):
    st = pd.read_parquet(WORK / "stops_snapped.parquet")
    code2node = st.set_index("BusStopCode").node_id
    rt = load_routes()
    rt["node"] = rt.BusStopCode.map(code2node)
    pairs = {}
    for (svc, d), g in rt.groupby(["ServiceNo", "Direction"]):
        ns = g.node.values
        for a, b in zip(ns[:-1], ns[1:]):
            if a != b:
                key = (min(a, b), max(a, b))
                pairs.setdefault(key, set()).add(f"{svc}-{d}")
    return pairs


def _mins(v):
    try:
        v = int(v)
        return (v // 100) * 60 + v % 100
    except (TypeError, ValueError):
        return np.nan


def calibrate_bus_time(K):
    """Fit bus_time = a * free_flow_road_time per link against LTA's scheduled
    weekday first-bus times (stop-to-stop schedule along each service). Services with
    fewer than 5 stops or implausible ratios (outside 0.8-6) are ignored."""
    st = pd.read_parquet(WORK / "stops_snapped.parquet")
    c2n = st.set_index("BusStopCode").node_id
    T = {}
    for r in K.itertuples():
        T[(r.i, r.j)] = r.time_ij_s; T[(r.j, r.i)] = r.time_ji_s
    rows = []
    for (svc, d), g in load_routes().groupby(["ServiceNo", "Direction"]):
        t = g.WD_FirstBus.map(_mins).values.astype(float)
        if len(g) < 5 or np.isnan(t).any():
            continue
        t = t + 1440 * np.cumsum(np.r_[0, np.diff(t) < -600])     # past midnight
        ns = g.BusStopCode.map(c2n).values
        legs = [(a, b) for a, b in zip(ns[:-1], ns[1:]) if a != b]
        road = sum(T.get(l, np.nan) for l in legs)
        sched = (t[-1] - t[0]) * 60
        if sched > 0 and np.isfinite(road):
            rows.append((sched, road, len(legs)))
    R = pd.DataFrame(rows, columns=["sched_s", "road_s", "legs"])
    R = R[(R.sched_s / R.road_s).between(0.8, 6)]
    # a single robust multiplier (median ratio): it includes dwell, acceleration and
    # traffic implicitly and keeps every link time positive
    a, b = float((R.sched_s / R.road_s).median()), 0.0
    pred = a * R.road_s
    return float(a), float(b), {"services_used": len(R),
                                "median_ratio_sched_to_free_flow": float((R.sched_s / R.road_s).median()),
                                "fit": f"bus_time_s = {a:.3f} * free_flow_s",
                                "source": "LTA weekday first-bus times, first to last stop of each service",
                                "median_abs_pct_error": float((abs(pred - R.sched_s) / R.sched_s).median() * 100)}


def main():
    nd = pd.read_parquet(WORK / "nodes.parquet")
    n = len(nd)
    P = nd[["x", "y"]].values
    tri = Delaunay(P)
    dl = set()
    for s in tri.simplices:
        for a, b in ((s[0], s[1]), (s[1], s[2]), (s[0], s[2])):
            a, b = min(a, b), max(a, b)
            if np.hypot(*(P[a] - P[b])) <= CAND_MAX_M:
                dl.add((int(a), int(b)))
    lta = lta_pairs(nd)
    cand_pairs = dl | set((int(a), int(b)) for a, b in lta)
    print(f"candidates: {len(dl):,} Delaunay, {len(lta):,} LTA, {len(cand_pairs):,} union")
    cand = {str(i): [] for i in range(n)}
    for a, b in cand_pairs:
        cand[str(a)].append(b); cand[str(b)].append(a)
    (WORK / "_candidates.json").write_text(json.dumps(cand))

    T = np.full((n, n), np.inf, dtype=np.float32)
    paths = {}
    workers = max(1, min(10, (os.cpu_count() or 2) - 2))
    with get_context("fork").Pool(workers, initializer=_init) as pool:
        for k, (i, idx, tv, pth) in enumerate(pool.imap_unordered(_run, range(n), chunksize=8)):
            T[i, idx] = tv
            for j, v in pth.items():
                paths[(i, j)] = v
            if k % 250 == 0:
                print(f"  dijkstra {k}/{n}", flush=True)
    np.fill_diagonal(T, 0)
    np.save(WORK / "road_times_limited.npy", T)

    _init()   # load XY in this process for geometry
    rows, geom = [], {}
    S = np.where(np.isfinite(T) & np.isfinite(T.T), (T + T.T) / 2, np.inf)
    for a, b in sorted(cand_pairs):
        if (a, b) not in paths or (b, a) not in paths:
            continue
        tab, lab, pab = paths[(a, b)]
        tba, lba, _ = paths[(b, a)]
        euc = float(np.hypot(*(P[a] - P[b])))
        rows.append(dict(i=a, j=b, time_ij_s=tab, time_ji_s=tba, time_s=sym_time(tab, tba),
                         length_ij_m=lab, length_ji_m=lba, euclid_m=euc,
                         in_delaunay=(a, b) in dl, in_lta=(a, b) in lta,
                         lta_services=";".join(sorted(lta.get((a, b), [])))))
        lat, lon = to_latlon(XY[pab, 0], XY[pab, 1])
        geom[f"{a}-{b}"] = np.round(np.c_[lon, lat], 6).tolist()[:: max(1, len(pab) // 60)] \
            + [[round(float(lon[-1]), 6), round(float(lat[-1]), 6)]]
    E = pd.DataFrame(rows)
    # nodes snapped to (almost) the same road point would get ~0 s links, which the
    # Mumford format reads as "no link": floor each time at the straight-line time at 90 km/h
    # (faster than any road here) and at MIN_LINK_S.
    floor = np.maximum(E.euclid_m / (90 / 3.6), MIN_LINK_S)
    E["time_floored"] = E.time_s < floor
    for c in ("time_ij_s", "time_ji_s"):
        E[c] = np.maximum(E[c], floor)
    E["time_s"] = [sym_time(a, b) for a, b in zip(E.time_ij_s, E.time_ji_s)]
    print(f"candidate links with road paths both ways: {len(E):,}")

    # ---------------------------------------------- prune Delaunay-only links
    E["circuity"] = ((E.length_ij_m + E.length_ji_m) / 2) / E.euclid_m.clip(lower=1)
    detour = np.zeros(len(E), bool)
    for r in E.itertuples():
        via = S[r.i] + S[:, r.j]
        via[[r.i, r.j]] = np.inf
        detour[r.Index] = via.min() <= DETOUR_RATIO * r.time_s
    E["detour_via_other_node"] = detour
    drop = (~E.in_lta) & (detour | (E.circuity > CIRCUITY_MAX))
    E["kept"] = ~drop
    K = E[E.kept].reset_index(drop=True)

    # ---------------------------------------------- make sure the graph is connected
    A = csr_matrix((np.ones(len(K)), (K.i, K.j)), shape=(n, n))
    nc, lab = connected_components(A, directed=False)
    added = 0
    while nc > 1:
        big = np.bincount(lab).argmax()
        # attach every small component through its best dropped candidate link
        cand_e = E[(~E.kept) & ((lab[E.i] != lab[E.j]))].sort_values("time_s")
        if cand_e.empty:
            break
        used = set()
        for r in cand_e.itertuples():
            c = frozenset((lab[r.i], lab[r.j]))
            if c in used:
                continue
            used.add(c)
            E.loc[r.Index, "kept"] = True; added += 1
        K = E[E.kept].reset_index(drop=True)
        A = csr_matrix((np.ones(len(K)), (K.i, K.j)), shape=(n, n))
        nc, lab = connected_components(A, directed=False)
    print(f"street graph: {len(K):,} links ({int(K.in_lta.sum()):,} used by LTA services), "
          f"{added} links re-added for connectivity, components={nc}")
    # ---------------------------------------------- calibrated bus travel times
    a, b, cal = calibrate_bus_time(K)
    for c in ("time_ij_s", "time_ji_s", "time_s"):
        K["free_flow_" + c] = K[c]
        K[c] = a * K[c] + b
    print("bus-time calibration:", cal)
    deg = np.bincount(np.r_[K.i, K.j], minlength=n)
    E.to_parquet(WORK / "street_candidates.parquet", index=False)
    K.drop(columns=["kept"]).to_parquet(WORK / "street_edges.parquet", index=False)
    (WORK / "edge_geometry.json").write_text(json.dumps(
        {f"{r.i}-{r.j}": geom[f"{r.i}-{r.j}"] for r in K.itertuples()}, separators=(",", ":")))
    write_json(WORK / "s03_stats.json", {
        "candidates_delaunay": len(dl), "candidates_lta": len(lta), "links": len(K),
        "links_lta": int(K.in_lta.sum()), "links_delaunay_only": int((~K.in_lta).sum()),
        "dropped_detour": int((drop & E.detour_via_other_node).sum()),
        "dropped_circuity": int((drop & (E.circuity > CIRCUITY_MAX)).sum()),
        "bus_time_calibration": cal,
        "readded_for_connectivity": added, "links_time_floored": int(K.time_floored.sum()), "components": int(nc),
        "degree": {"min": int(deg.min()), "median": float(np.median(deg)), "max": int(deg.max())},
        "link_time_s": K.time_s.describe().round(1).to_dict(),
        "asymmetry_ratio_median": float((K[["time_ij_s", "time_ji_s"]].max(axis=1) /
                                         K[["time_ij_s", "time_ji_s"]].min(axis=1)).median())})
    (WORK / "_candidates.json").unlink()


if __name__ == "__main__":
    main()
