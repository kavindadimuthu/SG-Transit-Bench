# Progress log

Scope agreed on 2026-12-24: step 1 (instance pipeline), step 2 (evaluation and LTA baselines) and step 3 (web tool). The datasheet, licence review, DOI and paper are out of scope for now. The source folder `../New-Try-on-LTA` is only read, never modified.

## Status: steps 1–3 complete

### Step 1: instance pipeline (`pipeline/`)
- [x] OSM roads from the Geofabrik Malaysia-Singapore-Brunei extract (checksum verified), clipped to a Singapore + Johor box: 500k nodes, 839k directed segments in the main component
- [x] Stops snapped to roads (median 8 m; 2 Jurong Island stops flagged at about 450 m)
- [x] Opposite-side stop pairs merged by code rule and distance: 5,210 stops → 3,025 nodes
- [x] Node-level street graph: Delaunay + LTA links, detour/circuity pruning, connected; 6,842 links
- [x] Bus travel times calibrated against LTA first-bus schedules: ×2.89 free-flow (711 services)
- [x] Asymmetric links (one-way systems) use the faster direction (see below)
- [x] Hourly OD base layer per instance; boundary flows; hourly node profiles (replaced the five fixed slices on 2026-12-27)
- [x] 12 standard instances (S/M/L/XL) with Mumford files, CSV, GeoJSON and Holliday configs
- [x] Custom regions from the command line (`--custom ... --lat/--lon/--radius-km` or `--polygon`)
- [x] `pipeline/build.py` rebuilds everything (full rebuild from raw data verified)

### Step 2: evaluation (`sgtb/`)
- [x] `sgtb.evaluate`: ATT, RTT, d0–d2, d_un, unserved, coverage, constraint checks; CLI and API
- [x] Tests: matches an independent Floyd–Warshall reference exactly; file-format checks on every instance
- [x] LTA baselines for every instance × predefined period: `data/baselines/lta_baseline.{csv,md}`
- [x] `tools/install_holliday_cfgs.py` writes eval configs into the Holliday repo (not run: that repo was left untouched)

### Step 3: web tool (`tool/`, serve with `tools/serve.py`)
- [x] Explore: layers, search, node and service pages, OD arcs, hourly profiles
- [x] Demand: hourly bubbles/heatmap with play-through, weekday/weekend, busiest pairs
- [x] Quality: 8 kinds of automatic checks, click to zoom
- [x] Instances: the 12 instances; draw a circle or polygon → live preview → .zip export
- [x] Compare: upload/paste routes → metrics vs LTA, route map, per-node trip-time and change maps
- [x] Checked in the browser: the browser evaluator equals the Python baseline on S/M/L/XL; the browser builder equals the Python builder on 3 standard instances and one drawn circle

### Added 2026-12-26: zone-based small instances
- [x] Measured why tiny cuts fail (15-node cut keeps a median 5.9% of trips) and chose zoning instead
- [x] Towns picked by self-containment: Jurong West, Yishun, Woodlands, Choa Chu Kang
- [x] `pipeline/s05b_zones.py`: 12 instances SG-Z15/Z20/Z40-<town>; real-stop mapping, contiguous zones, road paths, quality report
- [x] Compact setting: connected greedy cover of real LTA routes (3–11 routes), scored as baseline variant `lta_cover`
- [x] Tests: stop mapping, contiguity, cover validity, demand preserved vs SG-M-Yishun / SG-M-JurongWest, evaluator vs reference
- [x] Explorer: zones drawn as cells, routes expanded along roads, fidelity report, compact-cover button; browser = Python on Z15 and Z40

### Added 2026-12-26: downloads in the explorer
- [x] *Download .zip* for every released instance, fetching its files (byte-identical) with selectable file groups, presets, size estimate and a README.txt
- [x] The same options for drawn-region exports, which now also include GeoJSON layers
- [x] `tools/serve.py` sends `Cache-Control: no-cache` so a rebuilt dataset or tool is never served stale
- [x] Tested: Z15 Mumford preset (13 files), sgtb preset loads in `sgtb.evaluate`, GIS preset for a drawn region, whole-island Mumford files (92 MB → 1.4 MB zip)

### Added 2026-12-27: hourly OD and time windows
- [x] Hourly OD (day type × tap-in hour, monthly counts) is the base layer of every instance: `demand/od_hourly.csv.gz`, plus `demand/boundary_hourly.csv`; SG-XL-Island is the whole network
- [x] 11 predefined periods from the island profile (peak = hours ≥ 75% of the busiest hour), checked against the data on every build; any custom window `<day_type>:<start>-<end>`; units per day, per hour, month
- [x] One definition (`sgtb/od.py`) used by the pipeline, the Python API and the CLI (`python -m sgtb.od`), and passed to the explorer through `meta.json`
- [x] `sgtb.evaluate -w <window>` / `--all-periods`; baselines for every period (396 rows)
- [x] Explorer: Demand window picker (periods + custom) drives every OD view; hourly OD files in `tool/data/od/`; downloads generate OD matrices for any periods/custom windows in any unit as sparse CSV and/or Mumford matrices
- [x] Removed the old slice files and code: `demand/<slice>.csv`, `<P>Demand_<slice>.txt`, `boundary_demand.csv`, `node_hourly.csv` (per instance), `tool/data/od_<slice>.bin`, `SLICES`/`loadOD`
- [x] Checks: 8 tests pass (periods partition the day, units, custom windows, Mumford file, island file holds all 116.4 M kept trips, zone = stop-level demand hour by hour); baselines equal the old slice values to 1e-4 (the old files were rounded to 4 decimals); 84 browser-generated OD files byte-identical to the CLI; a drawn circle's hourly OD, boundary file, Demand.txt and period statistics identical to the Python builder; browser evaluator = Python on a custom window to 4 decimals

### Added 2026-12-27: separate hourly matrices on request
- [x] `inst.hourly_stack(day_type, unit, merge_night)` → (24, n, n), or (20, n, n) with 00–05 merged
- [x] `python -m sgtb.od <instance> --hourly weekday weekend [--merge-night] --format csv mumford npy` → `hourly/` with per-hour files, a stacked .npy per day type and steps.json
- [x] Explorer download option *Separate hourly matrices* (off by default) for released and drawn instances; size estimate; refused in the browser above 400 MB (the whole island's dense stack is 1.8 GB)
- [x] Checks: 9 tests pass (stack adds up to the day, merged night, CLI output); 121 browser files (per-hour CSV/Mumford, .npy stacks incl. merged night and per-hour unit, steps.json) byte-identical to the CLI
- [x] Fixed: empty CSVs written by the browser had an extra blank line (hourly files for empty night hours, and the drawn-region hourly/boundary writers)

## Decisions taken while working (worth reviewing)
1. **Bus speed calibration.** Free-flow car speeds made trips about 2 min long, so the 5-min transfer penalty dominated. The single factor 2.89 (median scheduled/free-flow ratio) gives realistic times. A fitted line had a negative intercept, so a pure ratio was used instead.
2. **Asymmetric links.** The mean of both directions inflated 192 links where one direction is a long one-way detour (e.g. 220 m apart, 2.7 km by road one way). Rule: use the mean, unless one direction is more than 1.5× slower, then the faster direction. CBD's baseline ATT went from 12.2 to 8.5 min.
3. **Baseline routes.** Only direction 1 of two-direction services is kept (routes are symmetric). Routes are split at region exits and loops. Duplicates and contained routes are merged, and the full version is kept as `baseline_routes_full.txt`.
4. **Recommended constraints.** `n_routes` is the number of distinct LTA routes; route length runs from the 10th percentile (at least 2) to the maximum LTA route length.
5. **Minimum link time** of 5 s, or the straight-line time at 90 km/h, for nodes that snap to the same road point (31 links).
7. **Zone instances.** Zones are weighted by demand (finer where trips are dense); the anchor is the busiest node; the compact cover must be connected (an unconnected cover left 28.7% of Z15-ChoaChuKang trips unserved). Names use Z (zonal) rather than XS to separate them clearly from stop-level cuts.
6. **Demand caveat.** LTA OD data is per ride, not per journey; documented prominently in the README.
8. **OD windows.** Windows are whole hours of one day type and never cross midnight (the day type changes there). Only `Demand.txt` (weekday daily, per day) is stored as a matrix; every other matrix is generated from the hourly file, so nothing is stored twice. Number formatting in the browser follows Python's (round half to even on exact ties) so both produce identical files.

## Ideas for next steps
- Journey-level demand (link rides with a transfer heuristic) to reduce the bias towards the current network
- Time-of-day speed factors (e.g. from LTA travel-time feeds) instead of one global factor
- A second evaluation mode with route frequencies, as in Nikolić / Mumford extensions
- Reference RL / EA results on each instance (Holliday's pretrained PPO and its EA)
- Datasheet, licence review (ODbL share-alike for road-derived files), Zenodo DOI, paper

## How to resume
```bash
.venv/bin/python pipeline/build.py --from 3      # rebuild from the street graph onward
.venv/bin/python -m pytest -q tests
.venv/bin/python tools/serve.py                  # http://127.0.0.1:8765/tool/
```
