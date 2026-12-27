// Build a benchmark instance for a region in the browser (port of pipeline/s05_instances.py).
// The Python builder is the reference; this export matches it up to number rounding.
import { D, toSVY21, pointInPolygon, linkPath, routePath } from "./data.js";
import { wanted, readme } from "./download.js";
import { regionDemand, demandMeta, addWindowFiles, gzip, localCounts, mumfordText, parseWindow, loadWindow } from "./od.js";

export function selectNodes(region) {
  const N = D.nodes, out = [];
  // circles are measured in SVY21 metres, exactly as the Python builder does
  const [cx, cy] = region.type === "circle" ? toSVY21(region.lat, region.lon) : [0, 0];
  for (let i = 0; i < D.nodeCount; i++) {
    if (region.type === "all") out.push(i);
    else if (region.type === "circle") {
      if (Math.hypot(N.x[i] - cx, N.y[i] - cy) <= region.radius_km * 1000) out.push(i);
    } else if (region.type === "polygon") {
      if (pointInPolygon(N.lon[i], N.lat[i], region.coords)) out.push(i);
    } else if (region.type === "nodes") {
      return region.nodes.slice().sort((a, b) => a - b);
    }
  }
  return out;
}

/** Largest connected component of the street graph induced by the selected nodes. */
export function regionGraph(sel) {
  const inSet = new Set(sel), L = D.links, edges = [];
  for (let k = 0; k < L.i.length; k++) if (inSet.has(L.i[k]) && inSet.has(L.j[k])) edges.push(k);
  const parent = new Map(sel.map((v) => [v, v]));
  const find = (a) => { while (parent.get(a) !== a) { parent.set(a, parent.get(parent.get(a))); a = parent.get(a); } return a; };
  for (const k of edges) { const a = find(L.i[k]), b = find(L.j[k]); if (a !== b) parent.set(Math.max(a, b), Math.min(a, b)); }
  const size = new Map();
  for (const v of sel) { const r = find(v); size.set(r, (size.get(r) || 0) + 1); }
  let best = null, bs = -1;
  for (const [r, s] of size) if (s > bs) { bs = s; best = r; }
  const gids = sel.filter((v) => find(v) === best).sort((a, b) => a - b);
  const dropped = sel.filter((v) => find(v) !== best);
  const g2l = new Map(gids.map((g, k) => [g, k]));
  const links = { i: [], j: [], t: [], k: [] };
  for (const k of edges) {
    if (!g2l.has(L.i[k]) || !g2l.has(L.j[k])) continue;
    let a = g2l.get(L.i[k]), b = g2l.get(L.j[k]);
    if (a > b) [a, b] = [b, a];
    links.i.push(a); links.j.push(b); links.t.push(L.t[k]); links.k.push(k);
  }
  const ord = links.i.map((_, q) => q).sort((p, q) => links.i[p] - links.i[q] || links.j[p] - links.j[q]);
  for (const f of ["i", "j", "t", "k"]) links[f] = ord.map((q) => links[f][q]);
  return { gids, g2l, links, dropped };
}

function contained(a, b) {
  if (a.length > b.length) return false;
  const sb = ` ${b.join(" ")} `;
  return sb.includes(` ${a.join(" ")} `) || sb.includes(` ${a.slice().reverse().join(" ")} `);
}

/** LTA services clipped to the region, split at exits and loops, then de-duplicated. */
export function baselineRoutes(g2l) {
  const dirs = new Map();
  for (const s of D.services) dirs.set(s.s, (dirs.get(s.s) || 0) + 1);
  const full = [];
  for (const s of D.services) {
    if (dirs.get(s.s) > 1 && s.d !== 1) continue;
    const pieces = []; let cur = [];
    for (const g of s.nodes) {
      const v = g2l.has(g) ? g2l.get(g) : -1;
      if (v < 0) { if (cur.length >= 2) pieces.push(cur); cur = []; continue; }
      if (cur.length && cur[cur.length - 1] === v) continue;
      if (cur.includes(v)) { if (cur.length >= 2) pieces.push(cur); cur = [cur[cur.length - 1], v]; continue; }
      cur.push(v);
    }
    if (cur.length >= 2) pieces.push(cur);
    pieces.forEach((p, k) => full.push({ service: s.s, direction: s.d, piece: k, nodes: p }));
  }
  const order = full.map((_, k) => k).sort((a, b) => full[b].nodes.length - full[a].nodes.length);
  const kept = [];
  for (const k of order) {
    const r = full[k];
    const host = kept.find((h) => contained(r.nodes, h.nodes));
    if (!host) kept.push({ ...r, services: [`${r.service}-${r.direction}`] });
    else host.services.push(`${r.service}-${r.direction}`);
  }
  kept.sort((a, b) => (a.service < b.service ? -1 : a.service > b.service ? 1 : a.piece - b.piece));
  return { full, routes: kept };
}

function percentile(arr, p) {   // numpy 'linear' interpolation
  const a = arr.slice().sort((x, y) => x - y), h = (a.length - 1) * p / 100;
  const lo = Math.floor(h), hi = Math.ceil(h);
  return a[lo] + (a[hi] - a[lo]) * (h - lo);
}

export async function buildInstance(name, region, progress) {
  const sel = selectNodes(region);
  const { gids, g2l, links, dropped } = regionGraph(sel);
  const n = gids.length;
  const demand = await regionDemand(g2l, n, progress);
  const br = baselineRoutes(g2l);
  const lens = br.routes.length ? br.routes.map((r) => r.nodes.length) : [2];
  const recommended = { n_routes: br.routes.length,
    min_route_len: Math.max(2, Math.floor(percentile(lens, 10))), max_route_len: Math.max(...lens) };
  return { name, region, gids, g2l, links, dropped, n, demand, baseline: br, recommended };
}

/** Summary used by the live preview while drawing. */
export function previewRegion(region, od) {
  const sel = selectNodes(region);
  if (!sel.length) return null;
  const { gids, links, dropped } = regionGraph(sel);
  const inSet = new Set(gids);
  let internal = 0, leave = 0, enter = 0;
  for (let k = 0; k < od.n; k++) {
    const oi = inSet.has(od.o[k]), di = inSet.has(od.d[k]);
    if (oi && di) internal += od.t[k]; else if (oi) leave += od.t[k]; else if (di) enter += od.t[k];
  }
  const g2l = new Map(gids.map((g, k) => [g, k]));
  const br = baselineRoutes(g2l);
  return { n: gids.length, links: links.i.length, dropped: dropped.length, internal, leave, enter,
    routes: br.routes.length, pieces: br.full.length, gids };
}

const mat = (n, fill) => Array.from({ length: n }, () => new Array(n).fill(fill));
const matText = (M, dec) => M.map((r) => r.map((v) => (Number.isFinite(v) ? v.toFixed(dec) : "inf")).join(" ")).join("\n") + "\n";

export async function instanceZip(inst, opts, progress) {
  const zip = new JSZip();
  const root = zip.folder(inst.name), pre = inst.name.replace(/-/g, ""), added = [];
  // add a file if the download options keep it; content may be a function (computed only if kept)
  const add = (path, content, always = false) => {
    if (!always && !wanted(path, opts)) return;
    root.file(path, typeof content === "function" ? content() : content); added.push(path);
  };
  const N = D.nodes, n = inst.n;
  // Mumford files
  const travelTimes = () => {
    const T = mat(n, Infinity);
    for (let q = 0; q < n; q++) T[q][q] = 0;
    inst.links.i.forEach((a, q) => { const b = inst.links.j[q]; T[a][b] = T[b][a] = inst.links.t[q] / 60; });
    return matText(T, 4);
  };
  add(`mumford/${pre}Coords.txt`, `${n}\n` + inst.gids.map((g) => `${N.x[g].toFixed(2)} ${N.y[g].toFixed(2)}`).join("\n") + "\n");
  add(`mumford/${pre}TravelTimes.txt`, travelTimes);
  const daily = parseWindow(D.meta.od.default_window);
  if (wanted(`mumford/${pre}Demand.txt`, opts))
    add(`mumford/${pre}Demand.txt`, mumfordText(localCounts(await loadWindow(daily), inst.g2l), daily, "per_day", n));
  if (wanted("demand/od_hourly.csv.gz", opts)) {
    add("demand/od_hourly.csv.gz", await gzip(inst.demand.hourlyCsv));
    add("demand/boundary_hourly.csv", inst.demand.boundaryCsv);
  }
  add("nodes.csv", "idx,global_id,name,lat,lon,x,y,n_stops,stops,is_hub,n_services\n" + inst.gids.map((g, k) =>
    [k, g, `"${N.name[g].replace(/"/g, '""')}"`, N.lat[g], N.lon[g], N.x[g], N.y[g], N.stops[g].split(";").length,
     N.stops[g], N.hub[g] ? "True" : "False", N.svc[g]].join(",")).join("\n") + "\n");
  const L = D.links;
  add("links.csv", "i,j,global_i,global_j,time_s,time_ij_s,time_ji_s,length_ij_m,euclid_m,in_lta,lta_services\n" +
    inst.links.k.map((k, q) => [inst.links.i[q], inst.links.j[q], L.i[k], L.j[k], L.t[k], L.tij[k], L.tji[k], L.len[k], L.euc[k],
      L.lta[k] ? "True" : "False", L.svc[k]].join(",")).join("\n") + "\n");
  const br = inst.baseline;
  add("baseline_routes.txt", `# LTA bus network clipped to ${inst.name}: ${br.routes.length} distinct routes (${br.full.length} service pieces), 0-based node indices\n` +
    br.routes.map((r) => r.nodes.join(" ")).join("\n") + "\n");
  add("baseline_routes_full.txt", br.full.map((r) => r.nodes.join(" ")).join("\n") + "\n");
  add("baseline_routes.csv", "route,service,direction,piece,n_nodes,also_serves,nodes\n" + br.routes.map((r, k) =>
    [k, r.service, r.direction, r.piece, r.nodes.length, r.services.slice(1).join(";"), r.nodes.join(" ")].join(",")).join("\n") + "\n");
  add("holliday_eval.yaml", `csv: true\nn_routes: ${inst.recommended.n_routes}\nmin_route_len: ${inst.recommended.min_route_len}\n` +
    `max_route_len: ${inst.recommended.max_route_len}\ndataset:\n  type: mumford\n  path: <SG-Transit-Bench>/data/instances/${inst.name}/mumford\n  city: ${pre}\n  scale_dynamically: false\n`);
  add("instance.json", JSON.stringify({
    name: inst.name, file_prefix: pre, region: inst.region, n_nodes: n, n_links: inst.links.i.length,
    nodes_dropped_disconnected: inst.dropped, demand: demandMeta(inst.demand.periods),
    baseline: { n_routes: br.routes.length, n_service_pieces: br.full.length }, recommended: inst.recommended,
    evaluation: { transfer_penalty_s: D.meta.transfer_penalty_s, symmetric_routes: true, mean_stop_time_s: 0 },
    units: { coords: "SVY21 / EPSG:3414 metres", travel_times_txt: "minutes", links_csv: "seconds, metres",
             demand: "see the demand section" },
    generated_by: "SG-Transit-Bench web tool (the Python builder pipeline/s05_instances.py is the reference)",
  }, null, 2));
  if (inst.region.type === "polygon" || inst.region.type === "circle")
    add("region.geojson", JSON.stringify({ type: "Feature", properties: { name: inst.name },
      geometry: { type: "Polygon", coordinates: [inst.region.coords || inst.region.ring] } }));
  // GeoJSON for GIS tools (same layers as the released instances)
  const fc = (features) => JSON.stringify({ type: "FeatureCollection", features });
  const line = (coords, properties) => ({ type: "Feature", properties, geometry: { type: "LineString", coordinates: coords } });
  add("geo/nodes.geojson", () => fc(inst.gids.map((g, k) => ({ type: "Feature",
    properties: { idx: k, name: N.name[g], stops: N.stops[g], is_hub: !!N.hub[g], n_services: N.svc[g] },
    geometry: { type: "Point", coordinates: [N.lon[g], N.lat[g]] } }))));
  add("geo/links.geojson", () => fc(inst.links.k.map((k, q) => line(linkPath(k),
    { i: inst.links.i[q], j: inst.links.j[q], time_s: +L.t[k].toFixed(1), in_lta: !!L.lta[k] }))));
  add("geo/baseline_routes.geojson", () => fc(br.routes.map((r, k) => line(routePath(r.nodes.map((v) => inst.gids[v])),
    { route: k, service: r.service, direction: r.direction, n_nodes: r.nodes.length }))));
  await addWindowFiles((path, content) => add(path, content, true), { name: inst.name, g2l: inst.g2l, n, prefix: pre }, opts, progress);
  root.file("README.txt", readme(inst.name, "stops", [...added, "README.txt"], opts));
  return zip.generateAsync({ type: "blob" });
}
