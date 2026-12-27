"""Step 7: export compact island-wide data for the web tool (tool/data/).

Binary files are little-endian:
  od/<day_type>_<HH>.bin  hourly OD base layer, one file per day type and tap-in hour:
                   uint32 count | uint16 o[count] | uint16 d[count] | uint16 trips_month[count]
                   (global node ids; the browser sums hours into any window)
  node_hourly.bin  float32 [n_nodes, 4, 24]: weekday out, weekday in, weekend out, weekend in
                   (average trips per day of that type, by hour)
"""
import json
import sys
from pathlib import Path
import numpy as np
import pandas as pd
from shapely.geometry import LineString

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import (ROOT, WORK, INST, DAYS, PERIODS, DEFAULT_WINDOW, OD_MONTH, PEAK_SHARE, MAX_SNAP_M,
                    load_routes, load_stops, write_json)
from sgtb.od import UNITS
import common

OUT = ROOT / "tool" / "data"


def cols(df, spec):
    return {k: (df[c].round(r).tolist() if r is not None else df[c].tolist()) for k, (c, r) in spec.items()}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    nd = pd.read_parquet(WORK / "nodes.parquet")
    st = pd.read_parquet(WORK / "stops_snapped.parquet")
    E = pd.read_parquet(WORK / "street_edges.parquet")
    geom = json.loads((WORK / "edge_geometry.json").read_text())
    n = len(nd)
    deg = np.bincount(np.r_[E.i, E.j], minlength=n)

    # ---------------------------------------------------------------- nodes & stops
    nd["degree"] = deg
    write_json(OUT / "nodes.json", cols(nd, {
        "lat": ("lat", 6), "lon": ("lon", 6), "x": ("x", 2), "y": ("y", 2),
        "name": ("name", None), "road": ("road", None),
        "stops": ("stops", None), "hub": ("is_hub", None), "svc": ("n_services", None),
        "snap": ("max_snap_m", 1), "deg": ("degree", None)}))
    write_json(OUT / "stops.json", cols(st, {
        "code": ("BusStopCode", None), "lat": ("Latitude", 6), "lon": ("Longitude", 6),
        "desc": ("Description", None), "road": ("RoadName", None), "node": ("node_id", None),
        "snap": ("snap_dist_m", 1), "svc": ("n_services", None)}))

    # ---------------------------------------------------------------- links
    gl = []
    for r in E.itertuples():
        g = geom[f"{r.i}-{r.j}"]
        if len(g) > 2:
            g = list(LineString(g).simplify(0.00003).coords)     # ~3 m
        gl.append([round(c, 5) for p in g for c in p])
    E["asym"] = E[["time_ij_s", "time_ji_s"]].max(axis=1) / E[["time_ij_s", "time_ji_s"]].min(axis=1)
    write_json(OUT / "links.json", {**cols(E, {
        "i": ("i", None), "j": ("j", None), "t": ("time_s", 3), "tij": ("time_ij_s", 3),
        "tji": ("time_ji_s", 3), "ff": ("free_flow_time_s", 1), "len": ("length_ij_m", 0),
        "euc": ("euclid_m", 0), "lta": ("in_lta", None), "svc": ("lta_services", None)}),
        "geom": gl})

    # ---------------------------------------------------------------- services
    rt = load_routes()
    c2n = st.set_index("BusStopCode").node_id
    services = []
    for (svc, d), g in rt.groupby(["ServiceNo", "Direction"], sort=False):
        services.append({"s": svc, "d": int(d), "op": g.Operator.iloc[0],
                         "stops": g.BusStopCode.tolist(), "nodes": g.BusStopCode.map(c2n).astype(int).tolist(),
                         "km": round(float(g.Distance.max() - g.Distance.min()), 1),
                         "first": g.WD_FirstBus.iloc[0], "last": g.WD_LastBus.iloc[0]})
    write_json(OUT / "services.json", services)

    # ---------------------------------------------------------------- demand
    od = pd.read_parquet(WORK / "od_nodes_hourly.parquet")
    for f in OUT.glob("od_*.bin"):          # pre-hourly format, no longer used
        f.unlink()
    (OUT / "od").mkdir(exist_ok=True)
    assert od.trips.max() < 2 ** 16 and n < 2 ** 16, "hourly chunk format needs uint16"
    chunk_bytes = {}
    for (day, hour), m in od.groupby(["day_type", "hour"]):
        m = m.sort_values(["o", "d"])
        buf = np.array([len(m)], "<u4").tobytes() + m.o.values.astype("<u2").tobytes() \
            + m.d.values.astype("<u2").tobytes() + m.trips.values.astype("<u2").tobytes()
        name = f"{day}_{hour:02d}"
        (OUT / "od" / f"{name}.bin").write_bytes(buf)
        chunk_bytes[name] = len(buf)
    for day in DAYS:                          # hours without any trip still get a file
        for hour in range(24):
            if f"{day}_{hour:02d}" not in chunk_bytes:
                (OUT / "od" / f"{day}_{hour:02d}.bin").write_bytes(np.zeros(1, "<u4").tobytes())
                chunk_bytes[f"{day}_{hour:02d}"] = 4
    nh = pd.read_parquet(WORK / "node_hourly.parquet")
    H = np.zeros((n, 4, 24), "<f4")
    for k, (day, col) in enumerate([("weekday", "trips_out"), ("weekday", "trips_in"),
                                    ("weekend", "trips_out"), ("weekend", "trips_in")]):
        x = nh[nh.day_type == day]
        H[x.node.values, k, x.hour.values] = x[col].values / DAYS[day]
    (OUT / "node_hourly.bin").write_bytes(H.tobytes())

    # ---------------------------------------------------------------- quality checks
    q = []
    for r in st[st.snap_dist_m > MAX_SNAP_M].itertuples():
        q.append({"type": "stop_far_from_road", "sev": "high", "lat": r.Latitude, "lon": r.Longitude,
                  "ref": r.BusStopCode, "msg": f"Stop {r.BusStopCode} ({r.Description}) is {r.snap_dist_m:.0f} m from the nearest bus-usable OSM road"})
    s04 = json.loads((WORK / "s04_stats.json").read_text())
    odraw = common.load_od(["ORIGIN_PT_CODE", "DESTINATION_PT_CODE", "TOTAL_TRIPS"])
    for c in s04["unmatched_codes"]:
        t = int(odraw.loc[(odraw.ORIGIN_PT_CODE == c) | (odraw.DESTINATION_PT_CODE == c), "TOTAL_TRIPS"].sum())
        q.append({"type": "od_code_not_in_stops", "sev": "medium", "ref": c,
                  "msg": f"OD stop code {c} has no coordinates in bus_stops.csv ({t:,} trips in the month dropped)"})
    cand = pd.read_parquet(WORK / "street_candidates.parquet")
    flo = cand[cand.time_floored & cand.kept]
    for r in flo.itertuples():
        q.append({"type": "link_time_floored", "sev": "low", "link": [int(r.i), int(r.j)],
                  "msg": f"Link {r.i}-{r.j}: road time below the floor (nodes snap to nearly the same road point); set to {r.time_s:.1f} s free-flow"})
    for r in E[E.asym > 2.5].itertuples():
        q.append({"type": "link_asymmetric", "sev": "low", "link": [int(r.i), int(r.j)],
                  "msg": f"Link {r.i}-{r.j}: {r.time_ij_s:.0f} s one way vs {r.time_ji_s:.0f} s back (one-way streets / no U-turn); the benchmark uses the faster direction"})
    circ = np.minimum(E.length_ij_m, E.length_ji_m) / E.euclid_m.clip(lower=1)
    for r in E[(circ > 3) & E.in_lta & (E.euclid_m > 100)].itertuples():
        q.append({"type": "lta_link_circuitous", "sev": "medium", "link": [int(r.i), int(r.j)],
                  "msg": f"LTA link {r.i}-{r.j} ({r.lta_services}): shortest road path {min(r.length_ij_m, r.length_ji_m):.0f} m in either direction vs {r.euclid_m:.0f} m straight; check stop snapping and OSM turn/one-way tags"})
    for i in np.where(deg == 1)[0]:
        q.append({"type": "dead_end_node", "sev": "info", "lat": float(nd.lat[i]), "lon": float(nd.lon[i]),
                  "ref": int(i), "msg": f"Node {i} ({nd.name[i]}) has a single street link"})
    for (svc, d), g in rt.groupby(["ServiceNo", "Direction"]):
        seq = g.StopSequence.values
        gaps = int((np.diff(seq) > 1).sum())
        if gaps:
            q.append({"type": "route_sequence_gap", "sev": "info", "ref": f"{svc}-{d}",
                      "msg": f"Service {svc} dir {d}: {gaps} gap(s) in StopSequence numbers"})
    for r in E[E.in_lta & ~E.in_delaunay & (E.euclid_m > 2000)].itertuples():
        q.append({"type": "long_lta_link", "sev": "info", "link": [int(r.i), int(r.j)],
                  "msg": f"LTA link {r.i}-{r.j} spans {r.euclid_m / 1000:.1f} km without intermediate stops ({r.lta_services})"})
    write_json(OUT / "quality.json", q)

    # ---------------------------------------------------------------- instances
    bl = pd.read_csv(ROOT / "data" / "baselines" / "lta_baseline.csv") \
        if (ROOT / "data" / "baselines" / "lta_baseline.csv").exists() else pd.DataFrame()
    insts = []
    for d in sorted(p for p in INST.iterdir() if p.is_dir()):
        m = json.loads((d / "instance.json").read_text())
        read = lambda f: [list(map(int, l.split())) for l in (d / f).read_text().splitlines()
                          if l and not l.startswith("#")]
        nodes_csv = pd.read_csv(d / "nodes.csv", dtype={"stops": str, "member_global_ids": str})
        zonal = m.get("kind") == "zonal"
        gids = (nodes_csv.anchor_global_id if zonal else nodes_csv.global_id).tolist()
        b = bl[bl.instance == m["name"]].drop(columns=["instance"]).to_dict("records") if len(bl) else []
        entry = {"name": m["name"], "kind": m.get("kind", "stops"), "region": m["region"],
                 "n_nodes": m["n_nodes"], "n_links": m["n_links"], "recommended": m["recommended"],
                 "periods": m["demand"]["periods"], "nodes": gids, "baseline_routes": read("baseline_routes.txt"),
                 "baseline_metrics": b,
                 # every file of the instance folder, for the explorer's download button
                 "files": [{"path": f.relative_to(d).as_posix(), "size": f.stat().st_size}
                           for f in sorted(d.rglob("*")) if f.is_file()]}
        if zonal:
            zl = pd.read_csv(d / "links.csv")
            zg = json.loads((d / "geo" / "zones.geojson").read_text())
            entry["zonal"] = {
                "members": [list(map(int, x.split(";"))) for x in nodes_csv.member_global_ids],
                "names": nodes_csv.name.tolist(), "n_stops": nodes_csv.n_stops.tolist(),
                "links": {"i": zl.i.tolist(), "j": zl.j.tolist(), "t": zl.time_s.round(3).tolist(),
                          "lta": zl.in_lta.tolist(),
                          "path": [list(map(int, p.split())) for p in zl.node_path]},
                "zones": [f["geometry"]["coordinates"] for f in zg["features"]],
                "quality": m["quality"], "recommended_compact": m["recommended_compact"],
                "cover_routes": read("baseline_routes_cover.txt")}
        insts.append(entry)
    order = {"Z15": 0, "Z20": 1, "Z40": 2, "S": 3, "M": 4, "L": 5, "XL": 6}
    insts.sort(key=lambda x: (order.get(x["name"].split("-")[1], 9), x["name"]))
    write_json(OUT / "instances.json", insts)

    stats = {k: json.loads((WORK / f"s0{k}_stats.json").read_text()) for k in range(1, 5)}
    write_json(OUT / "meta.json", {
        "od": {"month": OD_MONTH, "days": DAYS, "default_window": DEFAULT_WINDOW, "units": list(UNITS),
               "periods": {k: {"day_type": d, "start": a, "end": b} for k, (d, a, b) in PERIODS.items()},
               "peak_share": PEAK_SHARE, "chunk_bytes": chunk_bytes}, "n_nodes": n, "n_links": len(E),
        "n_stops": len(st), "n_services": len(services), "transfer_penalty_s": common.TRANSFER_PENALTY_S,
        "pipeline_stats": {f"s0{k}": v for k, v in stats.items()},
        "quality_counts": pd.Series([x["type"] for x in q]).value_counts().to_dict()})
    sizes = {p.name: p.stat().st_size for p in OUT.iterdir() if p.is_file()}
    sizes["od/ (48 hourly files)"] = sum(chunk_bytes.values())
    print({k: f"{v / 1e6:.2f} MB" for k, v in sorted(sizes.items())})
    print("quality issues:", pd.Series([x["type"] for x in q]).value_counts().to_dict())


if __name__ == "__main__":
    main()
