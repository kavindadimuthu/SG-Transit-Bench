"""Step 6: score the existing LTA network (clipped to each instance) on every predefined
demand period (sgtb.od.PERIODS).

Outputs: data/baselines/lta_baseline.csv and data/baselines/lta_baseline.md
"""
import sys
import time
from pathlib import Path
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sgtb import load_instance, read_routes   # noqa: E402
from sgtb.evaluate import evaluate        # noqa: E402
from common import INST, ROOT, PERIODS, DEFAULT_WINDOW   # noqa: E402


def main():
    out = ROOT / "data" / "baselines"
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for d in sorted(p for p in INST.iterdir() if p.is_dir()):
        inst = load_instance(d)
        variants = {"lta": inst.baseline_routes()}
        if (d / "baseline_routes_cover.txt").exists():
            variants["lta_cover"] = read_routes(d / "baseline_routes_cover.txt")
        for v, routes in variants.items():
            for s in PERIODS:
                t0 = time.time()
                r = evaluate(inst, routes, s)
                c = r.pop("constraints")
                r.update({"variant": v, "n_nodes": inst.n, "too_short": c["too_short"], "too_long": c["too_long"],
                          "eval_seconds": round(time.time() - t0, 2)})
                rows.append(r)
        print(f"{inst.name}: done ({rows[-1]['eval_seconds']} s per window)", flush=True)
    df = pd.DataFrame(rows)
    order = {n: k for k, n in enumerate(["Z15", "Z20", "Z40", "S", "M", "L", "XL"])}
    df["_size"] = df.instance.str.split("-").str[1].map(order)
    df["_w"] = df.window.map({w: k for k, w in enumerate(PERIODS)})
    df = df.sort_values(["_size", "instance", "variant", "_w"]).drop(columns=["_size", "_w"])
    df.insert(1, "variant", df.pop("variant"))
    df.to_csv(out / "lta_baseline.csv", index=False, float_format="%.4f")
    cols = ["instance", "n_nodes", "n_routes", "ATT_min", "RTT_min", "d0", "d1", "d2", "d_un",
            "node_coverage_pct"]
    main_tbl = df[(df.window == DEFAULT_WINDOW) & (df.variant == "lta")][cols].round(2)
    cover_tbl = df[(df.window == DEFAULT_WINDOW) & (df.variant == "lta_cover")][cols].round(2)
    lines = ["# LTA network baseline", "",
             "Existing LTA services clipped to each instance (distinct routes after de-duplication), "
             "evaluated with `sgtb.evaluate` (symmetric routes, 5-min transfer penalty, calibrated "
             "bus travel times). Demand window: weekday daily, trips per day.", "",
             main_tbl.to_markdown(index=False), "",
             "## Compact setting (zone instances)", "",
             "A few real LTA routes that form a connected network serving every zone (greedy cover, `baseline_routes_cover.txt`).", "",
             cover_tbl.to_markdown(index=False), "",
             "Every predefined period (sgtb.od.PERIODS) and both variants are in `lta_baseline.csv`."]
    (out / "lta_baseline.md").write_text("\n".join(lines) + "\n")
    print(main_tbl.to_string(index=False))


if __name__ == "__main__":
    main()
