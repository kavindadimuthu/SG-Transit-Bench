"""Step 2: densify the road graph, snap every LTA bus stop to it, and merge stops into nodes.

Merging rules (see common.py for thresholds):
  * opposite-side pairs: Singapore stop codes on two sides of a road usually share the
    first four digits and have last digits that sum to 10 (e.g. 57071 / 57079). Each
    stop is paired with its nearest such partner if closer than PAIR_MAX_M.
  * any two stops closer than CLUSTER_MAX_M are merged (split berths, kerbside pairs).
Outputs (data/work): road_graph.npz, stops_snapped.parquet, nodes.parquet, s02_stats.json
"""
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree
from common import (WORK, DENSIFY_M, PAIR_MAX_M, CLUSTER_MAX_M, MAX_SNAP_M,
                    load_stops, load_routes, to_xy, to_latlon, write_json)


class DSU:
    def __init__(self, n):
        self.p = np.arange(n)

    def find(self, a):
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)


def densify(seg, nodes):
    pos = nodes.set_index("osm_id")[["x", "y"]]
    vid = {o: i for i, o in enumerate(nodes.osm_id.values)}
    XY = [nodes[["x", "y"]].values]
    n_next = len(nodes)
    A, B, T, L, H = [], [], [], [], []
    hw_codes = {h: i for i, h in enumerate(sorted(seg.highway.unique()))}
    pa, pb = pos.loc[seg.u].values, pos.loc[seg.v].values
    k_all = np.maximum(1, np.ceil(seg.length_m.values / DENSIFY_M).astype(int))
    # midpoints are shared between the two directions of a two-way road
    mid = {}
    for i, r in enumerate(seg.itertuples(index=False)):
        k = k_all[i]
        ua, ub = vid[r.u], vid[r.v]
        key = (min(r.u, r.v), max(r.u, r.v))
        if k > 1:
            if key not in mid:
                lo, hi = (pa[i], pb[i]) if r.u < r.v else (pb[i], pa[i])
                f = np.arange(1, k)[:, None] / k
                pts = lo + (hi - lo) * f
                mid[key] = np.arange(n_next, n_next + k - 1)
                XY.append(pts)
                n_next += k - 1
            m = mid[key] if r.u < r.v else mid[key][::-1]
            chain = np.r_[ua, m, ub]
        else:
            chain = np.array([ua, ub])
        A.append(chain[:-1]); B.append(chain[1:])
        T.append(np.full(k, r.time_s / k)); L.append(np.full(k, r.length_m / k))
        H.append(np.full(k, hw_codes[r.highway], dtype=np.int16))
    return (np.vstack(XY), np.concatenate(A), np.concatenate(B), np.concatenate(T),
            np.concatenate(L), np.concatenate(H), hw_codes)


def main():
    seg = pd.read_parquet(WORK / "road_segments.parquet")
    nodes = pd.read_parquet(WORK / "road_nodes.parquet")
    XY, A, B, T, L, H, hw_codes = densify(seg, nodes)
    print(f"densified road graph: {len(XY):,} vertices, {len(A):,} directed edges")
    np.savez_compressed(WORK / "road_graph.npz", xy=XY, a=A, b=B, t=T, l=L, h=H,
                        hw_names=np.array(sorted(hw_codes, key=hw_codes.get)))

    # ------------------------------------------------------------ snap stops
    st = load_stops()
    rt = load_routes()
    st["x"], st["y"] = to_xy(st.Latitude.values, st.Longitude.values)
    service = hw_codes["service"]
    nonserv = np.zeros(len(XY), bool)
    nonserv[A[H != service]] = True
    nonserv[B[H != service]] = True
    cand = np.where(nonserv)[0]
    d1, j1 = cKDTree(XY[cand]).query(st[["x", "y"]].values)
    d2, j2 = cKDTree(XY).query(st[["x", "y"]].values)
    is_hub = st.Description.str.contains(r"\b(?:Int|Ter|Interchange|Terminal)\b", regex=True).values
    st["road_vertex"] = np.where(is_hub, j2, cand[j1])
    st["snap_dist_m"] = np.where(is_hub, d2, d1)
    # a stop far from any non-service road (e.g. inside a depot) may use a service road
    far = (~is_hub) & (d1 > MAX_SNAP_M) & (d2 < d1)
    st.loc[far, "road_vertex"] = j2[far]
    st.loc[far, "snap_dist_m"] = d2[far]
    st["is_hub"] = is_hub
    st["snap_flag"] = st.snap_dist_m > MAX_SNAP_M
    n_services = rt.groupby("BusStopCode").ServiceNo.nunique()
    st["n_services"] = st.BusStopCode.map(n_services).fillna(0).astype(int)

    # ------------------------------------------------------------ merge into nodes
    n = len(st)
    dsu = DSU(n)
    P = st[["x", "y"]].values
    tree = cKDTree(P)
    code = st.BusStopCode.values
    pairs_merged = 0
    # mutual-nearest partner rule for code pairs
    best = {}
    for i, j in tree.query_pairs(PAIR_MAX_M):
        ci, cj = code[i], code[j]
        if ci[:4] != cj[:4] or int(ci[4]) + int(cj[4]) != 10 or ci[4] == "5":
            continue
        dij = float(np.hypot(P[i, 0] - P[j, 0], P[i, 1] - P[j, 1]))
        for a, b in ((i, j), (j, i)):
            if a not in best or dij < best[a][1]:
                best[a] = (b, dij)
    for a, (b, _) in best.items():
        if best.get(b, (None,))[0] == a and a < b:
            dsu.union(a, b); pairs_merged += 1
    close_merged = 0
    for i, j in tree.query_pairs(CLUSTER_MAX_M):
        if dsu.find(i) != dsu.find(j):
            dsu.union(i, j); close_merged += 1
    roots = np.array([dsu.find(i) for i in range(n)])
    # node ids ordered by (rounded) position so they are stable and spatially coherent
    grp = pd.DataFrame({"root": roots, "x": st.x, "y": st.y}).groupby("root")[["x", "y"]].mean()
    grp = grp.sort_values(["y", "x"], ascending=[False, True])
    grp["node_id"] = np.arange(len(grp))
    st["node_id"] = grp.node_id.reindex(roots).values

    def node_name(g):
        g = g.sort_values(["is_hub", "n_services"], ascending=False)
        return g.Description.iloc[0]
    rows = []
    for nid, g in st.groupby("node_id"):
        x, y = g.x.mean(), g.y.mean()
        lat, lon = to_latlon(x, y)
        rows.append(dict(node_id=nid, name=node_name(g), road=g.RoadName.iloc[0],
                         lat=float(lat), lon=float(lon), x=x, y=y, n_stops=len(g),
                         stops=";".join(sorted(g.BusStopCode)),
                         road_vertices=";".join(map(str, sorted(set(g.road_vertex)))),
                         is_hub=bool(g.is_hub.any()),
                         n_services=int(rt[rt.BusStopCode.isin(g.BusStopCode)].ServiceNo.nunique()),
                         max_snap_m=float(g.snap_dist_m.max())))
    nd = pd.DataFrame(rows)
    st.to_parquet(WORK / "stops_snapped.parquet", index=False)
    nd.to_parquet(WORK / "nodes.parquet", index=False)
    stats = {"stops": n, "nodes": len(nd), "opposite_pairs_merged": pairs_merged,
             "proximity_merges": close_merged,
             "nodes_by_size": nd.n_stops.value_counts().sort_index().to_dict(),
             "snap_dist_m": st.snap_dist_m.describe()[["50%", "75%", "max"]].round(1).to_dict(),
             "stops_snap_flagged": int(st.snap_flag.sum()),
             "flagged_codes": st.loc[st.snap_flag, "BusStopCode"].tolist()}
    write_json(WORK / "s02_stats.json", stats)
    print({k: v for k, v in stats.items() if k != "flagged_codes"})


if __name__ == "__main__":
    main()
