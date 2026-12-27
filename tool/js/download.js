// Download options shared by released-instance downloads and drawn-region exports.
// Files of an instance belong to groups; OD matrices for time windows are generated in the
// browser from the hourly base layer (see od.js) in the chosen unit and formats.
import { D } from "./data.js";
import { UNITS, periods, dayTypes, makeWindow, parseWindow, windowLabel, hourlyBytes, HOURLY_BROWSER_MAX } from "./od.js";

export const GROUPS = [
  { id: "meta", label: "Metadata", desc: "instance.json, holliday_eval.yaml", locked: true },
  { id: "hourly", label: "Hourly OD base", desc: "demand/od_hourly.csv.gz and boundary_hourly.csv; needed by sgtb.evaluate and sgtb.od" },
  { id: "mumford", label: "Mumford files", desc: "Coords, TravelTimes and Demand.txt (weekday daily, trips per day), for Mandl/Mumford code and Holliday et al." },
  { id: "tables", label: "Tables (CSV)", desc: "nodes, links, zone members" },
  { id: "routes", label: "LTA baseline routes", desc: "baseline_routes.txt/.csv, full and compact versions" },
  { id: "geo", label: "GeoJSON", desc: "nodes, links, zones and baseline routes for GIS tools" },
];

export const PRESETS = {
  all: { label: "Everything", groups: ["meta", "hourly", "mumford", "tables", "routes", "geo"], windows: "all" },
  sgtb: { label: "For sgtb.evaluate", groups: ["meta", "hourly", "tables", "routes"], windows: "none" },
  mumford: { label: "Mumford / Holliday", groups: ["meta", "mumford", "routes"], windows: "keep" },
  gis: { label: "GIS", groups: ["meta", "tables", "geo"], windows: "keep" },
};

/** Group of a path inside an instance folder. */
export function classify(path) {
  const base = path.split("/").pop();
  if (path.startsWith("mumford/")) return "mumford";
  if (path.startsWith("demand/")) return "hourly";
  if (path.startsWith("geo/") || base.endsWith(".geojson")) return "geo";
  if (base.startsWith("baseline_routes")) return "routes";
  if (base === "instance.json" || base.endsWith(".yaml") || base === "README.txt") return "meta";
  return "tables";
}

export function wanted(path, opts) {
  const g = classify(path);
  return g === "meta" || opts.groups.has(g);
}

const sz = (b) => (b > 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1e3))} kB`);
const hourOpts = (from, to, sel) => Array.from({ length: to - from + 1 }, (_, k) => from + k)
  .map((h) => `<option value="${h}" ${h === sel ? "selected" : ""}>${String(h).padStart(2, "0")}:00</option>`).join("");

/** Render the options into `el`. files = [{path, size}] for released instances (null for drawn
 *  regions); n = number of nodes (for the Mumford matrix size warning). Returns {get}. */
export function renderOptions(el, { files = null, n = 0, prefix = "dl" }) {
  const P = periods(), custom = [];
  el.innerHTML = `
    <div class="row">${Object.entries(PRESETS).map(([k, p]) => `<button class="chip" data-preset="${k}">${p.label}</button>`).join("")}</div>
    ${GROUPS.map((g) => `<label class="inline" title="${g.desc}"><input type="checkbox" data-group="${g.id}" checked ${g.locked ? "disabled" : ""}>
      ${g.label} <span class="hint">· ${g.desc}</span></label>`).join("")}
    <h3>OD matrices for time windows <small>(built from the hourly base)</small></h3>
    ${dayTypes().map((day) => `<div>${Object.entries(P).filter(([, p]) => p.day_type === day).map(([k]) =>
      `<label class="chip"><input type="checkbox" data-period="${k}"> ${windowLabel(parseWindow(k))}</label>`).join("")}</div>`).join("")}
    <div class="row">Custom
      <select data-c="day">${dayTypes().map((d) => `<option>${d}</option>`).join("")}</select>
      <select data-c="start">${hourOpts(0, 23, 6)}</select>–<select data-c="end">${hourOpts(1, 24, 10)}</select>
      <button class="chip" data-c="add">Add</button></div>
    <div data-c="list"></div>
    <div class="row">
      <label>Unit <select data-c="unit">${Object.entries(UNITS).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select></label>
      <label class="inline"><input type="checkbox" data-fmt="csv" checked> sparse CSV</label>
      <label class="inline"><input type="checkbox" data-fmt="mumford"> Mumford matrix</label>
    </div>
    <div class="hint">Files: od/&lt;window&gt;_&lt;unit&gt;.csv (o, d, value) and mumford/&lt;P&gt;Demand_&lt;window&gt;_&lt;unit&gt;.txt (n × n). Same output as <code>python -m sgtb.od</code>.</div>
    <h3>Separate hourly matrices <small>(optional; the hourly base already holds every hour)</small></h3>
    <div class="row">${dayTypes().map((d) => `<label class="inline"><input type="checkbox" data-hday="${d}"> ${d}</label>`).join("")}
      <label class="inline" title="Hours 00–05 carry almost no trips; merge them into one step (20 steps a day)"><input type="checkbox" data-hc="night"> merge 00–05</label></div>
    <div class="row">
      <label class="inline"><input type="checkbox" data-hfmt="npy" checked> stacked .npy (steps × n × n)</label>
      <label class="inline"><input type="checkbox" data-hfmt="csv"> sparse CSV per hour</label>
      <label class="inline"><input type="checkbox" data-hfmt="mumford"> Mumford matrix per hour</label>
    </div>
    <div class="hint">Files in hourly/, with steps.json giving the hours of each step; uses the unit above. Same output as <code>python -m sgtb.od --hourly</code>.</div>
    <div class="hint" id="${prefix}-size"></div>`;
  const q = (s) => el.querySelector(s);
  const get = () => ({
    groups: new Set([...el.querySelectorAll("[data-group]")].filter((x) => x.checked).map((x) => x.dataset.group)),
    windows: [...[...el.querySelectorAll("[data-period]")].filter((x) => x.checked).map((x) => parseWindow(x.dataset.period)), ...custom],
    unit: q('[data-c="unit"]').value,
    formats: new Set([...el.querySelectorAll("[data-fmt]")].filter((x) => x.checked).map((x) => x.dataset.fmt)),
    hourly: { days: [...el.querySelectorAll("[data-hday]")].filter((x) => x.checked).map((x) => x.dataset.hday),
              mergeNight: q('[data-hc="night"]').checked,
              formats: new Set([...el.querySelectorAll("[data-hfmt]")].filter((x) => x.checked).map((x) => x.dataset.hfmt)) },
  });
  const update = () => {
    const o = get(), nw = o.formats.size ? o.windows.length * o.formats.size : 0;
    let txt = "";
    if (files) {
      const keep = files.filter((f) => wanted(f.path, o));
      txt = `${keep.length} of ${files.length} dataset files (about ${sz(keep.reduce((a, f) => a + (f.size || 0), 0))})`;
    }
    if (nw) txt += `${txt ? " + " : ""}${nw} generated OD file${nw > 1 ? "s" : ""}`;
    if (o.formats.has("mumford") && o.windows.length && n > 500) txt += ` · each Mumford matrix is about ${sz(n * n * 6)}`;
    const h = o.hourly;
    if (h.days.length && h.formats.size) {
      const steps = 24 - (h.mergeNight ? 4 : 0), nf = h.days.length * ((h.formats.has("csv") + h.formats.has("mumford")) * steps + h.formats.has("npy")) + 1;
      const hb = n ? hourlyBytes(n, h) : 0;
      txt += ` + ${nf} hourly files${hb ? ` (matrices about ${sz(hb)})` : ""}`;
      if (hb > HOURLY_BROWSER_MAX) txt += " · too large for the browser: choose sparse CSV, or run python -m sgtb.od --hourly";
    }
    q(`#${prefix}-size`).textContent = txt;
  };
  const renderCustom = () => {
    q('[data-c="list"]').innerHTML = custom.map((w, k) => `<span class="chip">${windowLabel(w)} <a href="#" data-del="${k}">×</a></span>`).join("");
    q('[data-c="list"]').querySelectorAll("[data-del]").forEach((a) => a.addEventListener("click", (e) => {
      e.preventDefault(); custom.splice(+a.dataset.del, 1); renderCustom(); update();
    }));
  };
  q('[data-c="add"]').addEventListener("click", () => {
    try {
      const w = makeWindow(q('[data-c="day"]').value, q('[data-c="start"]').value, q('[data-c="end"]').value);
      const box = el.querySelector(`[data-period="${w.name}"]`);
      if (box) box.checked = true;                       // a predefined period: tick it instead
      else if (!custom.some((x) => x.name === w.name)) custom.push(w);
      renderCustom(); update();
    } catch (e) { q(`#${prefix}-size`).textContent = e.message; }
  });
  el.querySelectorAll("input, select").forEach((x) => x.addEventListener("change", update));
  el.querySelectorAll("[data-preset]").forEach((b) => b.addEventListener("click", () => {
    const p = PRESETS[b.dataset.preset], g = new Set(p.groups);
    el.querySelectorAll("[data-group]").forEach((x) => { if (!x.disabled) x.checked = g.has(x.dataset.group); });
    if (p.windows !== "keep") el.querySelectorAll("[data-period]").forEach((x) => (x.checked = p.windows === "all"));
    if (p.windows === "none") { custom.length = 0; renderCustom(); }
    update();
  }));
  update();
  return { get };
}

/** A short README.txt describing what the zip contains. */
export function readme(name, kind, paths, opts) {
  const od = D.meta.od;
  return [`${name} — SG-Transit-Bench ${kind === "zonal" ? "zone" : "stop-level"} instance`,
    "", `Source: LTA DataMall (${od.month}) and OpenStreetMap (ODbL). See the dataset README for methods and licences.`,
    `Included groups: ${[...opts.groups].join(", ")}`,
    `OD windows: ${opts.windows.map((w) => `${w.name} (${windowLabel(w)})`).join(", ") || "(none)"}`,
    opts.hourly.days.length && opts.hourly.formats.size ? `Separate hourly matrices: ${opts.hourly.days.join(", ")}, ${opts.hourly.mergeNight ? "20 steps (00-05 merged)" : "24 steps"}, formats ${[...opts.hourly.formats].join(", ")} (see hourly/steps.json)` : "",
    opts.windows.length || opts.hourly.days.length ? `OD unit: ${opts.unit} = ${UNITS[opts.unit]}` : "",
    "", "Files:", ...paths.map((p) => "  " + p), "",
    "Node indices are 0-based and identical in every file. Travel times in the Mumford files are minutes;",
    "links.csv uses seconds. demand/od_hourly.csv.gz is the base layer: trips in the month by day type",
    `(weekday: ${od.days.weekday} days, weekend/holiday: ${od.days.weekend} days) and tap-in hour. Any window is a sum of`,
    "its hours; per_day divides by the number of days, per_hour also by the window length.",
    "Recreate or extend the OD files with:  python -m sgtb.od <instance folder> -w <window> --unit <unit>", ""]
    .filter((l, k, a) => l !== "" || a[k - 1] !== "").join("\n");
}
