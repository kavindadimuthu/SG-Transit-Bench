// Hourly OD base layer and time windows for the explorer.
// Same definitions as sgtb/od.py: a window is one day type and a range of whole tap-in
// hours [start, end); predefined periods and day counts come from data/meta.json.
import { D } from "./data.js";

const pad = (h) => String(h).padStart(2, "0");
export const UNITS = { per_day: "trips per day", per_hour: "trips per hour", month: "trips in the month" };
export const UNIT_COL = { per_day: "trips_per_day", per_hour: "trips_per_hour", month: "trips_month" };

// ------------------------------------------------------------------ windows
export const periods = () => D.meta.od.periods;
export const days = () => D.meta.od.days;
export const dayTypes = () => Object.keys(D.meta.od.days);

export function windowName(day, start, end) {
  for (const [k, p] of Object.entries(periods())) if (p.day_type === day && p.start === start && p.end === end) return k;
  return `${day}_${pad(start)}-${pad(end)}`;
}
export function makeWindow(day, start, end) {
  start = +start; end = +end;
  if (!dayTypes().includes(day)) throw new Error(`day type must be ${dayTypes().join(" or ")}`);
  if (!(Number.isInteger(start) && Number.isInteger(end) && start >= 0 && start < end && end <= 24))
    throw new Error("need whole hours with 0 ≤ start < end ≤ 24");
  return { day, start, end, name: windowName(day, start, end) };
}
/** A period name, "weekday:06-10" or "weekday_06-10". */
export function parseWindow(spec) {
  const p = periods()[spec];
  if (p) return makeWindow(p.day_type, p.start, p.end);
  const m = String(spec).match(/^(\w+?)[:_](\d{1,2})-(\d{1,2})$/);
  if (!m) throw new Error(`unknown window ${spec}`);
  return makeWindow(m[1], m[2], m[3]);
}
export const isPeriod = (w) => w.name in periods();
export const hoursOf = (w) => Array.from({ length: w.end - w.start }, (_, k) => w.start + k);
export const span = (w) => `${pad(w.start)}:00–${pad(w.end)}:00`;
/** "AM peak, weekday 07:00–09:00" for periods; "weekday 06:00–10:00" for custom windows. */
export function windowLabel(w, short = false) {
  if (!isPeriod(w)) return `${w.day} ${span(w)}`;
  const what = w.name.replace(/^(weekday|weekend)_/, "").replace(/_/g, " ").replace("am ", "AM ").replace("pm ", "PM ");
  return short ? `${w.day} ${what}` : `${w.day} ${what} · ${span(w)}`;
}

// ------------------------------------------------------------------ hourly chunks
const HOURS = new Map();   // "weekday_08" -> Promise<{n, o, d, c}>
function hourChunk(day, h) {
  const key = `${day}_${pad(h)}`;
  if (!HOURS.has(key)) {
    HOURS.set(key, fetch(`data/od/${key}.bin`).then((r) => {
      if (!r.ok) throw new Error(`od/${key}.bin: HTTP ${r.status}`);
      return r.arrayBuffer();
    }).then((buf) => {
      const n = new Uint32Array(buf, 0, 1)[0];
      return { n, o: new Uint16Array(buf, 4, n), d: new Uint16Array(buf, 4 + 2 * n, n), c: new Uint16Array(buf, 4 + 4 * n, n) };
    }));
  }
  return HOURS.get(key);
}

let ACC = null;   // dense n x n accumulator, reused
const CACHE = new Map(), CACHE_MAX = 16;

/** Island-wide OD for a window: {w, n, o, d, c (month counts), t (trips/day), byO, totalOut, totalIn}. */
export async function loadWindow(w) {
  if (CACHE.has(w.name)) return CACHE.get(w.name);
  const N = D.nodeCount;
  const chunks = await Promise.all(hoursOf(w).map((h) => hourChunk(w.day, h)));
  ACC ??= new Uint32Array(N * N);
  const touched = [];
  for (const ch of chunks) {
    for (let k = 0; k < ch.n; k++) {
      const i = ch.o[k] * N + ch.d[k];
      if (ACC[i] === 0) touched.push(i);
      ACC[i] += ch.c[k];
    }
  }
  const idx = Int32Array.from(touched).sort();
  const n = idx.length, o = new Uint16Array(n), d = new Uint16Array(n), c = new Uint32Array(n), t = new Float64Array(n);
  const nd = days()[w.day];
  for (let k = 0; k < n; k++) {
    const i = idx[k];
    o[k] = (i / N) | 0; d[k] = i % N; c[k] = ACC[i]; t[k] = c[k] / nd; ACC[i] = 0;
  }
  const byO = new Map(), totalOut = new Float64Array(N), totalIn = new Float64Array(N);
  for (let k = 0; k < n; k++) {
    let a = byO.get(o[k]); if (!a) byO.set(o[k], a = []); a.push(k);
    totalOut[o[k]] += t[k]; totalIn[d[k]] += t[k];
  }
  const out = { w, n, o, d, c, t, byO, totalOut, totalIn };
  if (CACHE.size >= CACHE_MAX) CACHE.delete(CACHE.keys().next().value);
  CACHE.set(w.name, out);
  return out;
}

/** Counts mapped to an instance. g2l: global node -> local index (zones: many -> one).
 *  Pairs inside one local index are dropped (as in the Python builder). Sorted by (o, d). */
export function localCounts(src, g2l) {
  const m = new Map();
  for (let k = 0; k < src.n; k++) {
    const a = g2l.get(src.o[k]), b = g2l.get(src.d[k]);
    if (a === undefined || b === undefined || a === b) continue;
    const key = a * 65536 + b;
    m.set(key, (m.get(key) || 0) + src.c[k]);
  }
  const keys = [...m.keys()].sort((x, y) => x - y);
  return { o: keys.map((x) => Math.floor(x / 65536)), d: keys.map((x) => x % 65536), c: keys.map((x) => m.get(x)) };
}

// ------------------------------------------------------------------ writers
const gcd = (a, b) => (b ? gcd(b, a % b) : a);
/** c / den with `dec` decimals, exactly as Python's "%.<dec>f" % (c / den): the two agree except
 *  on values that are exact binary ties, where Python rounds half to even and toFixed rounds up. */
function fixed(c, den, dec) {
  const s = (c / den).toFixed(dec);
  const scaled = c * 10 ** dec, r = scaled % den, red = den / gcd(c, den);
  if (2 * r !== den || (red & (red - 1)) !== 0) return s;   // not a tie, or not exactly representable
  const q = (scaled - r) / den;   // round half to even
  return ((q % 2 === 0 ? q : q + 1) / 10 ** dec).toFixed(dec);
}
const divisor = (w, unit) => (unit === "month" ? 1 : days()[w.day] * (unit === "per_hour" ? w.end - w.start : 1));
export function sparseCsv(tab, w, unit) {
  const den = divisor(w, unit);
  const v = unit === "month" ? (c) => String(c) : (c) => fixed(c, den, 4);
  return `o,d,${UNIT_COL[unit]}\n` + tab.o.map((o, q) => `${o},${tab.d[q]},${v(tab.c[q])}\n`).join("");
}
export function mumfordText(tab, w, unit, n) {
  const den = divisor(w, unit), zero = (0).toFixed(3);
  const rows = Array.from({ length: n }, () => new Array(n).fill(zero));
  tab.o.forEach((o, q) => (rows[o][tab.d[q]] = fixed(tab.c[q], den, 3)));
  return rows.map((r) => r.join(" ")).join("\n") + "\n";
}
export async function gzip(text) {
  const s = new Blob([text]).stream().pipeThrough(new CompressionStream("gzip"));
  return new Uint8Array(await new Response(s).arrayBuffer());
}

/** OD files for the selected windows and, if asked, separate hourly matrices.
 *  add(path, content) puts a file in the zip. inst: {name, g2l, n, prefix};
 *  opts: {windows: [w], unit, formats: Set("csv", "mumford"), hourly: {days, mergeNight, formats}}. */
export async function addWindowFiles(add, inst, opts, progress) {
  if (opts.hourly.days.length && opts.hourly.formats.size) await addHourlyFiles(add, inst, opts.hourly, opts.unit, progress);
  for (const [q, w] of (opts.formats.size ? opts.windows : []).entries()) {
    progress?.(`OD for ${windowLabel(w)} (${q + 1} of ${opts.windows.length})`);
    const tab = localCounts(await loadWindow(w), inst.g2l);
    const stem = `${w.name}_${opts.unit}`;
    if (opts.formats.has("csv")) add(`od/${stem}.csv`, sparseCsv(tab, w, opts.unit));
    if (opts.formats.has("mumford")) add(`mumford/${inst.prefix}Demand_${stem}.txt`, mumfordText(tab, w, opts.unit, inst.n));
  }
}

// ------------------------------------------------------------------ separate hourly matrices
const NIGHT = [0, 5];   // merged into one step on request (as sgtb.od.NIGHT)
/** The steps of a day: 24 one-hour windows, or 20 with 00-05 merged into one. */
export function hourlyWindows(day, mergeNight = false) {
  const first = mergeNight ? [makeWindow(day, NIGHT[0], NIGHT[1])] : [];
  return [...first, ...Array.from({ length: 24 - (mergeNight ? NIGHT[1] : 0) }, (_, k) => {
    const h = k + (mergeNight ? NIGHT[1] : 0); return makeWindow(day, h, h + 1); })];
}
export const stackName = (day, unit, mergeNight) => `${day}_hourly${mergeNight ? "_merged-night" : ""}_${unit}.npy`;
/** Bytes of a hourly-output selection, for the size estimate and the browser limit. */
export function hourlyBytes(n, h) {
  const steps = 24 - (h.mergeNight ? NIGHT[1] - 1 : 0), per = h.days.length * steps;
  return (h.formats.has("npy") ? per * n * n * 8 : 0) + (h.formats.has("mumford") ? per * n * n * 6 : 0);
}
export const HOURLY_BROWSER_MAX = 400e6;

/** A float64 C-order .npy file, header written exactly as numpy.save does. */
export function npyFloat64(data, shape) {
  let head = `{'descr': '<f8', 'fortran_order': False, 'shape': (${shape.join(", ")}), }`;
  head += " ".repeat(21 - String(shape[0]).length);          // numpy's GROWTH_AXIS_MAX_DIGITS
  const hlen = head.length + 1, pad = 64 - ((10 + hlen) % 64);
  const out = new Uint8Array(10 + hlen + pad + data.byteLength);
  out.set([0x93, 78, 85, 77, 80, 89, 1, 0], 0);               // \x93NUMPY v1.0
  new DataView(out.buffer).setUint16(8, hlen + pad, true);
  out.set(new TextEncoder().encode(head + " ".repeat(pad) + "\n"), 10);
  out.set(new Uint8Array(data.buffer, data.byteOffset, data.byteLength), 10 + hlen + pad);
  return out;
}

/** Separate hourly matrices into hourly/: per-hour CSV and/or Mumford files, a stacked
 *  (steps, n, n) .npy per day type, and steps.json (same files as `sgtb.od --hourly`).
 *  h: {days: [...], mergeNight, formats: Set("csv", "mumford", "npy")}. */
export async function addHourlyFiles(add, inst, h, unit, progress) {
  if (hourlyBytes(inst.n, h) > HOURLY_BROWSER_MAX)
    throw new Error(`hourly matrices for ${inst.n} nodes are too large for the browser; use sparse CSV or python -m sgtb.od --hourly`);
  const steps = {};
  for (const day of h.days) {
    const wins = hourlyWindows(day, h.mergeNight), n = inst.n;
    const stack = h.formats.has("npy") ? new Float64Array(wins.length * n * n) : null;
    for (const [k, w] of wins.entries()) {
      progress?.(`Hourly OD ${windowLabel(w)}`);
      const tab = localCounts(await loadWindow(w), inst.g2l);
      if (h.formats.has("csv")) add(`hourly/${w.name}_${unit}.csv`, sparseCsv(tab, w, unit));
      if (h.formats.has("mumford")) add(`hourly/${inst.prefix}Demand_${w.name}_${unit}.txt`, mumfordText(tab, w, unit, n));
      if (stack) { const den = divisor(w, unit); tab.o.forEach((o, q) => (stack[k * n * n + o * n + tab.d[q]] = tab.c[q] / den)); }
    }
    if (stack) add(`hourly/${stackName(day, unit, h.mergeNight)}`, npyFloat64(stack, [wins.length, n, n]));
    steps[day] = wins.map((w, k) => ({ index: k, window: w.name, start: w.start, end: w.end }));
  }
  add("hourly/steps.json", JSON.stringify({ instance: inst.name, unit, merge_night: h.mergeNight, steps }, null, 2));
}

/** Demand files and statistics for a drawn region, mirroring pipeline/s05_instances.write_demand:
 *  hourly OD (od_hourly.csv), boundary flows per node and hour, and per-period statistics. */
export async function regionDemand(g2l, n, progress) {
  const hourly = [], boundary = new Map(), perH = new Map();   // perH: "day|h" -> {kept, intra, out, in}
  for (const day of dayTypes()) {
    for (let h = 0; h < 24; h++) {
      progress?.(`Hourly OD ${day} ${pad(h)}:00`);
      const ch = await hourChunk(day, h);
      const tot = { kept: 0, intra: 0, out: 0, in: 0 }, m = new Map();
      for (let k = 0; k < ch.n; k++) {
        const a = g2l.get(ch.o[k]), b = g2l.get(ch.d[k]), c = ch.c[k];
        if (a !== undefined && b !== undefined) {
          if (a === b) { tot.intra += c; continue; }
          const key = a * 65536 + b; m.set(key, (m.get(key) || 0) + c); tot.kept += c;
        } else if (a !== undefined || b !== undefined) {
          const i = a ?? b, bk = `${i}|${day}|${h}`;
          const r = boundary.get(bk) || boundary.set(bk, { idx: i, day, h, out: 0, in: 0 }).get(bk);
          if (a !== undefined) { r.out += c; tot.out += c; } else { r.in += c; tot.in += c; }
        }
      }
      for (const key of [...m.keys()].sort((x, y) => x - y))
        hourly.push({ day, h, o: Math.floor(key / 65536), d: key % 65536, c: m.get(key) });
      perH.set(`${day}|${h}`, tot);
    }
  }
  const periodsOut = {};
  for (const [name, p] of Object.entries(periods())) {
    const w = makeWindow(p.day_type, p.start, p.end), nd = days()[p.day_type];
    const x = { kept: 0, intra: 0, out: 0, in: 0 };
    for (const h of hoursOf(w)) for (const k in x) x[k] += perH.get(`${p.day_type}|${h}`)[k];   // month counts
    const pairs = new Set(hourly.filter((r) => r.day === p.day_type && r.h >= p.start && r.h < p.end).map((r) => r.o * 65536 + r.d));
    const touching = Math.max(x.kept + x.intra + x.out + x.in, 1e-9), r1 = (c, den = nd) => +fixed(c, den, 1);
    periodsOut[name] = { day_type: p.day_type, start: p.start, end: p.end,
      internal_trips_per_day: r1(x.kept), internal_trips_per_hour: +(x.kept / nd / (p.end - p.start)).toFixed(1),
      od_pairs: pairs.size, intra_trips_per_day: r1(x.intra),
      trips_to_outside_per_day: r1(x.out), trips_from_outside_per_day: r1(x.in),
      internal_share_of_trips_touching_region: +((x.kept + x.intra) / touching).toFixed(4),
      kept_share_of_trips_touching_region: +(x.kept / touching).toFixed(4) };
  }
  const b = [...boundary.values()].sort((p, q) => p.idx - q.idx || dayTypes().indexOf(p.day) - dayTypes().indexOf(q.day) || p.h - q.h);
  return {
    periods: periodsOut,
    hourlyCsv: "day_type,hour,o,d,trips_month\n" + hourly.map((r) => `${r.day},${r.h},${r.o},${r.d},${r.c}\n`).join(""),
    boundaryCsv: "idx,day_type,hour,to_outside_month,from_outside_month\n" + b.map((r) => `${r.idx},${r.day},${r.h},${r.out},${r.in}\n`).join(""),
  };
}

/** The instance.json "demand" section for a drawn region (same keys as the Python builder). */
export function demandMeta(periodStats) {
  const m = D.meta.od;
  return {
    source: `LTA DataMall passenger volume by origin-destination bus stops, ${m.month}`,
    base_file: "demand/od_hourly.csv.gz",
    base_columns: "day_type (weekday | weekend = weekends and public holidays), hour (tap-in hour 0-23), o, d (local indices, o != d), trips_month (total trips in the month)",
    boundary_file: "demand/boundary_hourly.csv", month: m.month, days: m.days,
    windows: "any <day_type>:<start>-<end> in whole hours; predefined periods below (sgtb.od)",
    units: { per_day: "average trips per day of the day type inside the window", per_hour: "per_day / window length in hours",
             month: "total trips in the month inside the window" },
    default_window: m.default_window, mumford_demand: { window: m.default_window, unit: "per_day" }, periods: periodStats,
  };
}
