"""Step 5b: zone-based small instances (15-40 zones) built from whole towns.

A town (a 3 km circle of real nodes) is grouped into k zones of real stops, the way
transport planners build traffic analysis zones (and the way Mandl's network was made).
Grouping keeps every trip of the town: trips are summed between zones, and only trips
that start and end in the same zone drop out. Each zone stays tied to real stops.

  python pipeline/s05b_zones.py                  # every type=zonal entry in regions.json
  python pipeline/s05b_zones.py SG-Z15-Yishun    # only the named ones
  python pipeline/s05b_zones.py --custom SG-Z25-Bedok --lat 1.3245 --lon 103.93 --radius-km 3 --zones 25

Method
  1. Town: nodes in the circle; the largest connected part of their street graph.
  2. Zones: weighted k-medoids on street travel time (weights = trips at each node, so
     zones are finer where demand is high), best of ZONE_RESTARTS random starts. Every
     node joins the zone whose medoid it reaches fastest by road, so zones never straddle
     an expressway or river without a road; zones are checked to be connected.
  3. Anchor: each zone is represented by its busiest real node (usually the interchange).
     Coordinates, travel times and route maps use the anchor.
  4. Links: two zones are linked if a street link joins their nodes. The link time is the
     road time between the two anchors over the town's street graph. Links an LTA service
     uses are always kept; others are dropped if a third zone lies on the way
     (detour <= ZONE_DETOUR_RATIO). The road path is stored, so any zone route can be
     expanded back to real stops and roads.
  5. Hourly OD and boundary flows are summed from node level (same writer as s05).
  6. Baseline: the LTA services clipped to the town (as in s05), mapped to zone sequences,
     split at revisits and de-duplicated.

Output: the same files as s05 (so every tool works unchanged) plus zone_members.csv,
geo/zones.geojson and a "zoning" + "quality" section in instance.json.
"""
import argparse
import json
import shutil
import sys
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components, shortest_path
from shapely.geometry import MultiPoint, Point, mapping
from shapely.ops import unary_union, voronoi_diagram

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (INST, DAYS, DEFAULT_WINDOW, to_latlon, write_json,
                    TRANSFER_PENALTY_S, DETOUR_RATIO)
import common
from s05_instances import (select_nodes, baseline_routes, dedupe_routes, write_matrix, geo_line, write_demand,
                           load_context, write_index)

ZONE_RESTARTS = 30
ZONE_DETOUR_RATIO = 1.05
SEED = 20261226


# ---------------------------------------------------------------- clustering
def kmedoids(D, w, k, rng, iters=50):
    """Weighted k-medoids (alternating assignment / medoid update), k-medoids++ start."""
    n = len(D)
    med = [rng.choice(n, p=w / w.sum())]
    for _ in range(1, k):
        dmin = D[:, med].min(1)
        p = w * dmin ** 2
        med.append(rng.choice(n, p=p / p.sum()) if p.sum() > 0 else rng.choice(n))
    med = np.array(med)
    for _ in range(iters):
        lab = D[:, med].argmin(1)
        new = med.copy()
        for c in range(k):
            m = np.where(lab == c)[0]
            if len(m):
                new[c] = m[np.argmin((w[m][:, None] * D[np.ix_(m, m)]).sum(0))]
        if (new == med).all():
            break
        med = new
    lab = D[:, med].argmin(1)
    cost = float((w * D[np.arange(n), med[lab]]).sum())
    return med, lab, cost


def make_contiguous(lab, A, D, med):
    """Re-attach any piece of a zone that is cut off from its medoid to the neighbouring
    zone it reaches fastest (rare: ties in the network Voronoi assignment)."""
    changed = True
    while changed:
        changed = False
        for c in np.unique(lab):
            m = np.where(lab == c)[0]
            sub = A[m][:, m]
            nc, cl = connected_components(sub, directed=False)
            if nc == 1:
                continue
            keep = cl[np.where(m == med[c])[0][0]] if med[c] in m else np.bincount(cl).argmax()
            for v in m[cl != keep]:
                nb = A[v].indices
                opts = [lab[u] for u in nb if lab[u] != c]
                if opts:
                    lab[v] = min(opts, key=lambda z: D[v, med[z]])
                    changed = True
    return lab


# ---------------------------------------------------------------- builder
def build_zonal(reg, ctx, out_root=INST, verbose=True):
    name, k = reg["name"], int(reg["zones"])
    prefix = name.replace("-", "")
    nd, E, od, geom, rt, code2node = (ctx[x] for x in ("nodes", "links", "od", "geom", "routes", "code2node"))

    # 1. town --------------------------------------------------------------------
    inside = select_nodes(nd, reg["town"])
    gids = nd.node_id.values[inside]
    sub = E[np.isin(E.i, gids) & np.isin(E.j, gids)]
    idx = pd.Index(gids)
    A0 = csr_matrix((np.ones(len(sub)), (idx.get_indexer(sub.i), idx.get_indexer(sub.j))), shape=(len(gids),) * 2)
    _, lab0 = connected_components(A0, directed=False)
    dropped = gids[lab0 != np.bincount(lab0).argmax()]
    gids = np.sort(gids[lab0 == np.bincount(lab0).argmax()])
    n = len(gids)
    g2n = {g: q for q, g in enumerate(gids)}
    L = sub[np.isin(sub.i, gids) & np.isin(sub.j, gids)].reset_index(drop=True)
    li, lj = L.i.map(g2n).values, L.j.map(g2n).values
    W = csr_matrix((np.r_[L.time_s, L.time_s], (np.r_[li, lj], np.r_[lj, li])), shape=(n, n))
    A = csr_matrix((np.ones(2 * len(L)), (np.r_[li, lj], np.r_[lj, li])), shape=(n, n))
    D, pred = shortest_path(W, method="D", directed=False, return_predecessors=True)
    in_town = set(gids)
    wd = od[(od.day_type == "weekday")]
    node_trips = (wd.groupby("o").trips.sum().reindex(gids, fill_value=0).values
                  + wd.groupby("d").trips.sum().reindex(gids, fill_value=0).values) / DAYS["weekday"]
    w = node_trips + 1.0

    # 2. zones -------------------------------------------------------------------
    rng = np.random.default_rng(SEED + k + int(sum(gids) % 1000))
    best = None
    for _ in range(ZONE_RESTARTS):
        med, lab, cost = kmedoids(D, w, k, rng)
        if len(np.unique(lab)) == k and (best is None or cost < best[2]):
            best = (med, lab, cost)
    med, lab, cost = best
    lab = make_contiguous(lab.copy(), A, D, med)
    # renumber zones north->south, west->east (stable, readable ids)
    P = nd.set_index("node_id").loc[gids, ["x", "y"]].values
    cen = np.array([P[lab == c].mean(0) for c in range(k)])
    order = np.lexsort((cen[:, 0], -cen[:, 1]))
    remap = np.empty(k, int); remap[order] = np.arange(k)
    zone = remap[lab]

    # 3. anchors -----------------------------------------------------------------
    anchor = np.array([np.where(zone == z)[0][np.argmax(node_trips[zone == z])] for z in range(k)])
    nodes_t = nd.set_index("node_id").loc[gids].reset_index()

    # 4. zone links --------------------------------------------------------------
    za, zb = zone[li], zone[lj]
    cross = za != zb
    pairs = {}
    for q in np.where(cross)[0]:
        a, b = sorted((za[q], zb[q]))
        p = pairs.setdefault((a, b), {"n_node_links": 0, "lta": False, "svc": set()})
        p["n_node_links"] += 1
        if L.in_lta[q]:
            p["lta"] = True
            p["svc"].update(s for s in L.lta_services[q].split(";") if s)
    Z = pd.DataFrame([{"i": a, "j": b, "time_s": D[anchor[a], anchor[b]], "n_node_links": v["n_node_links"],
                       "in_lta": v["lta"], "lta_services": ";".join(sorted(v["svc"]))} for (a, b), v in pairs.items()])
    T = np.full((k, k), np.inf)
    T[Z.i, Z.j] = T[Z.j, Z.i] = Z.time_s
    drop = np.zeros(len(Z), bool)
    for r in Z.itertuples():
        if r.in_lta:
            continue
        via = T[r.i] + T[:, r.j]
        via[[r.i, r.j]] = np.inf
        drop[r.Index] = via.min() <= ZONE_DETOUR_RATIO * r.time_s
    Z["kept"] = ~drop
    while True:   # reconnect if pruning split the zone graph
        K = Z[Z.kept]
        nc, cl = connected_components(csr_matrix((np.ones(len(K)), (K.i, K.j)), shape=(k, k)), directed=False)
        if nc == 1:
            break
        cand = Z[~Z.kept & (cl[Z.i] != cl[Z.j])].sort_values("time_s")
        Z.loc[cand.index[0], "kept"] = True
    Z = Z[Z.kept].drop(columns="kept").sort_values(["i", "j"]).reset_index(drop=True)

    def node_path(a, b):
        p = [b]
        while p[-1] != a:
            p.append(pred[a, p[-1]])
        return p[::-1]
    Z["node_path"] = [" ".join(str(int(gids[v])) for v in node_path(anchor[r.i], anchor[r.j])) for r in Z.itertuples()]

    # 5. demand ------------------------------------------------------------------
    out = out_root / name
    if out.exists():
        shutil.rmtree(out)
    for sd in ("mumford", "demand", "geo"):
        (out / sd).mkdir(parents=True)
    z_of = dict(zip(gids, (int(z) for z in zone)))
    demand = write_demand(out, prefix, od, z_of, k)

    # 6. baseline routes ---------------------------------------------------------
    node_pieces = baseline_routes(rt, code2node, g2n)
    zpieces = []
    for r in node_pieces:
        seq = [int(zone[v]) for v in r["nodes"]]
        cur, k_piece = [], 0
        for z in seq:
            if cur and cur[-1] == z:
                continue
            if z in cur:
                if len(cur) >= 2:
                    zpieces.append({**r, "piece": k_piece, "nodes": cur, "_node_route": r["nodes"]}); k_piece += 1
                cur = [cur[-1], z]
                continue
            cur.append(z)
        if len(cur) >= 2:
            zpieces.append({**r, "piece": k_piece, "nodes": cur, "_node_route": r["nodes"]})
    br = dedupe_routes([{kk: v for kk, v in p.items() if kk != "_node_route"} for p in zpieces])
    lens = np.array([len(r["nodes"]) for r in br]) if br else np.array([2])
    rec = {"n_routes": int(len(br)), "min_route_len": int(max(2, np.floor(np.percentile(lens, 10)))),
           "max_route_len": int(lens.max())}
    with open(out / "baseline_routes.txt", "w") as f:
        f.write(f"# LTA bus network of the town mapped to {k} zones: {len(br)} distinct routes "
                f"({len(zpieces)} service pieces), 0-based zone indices\n")
        f.writelines(" ".join(map(str, r["nodes"])) + "\n" for r in br)
    # compact setting: fewest real LTA routes that together serve every zone (greedy cover)
    # (each added route must share a zone with the routes already chosen, so the compact
    # network is connected and every trip can be served)
    cover, left, served = [], set(range(k)), set()
    while left:
        ok = [q for q in range(len(br)) if q not in cover and (not served or served & set(br[q]["nodes"]))]
        q = max(ok, key=lambda q: (len(left & set(br[q]["nodes"])), len(br[q]["nodes"]), -q), default=None)
        if q is None or not left & set(br[q]["nodes"]):
            break
        cover.append(q); left -= set(br[q]["nodes"]); served |= set(br[q]["nodes"])
    cover.sort()
    with open(out / "baseline_routes_cover.txt", "w") as f:
        f.write(f"# Few LTA routes (connected greedy cover of baseline_routes.txt) serving all {k} zones: "
                f"{len(cover)} routes; route ids {cover}\n")
        f.writelines(" ".join(map(str, br[q]["nodes"])) + "\n" for q in cover)
    with open(out / "baseline_routes_full.txt", "w") as f:
        f.writelines(" ".join(map(str, r["nodes"])) + "\n" for r in zpieces)
    pd.DataFrame([{"route": q, "service": r["service"], "direction": r["direction"], "piece": r["piece"],
                   "n_nodes": len(r["nodes"]), "also_serves": ";".join(r["services"][1:]),
                   "nodes": " ".join(map(str, r["nodes"]))} for q, r in enumerate(br)]) \
        .to_csv(out / "baseline_routes.csv", index=False)

    # 7. tables -------------------------------------------------------------------
    rows, members = [], []
    for z in range(k):
        m = np.where(zone == z)[0]
        a = anchor[z]
        stops = sorted(";".join(nodes_t.stops.values[m]).split(";"))
        cx, cy = P[m].mean(0)
        clat, clon = to_latlon(cx, cy)
        reach = D[a, m].max() / 60
        rows.append({"idx": z, "anchor_global_id": int(gids[a]), "name": nodes_t.name.values[a],
                     "road": nodes_t.road.values[a], "lat": nodes_t.lat.values[a], "lon": nodes_t.lon.values[a],
                     "x": P[a, 0], "y": P[a, 1], "centroid_lat": float(clat), "centroid_lon": float(clon),
                     "n_nodes": len(m), "n_stops": len(stops), "stops": ";".join(stops),
                     "member_global_ids": ";".join(str(int(gids[v])) for v in m),
                     "is_hub": bool(nodes_t.is_hub.values[m].any()),
                     "n_services": int(rt[rt.BusStopCode.isin(stops)].ServiceNo.nunique()),
                     "trips_per_weekday": round(float(node_trips[m].sum()), 1),
                     "max_time_to_anchor_min": round(float(reach), 2)})
        for v in m:
            for c in nodes_t.stops.values[v].split(";"):
                members.append({"zone": z, "global_node_id": int(gids[v]), "stop_code": c,
                                "node_name": nodes_t.name.values[v], "is_anchor": bool(v == a)})
    Zn = pd.DataFrame(rows)
    Zn.round({"lat": 6, "lon": 6, "x": 2, "y": 2, "centroid_lat": 6, "centroid_lon": 6}).to_csv(out / "nodes.csv", index=False)
    pd.DataFrame(members).to_csv(out / "zone_members.csv", index=False)
    Z.round({"time_s": 3}).to_csv(out / "links.csv", index=False)
    with open(out / "mumford" / f"{prefix}Coords.txt", "w") as f:
        f.write(f"{k}\n" + "".join(f"{x:.2f} {y:.2f}\n" for x, y in Zn[["x", "y"]].values))
    TT = np.full((k, k), np.inf)
    TT[Z.i, Z.j] = TT[Z.j, Z.i] = Z.time_s / 60
    np.fill_diagonal(TT, 0)
    write_matrix(out / "mumford" / f"{prefix}TravelTimes.txt", TT, "%.4f")

    # 8. geometry ----------------------------------------------------------------
    def node_line(path_gids):
        pts = []
        for a, b in zip(path_gids[:-1], path_gids[1:]):
            g = geom[f"{min(a, b)}-{max(a, b)}"]
            g = g if a < b else g[::-1]
            pts += g if not pts else g[1:]
        return pts
    zpath = {(r.i, r.j): list(map(int, r.node_path.split())) for r in Z.itertuples()}

    def route_line(zs):
        pts = []
        for a, b in zip(zs[:-1], zs[1:]):
            p = zpath.get((a, b)) or zpath[(b, a)][::-1]
            seg = node_line(p)
            pts += seg if not pts else seg[1:]
        return pts
    vor = voronoi_diagram(MultiPoint([tuple(p) for p in P]), envelope=MultiPoint(P).buffer(2000).envelope)
    area = unary_union([Point(p).buffer(350) for p in P])
    cells = {}
    for poly in vor.geoms:
        hit = [q for q in range(n) if poly.contains(Point(P[q]))]
        if hit:
            cells.setdefault(zone[hit[0]], []).append(poly.intersection(area))
    fc = lambda feats: {"type": "FeatureCollection", "features": feats}

    def to_wgs(g):
        def ring(c):
            la, lo = to_latlon(np.array(c)[:, 0], np.array(c)[:, 1])
            return [[round(float(x), 6), round(float(y), 6)] for x, y in zip(lo, la)]
        gm = mapping(g.simplify(15))
        polys = [gm["coordinates"]] if gm["type"] == "Polygon" else gm["coordinates"]
        return {"type": "MultiPolygon", "coordinates": [[ring(r) for r in pg] for pg in polys]}
    (out / "geo" / "zones.geojson").write_text(json.dumps(fc([
        {"type": "Feature", "properties": {"idx": z, "name": Zn.name[z], "n_stops": int(Zn.n_stops[z])},
         "geometry": to_wgs(unary_union(cells[z]))} for z in range(k)]), separators=(",", ":")))
    (out / "geo" / "nodes.geojson").write_text(json.dumps(fc([
        {"type": "Feature", "properties": {"idx": int(r.idx), "name": r.name, "stops": r.stops, "anchor": True},
         "geometry": {"type": "Point", "coordinates": [round(r.lon, 6), round(r.lat, 6)]}} for r in Zn.itertuples()]),
        separators=(",", ":")))
    (out / "geo" / "links.geojson").write_text(json.dumps(fc([
        geo_line(node_line(zpath[(r.i, r.j)]), {"i": int(r.i), "j": int(r.j), "time_s": round(r.time_s, 1),
                                               "in_lta": bool(r.in_lta)}) for r in Z.itertuples()]), separators=(",", ":")))
    (out / "geo" / "baseline_routes.geojson").write_text(json.dumps(fc([
        geo_line(route_line(r["nodes"]), {"route": q, "service": r["service"], "n_nodes": len(r["nodes"])})
        for q, r in enumerate(br)]), separators=(",", ":")))

    # 9. quality report ------------------------------------------------------------
    Dz = shortest_path(csr_matrix((Z.time_s, (Z.i, Z.j)), shape=(k, k)), method="D", directed=False)
    node_t = sum(D[a, b] + D[b, a] for p in zpieces for a, b in zip(p["_node_route"][:-1], p["_node_route"][1:]))
    zone_t = sum(Dz[a, b] + Dz[b, a] for p in zpieces for a, b in zip(p["nodes"][:-1], p["nodes"][1:]))
    contiguous = all(connected_components(A[np.where(zone == z)[0]][:, np.where(zone == z)[0]], directed=False)[0] == 1
                     for z in range(k))
    sd = demand["periods"][DEFAULT_WINDOW]
    town_int = sd["internal_trips_per_day"] + sd["intra_trips_per_day"]
    quality = {
        "town_internal_share": sd["internal_share_of_trips_touching_region"],
        "intra_zone_share_of_town_trips": round(sd["intra_trips_per_day"] / max(town_int, 1e-9), 4),
        "kept_share_of_trips_touching_town": sd["kept_share_of_trips_touching_region"],
        "real_stops_mapped": int(Zn.n_stops.sum()),
        "real_nodes_mapped": int(n), "town_nodes_dropped_disconnected": [int(g) for g in dropped],
        "zones_contiguous": bool(contiguous),
        "nodes_per_zone": {"min": int(Zn.n_nodes.min()), "median": float(Zn.n_nodes.median()), "max": int(Zn.n_nodes.max())},
        "max_time_to_anchor_min": float(Zn.max_time_to_anchor_min.max()),
        "baseline_route_time_ratio_zone_vs_stop_level": round(float(zone_t / max(node_t, 1e-9)), 4),
        "town_lta_links_inside_zones_share": round(float((~cross & L.in_lta.values).sum() / max(L.in_lta.sum(), 1)), 4),
    }
    (out / "holliday_eval.yaml").write_text(
        f"# Install with: python tools/install_holliday_cfgs.py --holliday-dir <repo>\n"
        f"csv: true\nn_routes: {rec['n_routes']}\nmin_route_len: {rec['min_route_len']}\n"
        f"max_route_len: {rec['max_route_len']}\ndataset:\n  type: mumford\n"
        f"  path: <SG-Transit-Bench>/data/instances/{name}/mumford\n  city: {prefix}\n  scale_dynamically: false\n")
    deg = np.bincount(np.r_[Z.i, Z.j], minlength=k)
    meta = {
        "name": name, "kind": "zonal", "file_prefix": prefix, "region": reg["town"] | {"zones": k},
        "n_nodes": k, "n_stops": int(Zn.n_stops.sum()), "n_links": int(len(Z)), "n_links_lta": int(Z.in_lta.sum()),
        "nodes_dropped_disconnected": [],
        "degree": {"min": int(deg.min()), "mean": round(float(deg.mean()), 2), "max": int(deg.max())},
        "extent_km": {"x": round(float(np.ptp(Zn.x)) / 1000, 2), "y": round(float(np.ptp(Zn.y)) / 1000, 2)},
        "demand": demand,
        "baseline": {"n_routes": len(br), "n_service_pieces": len(zpieces),
                     "services": int(len({r["service"] for r in br})),
                     "route_len": {"min": int(lens.min()), "median": float(np.median(lens)), "max": int(lens.max())}},
        "recommended": rec,
        "recommended_compact": {"n_routes": len(cover), "min_route_len": rec["min_route_len"],
                                "max_route_len": rec["max_route_len"],
                                "note": "few real LTA routes forming a connected network that serves every zone "
                                        "(baseline_routes_cover.txt, greedy); a Mandl-like, harder setting"},
        "zoning": {"method": "weighted k-medoids on street travel time (weights = weekday trips per node), "
                             "network-Voronoi assignment, busiest node as anchor",
                   "restarts": ZONE_RESTARTS, "seed": SEED, "detour_ratio": ZONE_DETOUR_RATIO,
                   "town_nodes": int(n), "objective_trip_weighted_seconds": round(cost, 1)},
        "quality": quality,
        "evaluation": {"transfer_penalty_s": TRANSFER_PENALTY_S, "symmetric_routes": True,
                       "mean_stop_time_s": common.MEAN_STOP_TIME_S},
        "units": {"coords": "SVY21 / EPSG:3414 metres (zone anchor)", "travel_times_txt": "minutes",
                  "links_csv": "seconds", "demand": "see the demand section (o, d are zones)"},
        "sources": {"lta": "LTA DataMall bus stops, routes and passenger volume by OD (2026-09)",
                    "osm": common.OSM_PBF.name},
    }
    write_json(out / "instance.json", meta)
    if verbose:
        print(f"{name}: {k} zones from {n} town nodes ({int(Zn.n_stops.sum())} stops), {len(Z)} links, "
              f"{len(br)} LTA routes; kept {100 * quality['kept_share_of_trips_touching_town']:.1f}% of trips touching "
              f"the town, {100 * quality['intra_zone_share_of_town_trips']:.1f}% of town trips intra-zone; "
              f"route time ratio {quality['baseline_route_time_ratio_zone_vs_stop_level']:.3f}; "
              f"contiguous={contiguous}")
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*")
    ap.add_argument("--custom"); ap.add_argument("--lat", type=float); ap.add_argument("--lon", type=float)
    ap.add_argument("--radius-km", type=float, default=3.0); ap.add_argument("--zones", type=int)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    ctx = load_context()
    out_root = Path(a.out) if a.out else INST
    if a.custom:
        build_zonal({"name": a.custom, "type": "zonal", "zones": a.zones,
                     "town": {"type": "circle", "lat": a.lat, "lon": a.lon, "radius_km": a.radius_km}}, ctx, out_root)
        return
    regs = [r for r in json.loads((Path(__file__).parent / "regions.json").read_text())["instances"]
            if r["type"] == "zonal" and (not a.names or r["name"] in a.names)]
    for r in regs:
        build_zonal(r, ctx, out_root)
    write_index(out_root)


if __name__ == "__main__":
    main()
