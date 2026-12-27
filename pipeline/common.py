"""Shared paths, parameters and helpers for the SG-Transit-Bench pipeline.

Every tunable assumption lives in this file so that a rebuild with different choices
is a one-line change. Run the numbered scripts in order (or `python pipeline/build.py`).
"""
from pathlib import Path
import json
import numpy as np
import pandas as pd
from pyproj import Transformer

ROOT = Path(__file__).resolve().parent.parent
# Read-only source data (LTA DataMall export). Override with the SGTB_LTA_DIR env var.
import os
LTA_DIR = Path(os.environ.get("SGTB_LTA_DIR", ROOT.parent / "New-Try-on-LTA"))
OSM_PBF = ROOT / "raw" / "osm" / "malaysia-singapore-brunei-261222.osm.pbf"
WORK = ROOT / "data" / "work"          # intermediate, island-wide artefacts
INST = ROOT / "data" / "instances"     # released benchmark instances
for p in (WORK, INST):
    p.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------- road network
# Bounding box kept from the Geofabrik extract (Singapore plus the Johor side of the
# causeways, so that the few cross-border LTA stops can still be snapped).
BBOX = dict(min_lat=1.15, max_lat=1.52, min_lon=103.59, max_lon=104.10)
# Free-flow speed (km/h) when a way has no usable maxspeed tag.
DEFAULT_KMH = {"motorway": 80, "motorway_link": 50, "trunk": 70, "trunk_link": 40,
               "primary": 60, "primary_link": 40, "secondary": 50, "secondary_link": 40,
               "tertiary": 40, "tertiary_link": 30, "unclassified": 40, "residential": 40,
               "living_street": 15, "service": 15, "busway": 40, "bus_guideway": 40}
BUS_FACTOR = 1.0   # multiply all speeds (e.g. 0.7) to approximate bus vs car free-flow speed
DENSIFY_M = 15.0   # split road segments to <= this length so stop snapping is accurate

# ---------------------------------------------------------------- stops -> nodes
PAIR_MAX_M = 200.0     # opposite-side pair (codes ending d and 10-d) merged if closer than this
CLUSTER_MAX_M = 40.0   # any two stops closer than this are also merged (e.g. split berths)
MAX_SNAP_M = 150.0     # stops snapped further than this from a road are flagged

# ---------------------------------------------------------------- street graph
CAND_MAX_M = 2000.0    # Delaunay candidate links longer than this (straight line) are ignored
DETOUR_RATIO = 1.10    # drop link i-j if some k gives t(i,k)+t(k,j) <= ratio * t(i,j)
CIRCUITY_MAX = 2.5     # drop candidate if road distance > ratio * straight-line distance
DIJKSTRA_LIMIT_S = 900.0
MIN_LINK_S = 5.0       # minimum link travel time (s)
ASYM_MAX = 1.5         # if one direction is > this x slower, the link uses the faster one

# ---------------------------------------------------------------- demand
# The hourly OD table is the base layer; every demand matrix is a window of it. Windows,
# predefined periods and units are defined once, in sgtb/od.py, and shared by the
# pipeline, the Python package and (via meta.json) the web tool.
import sys
sys.path.insert(0, str(ROOT))
from sgtb.od import PERIODS, DEFAULT_WINDOW, PEAK_SHARE   # noqa: E402

OD_MONTH = "2026-09"
DAY_TYPE_MAP = {"WEEKDAY": "weekday", "WEEKENDS/HOLIDAY": "weekend"}   # LTA label -> ours
DAYS = {"weekday": 22, "weekend": 8}   # days of each type in September 2026 (no public holiday)

# ---------------------------------------------------------------- evaluation
TRANSFER_PENALTY_S = 300.0   # same as Holliday et al. / Mumford (5 min per transfer)
MEAN_STOP_TIME_S = 0.0

# ---------------------------------------------------------------- projection
_TO_SVY21 = Transformer.from_crs("EPSG:4326", "EPSG:3414", always_xy=True)
_TO_WGS = Transformer.from_crs("EPSG:3414", "EPSG:4326", always_xy=True)


def to_xy(lat, lon):
    """WGS84 -> SVY21 / Singapore TM (EPSG:3414), metres."""
    x, y = _TO_SVY21.transform(np.asarray(lon, float), np.asarray(lat, float))
    return x, y


def to_latlon(x, y):
    lon, lat = _TO_WGS.transform(np.asarray(x, float), np.asarray(y, float))
    return lat, lon


TIME_COLS = [f"{d}_{b}Bus" for d in ("WD", "SAT", "SUN") for b in ("First", "Last")]


def load_stops():
    return pd.read_csv(LTA_DIR / "bus_stops.csv", dtype={"BusStopCode": str})


def load_routes():
    rt = pd.read_csv(LTA_DIR / "bus_routes.csv",
                     dtype={c: str for c in ["ServiceNo", "BusStopCode", *TIME_COLS]})
    return rt.sort_values(["ServiceNo", "Direction", "StopSequence"]).reset_index(drop=True)


def load_od(usecols=None):
    return pd.read_csv(LTA_DIR / "origin_destination_bus_202609.csv",
                       dtype={"ORIGIN_PT_CODE": str, "DESTINATION_PT_CODE": str},
                       usecols=usecols)


def write_json(path, obj):
    Path(path).write_text(json.dumps(obj, indent=2, default=_json_default))


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(type(o))
