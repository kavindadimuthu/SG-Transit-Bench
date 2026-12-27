// Data loading and geometry helpers for the SG-Transit-Bench explorer.
const BASE = "data/";

export const D = {
  meta: null, nodes: null, stops: null, links: null, services: null, instances: null,
  quality: null, hourly: null, linkIndex: new Map(), adj: null, nodeCount: 0,
};

async function json(name) {
  const r = await fetch(BASE + name);
  if (!r.ok) throw new Error(`${name}: HTTP ${r.status}`);
  return r.json();
}

export async function loadCore(progress) {
  const parts = ["meta.json", "nodes.json", "links.json", "services.json", "instances.json",
                 "quality.json", "stops.json"];
  const res = [];
  for (const p of parts) { progress?.(`Loading ${p}`); res.push(await json(p)); }
  [D.meta, D.nodes, D.links, D.services, D.instances, D.quality, D.stops] = res;
  D.nodeCount = D.nodes.lat.length;
  const L = D.links;
  D.adj = Array.from({ length: D.nodeCount }, () => []);
  for (let k = 0; k < L.i.length; k++) {
    D.linkIndex.set(key(L.i[k], L.j[k]), k);
    D.adj[L.i[k]].push([L.j[k], L.t[k]]);
    D.adj[L.j[k]].push([L.i[k], L.t[k]]);
  }
  progress?.("Loading hourly profiles");
  const hb = await (await fetch(BASE + "node_hourly.bin")).arrayBuffer();
  D.hourly = new Float32Array(hb);   // [node][4][24]
}

export const key = (a, b) => (a < b ? `${a}-${b}` : `${b}-${a}`);

export function linkPath(k) {
  const g = D.links.geom[k], pts = [];
  for (let q = 0; q < g.length; q += 2) pts.push([g[q], g[q + 1]]);
  return pts;
}

export const nodePos = (i) => [D.nodes.lon[i], D.nodes.lat[i]];

/** Polyline following street links for a sequence of global node ids. */
export function routePath(nodes) {
  const pts = [];
  for (let q = 0; q < nodes.length - 1; q++) {
    const a = nodes[q], b = nodes[q + 1];
    if (a === b) continue;
    const k = D.linkIndex.get(key(a, b));
    let seg = k === undefined ? [nodePos(a), nodePos(b)] : linkPath(k);
    if (k !== undefined && D.links.i[k] !== a) seg = seg.slice().reverse();
    pts.push(...(pts.length ? seg.slice(1) : seg));
  }
  return pts;
}

/** hourly[node][series][hour]; series 0 wd out, 1 wd in, 2 we out, 3 we in */
export const hourlyAt = (node, series, hour) => D.hourly[node * 96 + series * 24 + hour];

export function haversine(lat1, lon1, lat2, lon2) {
  const R = 6371000, r = Math.PI / 180;
  const a = Math.sin((lat2 - lat1) * r / 2) ** 2 +
    Math.cos(lat1 * r) * Math.cos(lat2 * r) * Math.sin((lon2 - lon1) * r / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(a));
}

/** WGS84 lat/lon -> SVY21 (EPSG:3414) metres; transverse Mercator (Snyder 1987), sub-mm here. */
export function toSVY21(lat, lon) {
  const a = 6378137, f = 1 / 298.257223563, e2 = f * (2 - f), ep2 = e2 / (1 - e2);
  const k0 = 1, lat0 = 1.366666, lon0 = 103.833333, FE = 28001.642, FN = 38744.572, r = Math.PI / 180;
  const M = (p) => a * ((1 - e2 / 4 - 3 * e2 * e2 / 64 - 5 * e2 ** 3 / 256) * p
    - (3 * e2 / 8 + 3 * e2 * e2 / 32 + 45 * e2 ** 3 / 1024) * Math.sin(2 * p)
    + (15 * e2 * e2 / 256 + 45 * e2 ** 3 / 1024) * Math.sin(4 * p) - (35 * e2 ** 3 / 3072) * Math.sin(6 * p));
  const p = lat * r, N = a / Math.sqrt(1 - e2 * Math.sin(p) ** 2), T = Math.tan(p) ** 2;
  const C = ep2 * Math.cos(p) ** 2, A = (lon - lon0) * r * Math.cos(p);
  const x = FE + k0 * N * (A + (1 - T + C) * A ** 3 / 6 + (5 - 18 * T + T * T + 72 * C - 58 * ep2) * A ** 5 / 120);
  const y = FN + k0 * (M(p) - M(lat0 * r) + N * Math.tan(p) * (A * A / 2 + (5 - T + 9 * C + 4 * C * C) * A ** 4 / 24
    + (61 - 58 * T + T * T + 600 * C - 330 * ep2) * A ** 6 / 720));
  return [x, y];
}

export function pointInPolygon(lon, lat, poly) {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if ((yi > lat) !== (yj > lat) && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

export function circlePolygon(lat, lon, radiusM, steps = 72) {
  const pts = [];
  for (let k = 0; k <= steps; k++) {
    const a = (2 * Math.PI * k) / steps;
    const dLat = (radiusM * Math.cos(a)) / 110574;
    const dLon = (radiusM * Math.sin(a)) / (111320 * Math.cos((lat * Math.PI) / 180));
    pts.push([lon + dLon, lat + dLat]);
  }
  return pts;
}

export function fmt(x, d = 0) {
  if (x === null || x === undefined || Number.isNaN(x)) return "–";
  return Number(x).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d });
}
