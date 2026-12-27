"""Step 1: extract bus-usable roads in the Singapore bounding box from the Geofabrik extract.

Output: data/work/road_segments.parquet  (directed OSM segments, largest strongly
connected component only) and data/work/road_nodes.parquet (OSM node coordinates).
"""
import re
import numpy as np
import pandas as pd
import osmium
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from common import OSM_PBF, WORK, BBOX, DEFAULT_KMH, BUS_FACTOR, to_xy, write_json

BLOCKED = ("private", "no", "customers", "delivery", "agricultural", "forestry")


def in_bbox(lat, lon):
    return BBOX["min_lat"] <= lat <= BBOX["max_lat"] and BBOX["min_lon"] <= lon <= BBOX["max_lon"]


def speed_kmh(tags, hw):
    m = re.match(r"\s*(\d+)", tags.get("maxspeed", "") or "")
    return (int(m.group(1)) if m else DEFAULT_KMH[hw]) * BUS_FACTOR


class Roads(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.seg = []      # u, v, way_id, highway, speed, oneway(fwd,bwd)
        self.coords = {}

    def way(self, w):
        hw = w.tags.get("highway")
        if hw not in DEFAULT_KMH:
            return
        t = {k: w.tags.get(k) for k in ("access", "motor_vehicle", "bus", "psv", "oneway",
                                          "junction", "maxspeed", "name", "area")}
        if t["area"] == "yes":
            return
        bus_ok = t["bus"] in ("yes", "designated") or t["psv"] in ("yes", "designated")
        if (t["access"] in BLOCKED or t["motor_vehicle"] in BLOCKED) and not bus_ok \
                and not re.search(r"interchange|terminal", t["name"] or "", re.I):
            return
        try:
            pts = [(n.ref, n.location.lat, n.location.lon) for n in w.nodes if n.location.valid()]
        except osmium.InvalidLocationError:
            return
        if len(pts) < 2 or not any(in_bbox(la, lo) for _, la, lo in pts):
            return
        ow = t["oneway"] or "no"
        fwd, bwd = True, True
        if ow in ("yes", "true", "1") or t["junction"] in ("roundabout", "circular") \
                or (hw in ("motorway", "motorway_link") and ow != "no"):
            bwd = False
        if ow == "-1":
            fwd, bwd = False, True
        if bus_ok and t["oneway"] is None and w.tags.get("oneway:bus") == "no":
            bwd = True
        sp = speed_kmh(t, hw)
        for (a, la, lo) in pts:
            self.coords[a] = (la, lo)
        for (a, *_), (b, *_) in zip(pts[:-1], pts[1:]):
            if a == b:
                continue
            if fwd:
                self.seg.append((a, b, w.id, hw, sp, t["name"] or ""))
            if bwd:
                self.seg.append((b, a, w.id, hw, sp, t["name"] or ""))


def main():
    h = Roads()
    h.apply_file(str(OSM_PBF), locations=True, idx="flex_mem")
    seg = pd.DataFrame(h.seg, columns=["u", "v", "way_id", "highway", "speed_kmh", "name"])
    nodes = pd.DataFrame([(k, *v) for k, v in h.coords.items()], columns=["osm_id", "lat", "lon"])
    print(f"raw directed segments: {len(seg):,}  nodes: {len(nodes):,}")

    nodes["x"], nodes["y"] = to_xy(nodes.lat.values, nodes.lon.values)
    pos = nodes.set_index("osm_id")[["x", "y"]]
    a, b = pos.loc[seg.u].values, pos.loc[seg.v].values
    seg["length_m"] = np.hypot(*(b - a).T)
    seg = seg[seg.length_m > 0].drop_duplicates(["u", "v"]).reset_index(drop=True)
    seg["time_s"] = seg.length_m / (seg.speed_kmh / 3.6)

    ids = pd.Index(pd.unique(np.r_[seg.u.values, seg.v.values]))
    ui, vi = ids.get_indexer(seg.u), ids.get_indexer(seg.v)
    n_comp, lab = connected_components(
        coo_matrix((np.ones(len(seg)), (ui, vi)), shape=(len(ids),) * 2), connection="strong")
    big = np.bincount(lab).argmax()
    keep = (lab[ui] == big) & (lab[vi] == big)
    seg = seg[keep].reset_index(drop=True)
    used = pd.unique(np.r_[seg.u.values, seg.v.values])
    nodes = nodes[nodes.osm_id.isin(used)].reset_index(drop=True)
    print(f"largest strongly connected component: {keep.sum():,} of {len(keep):,} segments, "
          f"{len(nodes):,} nodes ({n_comp:,} components in total)")

    seg.to_parquet(WORK / "road_segments.parquet", index=False)
    nodes.to_parquet(WORK / "road_nodes.parquet", index=False)
    stats = {"segments": len(seg), "nodes": len(nodes), "km_directed": seg.length_m.sum() / 1000,
             "by_highway_km": (seg.groupby("highway").length_m.sum() / 1000).round(1).to_dict(),
             "segments_dropped_not_in_main_component": int((~keep).sum())}
    write_json(WORK / "s01_stats.json", stats)
    print(stats["by_highway_km"])


if __name__ == "__main__":
    main()
