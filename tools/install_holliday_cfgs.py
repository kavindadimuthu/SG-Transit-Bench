"""Write a cfg/eval/<instance>.yaml into Holliday et al.'s DeepRL repo for every instance,
with the absolute path of this dataset filled in.

  python tools/install_holliday_cfgs.py --holliday-dir /path/to/2025-AHolliday-DeepRL-Research
then, inside that repo, e.g.
  python learning/eval_route_generator.py +model.weights=W.pt +eval=sg-s-yishun
"""
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--holliday-dir", required=True)
    ap.add_argument("--only", nargs="*", help="instance names (default: all)")
    a = ap.parse_args()
    dest = Path(a.holliday_dir) / "cfg" / "eval"
    if not dest.is_dir():
        raise SystemExit(f"{dest} not found: is --holliday-dir the repo root?")
    for d in sorted((ROOT / "data" / "instances").iterdir()):
        y = d / "holliday_eval.yaml"
        if not y.exists() or (a.only and d.name not in a.only):
            continue
        text = y.read_text().replace("<SG-Transit-Bench>", ROOT.as_posix())
        (dest / f"{d.name.lower()}.yaml").write_text(text)
        print("wrote", dest / f"{d.name.lower()}.yaml")


if __name__ == "__main__":
    main()
