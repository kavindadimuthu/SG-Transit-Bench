"""Step 5: cut benchmark instances out of the island-wide node graph.

  python pipeline/s05_instances.py                 # every instance in regions.json
  python pipeline/s05_instances.py SG-S-Yishun     # only the named ones
  python pipeline/s05_instances.py --custom NAME --lat 1.35 --lon 103.94 --radius-km 2
  python pipeline/s05_instances.py --custom NAME --polygon region.geojson

Each instance folder holds:
  mumford/<P>Coords.txt, <P>TravelTimes.txt, <P>Demand.txt   (Mumford format; P = name
      without dashes). Coordinates are SVY21 metres, travel times minutes, demand
      average trips per day on weekdays (window weekday_daily).
  nodes.csv, links.csv            local node table and undirected street links
  demand/od_hourly.csv.gz         hourly OD base layer: day_type, hour, o, d, trips_month;
                                  any other OD matrix is a window of it (sgtb.od)
  demand/boundary_hourly.csv      per node and hour, trips to / from outside the region
  baseline_routes.txt/.csv        the LTA network clipped to the region
  geo/*.geojson                   nodes, links and baseline routes for mapping
  holliday_eval.yaml              config for Holliday et al.'s code (cfg/eval/)
  instance.json                   metadata, statistics and recommended constraints
"""
import argparse
import json
import shutil
import sys
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import (ROOT, WORK, INST, DAYS, PERIODS, DEFAULT_WINDOW, OD_MONTH, to_xy, load_routes,
                    write_json, TRANSFER_PENALTY_S)
import common
from sgtb import od as sod


def select_nodes(nd, reg):
    if reg["type"] == "all":
        return np.ones(len(nd), bool)
    if reg["type"] == "circle":
        x, y = to_xy(reg["lat"], reg["lon"])
        return np.hypot(nd.x - x, nd.y - y) <= reg["radius_km"] * 1000
    if reg["type"] == "polygon":
        from shapely.geometry import Polygon, Point
        poly = Polygon(reg["coords"])
        return np.array([poly.contains(Point(lo, la)) for la, lo in zip(nd.lat, nd.lon)])
    raise ValueError(reg["type"])


def baseline_routes(rt, code2node, g2l):
    """LTA services clipped to the region, as sequences of local node ids.

    * stops are mapped to nodes; consecutive repeats (both sides of a merged pair) collapse;
    * a service is split wherever it leaves the region;
    * a piece is split again where it would revisit a node (loops), so no route repeats a stop;
    * for two-direction services only direction 1 is kept, because routes are evaluated
      symmetrically (direction 2 is, after merging opposite stops, nearly its reverse);
    * pieces with fewer than 2 nodes are dropped.
    """
    out = []
    dirs = rt.groupby("ServiceNo").Direction.nunique()
    for (svc, d), g in rt.groupby(["ServiceNo", "Direction"], sort=False):
        if dirs[svc] > 1 and d != 1:
            continue
        seq = [g2l.get(code2node[c], -1) for c in g.BusStopCode]
        pieces, cur = [], []
        for v in seq:
            if v < 0:
                if len(cur) >= 2:
                    pieces.append(cur)
                cur = []
                continue
            if cur and cur[-1] == v:
                continue
            if v in cur:
                if len(cur) >= 2:
                    pieces.append(cur)
                cur = [cur[-1], v]
                continue
            cur.append(v)
        if len(cur) >= 2:
            pieces.append(cur)
        for k, p in enumerate(pieces):
            out.append({"service": svc, "direction": int(d), "piece": k, "nodes": p})
    return out


def _contained(a, b):
    """True if route a is a contiguous piece of b (either direction)."""
    if len(a) > len(b):
        return False
    sa, sr = " ".join(map(str, a)), " ".join(map(str, a[::-1]))
    sb = " " + " ".join(map(str, b)) + " "
    return f" {sa} " in sb or f" {sr} " in sb


def dedupe_routes(br):
    """Merge routes that are identical to, or a contiguous piece of, a longer route
    (either direction). Under symmetric, frequency-free evaluation such routes add
    operating time but no new direct connection. Returns the kept routes, each with the
    list of services it stands for."""
    order = sorted(range(len(br)), key=lambda k: -len(br[k]["nodes"]))
    kept = []
    for k in order:
        r = br[k]
        host = next((h for h in kept if _contained(r["nodes"], h["nodes"])), None)
        if host is None:
            kept.append({**r, "services": [f"{r['service']}-{r['direction']}"]})
        else:
            host["services"].append(f"{r['service']}-{r['direction']}")
    return sorted(kept, key=lambda r: (r["service"], r["piece"]))


def write_matrix(path, M, fmt):
    with open(path, "w") as f:
        for row in M:
            f.write(" ".join("inf" if not np.isfinite(v) else (fmt % v) for v in row) + "\n")


def write_demand(out, prefix, od, node2local, n):
    """Write the demand files of an instance and return its instance.json demand section.

    od          island-wide hourly OD (day_type, hour, o, d, trips) on global node ids
    node2local  global node id -> local index; several nodes may share one index (zones):
                their trips are summed, and trips that start and end at the same local
                index are dropped (counted as intra_trips_per_day)
    """
    L = np.full(int(max(od.o.max(), od.d.max(), max(node2local)) + 1), -1, np.int64)
    L[list(node2local)] = list(node2local.values())
    lo, ld = L[od.o.values], L[od.d.values]
    cols = {"day_type": od.day_type.values, "hour": od.hour.values, "trips": od.trips.values}
    inside = (lo >= 0) & (ld >= 0)
    keep = inside & (lo != ld)
    h = (pd.DataFrame({**{k: v[keep] for k, v in cols.items()}, "o": lo[keep], "d": ld[keep]})
         .groupby(["day_type", "hour", "o", "d"], as_index=False).trips.sum()
         .rename(columns={"trips": "trips_month"}))
    h["day_type"] = pd.Categorical(h.day_type, categories=list(DAYS))
    h = h.sort_values(["day_type", "hour", "o", "d"])
    h.to_csv(out / "demand" / "od_hourly.csv.gz", index=False,
             compression={"method": "gzip", "compresslevel": 6, "mtime": 0})
    # trips leaving / entering the region, per local index and hour
    side = lambda m, idx, col: (pd.DataFrame({"day_type": cols["day_type"][m], "hour": cols["hour"][m],
                                              "idx": idx[m], col: cols["trips"][m]})
                                .groupby(["day_type", "hour", "idx"]).sum())
    b = pd.concat([side((lo >= 0) & (ld < 0), lo, "to_outside_month"),
                   side((lo < 0) & (ld >= 0), ld, "from_outside_month")], axis=1).fillna(0).astype(np.int64)
    b = b.reset_index()[["idx", "day_type", "hour", "to_outside_month", "from_outside_month"]]
    b.sort_values(["idx", "day_type", "hour"]).to_csv(out / "demand" / "boundary_hourly.csv", index=False)
    # totals per (day type, hour), then per predefined period
    intra = pd.DataFrame({k: v[inside & (lo == ld)] for k, v in cols.items()})
    per_h = pd.concat([h.groupby(["day_type", "hour"], observed=True).trips_month.sum().rename("kept"),
                       intra.groupby(["day_type", "hour"]).trips.sum().rename("intra"),
                       b.groupby(["day_type", "hour"])[["to_outside_month", "from_outside_month"]].sum()],
                      axis=1).fillna(0)
    periods = {}
    for name, (day, s0, s1) in PERIODS.items():
        w = sod.Window(day, s0, s1)
        x = per_h.loc[[(day, hr) for hr in w.hours if (day, hr) in per_h.index]].sum() / DAYS[day]
        touching = x.kept + x.intra + x.to_outside_month + x.from_outside_month
        pairs = h[(h.day_type == day) & h.hour.between(s0, s1 - 1)][["o", "d"]].drop_duplicates()
        periods[name] = {"day_type": day, "start": s0, "end": s1,
                         "internal_trips_per_day": round(float(x.kept), 1),
                         "internal_trips_per_hour": round(float(x.kept) / w.length_h, 1),
                         "od_pairs": int(len(pairs)),
                         "intra_trips_per_day": round(float(x.intra), 1),
                         "trips_to_outside_per_day": round(float(x.to_outside_month), 1),
                         "trips_from_outside_per_day": round(float(x.from_outside_month), 1),
                         "internal_share_of_trips_touching_region":
                             round(float((x.kept + x.intra) / max(touching, 1e-9)), 4),
                         "kept_share_of_trips_touching_region": round(float(x.kept / max(touching, 1e-9)), 4)}
    # the one Mumford demand matrix: the default window, trips per day
    sod.write_mumford(sod.to_matrix(sod.aggregate(h, DEFAULT_WINDOW, DAYS), n), out / "mumford" / f"{prefix}Demand.txt")
    return {
        "source": f"LTA DataMall passenger volume by origin-destination bus stops, {OD_MONTH}",
        "base_file": "demand/od_hourly.csv.gz",
        "base_columns": "day_type (weekday | weekend = weekends and public holidays), hour (tap-in hour 0-23), "
                        "o, d (local indices, o != d), trips_month (total trips in the month)",
        "boundary_file": "demand/boundary_hourly.csv",
        "month": OD_MONTH, "days": DAYS,
        "windows": "any <day_type>:<start>-<end> in whole hours; predefined periods below (sgtb.od)",
        "units": {"per_day": "average trips per day of the day type inside the window",
                  "per_hour": "per_day / window length in hours",
                  "month": "total trips in the month inside the window"},
        "default_window": DEFAULT_WINDOW,
        "mumford_demand": {"window": DEFAULT_WINDOW, "unit": "per_day"},
        "periods": periods,
    }


def geo_line(coords, props):
    return {"type": "Feature", "properties": props,
            "geometry": {"type": "LineString", "coordinates": coords}}


def build(reg, ctx, out_root=INST, verbose=True):
    name = reg["name"]
    prefix = name.replace("-", "")
    nd, E, od, geom, rt, code2node = (ctx[k] for k in ("nodes", "links", "od", "geom", "routes", "code2node"))
    inside = select_nodes(nd, reg)
    gids = nd.node_id.values[inside]
    sub = E[np.isin(E.i, gids) & np.isin(E.j, gids)]
    # keep the largest connected piece (an induced subgraph can split along the boundary)
    idx = pd.Index(gids)
    A = csr_matrix((np.ones(len(sub)), (idx.get_indexer(sub.i), idx.get_indexer(sub.j))),
                   shape=(len(gids), len(gids)))
    nc, lab = connected_components(A, directed=False)
    big = np.bincount(lab).argmax()
    dropped = gids[lab != big]
    gids = np.sort(gids[lab == big])
    g2l = {g: k for k, g in enumerate(gids)}
    n = len(gids)
    nodes = nd.set_index("node_id").loc[gids].reset_index()
    nodes.insert(0, "idx", np.arange(n))
    links = sub[np.isin(sub.i, gids) & np.isin(sub.j, gids)].copy()
    links["global_i"], links["global_j"] = links.i, links.j
    links["i"], links["j"] = links.global_i.map(g2l), links.global_j.map(g2l)
    swap = links.i > links.j
    links.loc[swap, ["i", "j"]] = links.loc[swap, ["j", "i"]].values
    links = links.sort_values(["i", "j"]).reset_index(drop=True)

    out = out_root / name
    if out.exists():
        shutil.rmtree(out)
    for sd in ("mumford", "demand", "geo"):
        (out / sd).mkdir(parents=True)

    # ---------------------------------------------------------------- street graph
    T = np.full((n, n), np.inf)
    T[links.i, links.j] = links.time_s / 60
    T[links.j, links.i] = links.time_s / 60
    np.fill_diagonal(T, 0)
    with open(out / "mumford" / f"{prefix}Coords.txt", "w") as f:
        f.write(f"{n}\n")
        for x, y in nodes[["x", "y"]].values:
            f.write(f"{x:.2f} {y:.2f}\n")
    write_matrix(out / "mumford" / f"{prefix}TravelTimes.txt", T, "%.4f")

    # ---------------------------------------------------------------- demand
    demand = write_demand(out, prefix, od, dict(zip(gids, range(n))), n)

    # ---------------------------------------------------------------- baseline routes
    br_full = baseline_routes(rt, code2node, g2l)
    br = dedupe_routes(br_full)
    with open(out / "baseline_routes_full.txt", "w") as f:
        f.write(f"# LTA bus network clipped to {name}, one line per service piece before "
                f"de-duplication: {len(br_full)} routes\n")
        for r in br_full:
            f.write(" ".join(map(str, r["nodes"])) + "\n")
    lens = np.array([len(r["nodes"]) for r in br]) if br else np.array([2])
    rec = {"n_routes": int(len(br)),
           "min_route_len": int(max(2, np.floor(np.percentile(lens, 10)))),
           "max_route_len": int(lens.max())}
    with open(out / "baseline_routes.txt", "w") as f:
        f.write(f"# LTA bus network clipped to {name}: {len(br)} distinct routes "
                f"({len(br_full)} service pieces), 0-based node indices\n")
        for r in br:
            f.write(" ".join(map(str, r["nodes"])) + "\n")
    pd.DataFrame([{"route": k, "service": r["service"], "direction": r["direction"],
                   "piece": r["piece"], "n_nodes": len(r["nodes"]),
                   "also_serves": ";".join(r["services"][1:]),
                   "nodes": " ".join(map(str, r["nodes"]))} for k, r in enumerate(br)]) \
        .to_csv(out / "baseline_routes.csv", index=False)

    # ---------------------------------------------------------------- tables & geojson
    nodes_out = nodes[["idx", "node_id", "name", "road", "lat", "lon", "x", "y", "n_stops",
                       "stops", "is_hub", "n_services", "max_snap_m"]].rename(columns={"node_id": "global_id"})
    nodes_out.round({"lat": 6, "lon": 6, "x": 2, "y": 2, "max_snap_m": 1}).to_csv(out / "nodes.csv", index=False)
    links_out = links[["i", "j", "global_i", "global_j", "time_s", "time_ij_s", "time_ji_s",
                       "length_ij_m", "length_ji_m", "euclid_m", "in_lta", "in_delaunay", "lta_services"]]
    links_out.round(2).to_csv(out / "links.csv", index=False)
    fc = lambda feats: {"type": "FeatureCollection", "features": feats}
    (out / "geo" / "nodes.geojson").write_text(json.dumps(fc([
        {"type": "Feature", "properties": {"idx": int(r.idx), "name": r.name, "stops": r.stops,
                                           "is_hub": bool(r.is_hub), "n_services": int(r.n_services)},
         "geometry": {"type": "Point", "coordinates": [round(r.lon, 6), round(r.lat, 6)]}}
        for r in nodes_out.itertuples()]), separators=(",", ":")))
    link_geo = {}
    for r in links.itertuples():
        g = geom[f"{min(r.global_i, r.global_j)}-{max(r.global_i, r.global_j)}"]
        link_geo[(r.i, r.j)] = g if r.global_i < r.global_j else g  # stored i<j globally
    (out / "geo" / "links.geojson").write_text(json.dumps(fc([
        geo_line(link_geo[(r.i, r.j)], {"i": int(r.i), "j": int(r.j), "time_s": round(r.time_s, 1),
                                        "in_lta": bool(r.in_lta)}) for r in links.itertuples()]),
        separators=(",", ":")))

    def route_coords(ns):
        pts = []
        for a, b in zip(ns[:-1], ns[1:]):
            ga, gb = gids[a], gids[b]
            g = geom.get(f"{min(ga, gb)}-{max(ga, gb)}")
            if g is None:
                g = [[nodes.lon[a], nodes.lat[a]], [nodes.lon[b], nodes.lat[b]]]
            elif ga > gb:
                g = g[::-1]
            pts += g if not pts else g[1:]
        return pts
    (out / "geo" / "baseline_routes.geojson").write_text(json.dumps(fc([
        geo_line(route_coords(r["nodes"]), {"route": k, "service": r["service"],
                                            "direction": r["direction"], "n_nodes": len(r["nodes"])})
        for k, r in enumerate(br)]), separators=(",", ":")))

    # ---------------------------------------------------------------- configs & metadata
    (out / "holliday_eval.yaml").write_text(
        f"# Install with: python tools/install_holliday_cfgs.py --holliday-dir <repo>\n"
        f"# (it writes cfg/eval/{name.lower()}.yaml with the absolute path filled in), then e.g.\n"
        f"#   python learning/eval_route_generator.py +model.weights=W.pt +eval={name.lower()}\n"
        f"csv: true\nn_routes: {rec['n_routes']}\nmin_route_len: {rec['min_route_len']}\n"
        f"max_route_len: {rec['max_route_len']}\ndataset:\n  type: mumford\n"
        f"  path: <SG-Transit-Bench>/data/instances/{name}/mumford\n  city: {prefix}\n"
        f"  scale_dynamically: false\n")
    deg = np.bincount(np.r_[links.i, links.j], minlength=n)
    meta = {
        "name": name, "file_prefix": prefix, "region": reg,
        "n_nodes": n, "n_stops": int(nodes.n_stops.sum()), "n_links": int(len(links)),
        "n_links_lta": int(links.in_lta.sum()),
        "nodes_dropped_disconnected": [int(g) for g in dropped],
        "degree": {"min": int(deg.min()), "mean": round(float(deg.mean()), 2), "max": int(deg.max())},
        "extent_km": {"x": round(float(np.ptp(nodes.x)) / 1000, 2), "y": round(float(np.ptp(nodes.y)) / 1000, 2)},
        "demand": demand,
        "baseline": {"n_routes": len(br), "n_service_pieces": len(br_full), "services": int(len({r["service"] for r in br})),
                     "route_len": {"min": int(lens.min()), "median": float(np.median(lens)),
                                   "max": int(lens.max())}},
        "recommended": rec,
        "evaluation": {"transfer_penalty_s": TRANSFER_PENALTY_S, "symmetric_routes": True,
                       "mean_stop_time_s": common.MEAN_STOP_TIME_S},
        "units": {"coords": "SVY21 / EPSG:3414 metres", "travel_times_txt": "minutes",
                  "links_csv": "seconds, metres", "demand": "see the demand section"},
        "sources": {"lta": "LTA DataMall bus stops, routes and passenger volume by OD (2026-09)",
                    "osm": common.OSM_PBF.name},
    }
    write_json(out / "instance.json", meta)
    if verbose:
        print(f"{name}: {n} nodes ({len(dropped)} dropped), {len(links)} links, {len(br)} baseline routes, "
              f"{demand['periods'][DEFAULT_WINDOW]['internal_trips_per_day']:,.0f} trips/day")
    return meta


def load_context():
    nd = pd.read_parquet(WORK / "nodes.parquet")
    st = pd.read_parquet(WORK / "stops_snapped.parquet")
    return {"nodes": nd, "links": pd.read_parquet(WORK / "street_edges.parquet"),
            "od": pd.read_parquet(WORK / "od_nodes_hourly.parquet"),
            "geom": json.loads((WORK / "edge_geometry.json").read_text()),
            "routes": load_routes(), "code2node": st.set_index("BusStopCode").node_id.to_dict()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*")
    ap.add_argument("--custom"); ap.add_argument("--lat", type=float); ap.add_argument("--lon", type=float)
    ap.add_argument("--radius-km", type=float); ap.add_argument("--polygon")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    ctx = load_context()
    out_root = Path(a.out) if a.out else INST
    if a.custom:
        if a.polygon:
            gj = json.loads(Path(a.polygon).read_text())
            geom = gj["features"][0]["geometry"] if gj.get("type") == "FeatureCollection" else gj.get("geometry", gj)
            reg = {"name": a.custom, "type": "polygon", "coords": geom["coordinates"][0]}
        else:
            reg = {"name": a.custom, "type": "circle", "lat": a.lat, "lon": a.lon, "radius_km": a.radius_km}
        build(reg, ctx, out_root)
        return
    regs = json.loads((Path(__file__).parent / "regions.json").read_text())["instances"]
    regs = [r for r in regs if r["type"] != "zonal"]          # zonal ones: s05b_zones.py
    for r in regs:
        if not a.names or r["name"] in a.names:
            build(r, ctx, out_root)
    write_index(out_root)


def write_index(out_root=INST):
    """index.json: one summary line per instance folder (stop-level and zonal)."""
    order = {"S": 0, "M": 1, "L": 2, "XL": 3}
    rows = []
    for d in sorted(p for p in out_root.iterdir() if p.is_dir() and (p / "instance.json").exists()):
        m = json.loads((d / "instance.json").read_text())
        rows.append({k: m[k] for k in ("name", "n_nodes", "n_links", "region", "recommended")}
                    | {"kind": m.get("kind", "stops")})
    size = lambda n: (0, int(n.split("-")[1][1:])) if n.split("-")[1].startswith("Z") \
        else (1, order.get(n.split("-")[1], 9))
    rows.sort(key=lambda r: (size(r["name"]), r["name"]))
    write_json(out_root / "index.json", rows)


if __name__ == "__main__":
    main()
