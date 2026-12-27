"""Step 4: aggregate the LTA origin-destination trips from stops to nodes.

Outputs (data/work):
  od_nodes_hourly.parquet : day_type (weekday/weekend), hour, o, d, trips (monthly total, o != d)
                            -- the island-wide hourly OD base layer
  node_hourly.parquet     : node, day_type, hour, trips_out, trips_in (incl. intra-node)
  s04_stats.json          : what was dropped and why
"""
import numpy as np
import pandas as pd
from common import WORK, DAYS, DAY_TYPE_MAP, PERIODS, PEAK_SHARE, load_od, write_json


def main():
    st = pd.read_parquet(WORK / "stops_snapped.parquet")
    code2node = st.set_index("BusStopCode").node_id
    od = load_od(["DAY_TYPE", "TIME_PER_HOUR", "ORIGIN_PT_CODE", "DESTINATION_PT_CODE", "TOTAL_TRIPS"])
    total = int(od.TOTAL_TRIPS.sum())
    od["o"] = od.ORIGIN_PT_CODE.map(code2node)
    od["d"] = od.DESTINATION_PT_CODE.map(code2node)
    unmatched = od.o.isna() | od.d.isna()
    um_codes = sorted(set(od.loc[od.o.isna(), "ORIGIN_PT_CODE"]) | set(od.loc[od.d.isna(), "DESTINATION_PT_CODE"]))
    od = od[~unmatched].astype({"o": np.int32, "d": np.int32})
    od = od.rename(columns={"DAY_TYPE": "day_type", "TIME_PER_HOUR": "hour", "TOTAL_TRIPS": "trips"})
    od["day_type"] = od.day_type.map(DAY_TYPE_MAP)
    assert od.day_type.notna().all(), "unknown LTA DAY_TYPE"

    out = od.groupby(["o", "day_type", "hour"]).trips.sum().rename("trips_out")
    inn = od.groupby(["d", "day_type", "hour"]).trips.sum().rename("trips_in")
    out.index.names = inn.index.names = ["node", "day_type", "hour"]
    nh = pd.concat([out, inn], axis=1).fillna(0).astype(np.int64).reset_index()
    nh.to_parquet(WORK / "node_hourly.parquet", index=False)

    intra = od.o == od.d
    agg = (od[~intra].groupby(["day_type", "hour", "o", "d"], as_index=False).trips.sum())
    agg["hour"] = agg.hour.astype(np.int8)
    agg.to_parquet(WORK / "od_nodes_hourly.parquet", index=False)
    profile, peaks = {}, {}
    for day, n_days in DAYS.items():
        p = agg[agg.day_type == day].groupby("hour").trips.sum().reindex(range(24), fill_value=0) / n_days
        profile[day] = [round(float(v), 1) for v in p]
        peaks[day] = [int(h) for h in p.index[p >= PEAK_SHARE * p.max()]]
    stats = {
        "total_trips": total,
        "unmatched_codes": um_codes,
        "unmatched_trips": int(total - od.trips.sum()),
        "intra_node_trips_dropped": int(od.loc[intra, "trips"].sum()),
        "kept_trips": int(agg.trips.sum()),
        "node_pairs": int(agg[["o", "d"]].drop_duplicates().shape[0]),
        "avg_daily_trips": {k: float(agg[agg.day_type == k].trips.sum() / v) for k, v in DAYS.items()},
        "profile_trips_per_day": profile,
        "peak_hours": peaks,
    }
    for day, hrs in peaks.items():   # the predefined periods must follow the data
        period_hours = sorted(h for k, (d, s, e) in PERIODS.items()
                              if d == day and (k.endswith("_peak") or k == "weekend_day") for h in range(s, e))
        assert period_hours == hrs, f"{day}: peak hours in data {hrs} != PERIODS {period_hours}"
    write_json(WORK / "s04_stats.json", stats)
    print(stats)


if __name__ == "__main__":
    main()
