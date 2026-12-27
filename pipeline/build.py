"""Rebuild SG-Transit-Bench end to end from the raw LTA export and the OSM extract.

  python pipeline/build.py            # all steps
  python pipeline/build.py --from 3   # resume from step 3
"""
import argparse
import importlib
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
STEPS = ["s01_extract_roads", "s02_stops_nodes", "s03_street_graph", "s04_demand",
         "s05_instances", "s05b_zones", "s06_baselines", "s07_web_data"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", type=int, default=1)
    ap.add_argument("--to", dest="end", type=int, default=len(STEPS))
    a = ap.parse_args()
    for k in range(a.start, a.end + 1):
        name = STEPS[k - 1]
        print(f"\n=== step {k}: {name}", flush=True)
        t0 = time.time()
        mod = importlib.import_module(name)
        saved = sys.argv
        sys.argv = [name]
        try:
            mod.main()
        finally:
            sys.argv = saved
        print(f"=== step {k} done in {time.time() - t0:.0f} s", flush=True)


if __name__ == "__main__":
    main()
