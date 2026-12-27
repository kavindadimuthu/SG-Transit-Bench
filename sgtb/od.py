"""Origin-destination (OD) demand for SG-Transit-Bench instances.

The base layer of every instance is hourly OD: ``demand/od_hourly.csv.gz`` with columns

    day_type  "weekday" or "weekend" (weekends and public holidays)
    hour      0..23, the hour the passenger tapped in
    o, d      local node (or zone) indices, o != d
    trips_month  total trips in the source month for that day type and hour

Every other demand matrix is a sum of hours of one day type: a *window*. A window is
given as a predefined period name (see PERIODS) or as ``"<day_type>:<start>-<end>"``
with whole hours, end exclusive, e.g. ``"weekday:06-10"`` (06:00-10:00).

Units for a window:
    per_day   average trips per day of that day type inside the window (default; the
              Mumford convention, and what sgtb.evaluate uses)
    per_hour  per_day divided by the window length in hours (an average hourly rate,
              comparable between windows of different length)
    month     total trips in the month inside the window (exact integers)

The whole network is the instance SG-XL-Island (every node), so island-wide matrices
come from the same functions.

Python:
    from sgtb import load_instance
    from sgtb.od import od_matrix, od_table
    inst = load_instance("data/instances/SG-M-Yishun")
    M = od_matrix(inst, "weekday_am_peak")              # n x n, trips/day in 07-09
    T = od_table(inst, "weekend:10-14", unit="per_hour")  # sparse o, d, value

    S = inst.hourly_stack("weekday")                    # (24, n, n), one matrix per hour

Separate hourly matrices are produced only on request (the dataset stores the single
hourly file): hourly_stack() in Python, --hourly on the command line, or the explorer's
download options. With merge_night the nearly empty hours 00-05 become one step
(weekday_night / 00-05), so a day has 20 steps instead of 24.

CLI:
    python -m sgtb.od data/instances/SG-M-Yishun --list
    python -m sgtb.od data/instances/SG-M-Yishun -w weekday_am_peak -w weekday:06-10 \
        --unit per_day --format csv mumford --out od_out/
    python -m sgtb.od data/instances/SG-Z15-Yishun --hourly weekday weekend \
        --format csv npy [--merge-night] --out od_out/
"""
import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path
import numpy as np
import pandas as pd

DAY_TYPES = ("weekday", "weekend")
UNITS = ("per_day", "per_hour", "month")

# Predefined periods, set from the island-wide hourly demand profile (September 2026):
# a peak is a run of hours carrying at least PEAK_SHARE of the busiest hour of that day
# type (weekday 07, 08, 17, 18; weekend 08-19). Weekday periods and weekend periods each
# cover the whole day without overlap, plus one "daily" window per day type.
PEAK_SHARE = 0.75
PERIODS = {
    "weekday_daily": ("weekday", 0, 24),
    "weekday_night": ("weekday", 0, 5),
    "weekday_early": ("weekday", 5, 7),
    "weekday_am_peak": ("weekday", 7, 9),
    "weekday_interpeak": ("weekday", 9, 17),
    "weekday_pm_peak": ("weekday", 17, 19),
    "weekday_evening": ("weekday", 19, 24),
    "weekend_daily": ("weekend", 0, 24),
    "weekend_early": ("weekend", 0, 8),
    "weekend_day": ("weekend", 8, 20),
    "weekend_evening": ("weekend", 20, 24),
}
DEFAULT_WINDOW = "weekday_daily"


@dataclass(frozen=True)
class Window:
    day_type: str
    start: int
    end: int

    def __post_init__(self):
        if self.day_type not in DAY_TYPES:
            raise ValueError(f"day type must be one of {DAY_TYPES}, not {self.day_type!r}")
        if not (0 <= self.start < self.end <= 24):
            raise ValueError(f"need 0 <= start < end <= 24 (whole hours), got {self.start}-{self.end}")

    @property
    def hours(self):
        return list(range(self.start, self.end))

    @property
    def length_h(self):
        return self.end - self.start

    @property
    def name(self):
        """The period name if the window is predefined, else e.g. 'weekday_06-10'."""
        for k, v in PERIODS.items():
            if v == (self.day_type, self.start, self.end):
                return k
        return f"{self.day_type}_{self.start:02d}-{self.end:02d}"

    def __str__(self):
        return f"{self.day_type} {self.start:02d}:00-{self.end:02d}:00"


def window(spec=None):
    """Window from a period name, 'weekday:06-10', a (day_type, start, end) tuple or a Window."""
    if spec is None:
        spec = DEFAULT_WINDOW
    if isinstance(spec, Window):
        return spec
    if isinstance(spec, (tuple, list)):
        return Window(spec[0], int(spec[1]), int(spec[2]))
    s = str(spec).strip()
    if s in PERIODS:
        return Window(*PERIODS[s])
    m = re.fullmatch(r"(\w+?)[:_](\d{1,2})-(\d{1,2})", s)   # weekday:06-10 or weekday_06-10
    if not m:
        raise ValueError(f"unknown window {spec!r}: use a period name ({', '.join(PERIODS)}) "
                         f"or '<weekday|weekend>:<start>-<end>', e.g. 'weekday:06-10'")
    return Window(m[1], int(m[2]), int(m[3]))


def read_hourly(path):
    """The hourly OD base table of an instance folder (or of the file itself)."""
    p = Path(path)
    if p.is_dir():
        p = p / "demand" / "od_hourly.csv.gz"
    return pd.read_csv(p, dtype={"day_type": "category", "hour": np.int8, "o": np.int32, "d": np.int32,
                                 "trips_month": np.int64})


def aggregate(hourly, spec, days, unit="per_day"):
    """Sparse OD table (o, d, value) for a window, from an hourly table.
    `days` maps day type -> number of days of that type in the month."""
    w = window(spec)
    if unit not in UNITS:
        raise ValueError(f"unit must be one of {UNITS}")
    h = hourly[(hourly.day_type == w.day_type) & hourly.hour.between(w.start, w.end - 1)]
    t = h.groupby(["o", "d"], as_index=False, observed=True).trips_month.sum().sort_values(["o", "d"])
    if unit == "month":
        return t.reset_index(drop=True)
    div = days[w.day_type] * (w.length_h if unit == "per_hour" else 1)
    col = "trips_per_day" if unit == "per_day" else "trips_per_hour"
    return pd.DataFrame({"o": t.o.values, "d": t.d.values, col: t.trips_month.values / div})


def to_matrix(table, n):
    M = np.zeros((n, n))
    M[table.o.values, table.d.values] = table.iloc[:, 2].values
    return M


def od_table(inst, spec=None, unit="per_day"):
    """Sparse OD table for an Instance (see sgtb.instance.load_instance)."""
    return aggregate(inst.hourly, spec, inst.days, unit)


def od_matrix(inst, spec=None, unit="per_day"):
    """n x n OD matrix for an Instance."""
    return to_matrix(od_table(inst, spec, unit), inst.n)


NIGHT = (0, 5)   # hours merged into one step by merge_night


def hourly_windows(day_type, merge_night=False):
    """The steps of a day: 24 one-hour windows, or 20 with 00-05 merged into one."""
    first = [Window(day_type, *NIGHT)] if merge_night else []
    return first + [Window(day_type, h, h + 1) for h in range(NIGHT[1] if merge_night else 0, 24)]


def hourly_stack(inst, day_type="weekday", unit="per_day", merge_night=False):
    """Array of shape (steps, n, n): one OD matrix per hour of the day type (steps = 24,
    or 20 with merge_night). With the default unit each one-hour matrix holds trips per
    day starting in that hour, which for one hour is also trips per hour."""
    return np.stack([od_matrix(inst, w, unit) for w in hourly_windows(day_type, merge_night)])


def stack_name(day_type, unit, merge_night=False):
    return f"{day_type}_hourly{'_merged-night' if merge_night else ''}_{unit}.npy"


def write_csv(table, path):
    fmt = "%d" if table.columns[2] == "trips_month" else "%.4f"
    table.to_csv(path, index=False, float_format=fmt)


def write_mumford(M, path):
    """n x n text matrix, one row per line (Mumford Demand.txt layout)."""
    with open(path, "w") as f:
        for row in M:
            f.write(" ".join("%.3f" % v for v in row) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("instance", help="instance folder (SG-XL-Island for the whole network)")
    ap.add_argument("-w", "--window", action="append", default=[],
                    help="period name or <day_type>:<start>-<end>; repeatable")
    ap.add_argument("--all-periods", action="store_true", help="every predefined period (plus any -w)")
    ap.add_argument("--unit", choices=UNITS, default="per_day")
    ap.add_argument("--format", nargs="+", choices=("csv", "mumford", "npy"), default=["csv"])
    ap.add_argument("--out", default="od_out", help="output folder")
    ap.add_argument("--hourly", nargs="+", choices=DAY_TYPES, default=[],
                    help="also write separate hourly matrices for these day types into hourly/ "
                         "(csv / mumford: one file per hour; npy: one stacked (steps, n, n) array)")
    ap.add_argument("--merge-night", action="store_true", help="with --hourly: merge 00-05 into one step")
    ap.add_argument("--list", action="store_true", help="list the predefined periods and exit")
    a = ap.parse_args(argv)
    from .instance import load_instance
    inst = load_instance(a.instance)
    if a.list:
        for k, (d, s, e) in PERIODS.items():
            print(f"{k:20s} {d:8s} {s:02d}:00-{e:02d}:00")
        return
    specs = (list(PERIODS) if a.all_periods else []) + a.window or ([] if a.hourly else [DEFAULT_WINDOW])
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    summary = []
    for s in specs:
        w = window(s)
        t = od_table(inst, w, a.unit)
        stem = f"{w.name}_{a.unit}"
        if "csv" in a.format:
            write_csv(t, out / f"{stem}.csv")
        if "mumford" in a.format or "npy" in a.format:
            M = to_matrix(t, inst.n)
            if "mumford" in a.format:
                write_mumford(M, out / f"{inst.meta['file_prefix']}Demand_{stem}.txt")
            if "npy" in a.format:
                np.save(out / f"{stem}.npy", M)
        summary.append({"window": w.name, "day_type": w.day_type, "start": w.start, "end": w.end,
                        "unit": a.unit, "od_pairs": len(t), "total": float(t.iloc[:, 2].sum())})
        print(f"{w.name:20s} {str(w):26s} {len(t):8d} pairs  total {t.iloc[:, 2].sum():,.2f} ({a.unit})")
    if summary:
        (out / "windows.json").write_text(json.dumps({"instance": inst.name, "windows": summary}, indent=2))
    if a.hourly:
        write_hourly(inst, a.hourly, a.unit, a.format, a.merge_night, out / "hourly")


def write_hourly(inst, day_types, unit, formats, merge_night, out):
    """Separate hourly matrices; steps.json says which hours each step (stack index) covers."""
    out.mkdir(parents=True, exist_ok=True)
    steps = {}
    for day in day_types:
        wins = hourly_windows(day, merge_night)
        mats = []
        for w in wins:
            t = od_table(inst, w, unit)
            if "csv" in formats:
                write_csv(t, out / f"{w.name}_{unit}.csv")
            if "mumford" in formats or "npy" in formats:
                M = to_matrix(t, inst.n)
                if "mumford" in formats:
                    write_mumford(M, out / f"{inst.meta['file_prefix']}Demand_{w.name}_{unit}.txt")
                mats.append(M)
        if "npy" in formats:
            np.save(out / stack_name(day, unit, merge_night), np.stack(mats))
        steps[day] = [{"index": k, "window": w.name, "start": w.start, "end": w.end} for k, w in enumerate(wins)]
        print(f"{day}: {len(wins)} hourly steps written to {out}/")
    (out / "steps.json").write_text(json.dumps({"instance": inst.name, "unit": unit, "merge_night": merge_night,
                                                "steps": steps}, indent=2))


if __name__ == "__main__":
    main()
