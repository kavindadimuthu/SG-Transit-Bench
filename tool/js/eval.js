// Browser port of sgtb/evaluate.py (same definitions; see that file for documentation).
export const TRANSFER_PENALTY_S = 300;

class Heap {   // binary min-heap of (key, value) pairs
  constructor(cap = 1024) { this.k = new Float64Array(cap); this.v = new Int32Array(cap); this.n = 0; }
  push(key, val) {
    if (this.n === this.k.length) {
      const k = new Float64Array(this.n * 2); k.set(this.k); this.k = k;
      const v = new Int32Array(this.n * 2); v.set(this.v); this.v = v;
    }
    let i = this.n++;
    while (i > 0) {
      const p = (i - 1) >> 1;
      if (this.k[p] <= key) break;
      this.k[i] = this.k[p]; this.v[i] = this.v[p]; i = p;
    }
    this.k[i] = key; this.v[i] = val;
  }
  pop() {   // returns value; key in this.lastKey
    const topV = this.v[0]; this.lastKey = this.k[0];
    const key = this.k[--this.n], val = this.v[this.n];
    let i = 0;
    for (;;) {
      let c = 2 * i + 1;
      if (c >= this.n) break;
      if (c + 1 < this.n && this.k[c + 1] < this.k[c]) c++;
      if (this.k[c] >= key) break;
      this.k[i] = this.k[c]; this.v[i] = this.v[c]; i = c;
    }
    this.k[i] = key; this.v[i] = val;
    return topV;
  }
}

/** CSR adjacency from edge lists. */
function csr(nv, from, to, w, flag) {
  const deg = new Int32Array(nv + 1);
  for (const f of from) deg[f + 1]++;
  for (let i = 0; i < nv; i++) deg[i + 1] += deg[i];
  const pos = deg.slice(0, nv), col = new Int32Array(from.length), wt = new Float64Array(from.length);
  const fl = new Uint8Array(from.length);
  for (let e = 0; e < from.length; e++) {
    const p = pos[from[e]]++; col[p] = to[e]; wt[p] = w[e]; fl[p] = flag ? flag[e] : 0;
  }
  return { ptr: deg, col, wt, fl };
}

/** Street-graph shortest path times from one source (seconds). */
export function streetDijkstra(G, n, src) {
  const dist = new Float64Array(n).fill(Infinity), h = new Heap(n);
  dist[src] = 0; h.push(0, src);
  while (h.n) {
    const u = h.pop(), du = h.lastKey;
    if (du > dist[u]) continue;
    for (let e = G.ptr[u]; e < G.ptr[u + 1]; e++) {
      const v = G.col[e], nd = du + G.wt[e];
      if (nd < dist[v]) { dist[v] = nd; h.push(nd, v); }
    }
  }
  return dist;
}

/**
 * inst: { n, links: {i[], j[], t[]}, recommended: {min_route_len, max_route_len} }
 * routes: arrays of local node indices; demand: {o[], d[], t[]} (local indices, trips/day)
 * Returns metrics plus per-node average travel time of trips starting there.
 */
export async function evaluate(inst, routes, demand, opts = {}) {
  const n = inst.n, P = TRANSFER_PENALTY_S, stopTime = opts.stopTime ?? 0;
  const progress = opts.progress ?? (() => {});
  const L = inst.links, E2 = L.i.length;
  const SG = csr(n, [...L.i, ...L.j], [...L.j, ...L.i], [...L.t, ...L.t]);
  const adjSet = new Set();
  for (let k = 0; k < E2; k++) adjSet.add(L.i[k] * n + L.j[k]), adjSet.add(L.j[k] * n + L.i[k]);
  const dcache = new Map();
  const D = (a, b) => {
    let row = dcache.get(a);
    if (!row) { row = streetDijkstra(SG, n, a); dcache.set(a, row); }
    return row[b];
  };
  const minLen = opts.minLen ?? inst.recommended.min_route_len;
  const maxLen = opts.maxLen ?? inst.recommended.max_route_len;
  const viol = { too_short: 0, too_long: 0, repeated_stops: 0, non_adjacent_legs: 0, bad_node_ids: 0 };
  const clean = [];
  for (const r of routes) {
    if (r.some((v) => !(Number.isInteger(v) && v >= 0 && v < n))) { viol.bad_node_ids++; continue; }
    if (r.length < minLen) viol.too_short++;
    if (r.length > maxLen) viol.too_long++;
    if (new Set(r).size !== r.length) viol.repeated_stops++;
    for (let q = 0; q < r.length - 1; q++) if (!adjSet.has(r[q] * n + r[q + 1])) viol.non_adjacent_legs++;
    if (r.length >= 2) clean.push(r);
  }
  let rtt = 0;
  for (const r of clean) for (let q = 0; q < r.length - 1; q++)
    rtt += D(r[q], r[q + 1]) + D(r[q + 1], r[q]) + 2 * stopTime;

  // transit state graph: 0..n-1 stops, then one state per (route, position)
  const from = [], to = [], w = [], fl = [];
  let ns = n;
  for (const r of clean) {
    const base = ns; ns += r.length;
    r.forEach((v, k) => {
      from.push(v, base + k); to.push(base + k, v); w.push(P, 1e-9); fl.push(1, 0);
    });
    for (let k = 0; k < r.length - 1; k++) {
      from.push(base + k, base + k + 1); to.push(base + k + 1, base + k);
      w.push(D(r[k], r[k + 1]) + stopTime, D(r[k + 1], r[k]) + stopTime); fl.push(0, 0);
    }
  }
  const G = csr(ns, from, to, w, fl);

  // demand grouped by origin
  const byO = new Map();
  let total = 0;
  for (let k = 0; k < demand.o.length; k++) {
    if (demand.o[k] === demand.d[k] || !(demand.t[k] > 0)) continue;
    total += demand.t[k];
    let a = byO.get(demand.o[k]); if (!a) byO.set(demand.o[k], a = []); a.push(k);
  }
  const dist = new Float64Array(ns), board = new Int32Array(ns), h = new Heap(ns);
  let timeSum = 0, served = 0, disconnected = 0;
  const tr = [0, 0, 0, 0];
  const nodeAvg = new Float64Array(n).fill(NaN), nodeServedShare = new Float64Array(n).fill(NaN);
  let done = 0;
  for (const [o, ks] of byO) {
    dist.fill(Infinity); board.fill(0); h.n = 0;
    dist[o] = 0; h.push(0, o);
    while (h.n) {
      const u = h.pop(), du = h.lastKey;
      if (du > dist[u]) continue;
      for (let e = G.ptr[u]; e < G.ptr[u + 1]; e++) {
        const v = G.col[e], nd = du + G.wt[e];
        if (nd < dist[v]) { dist[v] = nd; board[v] = board[u] + G.fl[e]; h.push(nd, v); }
      }
    }
    let ts = 0, sv = 0, all = 0;
    for (const k of ks) {
      const d = demand.d[k], q = demand.t[k], t = dist[d] - P;
      all += q;
      if (Number.isFinite(t)) {
        timeSum += t * q; served += q; ts += t * q; sv += q;
        const x = Math.min(Math.max(board[d] - 1, 0), 3);
        tr[x] += q;
      } else { disconnected++; tr[3] += q; }
    }
    nodeAvg[o] = sv > 0 ? ts / sv / 60 : NaN;
    nodeServedShare[o] = all > 0 ? sv / all : NaN;
    if (++done % 50 === 0) { progress(done / byO.size); await new Promise((r) => setTimeout(r, 0)); }
  }
  const onRoute = new Uint8Array(n);
  clean.forEach((r) => r.forEach((v) => (onRoute[v] = 1)));
  const pct = tr.map((x) => (100 * x) / Math.max(total, 1e-9));
  return {
    n_routes: clean.length, ATT_min: timeSum / Math.max(served, 1e-9) / 60, RTT_min: rtt / 60,
    d0: pct[0], d1: pct[1], d2: pct[2], d_un: pct[3],
    unserved_pct: Math.max(0, (100 * (total - served)) / Math.max(total, 1e-9)),
    disconnected_pairs: disconnected,
    node_coverage_pct: (100 * onRoute.reduce((a, b) => a + b, 0)) / n,
    total_demand_per_day: total,
    route_len_min: clean.length ? Math.min(...clean.map((r) => r.length)) : 0,
    route_len_max: clean.length ? Math.max(...clean.map((r) => r.length)) : 0,
    constraints: { min_route_len: minLen, max_route_len: maxLen, ...viol },
    nodeAvg, nodeServedShare,
  };
}

/** Parse a route file: one route per line, 0-based indices; '#' comments; JSON arrays also accepted. */
export function parseRoutes(text) {
  const s = text.trim();
  if (s.startsWith("[")) {
    const j = JSON.parse(s);
    return (Array.isArray(j[0]) && Array.isArray(j[0][0]) ? j[0] : j).map((r) => r.filter((v) => v >= 0));
  }
  return s.split(/\r?\n/).map((l) => l.split("#")[0].replace(/,/g, " ").trim()).filter(Boolean)
    .map((l) => l.split(/\s+/).map(Number));
}
