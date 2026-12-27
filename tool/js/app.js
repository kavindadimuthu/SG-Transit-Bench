// SG-Transit-Bench Explorer: map-based viewer and analysis tool.
import { D, loadCore, linkPath, routePath, nodePos, hourlyAt, circlePolygon, fmt } from "./data.js";
import { loadWindow, parseWindow, makeWindow, windowLabel, isPeriod, periods, dayTypes, addWindowFiles } from "./od.js";
import { evaluate, parseRoutes } from "./eval.js";
import { regionGraph, buildInstance, previewRegion, instanceZip } from "./export.js";
import { renderOptions, wanted, readme } from "./download.js";

const $ = (id) => document.getElementById(id);
const PALETTE = [[37, 99, 235], [220, 38, 38], [22, 163, 74], [217, 119, 6], [147, 51, 234], [8, 145, 178],
  [219, 39, 119], [101, 163, 13], [234, 88, 12], [79, 70, 229], [13, 148, 136], [190, 18, 60]];
const color = (k, a = 230) => [...PALETTE[k % PALETTE.length], a];
const OP_COLORS = { SBST: [124, 58, 237], SMRT: [220, 38, 38], TTS: [22, 163, 74], GAS: [234, 179, 8] };
const BASEMAPS = {
  light: "https://basemaps.cartocdn.com/gl/positron-gl-style/style.json",
  dark: "https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json",
  osm: { version: 8, sources: { osm: { type: "raster", tileSize: 256, attribution: "© OpenStreetMap contributors",
    tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"] } }, layers: [{ id: "osm", type: "raster", source: "osm" }] },
};

const S = {
  tab: "explore", win: null, od: null, node: null, service: null, arcs: [],   // win: demand window; od: its island OD
  dm: { day: 0, dir: 0, hour: 8, heat: false, timer: null },
  q: { type: null, sel: null },
  inst: { sel: null },
  draw: { mode: null, center: null, radius: 2, poly: [], closed: false, preview: null, region: null },
  cmp: { inst: null, routes: null, result: null, base: null, color: "routes", selRoute: null },
};
let map, overlay, LINK_PATHS, SERVICE_PATHS = null, CUSTOM_DL = null;
const status = (t) => ($("status").textContent = t);

// ------------------------------------------------------------------ startup
async function init() {
  map = new maplibregl.Map({ container: "map", style: BASEMAPS.light, center: [103.82, 1.355], zoom: 10.6,
    attributionControl: { compact: true } });
  map.addControl(new maplibregl.NavigationControl(), "top-right");
  overlay = new deck.MapboxOverlay({ interleaved: false, layers: [], getTooltip: tooltip, onClick: onPick,
    getCursor: ({ isHovering }) => (S.draw.mode ? "crosshair" : isHovering ? "pointer" : "grab") });
  map.addControl(overlay);
  window.sgtb = { map, S, D };   // handy for debugging in the console
  map.on("click", onMapClick);
  map.on("dblclick", (e) => { if (S.draw.mode === "poly") { e.preventDefault(); finishPolygon(); } });

  await loadCore(status);
  LINK_PATHS = D.links.i.map((_, k) => linkPath(k));
  initWindowPicker();
  S.win = parseWindow(D.meta.od.default_window);
  S.od = await loadWindow(S.win);
  status(`${fmt(D.nodeCount)} nodes · ${fmt(D.links.i.length)} links · ${fmt(D.services.length)} service directions`);
  bindUI();
  CUSTOM_DL = renderOptions($("custom-dl-opts"), { prefix: "cdl" });
  renderIslandStats();
  renderQualityTypes();
  renderInstances();
  renderDemandSide();
  for (const it of D.instances) $("cmp-inst").add(new Option(`${it.name} (${it.n_nodes} ${it.kind === "zonal" ? "zones" : "nodes"})`, it.name));
  syncCoverButton();
  render();
}

function initWindowPicker() {
  const sel = $("win");
  for (const day of dayTypes()) {
    const g = document.createElement("optgroup"); g.label = day === "weekday" ? "Weekday" : "Weekend / holiday";
    for (const [k, p] of Object.entries(periods())) if (p.day_type === day) g.append(new Option(windowLabel(parseWindow(k)), k));
    sel.append(g);
  }
  sel.append(new Option("Custom window…", "custom"));
  sel.value = D.meta.od.default_window;
  const hours = (a, b) => Array.from({ length: b - a + 1 }, (_, k) => a + k).map((h) => `<option value="${h}">${String(h).padStart(2, "0")}:00</option>`).join("");
  $("win-day").innerHTML = dayTypes().map((d) => `<option>${d}</option>`).join("");
  $("win-start").innerHTML = hours(0, 23); $("win-end").innerHTML = hours(1, 24);
  $("win-start").value = 6; $("win-end").value = 10;
}

/** Switch the demand window everywhere in the explorer. */
async function setWindow(w) {
  status(`Loading OD for ${windowLabel(w)}…`);
  S.win = w; S.od = await loadWindow(w);
  const custom = $("win").querySelector('option[value="custom"]');
  custom.textContent = isPeriod(w) ? "Custom window…" : `Custom: ${windowLabel(w)}`;
  if (isPeriod(w)) { $("win").value = w.name; $("win-custom").classList.add("hidden"); }
  status(`${windowLabel(w)}: ${fmt(S.od.t.reduce((a, b) => a + b, 0))} trips/day on ${fmt(S.od.n)} OD pairs`);
  renderIslandStats(); renderDemandSide(); renderInstances();
  if (S.node !== null) selectNode(S.node, false);
  if (S.inst.sel) renderInstanceDetail(S.inst.sel);
  if (S.draw.region) updatePreview();
  render();
}

function bindUI() {
  document.querySelectorAll("#tabs button").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll("#tabs button").forEach((x) => x.classList.toggle("active", x === b));
    document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x.id === "tab-" + b.dataset.tab));
    S.tab = b.dataset.tab;
    if (S.tab !== "demand") stopPlay();
    render();
  }));
  $("win").addEventListener("change", () => {
    const v = $("win").value;
    $("win-custom").classList.toggle("hidden", v !== "custom");
    if (v !== "custom") setWindow(parseWindow(v));
  });
  $("win-apply").addEventListener("click", () => {
    try { setWindow(makeWindow($("win-day").value, $("win-start").value, $("win-end").value)); }
    catch (e) { status(e.message); }
  });
  $("basemap").addEventListener("change", () => map.setStyle(BASEMAPS[$("basemap").value]));
  ["ly-links", "ly-nodes", "ly-stops", "ly-lta"].forEach((id) => $(id).addEventListener("change", render));
  $("search").addEventListener("input", doSearch);
  $("dm-day").addEventListener("change", () => { S.dm.day = +$("dm-day").value; renderDemandSide(); render(); });
  $("dm-dir").addEventListener("change", () => { S.dm.dir = +$("dm-dir").value; renderDemandSide(); render(); });
  $("dm-hour").addEventListener("input", () => { S.dm.hour = +$("dm-hour").value; renderDemandSide(); render(); });
  $("dm-heat").addEventListener("change", () => { S.dm.heat = $("dm-heat").checked; render(); });
  $("dm-play").addEventListener("click", () => (S.dm.timer ? stopPlay() : startPlay()));
  $("draw-circle").addEventListener("click", () => startDraw("circle"));
  $("draw-poly").addEventListener("click", () => startDraw("poly"));
  $("draw-clear").addEventListener("click", clearDraw);
  $("circle-r").addEventListener("input", () => {
    S.draw.radius = +$("circle-r").value; $("circle-r-label").textContent = `${S.draw.radius.toFixed(1)} km`;
    if (S.draw.center) { setCircleRegion(); }
  });
  $("custom-export").addEventListener("click", exportCustom);
  $("cmp-file").addEventListener("change", async (e) => { const f = e.target.files[0]; if (f) $("cmp-text").value = await f.text(); });
  $("cmp-run").addEventListener("click", runCompare);
  $("cmp-baseline").addEventListener("click", () => {
    const it = D.instances.find((x) => x.name === $("cmp-inst").value);
    $("cmp-text").value = it.baseline_routes.map((r) => r.join(" ")).join("\n"); runCompare();
  });
  $("cmp-cover").addEventListener("click", () => {
    const it = D.instances.find((x) => x.name === $("cmp-inst").value);
    if (it.kind !== "zonal") return;
    $("cmp-text").value = it.zonal.cover_routes.map((r) => r.join(" ")).join("\n"); runCompare();
  });
  $("cmp-inst").addEventListener("change", syncCoverButton);
  $("cmp-color").addEventListener("change", () => { S.cmp.color = $("cmp-color").value; renderLegend(); render(); });
}

// ------------------------------------------------------------------ picking & tooltip
function tooltip(info) {
  if (!info.layer || info.index < 0) return null;
  const id = info.layer.id, N = D.nodes;
  if (id.startsWith("nodes") || id === "bubbles" || id === "cmp-nodes" || id === "inst-nodes") {
    const g = id === "cmp-nodes" ? S.cmp.inst.gids[info.object] : info.object;
    let extra = "";
    if (id === "cmp-nodes" && S.cmp.result) {
      const v = S.cmp.result.nodeAvg[info.object];
      extra = `<br>avg trip from here: ${fmt(v, 2)} min`;
      if (S.cmp.base) extra += ` (LTA ${fmt(S.cmp.base.nodeAvg[info.object], 2)})`;
      extra += `<br>local index ${info.object}`;
    }
    if (id === "bubbles") extra = `<br>${fmt(hourlyAt(g, S.dm.day + S.dm.dir, S.dm.hour), 0)} trips/day at ${String(S.dm.hour).padStart(2, "0")}:00`;
    return { html: `<b>${N.name[g]}</b><br>node ${g} · stops ${N.stops[g].replace(/;/g, ", ")}<br>${N.svc[g]} services${extra}` };
  }
  if (id === "links" || id === "q-links") {
    const k = info.object, L = D.links;
    return { html: `link ${L.i[k]}–${L.j[k]}<br>${fmt(L.t[k], 0)} s (bus) · ${fmt(L.ff[k], 0)} s free-flow<br>${L.lta[k] ? "used by " + L.svc[k].replace(/;/g, ", ") : "not on an LTA service"}` };
  }
  if (id === "stops") {
    const k = info.object, s = D.stops;
    return { html: `<b>${s.code[k]}</b> ${s.desc[k]}<br>${s.road[k]} · node ${s.node[k]} · snapped ${fmt(s.snap[k], 0)} m` };
  }
  if (id === "lta-all" || id === "service") {
    const sv = D.services[info.object];
    return sv ? { html: `Service <b>${sv.s}</b> dir ${sv.d} (${sv.op}) · ${sv.km} km` } : null;
  }
  if (id === "arcs") { const a = info.object; return { html: `${D.nodes.name[a.o]} → ${D.nodes.name[a.d]}<br>${fmt(a.t, 1)} trips/day` }; }
  if (id === "cmp-routes" || id === "inst-routes") {
    const r = info.object;
    return { html: `route ${r.k}${r.label ? " · " + r.label : ""} · ${r.nodes.length} nodes` };
  }
  if (id === "q-points") return { html: info.object.msg };
  if (id === "inst-zones" || id === "cmp-zones") {
    const it = id === "cmp-zones" ? S.cmp.inst.meta : D.instances.find((x) => x.name === S.inst.sel), z = info.object.z;
    let extra = "";
    if (id === "cmp-zones" && S.cmp.result) extra = `<br>avg trip from here: ${fmt(S.cmp.result.nodeAvg[z], 2)} min (LTA ${fmt(S.cmp.base.nodeAvg[z], 2)})`;
    return { html: `<b>Zone ${z}</b>: ${it.zonal.names[z]}<br>${it.zonal.members[z].length} nodes · ${it.zonal.n_stops[z]} real stops${extra}` };
  }
  return null;
}

function onPick(info) {
  if (S.draw.mode || !info.layer || info.index < 0) return;
  const id = info.layer.id;
  if (id.startsWith("nodes") || id === "bubbles" || id === "inst-nodes") { selectNode(info.object); if (S.tab !== "demand") gotoTab("explore"); }
  else if (id === "cmp-nodes") selectNode(S.cmp.inst.gids[info.object]);
  else if (id === "stops") selectNode(D.stops.node[info.object]);
  else if (id === "lta-all" || id === "service") selectService(info.object);
  else if (id === "cmp-routes") { S.cmp.selRoute = info.object.k; renderCompareRoutes(); render(); }
}

function gotoTab(t) { document.querySelector(`#tabs button[data-tab=${t}]`).click(); }

// ------------------------------------------------------------------ explore
function renderIslandStats() {
  const od = S.od;
  const tot = od ? od.t.reduce((a, b) => a + b, 0) : 0;
  const st = D.meta.pipeline_stats;
  $("island-stats").innerHTML = [
    [fmt(D.meta.n_stops), "LTA stops"], [fmt(D.nodeCount), "nodes after merging"], [fmt(D.links.i.length), "street links"],
    [fmt(D.meta.n_services), "service directions"], [fmt(tot), `trips / day (${windowLabel(S.win, true)})`], [fmt(od?.n ?? 0), "OD node pairs"],
    [st.s03.bus_time_calibration.median_ratio_sched_to_free_flow.toFixed(2) + "×", "bus vs free-flow time"],
    [fmt(st.s02.opposite_pairs_merged), "opposite pairs merged"], [fmt(D.quality.length), "quality flags"],
  ].map(([v, l]) => `<div class="stat"><b>${v}</b><span>${l}</span></div>`).join("");
}

function doSearch() {
  const q = $("search").value.trim().toLowerCase();
  const out = [];
  if (q.length >= 1) {
    for (let k = 0; k < D.services.length && out.length < 12; k++) {
      const s = D.services[k];
      if (s.s.toLowerCase() === q || (q.length >= 2 && s.s.toLowerCase().startsWith(q)))
        out.push(`<div class="item" data-svc="${k}"><b>Service ${s.s}</b> dir ${s.d}<div class="sub">${s.op} · ${s.stops.length} stops · ${s.km} km</div></div>`);
    }
    const st = D.stops;
    for (let k = 0; k < st.code.length && out.length < 40; k++) {
      if (st.code[k].startsWith(q) || (q.length >= 3 && (st.desc[k].toLowerCase().includes(q) || st.road[k].toLowerCase().includes(q))))
        out.push(`<div class="item" data-node="${st.node[k]}"><b>${st.code[k]}</b> ${st.desc[k]}<div class="sub">${st.road[k]} · node ${st.node[k]}</div></div>`);
    }
  }
  $("search-results").innerHTML = out.join("") || (q ? '<div class="hint">No match.</div>' : "");
  $("search-results").querySelectorAll(".item").forEach((el) => el.addEventListener("click", () => {
    if (el.dataset.svc !== undefined) selectService(+el.dataset.svc); else selectNode(+el.dataset.node);
  }));
}

function selectNode(g, fly = true) {
  S.node = g; S.service = null;
  const N = D.nodes, od = S.od;
  const ks = od.byO.get(g) || [];
  const dests = ks.map((k) => ({ o: g, d: od.d[k], t: od.t[k] })).sort((a, b) => b.t - a.t);
  S.arcs = dests.slice(0, 40);
  const svcs = D.services.map((s, k) => [s, k]).filter(([s]) => s.nodes.includes(g));
  const stops = N.stops[g].split(";").map((c) => { const k = D.stops.code.indexOf(c); return `${c} ${k >= 0 ? D.stops.desc[k] : ""}`; });
  $("detail").innerHTML = `
    <h4>${N.name[g]} <small class="hint">node ${g}</small></h4>
    <div class="hint">${N.road[g]} · ${N.hub[g] ? "interchange / terminal · " : ""}${N.deg[g]} street links · max snap ${fmt(N.snap[g], 0)} m</div>
    <div class="hint">Stops: ${stops.join(" · ")}</div>
    <div class="stats" style="margin-top:8px">
      <div class="stat"><b>${fmt(od.totalOut[g])}</b><span>trips start / day</span></div>
      <div class="stat"><b>${fmt(od.totalIn[g])}</b><span>trips end / day</span></div>
      <div class="stat"><b>${svcs.length}</b><span>service directions</span></div></div>
    <canvas id="node-chart" width="340" height="110"></canvas>
    <div class="legend"><span class="swatch" style="background:#2563eb"></span>weekday starts <span class="swatch" style="background:#dc2626;margin-left:8px"></span>weekday ends <span class="swatch" style="background:#9ca3af;margin-left:8px"></span>weekend starts</div>
    <h3>Services</h3><div>${svcs.map(([s, k]) => `<span class="chip" data-svc="${k}">${s.s}${s.d === 2 ? "↩" : ""}</span>`).join("")}</div>
    <h3>Top destinations <small>(${windowLabel(S.win)})</small></h3>
    <div class="list">${dests.slice(0, 12).map((x) => `<div class="item" data-node="${x.d}">${N.name[x.d]} <span class="sub">· ${fmt(x.t, 1)} trips/day</span></div>`).join("") || '<div class="hint">No trips in this window.</div>'}</div>`;
  $("detail").querySelectorAll("[data-svc]").forEach((el) => el.addEventListener("click", () => selectService(+el.dataset.svc)));
  $("detail").querySelectorAll("[data-node]").forEach((el) => el.addEventListener("click", () => selectNode(+el.dataset.node)));
  const h = (s) => Array.from({ length: 24 }, (_, k) => hourlyAt(g, s, k));
  drawChart($("node-chart"), [h(0), h(1), h(2)], ["#2563eb", "#dc2626", "#9ca3af"]);
  if (fly) map.flyTo({ center: nodePos(g), zoom: Math.max(map.getZoom(), 14) });
  render();
}

function selectService(k) {
  S.service = k; S.node = null; S.arcs = [];
  const s = D.services[k], N = D.nodes;
  $("detail").innerHTML = `<h4>Service ${s.s} <small class="hint">direction ${s.d} · ${s.op}</small></h4>
    <div class="hint">${s.stops.length} stops · ${s.km} km · weekday first bus ${s.first}, last ${s.last}</div>
    <h3>Stops</h3><div class="list">${s.stops.map((c, q) => `<div class="item" data-node="${s.nodes[q]}">${q + 1}. ${c} <span class="sub">${N.name[s.nodes[q]]}</span></div>`).join("")}</div>`;
  $("detail").querySelectorAll("[data-node]").forEach((el) => el.addEventListener("click", () => selectNode(+el.dataset.node)));
  const p = routePath(s.nodes);
  fitTo(p);
  render();
}

function fitTo(pts) {
  if (!pts.length) return;
  let a = [180, 90], b = [-180, -90];
  for (const [x, y] of pts) { a = [Math.min(a[0], x), Math.min(a[1], y)]; b = [Math.max(b[0], x), Math.max(b[1], y)]; }
  map.fitBounds([a, b], { padding: 60, maxZoom: 15 });
}

// ------------------------------------------------------------------ demand
function startPlay() {
  $("dm-play").textContent = "❚❚ Pause";
  S.dm.timer = setInterval(() => { S.dm.hour = (S.dm.hour + 1) % 24; $("dm-hour").value = S.dm.hour; renderDemandSide(); render(); }, 900);
}
function stopPlay() { clearInterval(S.dm.timer); S.dm.timer = null; $("dm-play").textContent = "▶ Play"; }

function renderDemandSide() {
  $("dm-hour-label").textContent = `${String(S.dm.hour).padStart(2, "0")}:00`;
  const series = S.dm.day + S.dm.dir, tot = new Array(24).fill(0);
  for (let g = 0; g < D.nodeCount; g++) for (let h = 0; h < 24; h++) tot[h] += hourlyAt(g, series, h);
  drawChart($("dm-chart"), [tot], ["#2563eb"], S.dm.hour, true);
  $("dm-total").textContent = `${fmt(tot[S.dm.hour])} trips/day ${S.dm.dir ? "end" : "start"} at ${String(S.dm.hour).padStart(2, "0")}:00 on an average ${S.dm.day ? "weekend day" : "weekday"} · ${fmt(tot.reduce((a, b) => a + b, 0))} over the day`;
  const od = S.od;
  if (!od) return;
  const idx = Array.from({ length: od.n }, (_, k) => k).sort((a, b) => od.t[b] - od.t[a]).slice(0, 15);
  const N = D.nodes;
  $("dm-top").innerHTML = idx.map((k) => `<div class="item" data-node="${od.o[k]}">${N.name[od.o[k]]} → ${N.name[od.d[k]]}<div class="sub">${fmt(od.t[k], 1)} trips/day</div></div>`).join("");
  $("dm-top").querySelectorAll("[data-node]").forEach((el) => el.addEventListener("click", () => selectNode(+el.dataset.node)));
}

function drawChart(cv, series, colors, mark = null, bars = false) {
  const ctx = cv.getContext("2d"), W = cv.width, H = cv.height, pad = 18;
  ctx.clearRect(0, 0, W, H);
  const mx = Math.max(1e-9, ...series.flat());
  ctx.strokeStyle = "#e5e7eb"; ctx.fillStyle = "#6b7280"; ctx.font = "10px system-ui";
  for (const h of [0, 6, 12, 18, 23]) ctx.fillText(String(h).padStart(2, "0"), pad + (h / 23) * (W - 2 * pad) - 6, H - 3);
  ctx.fillText(fmt(mx), 2, 10);
  series.forEach((s, q) => {
    ctx.strokeStyle = ctx.fillStyle = colors[q]; ctx.lineWidth = 1.8;
    if (bars) {
      const bw = (W - 2 * pad) / 24;
      s.forEach((v, h) => { ctx.globalAlpha = h === mark ? 1 : 0.45; ctx.fillRect(pad + h * bw - bw / 2 + 1 + bw / 2, H - pad - (v / mx) * (H - 2 * pad), bw - 2, (v / mx) * (H - 2 * pad)); });
      ctx.globalAlpha = 1;
    } else {
      ctx.beginPath();
      s.forEach((v, h) => { const x = pad + (h / 23) * (W - 2 * pad), y = H - pad - (v / mx) * (H - 2 * pad); h ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
      ctx.stroke();
    }
  });
}

// ------------------------------------------------------------------ quality
function renderQualityTypes() {
  const counts = {};
  D.quality.forEach((x) => (counts[x.type] = (counts[x.type] || 0) + 1));
  const sev = {}; D.quality.forEach((x) => (sev[x.type] = x.sev));
  const order = ["high", "medium", "low", "info"];
  const types = Object.keys(counts).sort((a, b) => order.indexOf(sev[a]) - order.indexOf(sev[b]));
  $("q-types").innerHTML = types.map((t) => `<span class="chip ${S.q.type === t ? "sel" : ""}" data-t="${t}">${t.replace(/_/g, " ")} (${counts[t]})</span>`).join("");
  $("q-types").querySelectorAll(".chip").forEach((el) => el.addEventListener("click", () => {
    S.q.type = S.q.type === el.dataset.t ? null : el.dataset.t; S.q.sel = null; renderQualityTypes(); renderQualityList(); render();
  }));
  renderQualityList();
}

function qPos(x) {
  if (x.lat !== undefined) return [x.lon, x.lat];
  if (x.link) { const k = D.linkIndex.get(`${x.link[0]}-${x.link[1]}`); return LINK_PATHS[k][0]; }
  if (typeof x.ref === "string" && x.ref.includes("-")) {
    const [s, d] = x.ref.split("-"); const sv = D.services.find((v) => v.s === s && String(v.d) === d);
    return sv ? nodePos(sv.nodes[0]) : null;
  }
  return null;
}

function renderQualityList() {
  const items = D.quality.map((x, k) => ({ ...x, k })).filter((x) => !S.q.type || x.type === S.q.type).slice(0, 300);
  $("q-list").innerHTML = items.map((x) => `<div class="item sev-${x.sev} ${S.q.sel === x.k ? "sel" : ""}" data-k="${x.k}">${x.msg}<div class="sub">${x.type.replace(/_/g, " ")} · ${x.sev}</div></div>`).join("") +
    (D.quality.filter((x) => !S.q.type || x.type === S.q.type).length > 300 ? '<div class="hint">Showing the first 300; pick a type above to narrow down.</div>' : "");
  $("q-list").querySelectorAll(".item").forEach((el) => el.addEventListener("click", () => {
    const x = D.quality[+el.dataset.k]; S.q.sel = +el.dataset.k;
    if (x.link) { const k = D.linkIndex.get(`${x.link[0]}-${x.link[1]}`); fitTo(LINK_PATHS[k]); }
    else if (x.type === "route_sequence_gap") { const [s, d] = x.ref.split("-"); const k = D.services.findIndex((v) => v.s === s && String(v.d) === d); if (k >= 0) { S.service = k; fitTo(routePath(D.services[k].nodes)); } }
    else { const p = qPos(x); if (p) map.flyTo({ center: p, zoom: 16 }); }
    renderQualityList(); render();
  }));
}

// ------------------------------------------------------------------ instances
function regionRing(r) {
  if (r.type === "circle") return circlePolygon(r.lat, r.lon, r.radius_km * 1000);
  if (r.type === "polygon") return r.coords;
  return null;
}

/** Global node ids along roads for a route given in instance-local indices
 *  (zone routes are expanded through the stored road paths between zone anchors). */
function expandRoute(it, r) {
  if (it.kind !== "zonal") return r.map((v) => it.nodes[v]);
  const Z = it.zonal.links, out = [];
  for (let q = 0; q < r.length - 1; q++) {
    const a = r[q], b = r[q + 1];
    const k = Z.i.findIndex((x, p) => (x === a && Z.j[p] === b) || (x === b && Z.j[p] === a));
    let p = k >= 0 ? Z.path[k] : [it.nodes[a], it.nodes[b]];
    if (k >= 0 && Z.i[k] !== a) p = p.slice().reverse();
    out.push(...(out.length ? p.slice(1) : p));
  }
  return out.length ? out : r.map((v) => it.nodes[v]);
}
const zonePolys = (it) => it.zonal.zones.flatMap((mp, z) => mp.map((pg) => ({ z, poly: pg })));
const ltaMetrics = (it, variant = "lta") =>
  it.baseline_metrics.find((m) => m.window === S.win.name && (m.variant ?? "lta") === variant) || {};

function renderInstances() {
  let lastKind = null;
  $("inst-list").innerHTML = D.instances.map((it) => {
    const b = ltaMetrics(it);
    const head = it.kind !== lastKind ? `<div class="hint" style="margin:10px 0 4px"><b>${it.kind === "zonal"
      ? "Zone instances: whole towns grouped into 15, 20 or 40 zones of real stops"
      : "Stop-level instances: every merged stop is a node"}</b></div>` : "";
    lastKind = it.kind;
    const size = it.kind === "zonal"
      ? `${it.n_nodes} zones (${it.zonal.n_stops.reduce((a, c) => a + c, 0)} real stops) · ${it.recommended.n_routes} LTA routes / ${it.zonal.recommended_compact.n_routes} compact`
      : `${it.n_nodes} nodes · ${it.n_links} links · ${it.recommended.n_routes} LTA routes`;
    return `${head}<div class="item ${S.inst.sel === it.name ? "sel" : ""}" data-n="${it.name}"><b>${it.name}</b>
      <div class="sub">${size} · ATT ${fmt(b.ATT_min, 2)} min · d₀ ${fmt(b.d0, 1)}%</div></div>`;
  }).join("");
  $("inst-list").querySelectorAll(".item").forEach((el) => el.addEventListener("click", () => {
    S.inst.sel = el.dataset.n; renderInstances(); renderInstanceDetail(S.inst.sel);
    const it = D.instances.find((x) => x.name === S.inst.sel);
    fitTo(it.nodes.map(nodePos)); render();
  }));
}

function renderInstanceDetail(name) {
  const it = D.instances.find((x) => x.name === name);
  const rows = Object.entries(it.periods).map(([k, v]) => `<tr class="${k === S.win.name ? "sel" : ""}"><td>${windowLabel(parseWindow(k))}</td><td>${fmt(v.internal_trips_per_day)}</td><td>${fmt(v.internal_trips_per_hour)}</td><td>${fmt(v.od_pairs)}</td><td>${fmt(100 * v.internal_share_of_trips_touching_region, 0)}%</td></tr>`).join("");
  const m = ltaMetrics(it);
  const base = `../data/instances/${name}/`;
  const row = (x) => `<td>${fmt(x.ATT_min, 2)}</td><td>${fmt(x.RTT_min, 0)}</td><td>${fmt(x.d0, 1)}</td><td>${fmt(x.d1, 1)}</td><td>${fmt(x.d2, 1)}</td><td>${fmt(x.d_un, 1)}</td>`;
  let zonal = "";
  if (it.kind === "zonal") {
    const q = it.zonal.quality, c = ltaMetrics(it, "lta_cover"), rc = it.zonal.recommended_compact;
    zonal = `<h3>Real-world fidelity</h3><table>
      <tr><td>Trips touching the town that stay inside it</td><td>${fmt(100 * q.town_internal_share, 1)}%</td></tr>
      <tr><td>…kept as zone-to-zone demand</td><td>${fmt(100 * q.kept_share_of_trips_touching_town, 1)}%</td></tr>
      <tr><td>Town trips lost inside a single zone</td><td>${fmt(100 * q.intra_zone_share_of_town_trips, 1)}%</td></tr>
      <tr><td>Real stops mapped to zones</td><td>${fmt(q.real_stops_mapped)}</td></tr>
      <tr><td>Nodes per zone (min / median / max)</td><td>${q.nodes_per_zone.min} / ${q.nodes_per_zone.median} / ${q.nodes_per_zone.max}</td></tr>
      <tr><td>Furthest node from its zone anchor</td><td>${fmt(q.max_time_to_anchor_min, 1)} min</td></tr>
      <tr><td>LTA route time, zone vs stop level</td><td>${fmt(q.baseline_route_time_ratio_zone_vs_stop_level, 2)}×</td></tr>
      <tr><td>Zones connected by streets</td><td>${q.zones_contiguous ? "yes" : "no"}</td></tr></table>
      <h3>Compact setting <small>(${rc.n_routes} real routes serving every zone)</small></h3>
      <table><tr><th>ATT</th><th>RTT</th><th>d₀</th><th>d₁</th><th>d₂</th><th>d_un</th></tr><tr>${row(c)}</tr></table>`;
  }
  $("inst-detail").innerHTML = `<h4>${name}</h4>
    <div class="hint">Recommended: ${it.recommended.n_routes} routes, ${it.recommended.min_route_len}–${it.recommended.max_route_len} nodes each</div>
    <h3>Demand by predefined period</h3>
    <table><tr><th>window</th><th>trips/day</th><th>per hour</th><th>OD pairs</th><th>internal</th></tr>${rows}</table>
    <h3>LTA baseline <small>(${windowLabel(S.win)})</small></h3>
    ${isPeriod(S.win) ? "" : '<div class="hint">Published baselines cover the predefined periods; evaluate this custom window in Compare.</div>'}
    <table><tr><th>ATT</th><th>RTT</th><th>d₀</th><th>d₁</th><th>d₂</th><th>d_un</th></tr>
    <tr>${row(m)}</tr></table>${zonal}
    <div class="row"><button id="inst-to-cmp">Open in Compare</button>
    <a href="${base}instance.json" target="_blank">instance.json</a> · <a href="${base}baseline_routes.txt" target="_blank">routes</a> · <a href="${base}nodes.csv" target="_blank">nodes</a>${it.kind === "zonal" ? ` · <a href="${base}zone_members.csv" target="_blank">zone → stops</a>` : ""}</div>
    <div class="hint">"internal" = share of trips touching the region that start and end inside it.</div>
    <h3>Download this instance</h3>
    <div id="inst-dl-opts"></div>
    <div class="row"><button id="inst-dl">Download ${name}.zip</button></div>`;
  const dl = renderOptions($("inst-dl-opts"), { files: it.files, n: it.n_nodes, prefix: "idl" });
  $("inst-dl").addEventListener("click", () => downloadInstance(it, dl.get()));
  $("inst-to-cmp").addEventListener("click", () => { $("cmp-inst").value = name; syncCoverButton(); gotoTab("compare"); $("cmp-baseline").click(); });
}

async function downloadInstance(it, opts) {
  const files = it.files.filter((f) => wanted(f.path, opts));
  const zip = new JSZip(), root = zip.folder(it.name), base = `../data/instances/${it.name}/`;
  const btn = $("inst-dl"); btn.disabled = true;
  try {
    for (let q = 0; q < files.length; q++) {
      status(`Fetching ${it.name}: file ${q + 1} of ${files.length} (${files[q].path})`);
      const r = await fetch(base + files[q].path);
      if (!r.ok) throw new Error(`${files[q].path}: HTTP ${r.status}`);
      root.file(files[q].path, await r.arrayBuffer());
    }
    const made = [];
    const li = localInstance(it);
    await addWindowFiles((path, content) => { root.file(path, content); made.push(path); },
      { name: it.name, g2l: li.g2l, n: li.n, prefix: it.name.replace(/-/g, "") }, opts, status);
    root.file("README.txt", readme(it.name, it.kind, [...files.map((f) => f.path), ...made, "README.txt"], opts));
    status(`Compressing ${it.name}…`);
    const blob = await zip.generateAsync({ type: "blob", compression: "DEFLATE", compressionOptions: { level: 6 } });
    const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `${it.name}.zip`; a.click();
    const size = blob.size > 1e6 ? `${(blob.size / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(blob.size / 1e3))} kB`;
    status(`Downloaded ${it.name}.zip: ${files.length + made.length} files, ${size}`);
  } catch (e) { status("Download failed: " + e.message); }
  finally { btn.disabled = false; }
}

// drawing
function startDraw(mode) {
  clearDraw();
  S.draw.mode = mode;
  $("draw-circle").classList.toggle("on", mode === "circle"); $("draw-poly").classList.toggle("on", mode === "poly");
  $("circle-ctl").classList.toggle("hidden", mode !== "circle");
  $("draw-hint").textContent = mode === "circle" ? "Click the map to place the centre; adjust the radius with the slider." : "Click to add corners; double-click to finish.";
  if (mode === "poly") map.doubleClickZoom.disable();
}
function clearDraw() {
  Object.assign(S.draw, { mode: null, center: null, poly: [], closed: false, preview: null, region: null });
  $("draw-circle").classList.remove("on"); $("draw-poly").classList.remove("on");
  $("circle-ctl").classList.add("hidden"); $("draw-hint").textContent = ""; $("draw-preview").innerHTML = "";
  $("custom-export").disabled = true; $("custom-cmd").classList.add("hidden");
  map.doubleClickZoom.enable(); render();
}
function onMapClick(e) {
  if (!S.draw.mode) return;
  const { lng, lat } = e.lngLat;
  if (S.draw.mode === "circle") { S.draw.center = [lng, lat]; setCircleRegion(); }
  else if (S.draw.mode === "poly" && !S.draw.closed) { S.draw.poly.push([lng, lat]); render(); }
}
function setCircleRegion() {
  const [lon, lat] = S.draw.center;
  S.draw.region = { type: "circle", lat: +lat.toFixed(5), lon: +lon.toFixed(5), radius_km: S.draw.radius };
  updatePreview();
}
function finishPolygon() {
  if (S.draw.poly.length < 3) return;
  S.draw.closed = true; S.draw.mode = null; map.doubleClickZoom.enable();
  $("draw-poly").classList.remove("on");
  const ring = [...S.draw.poly.map(([a, b]) => [+a.toFixed(6), +b.toFixed(6)])]; ring.push(ring[0]);
  S.draw.region = { type: "polygon", coords: ring };
  updatePreview();
}
let previewToken = 0;
async function updatePreview() {
  const tok = ++previewToken;
  const p = previewRegion(S.draw.region, S.od);
  if (tok !== previewToken) return;
  S.draw.preview = p;
  if (!p) { $("draw-preview").innerHTML = '<div class="hint">No nodes inside.</div>'; $("custom-export").disabled = true; render(); return; }
  $("draw-preview").innerHTML = `<div class="stats">
    <div class="stat"><b>${p.n}</b><span>nodes${p.dropped ? ` (${p.dropped} cut off)` : ""}</span></div>
    <div class="stat"><b>${p.links}</b><span>street links</span></div>
    <div class="stat"><b>${p.routes}</b><span>LTA routes (${p.pieces} pieces)</span></div>
    <div class="stat"><b>${fmt(p.internal)}</b><span>internal trips/day</span></div>
    <div class="stat"><b>${fmt(p.leave)}</b><span>to outside</span></div>
    <div class="stat"><b>${fmt(p.enter)}</b><span>from outside</span></div></div>`;
  $("custom-export").disabled = p.n < 3;
  const r = S.draw.region, nm = $("custom-name").value || "SG-Custom-1";
  $("custom-cmd").classList.remove("hidden");
  $("custom-cmd").textContent = r.type === "circle"
    ? `# Reference build with the Python pipeline:\npython pipeline/s05_instances.py --custom ${nm} --lat ${r.lat} --lon ${r.lon} --radius-km ${r.radius_km}`
    : `# Reference build: save region.geojson from the zip, then\npython pipeline/s05_instances.py --custom ${nm} --polygon region.geojson`;
  render();
}
async function exportCustom() {
  const name = ($("custom-name").value || "SG-Custom-1").replace(/[^A-Za-z0-9_-]/g, "");
  status("Building instance…");
  const region = { name, ...S.draw.region };
  if (region.type === "circle") region.ring = circlePolygon(region.lat, region.lon, region.radius_km * 1000);
  $("custom-export").disabled = true;
  try {
    const inst = await buildInstance(name, region, status);
    const blob = await instanceZip(inst, CUSTOM_DL.get(), status);
    const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `${name}.zip`; a.click();
    status(`Downloaded ${name}.zip (${inst.n} nodes)`);
  } catch (e) { status("Export failed: " + e.message); }
  finally { $("custom-export").disabled = false; }
}

// ------------------------------------------------------------------ compare
function syncCoverButton() {
  const it = D.instances.find((x) => x.name === $("cmp-inst").value);
  $("cmp-cover").classList.toggle("hidden", !it || it.kind !== "zonal");
}
function localInstance(it) {
  if (it.kind === "zonal") {   // every member node maps to its zone; links are zone links
    const g2l = new Map();
    it.zonal.members.forEach((m, z) => m.forEach((g) => g2l.set(g, z)));
    const L = it.zonal.links;
    return { name: it.name, n: it.n_nodes, gids: it.nodes, g2l, links: { i: L.i, j: L.j, t: L.t },
      recommended: it.recommended, meta: it, zonal: true };
  }
  const { gids, g2l, links } = regionGraph(it.nodes);
  return { name: it.name, n: gids.length, gids, g2l, links, recommended: it.recommended, meta: it };
}
function localDemand(inst, od) {
  const o = [], d = [], t = [];
  for (let k = 0; k < od.n; k++) {
    const a = inst.g2l.get(od.o[k]), b = inst.g2l.get(od.d[k]);
    if (a !== undefined && b !== undefined) { o.push(a); d.push(b); t.push(od.t[k]); }
  }
  return { o, d, t };
}
async function runCompare() {
  const it = D.instances.find((x) => x.name === $("cmp-inst").value);
  let routes;
  try { routes = parseRoutes($("cmp-text").value); } catch (e) { $("cmp-progress").textContent = "Could not read routes: " + e.message; return; }
  if (!routes.length) { $("cmp-progress").textContent = "No routes given."; return; }
  const inst = localInstance(it);
  const dem = localDemand(inst, S.od);
  const prog = (lab) => (f) => ($("cmp-progress").textContent = `${lab}… ${Math.round(100 * f)}%`);
  S.cmp = { ...S.cmp, inst, routes, result: null, selRoute: null };
  const t0 = performance.now();
  S.cmp.result = await evaluate(inst, routes, dem, { progress: prog("Evaluating routes") });
  S.cmp.base = await evaluate(inst, it.baseline_routes, dem, { progress: prog("Evaluating LTA baseline") });
  $("cmp-progress").textContent = `Done in ${((performance.now() - t0) / 1000).toFixed(1)} s.`;
  renderCompareResult(it); renderCompareRoutes(); renderLegend();
  fitTo(inst.gids.map(nodePos)); render();
}
function renderCompareResult(it) {
  const r = S.cmp.result, b = S.cmp.base, pub = ltaMetrics(it);
  const rows = [["Average trip time (min)", "ATT_min", 2, -1], ["Total route time (min)", "RTT_min", 0, -1],
    ["d₀ direct (%)", "d0", 1, 1], ["d₁ one transfer (%)", "d1", 1, 0], ["d₂ two transfers (%)", "d2", 1, 0],
    ["d_un >2 or unserved (%)", "d_un", 2, -1], ["Unserved (%)", "unserved_pct", 2, -1],
    ["Node coverage (%)", "node_coverage_pct", 1, 1], ["Routes", "n_routes", 0, 0]];
  const cell = (row) => {
    const [lab, k, dec, better] = row, dv = r[k] - b[k];
    const cls = better === 0 || Math.abs(dv) < 1e-9 ? "" : dv * better > 0 ? "good" : "bad";
    return `<tr><td>${lab}</td><td>${fmt(r[k], dec)}</td><td>${fmt(b[k], dec)}</td><td class="${cls}">${dv > 0 ? "+" : ""}${fmt(dv, dec)}</td></tr>`;
  };
  const c = r.constraints, bad = c.too_short + c.too_long + c.repeated_stops + c.non_adjacent_legs + c.bad_node_ids;
  const check = pub.ATT_min !== undefined ? Math.abs(pub.ATT_min - b.ATT_min) < 1e-3 : null;
  $("cmp-result").innerHTML = `<table><tr><th></th><th>yours</th><th>LTA</th><th>Δ</th></tr>${rows.map(cell).join("")}</table>
    <div class="hint" style="margin-top:6px">${bad ? `<span class="bad">Constraint issues:</span> ${c.too_short} too short, ${c.too_long} too long (allowed ${c.min_route_len}–${c.max_route_len} nodes), ${c.repeated_stops} with repeated stops, ${c.non_adjacent_legs} non-adjacent legs, ${c.bad_node_ids} with invalid node ids.` : '<span class="good">All routes meet the instance constraints.</span>'}</div>
    ${check === null ? "" : `<div class="hint">Browser evaluator vs published Python baseline: ATT ${fmt(b.ATT_min, 4)} vs ${fmt(pub.ATT_min, 4)} min ${check ? "✓" : "(differs)"}</div>`}
    <div class="row"><button id="cmp-save">Download results (JSON)</button></div>`;
  $("cmp-save").addEventListener("click", () => {
    const strip = (m) => Object.fromEntries(Object.entries(m).filter(([k]) => !["nodeAvg", "nodeServedShare"].includes(k)));
    const out = { instance: it.name, window: { name: S.win.name, day_type: S.win.day, start: S.win.start, end: S.win.end, unit: "per_day" }, routes: S.cmp.routes, result: strip(r), lta_baseline: strip(b),
      evaluator: "SG-Transit-Bench explorer (same definitions as sgtb.evaluate)" };
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(out, null, 2)], { type: "application/json" }));
    a.download = `${it.name}_${S.win.name}_evaluation.json`; a.click();
  });
}
function renderCompareRoutes() {
  const r = S.cmp.routes || [];
  $("cmp-routes").innerHTML = r.map((x, k) => `<div class="item ${S.cmp.selRoute === k ? "sel" : ""}" data-k="${k}"><span class="swatch" style="background:rgb(${color(k).slice(0, 3)})"></span>route ${k} · ${x.length} nodes</div>`).join("");
  $("cmp-routes").querySelectorAll(".item").forEach((el) => el.addEventListener("click", () => {
    const k = +el.dataset.k; S.cmp.selRoute = S.cmp.selRoute === k ? null : k; renderCompareRoutes(); render();
  }));
}
function ramp(t, diverging = false) {
  t = Math.max(0, Math.min(1, t));
  if (diverging) {   // green (better) - grey - red (worse)
    return t < 0.5 ? lerp([22, 163, 74], [209, 213, 219], t * 2) : lerp([209, 213, 219], [220, 38, 38], (t - 0.5) * 2);
  }
  return lerp([254, 240, 138], [124, 45, 18], t);   // yellow -> brown
}
const lerp = (a, b, t) => a.map((v, q) => Math.round(v + (b[q] - v) * t));
function attRange() {
  const v = Array.from(S.cmp.result.nodeAvg).filter(Number.isFinite).sort((a, b) => a - b);
  return [v[Math.floor(v.length * 0.05)] || 0, v[Math.floor(v.length * 0.95)] || 1];
}
function renderLegend() {
  const el = $("cmp-legend");
  if (!S.cmp.result || S.cmp.color === "routes") { el.innerHTML = ""; return; }
  if (S.cmp.color === "att") {
    const [lo, hi] = attRange();
    el.innerHTML = `Average trip time from each node (served trips)<div class="bar" style="background:linear-gradient(90deg,rgb(254,240,138),rgb(124,45,18))"></div>${fmt(lo, 1)} min … ${fmt(hi, 1)} min · grey = no trips`;
  } else {
    el.innerHTML = `Change in average trip time vs LTA<div class="bar" style="background:linear-gradient(90deg,rgb(22,163,74),rgb(209,213,219),rgb(220,38,38))"></div>−3 min (better) … +3 min (worse)`;
  }
}

// ------------------------------------------------------------------ layers
function linksLayer(alpha = 1, id = "links") {
  return new deck.PathLayer({ id, data: LINK_PATHS.map((_, k) => k), getPath: (k) => LINK_PATHS[k],
    getColor: (k) => (D.links.lta[k] ? [71, 85, 105, 150 * alpha] : [148, 163, 184, 120 * alpha]),
    getWidth: (k) => (D.links.lta[k] ? 2 : 1.2), widthUnits: "pixels", pickable: id === "links" && alpha === 1 });
}
function nodesLayer(alpha = 1, id = "nodes") {
  const N = D.nodes;
  return new deck.ScatterplotLayer({ id, data: N.lat.map((_, k) => k), getPosition: nodePos,
    getRadius: (k) => 14 + Math.sqrt(N.svc[k]) * 6, radiusUnits: "meters", radiusMinPixels: 1.5, radiusMaxPixels: 9,
    getFillColor: (k) => (N.hub[k] ? [220, 38, 38, 230 * alpha] : [37, 99, 235, 200 * alpha]),
    stroked: true, getLineColor: [255, 255, 255, 200 * alpha], lineWidthMinPixels: 0.5, pickable: alpha === 1 });
}
function arcsLayer() {
  if (!S.arcs.length) return null;
  const mx = S.arcs[0].t;
  return new deck.ArcLayer({ id: "arcs", data: S.arcs, getSourcePosition: (a) => nodePos(a.o), getTargetPosition: (a) => nodePos(a.d),
    getSourceColor: [37, 99, 235, 220], getTargetColor: [220, 38, 38, 220], getWidth: (a) => 1 + 7 * Math.sqrt(a.t / mx),
    widthUnits: "pixels", getHeight: 0.4, pickable: true });
}
function selectedLayers() {
  const out = [];
  if (S.service !== null) {
    out.push(new deck.PathLayer({ id: "service", data: [S.service], getPath: (k) => routePath(D.services[k].nodes),
      getColor: [234, 88, 12, 240], getWidth: 6, widthUnits: "pixels", capRounded: true, jointRounded: true, pickable: true }));
    const s = D.services[S.service];
    out.push(new deck.ScatterplotLayer({ id: "service-stops", data: s.nodes, getPosition: nodePos, getRadius: 4, radiusUnits: "pixels",
      getFillColor: [255, 255, 255], stroked: true, getLineColor: [234, 88, 12], lineWidthMinPixels: 2 }));
  }
  if (S.node !== null) out.push(new deck.ScatterplotLayer({ id: "sel-node", data: [S.node], getPosition: nodePos, getRadius: 11,
    radiusUnits: "pixels", filled: false, stroked: true, getLineColor: [234, 88, 12], lineWidthMinPixels: 3 }));
  return out;
}

function render() {
  if (!overlay || !LINK_PATHS) return;
  const L = [];
  const N = D.nodes;
  if (S.tab === "explore") {
    if ($("ly-links").checked) L.push(linksLayer());
    if ($("ly-lta").checked) {
      SERVICE_PATHS ??= D.services.map((s) => routePath(s.nodes));
      L.push(new deck.PathLayer({ id: "lta-all", data: D.services.map((_, k) => k), getPath: (k) => SERVICE_PATHS[k],
        getColor: (k) => [...(OP_COLORS[D.services[k].op] || [100, 100, 100]), 70], getWidth: 2, widthUnits: "pixels", pickable: true }));
    }
    if ($("ly-nodes").checked) L.push(nodesLayer());
    if ($("ly-stops").checked) L.push(new deck.ScatterplotLayer({ id: "stops", data: D.stops.code.map((_, k) => k),
      getPosition: (k) => [D.stops.lon[k], D.stops.lat[k]], getRadius: 2.2, radiusUnits: "pixels",
      getFillColor: (k) => (D.stops.snap[k] > 150 ? [220, 38, 38] : [17, 24, 39, 220]), pickable: true }));
    L.push(...selectedLayers(), arcsLayer());
  } else if (S.tab === "demand") {
    L.push(linksLayer(0.5, "links-faint"));
    const series = S.dm.day + S.dm.dir, ids = N.lat.map((_, k) => k), h = S.dm.hour;
    if (S.dm.heat) {
      L.push(new deck.HeatmapLayer({ id: "heat", data: ids, getPosition: nodePos, getWeight: (k) => hourlyAt(k, series, h),
        radiusPixels: 40, intensity: 1, threshold: 0.03, updateTriggers: { getWeight: [series, h] } }));
    } else {
      L.push(new deck.ScatterplotLayer({ id: "bubbles", data: ids, getPosition: nodePos,
        getRadius: (k) => Math.sqrt(hourlyAt(k, series, h)) * 12, radiusUnits: "meters", radiusMinPixels: 1, radiusMaxPixels: 60,
        getFillColor: S.dm.dir ? [220, 38, 38, 110] : [37, 99, 235, 110], stroked: true,
        getLineColor: S.dm.dir ? [153, 27, 27, 180] : [30, 64, 175, 180], lineWidthMinPixels: 0.5, pickable: true,
        updateTriggers: { getRadius: [series, h] } }));
    }
    L.push(...selectedLayers(), arcsLayer());
  } else if (S.tab === "quality") {
    L.push(linksLayer(0.6, "links-faint"), nodesLayer(0.35, "nodes-faint"));
    const items = D.quality.map((x, k) => ({ ...x, k })).filter((x) => !S.q.type || x.type === S.q.type);
    const linkItems = items.filter((x) => x.link), pts = items.filter((x) => !x.link && x.lat !== undefined);
    L.push(new deck.PathLayer({ id: "q-links", data: linkItems.map((x) => D.linkIndex.get(`${x.link[0]}-${x.link[1]}`)),
      getPath: (k) => LINK_PATHS[k], getColor: [234, 88, 12, 220], getWidth: 4, widthUnits: "pixels", pickable: true }));
    L.push(new deck.ScatterplotLayer({ id: "q-points", data: pts, getPosition: (x) => [x.lon, x.lat], getRadius: 7, radiusUnits: "pixels",
      getFillColor: (x) => (x.sev === "high" ? [220, 38, 38, 230] : [234, 88, 12, 200]), stroked: true, getLineColor: [255, 255, 255],
      lineWidthMinPixels: 1, pickable: true }));
    if (S.q.sel !== null) {
      const x = D.quality[S.q.sel];
      if (x.link) L.push(new deck.PathLayer({ id: "q-sel", data: [D.linkIndex.get(`${x.link[0]}-${x.link[1]}`)], getPath: (k) => LINK_PATHS[k],
        getColor: [220, 38, 38], getWidth: 8, widthUnits: "pixels" }));
      const p = qPos(x);
      if (p && !x.link) L.push(new deck.ScatterplotLayer({ id: "q-sel-pt", data: [p], getPosition: (q) => q, getRadius: 14, radiusUnits: "pixels",
        filled: false, stroked: true, getLineColor: [220, 38, 38], lineWidthMinPixels: 3 }));
    }
    L.push(...selectedLayers());
  } else if (S.tab === "instances") {
    L.push(linksLayer(0.5, "links-faint"), nodesLayer(0.3, "nodes-faint"));
    const it = S.inst.sel && D.instances.find((x) => x.name === S.inst.sel);
    if (it) {
      const ring = regionRing(it.region);
      if (ring) L.push(new deck.PolygonLayer({ id: "inst-region", data: [ring], getPolygon: (r) => r, getFillColor: [37, 99, 235, 18],
        getLineColor: [37, 99, 235, 200], lineWidthMinPixels: 2, stroked: true }));
      if (it.kind === "zonal") L.push(new deck.PolygonLayer({ id: "inst-zones", data: zonePolys(it), getPolygon: (d) => d.poly,
        getFillColor: (d) => color(d.z, 55), getLineColor: (d) => color(d.z, 220), lineWidthMinPixels: 1.5, stroked: true, pickable: true }));
      const routes = it.baseline_routes.map((r, k) => ({ k, nodes: expandRoute(it, r) }));
      L.push(new deck.PathLayer({ id: "inst-routes", data: routes, getPath: (r) => routePath(r.nodes), getColor: (r) => color(r.k, 170),
        getWidth: 3, widthUnits: "pixels", pickable: true }));
      L.push(new deck.ScatterplotLayer({ id: "inst-nodes", data: it.nodes, getPosition: nodePos, getRadius: it.kind === "zonal" ? 6 : 3.5,
        radiusUnits: "pixels", getFillColor: [17, 24, 39, 230], stroked: true, getLineColor: [255, 255, 255], lineWidthMinPixels: 1, pickable: true }));
    }
    const dr = S.draw;
    let ring = null;
    if (dr.region?.type === "circle") ring = circlePolygon(dr.region.lat, dr.region.lon, dr.region.radius_km * 1000);
    if (dr.region?.type === "polygon") ring = dr.region.coords;
    if (ring) L.push(new deck.PolygonLayer({ id: "draw-region", data: [ring], getPolygon: (r) => r, getFillColor: [234, 88, 12, 25],
      getLineColor: [234, 88, 12, 230], lineWidthMinPixels: 2, stroked: true }));
    if (dr.poly.length && !dr.closed) {
      L.push(new deck.PathLayer({ id: "draw-line", data: [dr.poly], getPath: (p) => p, getColor: [234, 88, 12], getWidth: 2, widthUnits: "pixels" }));
      L.push(new deck.ScatterplotLayer({ id: "draw-pts", data: dr.poly, getPosition: (p) => p, getRadius: 4, radiusUnits: "pixels", getFillColor: [234, 88, 12] }));
    }
    if (dr.preview) L.push(new deck.ScatterplotLayer({ id: "draw-nodes", data: dr.preview.gids, getPosition: nodePos, getRadius: 3.5,
      radiusUnits: "pixels", getFillColor: [234, 88, 12, 230] }));
  } else if (S.tab === "compare") {
    const c = S.cmp;
    if (!c.inst) { L.push(linksLayer(0.6, "links-faint"), nodesLayer(0.4, "nodes-faint")); }
    else {
      const inst = c.inst;
      if (inst.zonal) {
        L.push(new deck.PathLayer({ id: "cmp-links", data: inst.meta.zonal.links.path, getPath: (p) => routePath(p),
          getColor: [148, 163, 184, 170], getWidth: 1.5, widthUnits: "pixels" }));
      } else {
        L.push(new deck.PathLayer({ id: "cmp-links", data: inst.links.k, getPath: (k) => LINK_PATHS[k], getColor: [148, 163, 184, 150],
          getWidth: 1.2, widthUnits: "pixels" }));
      }
      if (c.color === "routes" && c.routes) {
        const routes = c.routes.map((r, k) => ({ k, nodes: expandRoute(inst.meta, r.filter((v) => v >= 0 && v < inst.n)) }))
          .filter((r) => c.selRoute === null || r.k === c.selRoute);
        L.push(new deck.PathLayer({ id: "cmp-routes", data: routes, getPath: (r) => routePath(r.nodes), getColor: (r) => color(r.k),
          getWidth: c.selRoute === null ? 3 : 6, widthUnits: "pixels", pickable: true, capRounded: true, jointRounded: true }));
      }
      const ids = inst.gids.map((_, k) => k);
      let fill = () => [17, 24, 39, 220];
      if (inst.zonal && c.color === "routes") L.unshift(new deck.PolygonLayer({ id: "cmp-zones-outline", data: zonePolys(inst.meta),
        getPolygon: (d) => d.poly, filled: false, stroked: true, getLineColor: [100, 116, 139, 160], lineWidthMinPixels: 1 }));
      if (c.result && c.color === "att") {
        const [lo, hi] = attRange();
        fill = (k) => { const v = c.result.nodeAvg[k]; return Number.isFinite(v) ? [...ramp((v - lo) / Math.max(hi - lo, 1e-9)), 235] : [200, 200, 200, 160]; };
      } else if (c.result && c.color === "delta") {
        fill = (k) => { const v = c.result.nodeAvg[k] - c.base.nodeAvg[k]; return Number.isFinite(v) ? [...ramp(0.5 + v / 6, true), 235] : [200, 200, 200, 160]; };
      }
      L.push(new deck.ScatterplotLayer({ id: "cmp-nodes", data: ids, getPosition: (k) => nodePos(inst.gids[k]),
        getRadius: c.color === "routes" ? 3.5 : 6, radiusUnits: "pixels", getFillColor: fill, stroked: true, getLineColor: [255, 255, 255, 200],
        lineWidthMinPixels: 0.5, pickable: true, updateTriggers: { getFillColor: [c.color, c.result] } }));
      if (inst.zonal && c.result && c.color !== "routes")   // colour whole zones, under the anchors
        L.splice(L.length - 1, 0, new deck.PolygonLayer({ id: "cmp-zones", data: zonePolys(inst.meta), getPolygon: (d) => d.poly,
          getFillColor: (d) => { const f = fill(d.z); return [f[0], f[1], f[2], 150]; }, stroked: true,
          getLineColor: [255, 255, 255, 220], lineWidthMinPixels: 1, pickable: true, updateTriggers: { getFillColor: [c.color, c.result] } }));
    }
    L.push(...selectedLayers());
  }
  overlay.setProps({ layers: L.filter(Boolean) });
}

init().catch((e) => { status("Error: " + e.message); console.error(e); });
