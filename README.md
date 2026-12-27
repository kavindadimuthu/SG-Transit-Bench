# SG-Transit-Bench

A transit network design benchmark built from Singapore's real bus network, real road network and observed passenger trips. It is meant for route-planning research (heuristics, metaheuristics, reinforcement learning) and is a drop-in for code written for the Mandl / Mumford instances, including Holliday et al.'s DeepRL code.

| | |
|---|---|
| Source data | LTA DataMall bus stops, routes and origin-destination passenger volumes (September 2026); OpenStreetMap roads (Geofabrik extract of 22 Dec 2026) |
| Network | 5,210 stops merged into 3,025 nodes; 6,842 street links with calibrated bus travel times |
| Demand | 116.7 M trips in the month as **hourly OD** (day type × tap-in hour) for every instance; OD matrices for 11 predefined periods or any custom time window, in trips per day, per hour or per month |
| Instances | 24 instances: 12 zone-based small ones (15, 20, 40 zones of real stops) and 12 stop-level ones (68 to 3,025 nodes), plus tools to cut your own |
| Baseline | The existing LTA network clipped to each instance, scored with the same metrics |
| Tooling | Python evaluator (`sgtb`), rebuildable pipeline, browser-based map explorer |

## Contents

```
SG-Transit-Bench/
├── data/
│   ├── instances/<name>/        released benchmark instances (see "Instance format")
│   │   └── index.json           summary of all instances
│   ├── baselines/               LTA-network scores (lta_baseline.csv / .md)
│   └── work/                    island-wide intermediate files (rebuildable)
├── sgtb/                        Python package: load instances, OD windows (sgtb.od), evaluate route sets
├── pipeline/                    the build pipeline (steps s01–s07, build.py, regions.json)
├── tool/                        the web explorer (static site; data in tool/data/)
├── tools/                       serve.py (local web server), install_holliday_cfgs.py
├── tests/                       consistency tests for instances and the evaluator
└── raw/osm/                     OpenStreetMap extract (downloaded, not edited)
```

## Quick start

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Evaluate the LTA baseline (or your own routes) on an instance:

```bash
.venv/bin/python -m sgtb.evaluate data/instances/SG-S-Yishun
.venv/bin/python -m sgtb.evaluate data/instances/SG-S-Yishun --routes my_routes.txt --all-periods -w weekday:06-10
```

From Python:

```python
from sgtb import load_instance
from sgtb.evaluate import evaluate

inst = load_instance("data/instances/SG-M-Bedok")
D = inst.drive_times_s            # n x n shortest street times (s)
dem = inst.demand("weekday_am_peak")   # n x n trips per day, 07:00-09:00 on weekdays
routes = inst.baseline_routes()   # list of node-index lists
print(evaluate(inst, routes, "weekday_am_peak"))
print(evaluate(inst, routes, "weekday:06-10"))   # any custom window of whole hours
```

Open the explorer:

```bash
.venv/bin/python tools/serve.py      # then open http://127.0.0.1:8765/tool/
```

## Instances

Stop-level size classes: S ≈ 70 nodes, M ≈ 120–210, L ≈ 380–450, XL = the whole network (zone instances are described below). Circles are measured in SVY21 metres; definitions are in `pipeline/regions.json`.

| Instance | Region | Nodes | Links | LTA routes | Route length (recommended) |
|---|---|--:|--:|--:|--|
| SG-S-Yishun | 1.5 km around Yishun | 68 | 155 | 41 | 5–21 |
| SG-S-Tampines | 1.5 km around Tampines | 71 | 161 | 35 | 5–15 |
| SG-S-JurongWest | 1.5 km around Jurong West | 71 | 154 | 34 | 4–19 |
| SG-S-Woodlands | 1.5 km around Woodlands | 71 | 147 | 28 | 3–13 |
| SG-M-Yishun | 3 km around Yishun | 124 | 274 | 53 | 5–29 |
| SG-M-SengkangPunggol | 3 km around Sengkang/Punggol | 168 | 405 | 73 | 5–22 |
| SG-M-JurongWest | 3 km around Jurong West | 186 | 389 | 57 | 5–31 |
| SG-M-Bedok | 3 km around Bedok | 206 | 430 | 82 | 5–30 |
| SG-L-ToaPayoh | 4 km around Toa Payoh | 378 | 855 | 144 | 4–33 |
| SG-L-Tampines | 5 km around Tampines | 410 | 858 | 123 | 7–38 |
| SG-L-CBD | 5 km around the city centre | 448 | 1,084 | 135 | 5–49 |
| SG-XL-Island | all of Singapore | 3,025 | 6,842 | 658 | 9–98 |

"LTA routes" is the number of distinct routes in the clipped LTA network, which is also the recommended `n_routes`. The recommended minimum route length is the 10th percentile of the LTA route lengths (at least 2) and the maximum is the longest LTA route.

### Zone instances (small: 15, 20 and 40 zones)

For methods that need small networks (Mandl has 15 nodes; many RL and exact methods are tested at 15–40), whole towns are grouped into zones of real stops, the way transport planners build traffic analysis zones. Cutting a tiny area instead would throw most real trips away: across 300 random samples, a 15-node cut keeps a median of only 5.9% of the trips touching it (40 nodes: 16.5%), while a whole 3 km town keeps 57–70%. Grouping keeps every trip of the town except those that start and end in the same zone.

The four towns are the most self-contained of 17 candidate town centres, measured as the share of trips touching a 3 km circle that stay inside it: Jurong West 70.0%, Yishun 63.4%, Woodlands 61.3%, Choa Chu Kang 56.8%.

| Instance | Town | Zones | Real stops | Links | LTA routes / compact | Route length | Trips kept | Lost inside zones | Route-time ratio |
|---|---|--:|--:|--:|--|--|--:|--:|--:|
| SG-Z15-ChoaChuKang | ChoaChuKang (3 km) | 15 | 289 | 25 | 24 / 5 | 3–7 | 49.8% | 12.4% | 0.85 |
| SG-Z15-JurongWest | JurongWest (3 km) | 15 | 333 | 30 | 22 / 4 | 3–7 | 63.6% | 9.2% | 0.75 |
| SG-Z15-Woodlands | Woodlands (3 km) | 15 | 240 | 28 | 18 / 4 | 3–6 | 51.5% | 15.9% | 0.85 |
| SG-Z15-Yishun | Yishun (3 km) | 15 | 234 | 33 | 26 / 3 | 4–10 | 58.9% | 7.1% | 0.77 |
| SG-Z20-ChoaChuKang | ChoaChuKang (3 km) | 20 | 289 | 37 | 34 / 5 | 3–9 | 52.1% | 8.4% | 0.82 |
| SG-Z20-JurongWest | JurongWest (3 km) | 20 | 333 | 40 | 27 / 5 | 2–9 | 65.5% | 6.5% | 0.85 |
| SG-Z20-Woodlands | Woodlands (3 km) | 20 | 240 | 38 | 21 / 6 | 4–8 | 56.7% | 7.5% | 0.95 |
| SG-Z20-Yishun | Yishun (3 km) | 20 | 234 | 42 | 29 / 5 | 4–11 | 59.3% | 6.6% | 0.74 |
| SG-Z40-ChoaChuKang | ChoaChuKang (3 km) | 40 | 289 | 79 | 50 / 8 | 3–14 | 55.1% | 3.0% | 0.98 |
| SG-Z40-JurongWest | JurongWest (3 km) | 40 | 333 | 90 | 40 / 7 | 3–14 | 68.2% | 2.6% | 0.91 |
| SG-Z40-Woodlands | Woodlands (3 km) | 40 | 240 | 90 | 39 / 11 | 3–11 | 59.8% | 2.4% | 0.88 |
| SG-Z40-Yishun | Yishun (3 km) | 40 | 234 | 79 | 42 / 8 | 4–18 | 61.5% | 3.1% | 0.88 |

* **Trips kept**: zone-to-zone demand as a share of all weekday trips touching the town. **Lost inside zones**: share of the town's internal trips that start and end in one zone. **Route-time ratio**: total LTA route time at zone level vs stop level (below 1 because zone routes run anchor to anchor).
* **LTA routes / compact**: the full clipped LTA network, and a compact setting of a few real LTA routes forming a connected network that serves every zone (`baseline_routes_cover.txt`, `recommended_compact` in `instance.json`). The compact counts (3–11 routes) are in the range used for Mandl-style experiments; the full network gives almost every trip a direct route.
* Every zone is a set of real stops (`zone_members.csv`: zone, node, stop code, anchor flag). Zones are contiguous on the street graph. Each zone is represented by its busiest real node (the anchor), which gives its coordinates. Each zone link stores the road path between anchors (`links.csv`, `node_path`), so a zone route can be expanded back to real stops and roads; the explorer does this when drawing routes.
* Zone instances have the same files as the others plus `zone_members.csv`, `geo/zones.geojson`, `baseline_routes_cover.txt`, and `zoning`, `quality` and `recommended_compact` sections in `instance.json`.

### LTA baseline (weekday daily demand)

| Instance | ATT (min) | RTT (min) | d0 % | d1 % | d2 % | d_un % | Coverage % |
|---|--:|--:|--:|--:|--:|--:|--:|
| SG-S-Yishun | 5.42 | 959 | 95.8 | 4.2 | 0.0 | 0.0 | 100.0 |
| SG-S-Tampines | 5.37 | 771 | 97.5 | 2.5 | 0.1 | 0.0 | 100.0 |
| SG-S-JurongWest | 6.22 | 731 | 99.6 | 0.4 | 0.0 | 0.0 | 98.6 |
| SG-S-Woodlands | 7.42 | 629 | 95.4 | 1.0 | 0.6 | 3.0 | 100.0 |
| SG-M-Yishun | 5.88 | 1,653 | 95.6 | 4.4 | 0.0 | 0.0 | 100.0 |
| SG-M-SengkangPunggol | 5.92 | 2,014 | 95.7 | 4.3 | 0.0 | 0.0 | 100.0 |
| SG-M-JurongWest | 7.39 | 1,935 | 99.2 | 0.8 | 0.0 | 0.0 | 100.0 |
| SG-M-Bedok | 6.47 | 2,582 | 96.5 | 3.3 | 0.2 | 0.1 | 98.5 |
| SG-L-ToaPayoh | 7.45 | 5,173 | 88.9 | 8.0 | 1.7 | 1.5 | 98.2 |
| SG-L-Tampines | 7.46 | 5,613 | 97.7 | 2.2 | 0.1 | 0.0 | 99.3 |
| SG-L-CBD | 8.54 | 6,536 | 80.1 | 14.3 | 2.8 | 2.8 | 96.9 |
| SG-XL-Island | 10.95 | 50,458 | 92.4 | 6.3 | 0.9 | 0.5 | 99.2 |

Zone instances, full LTA network and compact setting:

| Instance | ATT | RTT | d0 % | Compact routes | ATT | RTT | d0 % | d1 % | d2 % | d_un % |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| SG-Z15-ChoaChuKang | 7.46 | 924 | 99.0 | 5 | 8.54 | 237 | 90.6 | 9.4 | 0.0 | 0.0 |
| SG-Z15-JurongWest | 7.74 | 728 | 99.7 | 4 | 10.94 | 189 | 84.3 | 15.7 | 0.0 | 0.0 |
| SG-Z15-Woodlands | 9.07 | 677 | 99.2 | 4 | 15.10 | 176 | 78.1 | 21.3 | 0.5 | 0.0 |
| SG-Z15-Yishun | 6.06 | 882 | 99.7 | 3 | 8.69 | 151 | 78.2 | 20.9 | 1.0 | 0.0 |
| SG-Z20-ChoaChuKang | 6.92 | 1,135 | 98.8 | 5 | 11.81 | 227 | 83.2 | 15.7 | 1.1 | 0.0 |
| SG-Z20-JurongWest | 8.14 | 944 | 99.7 | 5 | 10.36 | 260 | 79.5 | 20.5 | 0.0 | 0.0 |
| SG-Z20-Woodlands | 9.53 | 847 | 99.3 | 6 | 11.61 | 291 | 83.2 | 16.8 | 0.0 | 0.0 |
| SG-Z20-Yishun | 5.94 | 919 | 99.7 | 5 | 7.27 | 225 | 83.9 | 15.8 | 0.3 | 0.0 |
| SG-Z40-ChoaChuKang | 6.92 | 1,569 | 99.2 | 8 | 11.30 | 311 | 65.4 | 31.3 | 3.2 | 0.1 |
| SG-Z40-JurongWest | 7.49 | 1,480 | 98.3 | 7 | 11.36 | 340 | 65.2 | 34.6 | 0.3 | 0.0 |
| SG-Z40-Woodlands | 8.56 | 1,337 | 98.9 | 11 | 10.56 | 447 | 76.3 | 23.3 | 0.2 | 0.2 |
| SG-Z40-Yishun | 6.26 | 1,314 | 98.7 | 8 | 8.71 | 369 | 72.7 | 26.1 | 1.1 | 0.0 |

Every predefined period and both variants (`lta`, `lta_cover`) are in `data/baselines/lta_baseline.csv`. Read d0 with the demand caveat below in mind.

## Instance format

Each `data/instances/<name>/` holds:

| File | Contents |
|---|---|
| `mumford/<P>Coords.txt` | Mumford format: node count, then `x y` per node (SVY21 / EPSG:3414 metres). `P` is the name without dashes, e.g. `SGSYishun`. |
| `mumford/<P>TravelTimes.txt` | n×n link travel times in **minutes**; `inf` where there is no street link, 0 on the diagonal. Symmetric. |
| `mumford/<P>Demand.txt` | n×n average trips per day on weekdays (window `weekday_daily`). Matrices for other windows: `python -m sgtb.od` or the explorer. |
| `nodes.csv` | `idx` (0-based index used everywhere), `global_id`, name, lat/lon, x/y, member LTA stop codes, hub flag, number of services, worst snap distance |
| `links.csv` | undirected links `i < j`: benchmark time `time_s`, directed times, road lengths, straight-line distance, whether an LTA service uses the link and which |
| `demand/od_hourly.csv.gz` | **hourly OD base layer**: `day_type, hour, o, d, trips_month` (see "OD demand") |
| `demand/boundary_hourly.csv` | per node, day type and hour: trips to and from places outside the instance (monthly totals) |
| `baseline_routes.txt` | the LTA network clipped to the region, one route per line (0-based node indices) |
| `baseline_routes.csv` | the same with service numbers, plus the services each route also stands for |
| `baseline_routes_full.txt` | the clipped LTA network before de-duplication |
| `geo/*.geojson` | nodes, links (road geometry) and baseline routes for GIS tools |
| `holliday_eval.yaml` | evaluation config for Holliday et al.'s code |
| `instance.json` | metadata: region, sizes, demand section (base file, days, units, per-period statistics), recommended constraints, units, sources |

## OD demand

**Base layer.** Every instance stores its OD demand by hour in `demand/od_hourly.csv.gz`:

| Column | Meaning |
|---|---|
| `day_type` | `weekday`, or `weekend` (weekends and public holidays), as published by LTA |
| `hour` | 0–23, the hour the passenger tapped in |
| `o`, `d` | local node (or zone) indices, `o ≠ d` |
| `trips_month` | total trips in September 2026 (22 weekdays, 8 weekend days), exact integers |

One hour of one day type is the finest detail LTA publishes. The whole network is the instance `SG-XL-Island` (all 3,025 nodes); its hourly file holds every OD trip kept by the pipeline (116.4 M).

**Windows.** Any other OD matrix is a sum of hours of one day type, called a window: a predefined period name, or `<day_type>:<start>-<end>` in whole hours with the end excluded, e.g. `weekday:06-10` for 06:00–10:00. Windows do not cross midnight, because the day type changes there.

**Predefined periods.** A peak is the run of hours carrying at least 75% of the busiest hour of that day type, measured on the island-wide hourly profile (weekday 07, 08, 17, 18; weekend 08–19). The pipeline checks this rule against the data on every build. The weekday periods cover the day without overlap, and so do the weekend periods:

| Period | Day type | Hours | Note |
|---|---|---|---|
| `weekday_daily` (default) | weekday | 00–24 | the Mumford `Demand.txt` and the published baselines |
| `weekday_night` | weekday | 00–05 | almost no service |
| `weekday_early` | weekday | 05–07 | start of service, rising demand |
| `weekday_am_peak` | weekday | 07–09 | |
| `weekday_interpeak` | weekday | 09–17 | |
| `weekday_pm_peak` | weekday | 17–19 | |
| `weekday_evening` | weekday | 19–24 | |
| `weekend_daily` | weekend | 00–24 | |
| `weekend_early` | weekend | 00–08 | |
| `weekend_day` | weekend | 08–20 | flat weekend plateau |
| `weekend_evening` | weekend | 20–24 | |

**Units.**

| Unit | Meaning |
|---|---|
| `per_day` (default) | average trips per day of that day type inside the window: `trips_month / days` |
| `per_hour` | `per_day / window length in hours`; compares windows of different length, and gives a design-hour rate for frequency or capacity work |
| `month` | total trips in the month inside the window, exact integers |

**Getting matrices.**

```bash
.venv/bin/python -m sgtb.od data/instances/SG-M-Yishun --list
.venv/bin/python -m sgtb.od data/instances/SG-M-Yishun -w weekday_am_peak -w weekday:06-10 \
    --unit per_hour --format csv mumford npy --out od_out/
.venv/bin/python -m sgtb.od data/instances/SG-XL-Island --all-periods --out island_od/   # whole network
```

```python
from sgtb import load_instance
from sgtb.od import od_matrix, od_table
inst = load_instance("data/instances/SG-Z20-Yishun")
M = od_matrix(inst, "weekday_pm_peak")              # n x n numpy array, trips per day
T = od_table(inst, "weekend:10-14", unit="month")   # sparse DataFrame o, d, trips_month
H = inst.hourly                                     # the base table itself
```

The CLI writes `<window>_<unit>.csv` (sparse `o, d, value`), `<P>Demand_<window>_<unit>.txt` (n×n Mumford layout, usable as `Demand.txt` in Mumford/Holliday code) and `.npy`. The explorer produces the same files byte for byte (checked on 84 window files covering every period, three custom windows and all three units, and 121 hourly files).

**Separate hourly matrices (on request).** The dataset stores only the single hourly file. When a model needs one matrix per hour (e.g. RL for time-dependent or adaptive planning), generate them:

```bash
.venv/bin/python -m sgtb.od data/instances/SG-Z15-Yishun --hourly weekday weekend --format npy csv --out od_out/
# od_out/hourly/weekday_hourly_per_day.npy   array (24, n, n), one matrix per tap-in hour
# od_out/hourly/weekday_07-08_per_day.csv    one sparse file per hour (mumford: one n x n file per hour)
# od_out/hourly/steps.json                   which hours each step covers
```

```python
S = inst.hourly_stack("weekday")                                  # (24, n, n), trips per day in each hour
S = inst.hourly_stack("weekday", unit="month", merge_night=True)  # (20, n, n), 00-05 as one step
```

`--merge-night` / `merge_night=True` folds the nearly empty hours 00–05 into one step, giving 20 steps a day. For one-hour steps, `per_day` and `per_hour` give the same values. A dense stack for the whole island is about 1.8 GB (24 × 3,025² float64); use sparse CSV for it, or a smaller instance.

**Caveats.** LTA counts each bus ride separately, so a journey with a transfer appears as two shorter trips (see "Known limitations"). Hourly matrices are sparse on stop-level instances: in a weekday peak hour about three quarters of the island's node pairs carry under one trip per day. Prefer multi-hour windows there, or the zone instances.

## Evaluation

`sgtb.evaluate` uses the same definitions as the Mandl/Mumford literature and Holliday et al.'s simulator, so results are comparable:

* Routes are symmetric: each one runs in both directions.
* A leg between consecutive route stops takes the shortest street time between them. Stop dwell is 0 s; it is already part of the calibrated link times.
* Passengers take the fastest itinerary. Each transfer adds a 300 s penalty and there is no walking between nodes.

| Metric | Meaning |
|---|---|
| `ATT_min` | average passenger travel time over served demand (min, including transfer penalties) |
| `RTT_min` | total route time, both directions, over all routes (min): the operator cost |
| `d0`, `d1`, `d2` | % of demand served with 0, 1 or 2 transfers |
| `d_un` | % of demand needing more than 2 transfers or not served |
| `unserved_pct`, `disconnected_pairs` | demand with no transit connection |
| `node_coverage_pct` | % of nodes on at least one route |
| `constraints` | routes outside the length bounds, with repeated stops, or with legs between non-adjacent nodes |

The evaluator is checked against an independent Floyd–Warshall implementation in `tests/test_benchmark.py`. The browser evaluator in the explorer gives the same values (checked on S, M, L and XL instances).

### Using the instances with Holliday et al.'s DeepRL code

```bash
.venv/bin/python tools/install_holliday_cfgs.py --holliday-dir /path/to/2025-AHolliday-DeepRL-Research
# then, in that repository:
python learning/eval_route_generator.py +model.weights=W.pt +eval=sg-s-yishun
python learning/bee_colony.py +eval=sg-m-bedok init.path=output_routes/...
```

The configs set `scale_dynamically: false` because the coordinates are already in metres. Their transfer penalty (300 s) and zero stop time match `sgtb.evaluate`. Their code runs Floyd–Warshall on the GPU, which is fine up to the L instances. The XL instance (3,025 nodes) needs a lot of memory.

## The explorer (web tool)

`tool/` is a static site using MapLibre GL, deck.gl and JSZip from public CDNs, with a CARTO or OpenStreetMap basemap. Serve the dataset root (`tools/serve.py`) so the tool can link to instance files. It has five panels:

* **Explore**: stops, merged nodes, street links (bus-time and free-flow time on hover) and all LTA services coloured by operator. Search by stop code, name or service. A node's page shows its member stops, services, an hourly profile and its top destinations, drawn as arcs.
* **Demand window** (top bar): choose a predefined period or a custom window (day type, start and end hour). It drives every OD view: island totals, a node's top destinations, the busiest pairs, the drawn-region preview and the Compare evaluation. The browser sums the hourly OD files (`tool/data/od/`) for the window.
* **Demand**: trips starting or ending at each node by hour, as bubbles or a heatmap. You can play through the day, compare weekday with weekend, and see the busiest node pairs for the demand window.
* **Quality**: the automatic checks from the build, each clickable on the map: stops far from roads, OD codes with no coordinates, asymmetric or circuitous links, links with a minimum time applied, dead ends, gaps in stop sequences, and long express links.
* **Instances**: all 24 instances with region outline (zone instances show their zones, fidelity report and compact setting), baseline routes, demand for every predefined period, and the LTA baseline for the current period. You can draw your own circle or polygon, preview node, link, route and demand counts live, and download it as a .zip in the same format. The Python builder gives the same instance (checked on S, M, L and a drawn circle).
* **Downloads**: every instance has a *Download .zip* button. Choose the file groups: metadata (always), hourly OD base, Mumford files, CSV tables, LTA baseline routes and GeoJSON. Then choose OD matrices for time windows: tick predefined periods, add custom windows, pick the unit (per day, per hour, per month) and the format (sparse CSV and/or Mumford matrix). Optionally tick *Separate hourly matrices* (weekday and/or weekend, merge 00–05, stacked .npy, per-hour CSV or Mumford), which gives the same files as `sgtb.od --hourly`. Presets are *Everything*, *For sgtb.evaluate*, *Mumford / Holliday* and *GIS*. The panel shows the file count and size; the zip includes a README.txt listing its contents. The same options apply to regions you draw yourself, whose hourly OD base is built in the browser and matches the Python builder.
* **Compare**: upload or paste a route set (text, or a JSON list of lists) for any instance. You get every metric next to the LTA baseline, the routes on the map, and per-node average trip time or change versus LTA as a colour map.

## How the dataset is built

Run everything with `python pipeline/build.py`, or resume with `--from N`. It takes about 3 minutes in total on a 20-core laptop. All parameters are in `pipeline/common.py`.

1. **Roads (`s01`)**: bus-usable OSM ways (motorway to service roads, busways; private access excluded unless buses are allowed) in a box covering Singapore and the Johor side of the causeways. One-way tags and roundabouts are respected. Speeds come from `maxspeed` or road-class defaults. Only the largest strongly connected component is kept.
2. **Stops to nodes (`s02`)**: road segments are split into pieces of at most 15 m. Each stop snaps to the nearest non-service road; interchanges and terminals may snap to service roads. Opposite-side stop pairs are merged: codes share the first four digits, the last digits sum to 10 (e.g. 57071/57079), the two are mutual nearest within 200 m. Stops closer than 40 m are also merged. Result: 5,210 stops → 3,025 nodes (2,176 pairs).
3. **Street graph (`s03`)**: candidate links come from a Delaunay triangulation of nodes (up to 2 km) plus every pair of nodes consecutive on an LTA service. Road times in both directions come from Dijkstra on the OSM graph. Delaunay-only links are dropped if another node lies on the way (detour ≤ 10%) or the road is more than 2.5× the straight line. LTA links are always kept, so every existing route is feasible.
   * Link time is the mean of both directions, or the faster direction when one is more than 1.5× slower (one-way systems: the opposite-direction service uses its own stop on another road).
   * **Bus time calibration**: free-flow times are multiplied by **2.89**, the median ratio of LTA's scheduled weekday first-bus run times to the free-flow time along the same services (711 services). This brings in dwell, acceleration and traffic in one robust factor. The free-flow times are kept in `links.csv` and the explorer.
4. **Demand (`s04`)**: stop-level OD is summed to node level, keeping day type and hour: this is the island-wide hourly OD base layer. Dropped: trips with stop codes missing from `bus_stops.csv` (239,064, 0.2%) and trips within a single node (16,987). The hourly profile and the peak hours are recorded in `s04_stats.json`, and the build stops if the predefined periods no longer match the peak rule.
5. **Instances (`s05`)**: nodes inside the region are selected and the largest connected piece is kept; dropped nodes are listed in `instance.json`. Their hourly OD (`od_hourly.csv.gz`), hourly boundary flows and per-period statistics are written by one function shared with `s05b`; `Demand.txt` is the default window. The LTA network is clipped:
   * Services are split where they leave the region or would revisit a node.
   * Only direction 1 of two-direction services is kept, since routes are symmetric.
   * Routes identical to, or contained in, another route are merged.
6. **Zone instances (`s05b`)**: the town (3 km circle, largest connected part) is grouped by weighted k-medoids on street travel time; weights are weekday trips per node, so zones are finer where demand is high. Best of 30 seeded starts. Each node joins the zone whose medoid it reaches fastest by road (contiguity is checked and repaired). Zones are linked where a street link joins them, with the anchor-to-anchor road time; links not used by an LTA service are dropped if a third zone lies on the way (detour ≤ 5%). Hourly OD and boundary flows are summed to zones (trips within one zone drop out and are reported), and LTA routes are mapped to zones; routes are split at revisits and de-duplicated, and the compact cover is chosen greedily.
7. **Baselines (`s06`)** and **web data (`s07`)**.

Make your own instance from the command line:

```bash
.venv/bin/python pipeline/s05b_zones.py --custom SG-Z25-Bedok --lat 1.3245 --lon 103.93 --radius-km 3 --zones 25
.venv/bin/python pipeline/s05_instances.py --custom SG-Custom-AMK --lat 1.374 --lon 103.847 --radius-km 2
.venv/bin/python pipeline/s05_instances.py --custom SG-Custom-X --polygon region.geojson
```

## Known limitations

* **Demand is by ride, not by journey.** LTA's OD volumes count each bus ride (tap-in to tap-out) separately, so a journey with a transfer appears as two direct rides. Demand is therefore biased towards pairs the current network already connects directly, which is why d0 is high for the LTA baseline. Treat d0/d1/d2 as relative measures between route sets, not as real transfer rates.
* **One speed factor.** Bus times are free-flow road times × 2.89 everywhere. There is no time-of-day congestion, and no separate dwell per stop.
* **Undirected abstraction.** Merging opposite-side stops and using symmetric routes follow the Mumford convention. Directional differences (one-way loops, different stops per direction) are simplified.
* **No frequencies or capacities.** As with Mandl/Mumford, the problem is route design only; headways, fleet size and crowding are not modelled.
* **Snapshot dates.** OD data is for September 2026. The stops and routes files carry no extraction date, so small mismatches are possible.
* **Zone aggregation.** Zone instances trade spatial detail for realistic demand: trips within one zone (2–16% of town trips) are dropped, and zone routes run anchor to anchor, so their times are 0.74–0.98× the stop-level route times. The per-instance numbers are in `instance.json` (`quality`) and the Instances panel.
* **Edge cases** (see the Quality panel): two Jurong Island stops are about 450 m from the nearest OSM road the pipeline allows; cross-border stops in Johor are part of SG-XL-Island; 43 LTA links have circuitous road paths in both directions, probably from snapping or OSM turn tags.

## Attribution

Contains information from LTA DataMall accessed in 2026, made available under the terms of the Singapore Open Data Licence. Road data © OpenStreetMap contributors, available under the Open Database Licence (ODbL). Basemaps © CARTO / OpenStreetMap. The evaluation conventions follow Mumford (2013) and Holliday, El-Geneidy & Dudek (2025), "Learning heuristics for transit network design and improvement with deep reinforcement learning", *Transportmetrica B*.
