"""Checks for SG-Transit-Bench instances and the evaluator.

Run:  .venv/bin/python -m pytest -q tests      (or: .venv/bin/python tests/test_benchmark.py)
"""
import json
import sys
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from sgtb import load_instance                         # noqa: E402
from sgtb.evaluate import evaluate, TRANSFER_PENALTY_S  # noqa: E402

INST = ROOT / "data" / "instances"
SMALL = "SG-S-Yishun"


def reference_metrics(inst, routes, dem):
    """Independent implementation in the style of Holliday et al.: a 'route edge matrix'
    (direct ride time between any two stops of a route, both directions) plus a transfer
    penalty per ride, then Floyd-Warshall that also tracks the number of rides."""
    n, D, P = inst.n, inst.drive_times_s, TRANSFER_PENALTY_S
    R = np.full((n, n), np.inf)
    for r in routes:
        for a in range(len(r)):
            t = 0.0
            for b in range(a + 1, len(r)):
                t += D[r[b - 1], r[b]]
                R[r[a], r[b]] = min(R[r[a], r[b]], t)
                tb = sum(D[r[k + 1], r[k]] for k in range(a, b))
                R[r[b], r[a]] = min(R[r[b], r[a]], tb)
    W = R + P
    np.fill_diagonal(W, 0)
    C = np.where(np.isfinite(R), 1, 0).astype(float)
    np.fill_diagonal(C, 0)
    for k in range(n):
        via = W[:, k:k + 1] + W[k:k + 1, :]
        better = via < W - 1e-9
        W = np.where(better, via, W)
        C = np.where(better, C[:, k:k + 1] + C[k:k + 1, :], C)
    T = W - P
    reach = np.isfinite(T) & (dem > 0)
    att = (T[reach] * dem[reach]).sum() / dem[reach].sum() / 60
    d0 = 100 * dem[reach & (C == 1)].sum() / dem.sum()
    return att, d0


def test_instance_files_consistent():
    for d in sorted(p for p in INST.iterdir() if p.is_dir()):
        m = json.loads((d / "instance.json").read_text())
        pre = m["file_prefix"]
        coords = np.genfromtxt(d / "mumford" / f"{pre}Coords.txt", skip_header=1)
        n = int((d / "mumford" / f"{pre}Coords.txt").read_text().split("\n", 1)[0])
        assert coords.shape == (n, 2) == (m["n_nodes"], 2)
        if n <= 500:   # the island matrices are large; checked through links.csv instead
            tt = np.genfromtxt(d / "mumford" / f"{pre}TravelTimes.txt")
            dm = np.genfromtxt(d / "mumford" / f"{pre}Demand.txt")
            assert tt.shape == dm.shape == (n, n)
            assert np.allclose(tt, tt.T, equal_nan=True)            # symmetric street graph
            off = ~np.eye(n, dtype=bool)
            edge = np.isfinite(tt) & off
            assert (tt[edge] > 0).all()                               # Holliday: edge iff > 0 and finite
            assert edge.sum() // 2 == m["n_links"]
            assert (np.diag(dm) == 0).all() and (dm >= 0).all()
        links = pd.read_csv(d / "links.csv")
        assert (links.i < links.j).all() and links.i.max() < n and (links.time_s > 0).all()
        routes = [list(map(int, l.split())) for l in (d / "baseline_routes.txt").read_text().splitlines()
                  if l and not l.startswith("#")]
        adj = set(zip(links.i, links.j))
        for r in routes:
            assert len(r) >= 2 and len(set(r)) == len(r)
            assert all((min(a, b), max(a, b)) in adj for a, b in zip(r[:-1], r[1:]))


def test_evaluator_matches_reference():
    inst = load_instance(INST / SMALL)
    routes = inst.baseline_routes()
    dem = inst.demand()
    res = evaluate(inst, routes)
    att, d0 = reference_metrics(inst, routes, dem.copy())
    assert abs(res["ATT_min"] - att) < 1e-6, (res["ATT_min"], att)
    assert abs(res["d0"] - d0) < 1e-6, (res["d0"], d0)


def test_evaluator_simple_cases():
    inst = load_instance(INST / SMALL)
    # one route along a single link: only that pair (both ways) is served, directly
    i, j = int(inst.links.i[0]), int(inst.links.j[0])
    dem = np.zeros((inst.n, inst.n)); dem[i, j] = 10; dem[j, i] = 5
    res = evaluate(inst, [[i, j]], demand=dem, min_len=2)
    t = inst.links.time_s[0] / 60
    assert abs(res["ATT_min"] - t) < 1e-9 and abs(res["d0"] - 100) < 1e-9
    assert abs(res["RTT_min"] - 2 * t) < 1e-9
    # no routes: everything unserved
    res = evaluate(inst, [], demand=dem, min_len=2)
    assert res["unserved_pct"] > 99.999 and res["disconnected_pairs"] == 2


# ---------------------------------------------------------------- zone instances
def zonal_dirs():
    return [d for d in sorted(INST.iterdir()) if d.is_dir() and d.name.startswith("SG-Z")]


def test_zonal_stop_mapping_and_contiguity():
    assert len(zonal_dirs()) >= 12
    for d in zonal_dirs():
        m = json.loads((d / "instance.json").read_text())
        nodes = pd.read_csv(d / "nodes.csv", dtype={"stops": str})
        mem = pd.read_csv(d / "zone_members.csv", dtype={"stop_code": str})
        assert mem.stop_code.is_unique                                   # each real stop in one zone
        assert len(mem) == nodes.n_stops.sum() == m["quality"]["real_stops_mapped"]
        assert set(mem.zone) == set(range(m["n_nodes"]))                 # no empty zone
        assert (mem.groupby("zone").is_anchor.sum() >= 1).all()
        assert m["quality"]["zones_contiguous"]
        # compact cover routes really serve every zone
        cover = [list(map(int, l.split())) for l in (d / "baseline_routes_cover.txt").read_text().splitlines()
                 if l and not l.startswith("#")]
        assert set(v for r in cover for v in r) == set(range(m["n_nodes"]))
        assert len(cover) == m["recommended_compact"]["n_routes"]


def test_zonal_demand_preserved():
    """Zone demand + intra-zone trips = stop-level demand of the same town (same 3 km circle),
    hour by hour."""
    pairs = {"Yishun": "SG-M-Yishun", "JurongWest": "SG-M-JurongWest"}
    checked = 0
    for d in zonal_dirs():
        town = d.name.split("-", 2)[2]
        if town not in pairs:
            continue
        zi, si = load_instance(d), load_instance(INST / pairs[town])
        assert zi.meta["region"]["lat"] == si.meta["region"]["lat"]
        assert zi.meta["region"]["radius_km"] == si.meta["region"]["radius_km"]
        zh = zi.hourly.groupby(["day_type", "hour"], observed=True).trips_month.sum()
        sh = si.hourly.groupby(["day_type", "hour"], observed=True).trips_month.sum()
        intra_daily = zi.meta["demand"]["periods"]["weekday_daily"]["intra_trips_per_day"] * 22
        assert zh.le(sh).all()                                          # zones only drop intra-zone trips
        assert abs((sh - zh).xs("weekday").sum() - intra_daily) < 2
        for k, v in zi.meta["demand"]["periods"].items():
            sv = si.meta["demand"]["periods"][k]
            assert abs(v["internal_trips_per_day"] + v["intra_trips_per_day"] - sv["internal_trips_per_day"]) < 0.5, (d.name, k)
            assert abs(v["trips_to_outside_per_day"] - sv["trips_to_outside_per_day"]) < 0.5
        checked += 1
    assert checked >= 6


# ---------------------------------------------------------------- OD windows
def test_od_windows():
    from sgtb.od import PERIODS, window, od_table, od_matrix
    import pytest
    inst = load_instance(INST / "SG-Z40-Yishun")
    days = inst.days
    daily = od_matrix(inst, "weekday_daily")
    # weekday periods (and weekend periods) partition the day
    for day in ("weekday", "weekend"):
        parts = [k for k, (d, a, b) in PERIODS.items() if d == day and k != f"{day}_daily"]
        assert sorted(h for k in parts for h in window(k).hours) == list(range(24))
        assert np.allclose(sum(od_matrix(inst, k) for k in parts), od_matrix(inst, f"{day}_daily"))
    # units
    am = od_matrix(inst, "weekday_am_peak")
    assert np.allclose(od_matrix(inst, "weekday_am_peak", "per_hour"), am / 2)
    assert np.allclose(od_matrix(inst, "weekday:07-09", "month"), am * days["weekday"])
    # a custom window is the sum of its hours
    h = inst.hourly
    t = od_table(inst, "weekend:10-14", "month")
    assert t.trips_month.sum() == h[(h.day_type == "weekend") & h.hour.between(10, 13)].trips_month.sum()
    assert window("weekday_06-10") == window("weekday:6-10") and window("weekday:06-10").name == "weekday_06-10"
    assert window("weekday:07-09").name == "weekday_am_peak"
    for bad in ("weekday:10-06", "monday:06-10", "weekday:00-25", "rush"):
        with pytest.raises(ValueError):
            window(bad)
    # the Mumford file is the default window, trips per day; stats agree with the tables
    pre = inst.meta["file_prefix"]
    assert np.abs(np.genfromtxt(INST / inst.name / "mumford" / f"{pre}Demand.txt") - daily).max() <= 0.0005 + 1e-9
    for k, v in inst.meta["demand"]["periods"].items():
        tk = od_table(inst, k)
        assert abs(tk.trips_per_day.sum() - v["internal_trips_per_day"]) < 0.06 and len(tk) == v["od_pairs"]


def test_hourly_stack(tmp_path):
    """Separate hourly matrices: 24 steps that add up to the day, or 20 with 00-05 merged;
    the CLI writes the same stack plus per-hour files and steps.json."""
    from sgtb.od import main as od_main
    inst = load_instance(INST / "SG-Z15-Yishun")
    for day in ("weekday", "weekend"):
        S = inst.hourly_stack(day)
        assert S.shape == (24, inst.n, inst.n)
        assert np.allclose(S.sum(0), inst.demand(f"{day}_daily"))
        M = inst.hourly_stack(day, unit="month", merge_night=True)
        assert M.shape == (20, inst.n, inst.n)
        assert np.allclose(M[0], S[:5].sum(0) * inst.days[day]) and np.allclose(M[1:], S[5:] * inst.days[day])
    od_main([str(INST / "SG-Z15-Yishun"), "--hourly", "weekday", "--format", "csv", "npy", "--out", str(tmp_path)])
    assert np.array_equal(np.load(tmp_path / "hourly" / "weekday_hourly_per_day.npy"), inst.hourly_stack("weekday"))
    assert len(list((tmp_path / "hourly").glob("weekday_*_per_day.csv"))) == 24
    steps = json.loads((tmp_path / "hourly" / "steps.json").read_text())["steps"]["weekday"]
    assert [x["start"] for x in steps] == list(range(24)) and not (tmp_path / "windows.json").exists()


def test_island_hourly_is_complete():
    """SG-XL-Island (the whole network) keeps every OD trip between distinct nodes."""
    stats = json.loads((ROOT / "data" / "work" / "s04_stats.json").read_text())
    inst = load_instance(INST / "SG-XL-Island")
    assert inst.hourly.trips_month.sum() == stats["kept_trips"]
    b = pd.read_csv(INST / "SG-XL-Island" / "demand" / "boundary_hourly.csv")
    assert len(b) == 0


def test_evaluator_matches_reference_zonal():
    inst = load_instance(INST / "SG-Z20-Woodlands")
    routes = inst.baseline_routes()
    res = evaluate(inst, routes)
    att, d0 = reference_metrics(inst, routes, inst.demand().copy())
    assert abs(res["ATT_min"] - att) < 1e-6 and abs(res["d0"] - d0) < 1e-6


if __name__ == "__main__":
    for f in (test_instance_files_consistent, test_evaluator_matches_reference, test_evaluator_simple_cases,
              test_zonal_stop_mapping_and_contiguity, test_zonal_demand_preserved, test_od_windows,
              test_island_hourly_is_complete, test_evaluator_matches_reference_zonal):
        f(); print("ok", f.__name__)
