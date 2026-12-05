/* Hand-rolled SVG charts — small, responsive, theme-aware. No chart dependency. */

const NS = "http://www.w3.org/2000/svg";

function svgEl(tag, attrs = {}) {
  const node = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
  return node;
}

function scale(domain, range) {
  const [d0, d1] = domain;
  const [r0, r1] = range;
  const span = d1 - d0 || 1;
  return (v) => r0 + ((v - d0) / span) * (r1 - r0);
}

function pathFrom(points, curve = 0.2) {
  if (!points.length) return "";
  if (points.length < 3 || !curve) return points.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(2)},${p[1].toFixed(2)}`).join(" ");
  let d = `M${points[0][0].toFixed(2)},${points[0][1].toFixed(2)}`;
  for (let i = 1; i < points.length; i++) {
    const prev = points[i - 1];
    const cur = points[i];
    const cx = prev[0] + (cur[0] - prev[0]) * 0.5;
    d += ` C${cx.toFixed(2)},${prev[1].toFixed(2)} ${cx.toFixed(2)},${cur[1].toFixed(2)} ${cur[0].toFixed(2)},${cur[1].toFixed(2)}`;
  }
  return d;
}

/** Responsive line/area chart. series: [{key,label,values:number[],color,dashed,fill}] */
export function lineChart(series, options = {}) {
  const {
    width = 720, height = 240, pad = { t: 12, r: 12, b: 22, l: 44 },
    yTicks = 4, xLabels = [], area = true, min: forceMin, max: forceMax,
    formatY = (v) => Math.round(v).toLocaleString("en-IN"), zeroLine = false,
  } = options;

  const all = series.flatMap((s) => s.values).filter((v) => Number.isFinite(v));
  if (!all.length) return emptyChart(width, height, "No series data");
  let min = forceMin ?? Math.min(...all);
  let max = forceMax ?? Math.max(...all);
  if (min === max) { min -= 1; max += 1; }
  const padY = (max - min) * 0.08;
  min -= padY; max += padY;

  const w = width - pad.l - pad.r;
  const h = height - pad.t - pad.b;
  const x = scale([0, Math.max(1, ...series.map((s) => s.values.length - 1))], [pad.l, pad.l + w]);
  const y = scale([min, max], [pad.t + h, pad.t]);

  const svg = svgEl("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": options.label || "Chart" });

  for (let i = 0; i <= yTicks; i++) {
    const value = min + ((max - min) * i) / yTicks;
    const yy = y(value);
    svg.append(svgEl("line", { x1: pad.l, x2: pad.l + w, y1: yy, y2: yy, class: "chart-grid-line" }));
    const label = svgEl("text", { x: pad.l - 7, y: yy + 3, "text-anchor": "end", class: "chart-axis" });
    label.textContent = formatY(value);
    svg.append(label);
  }

  if (zeroLine && min < 0 && max > 0) {
    svg.append(svgEl("line", { x1: pad.l, x2: pad.l + w, y1: y(0), y2: y(0), stroke: "#2b3d52", "stroke-width": 1, "stroke-dasharray": "3 4" }));
  }

  series.forEach((s) => {
    const pts = s.values.map((v, i) => [x(i), y(v)]);
    if (!pts.length) return;
    const color = s.color || "#34e5a4";
    if (s.fill !== false && area) {
      const gradId = `g-${Math.random().toString(36).slice(2, 9)}`;
      const defs = svgEl("defs");
      const grad = svgEl("linearGradient", { id: gradId, x1: 0, y1: 0, x2: 0, y2: 1 });
      grad.append(svgEl("stop", { offset: "0%", "stop-color": color, "stop-opacity": s.fillOpacity ?? 0.18 }));
      grad.append(svgEl("stop", { offset: "100%", "stop-color": color, "stop-opacity": 0 }));
      defs.append(grad);
      svg.append(defs);
      const areaPath = pathFrom(pts, 0.25) + ` L${pts[pts.length - 1][0].toFixed(2)},${pad.t + h} L${pts[0][0].toFixed(2)},${pad.t + h} Z`;
      svg.append(svgEl("path", { d: areaPath, fill: `url(#${gradId})`, stroke: "none" }));
    }
    svg.append(svgEl("path", {
      d: pathFrom(pts, 0.25), fill: "none", stroke: color,
      "stroke-width": s.width || 1.8, "stroke-linecap": "round", "stroke-linejoin": "round",
      "stroke-dasharray": s.dashed ? "5 4" : "none",
    }));
    if (s.lastDot) {
      const [lx, ly] = pts[pts.length - 1];
      svg.append(svgEl("circle", { cx: lx, cy: ly, r: 3, fill: color, stroke: "#0a0f18", "stroke-width": 2 }));
    }
  });

  xLabels.forEach((label, i) => {
    if (!label) return;
    const idx = Math.round((i / Math.max(1, xLabels.length - 1)) * (series[0].values.length - 1));
    const t = svgEl("text", { x: x(idx), y: height - 6, "text-anchor": i === 0 ? "start" : i === xLabels.length - 1 ? "end" : "middle", class: "chart-axis" });
    t.textContent = label;
    svg.append(t);
  });

  return svg;
}

/** Small inline sparkline as an <svg> element. */
export function sparkline(values, { width = 96, height = 28, color = "#34e5a4", fill = true } = {}) {
  const svg = svgEl("svg", { viewBox: `0 0 ${width} ${height}`, width, height, "aria-hidden": "true" });
  if (!values || values.length < 2) return svg;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const x = scale([0, values.length - 1], [1, width - 1]);
  const y = scale([min, max || min + 1], [height - 2, 2]);
  const pts = values.map((v, i) => [x(i), y(v)]);
  if (fill) {
    svg.append(svgEl("path", {
      d: pathFrom(pts, 0.2) + ` L${width - 1},${height} L1,${height} Z`,
      fill: color, "fill-opacity": 0.12, stroke: "none",
    }));
  }
  svg.append(svgEl("path", { d: pathFrom(pts, 0.2), fill: "none", stroke: color, "stroke-width": 1.5, "stroke-linecap": "round" }));
  return svg;
}

/** Vertical bars. items: [{label, value, color}] */
export function barChart(items, { width = 640, height = 200, pad = { t: 10, r: 8, b: 24, l: 40 }, formatY = (v) => String(v), signed = false } = {}) {
  const svg = svgEl("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": "Bar chart" });
  if (!items.length) return emptyChart(width, height, "No data");
  const values = items.map((i) => i.value).filter(Number.isFinite);
  const min = signed ? Math.min(0, ...values) : 0;
  const max = Math.max(1, ...values, 0);
  const w = width - pad.l - pad.r;
  const h = height - pad.t - pad.b;
  const y = scale([min, max], [pad.t + h, pad.t]);
  const step = w / items.length;

  for (let i = 0; i <= 3; i++) {
    const v = min + ((max - min) * i) / 3;
    svg.append(svgEl("line", { x1: pad.l, x2: pad.l + w, y1: y(v), y2: y(v), class: "chart-grid-line" }));
    const t = svgEl("text", { x: pad.l - 6, y: y(v) + 3, "text-anchor": "end", class: "chart-axis" });
    t.textContent = formatY(v);
    svg.append(t);
  }

  items.forEach((item, i) => {
    const bw = Math.max(3, step * 0.55);
    const bx = pad.l + i * step + (step - bw) / 2;
    const top = y(Math.max(item.value, 0));
    const bottom = y(Math.min(item.value, 0));
    svg.append(svgEl("rect", {
      x: bx, y: top, width: bw, height: Math.max(1, bottom - top), rx: 2,
      fill: item.color || (item.value >= 0 ? "#34e5a4" : "#ff6b7a"), "fill-opacity": 0.85,
    }));
    if (items.length <= 14) {
      const t = svgEl("text", { x: bx + bw / 2, y: height - 8, "text-anchor": "middle", class: "chart-axis" });
      t.textContent = item.label;
      svg.append(t);
    }
  });
  return svg;
}

/** Donut. segments: [{label, value, color}] */
export function donut(segments, { size = 140, thickness = 14, centerLabel = "", centerValue = "" } = {}) {
  const total = segments.reduce((a, s) => a + (s.value || 0), 0);
  const r = (size - thickness) / 2;
  const c = 2 * Math.PI * r;
  const svg = svgEl("svg", { viewBox: `0 0 ${size} ${size}`, width: size, height: size, role: "img", "aria-label": "Donut chart" });
  svg.append(svgEl("circle", { cx: size / 2, cy: size / 2, r, fill: "none", stroke: "#16202f", "stroke-width": thickness }));
  let offset = 0;
  segments.forEach((s) => {
    const frac = total ? (s.value || 0) / total : 0;
    const dash = `${(frac * c).toFixed(2)} ${(c - frac * c).toFixed(2)}`;
    svg.append(svgEl("circle", {
      cx: size / 2, cy: size / 2, r, fill: "none", stroke: s.color || "#34e5a4",
      "stroke-width": thickness, "stroke-dasharray": dash, "stroke-dashoffset": (-offset).toFixed(2),
      transform: `rotate(-90 ${size / 2} ${size / 2})`, "stroke-linecap": "butt",
    }));
    offset += frac * c;
  });
  if (centerValue) {
    const v = svgEl("text", { x: size / 2, y: size / 2 + 2, "text-anchor": "middle", fill: "#e9eff7", "font-family": "ui-monospace, monospace", "font-size": 20, "font-weight": 600 });
    v.textContent = centerValue;
    svg.append(v);
  }
  if (centerLabel) {
    const l = svgEl("text", { x: size / 2, y: size / 2 + 18, "text-anchor": "middle", fill: "#61748b", "font-size": 9, "letter-spacing": 0.6 });
    l.textContent = centerLabel.toUpperCase();
    svg.append(l);
  }
  return svg;
}

/** Candlestick chart from OHLC rows — used only for clearly-labelled demo previews. */
export function candles(rows, { width = 720, height = 260, pad = { t: 12, r: 10, b: 22, l: 48 }, formatY = (v) => v.toFixed(0) } = {}) {
  const svg = svgEl("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": "Candlestick chart" });
  if (!rows || !rows.length) return emptyChart(width, height, "No candles");
  const lows = rows.map((r) => r.low);
  const highs = rows.map((r) => r.high);
  let min = Math.min(...lows), max = Math.max(...highs);
  const padY = (max - min) * 0.08 || 1;
  min -= padY; max += padY;
  const w = width - pad.l - pad.r;
  const h = height - pad.t - pad.b;
  const y = scale([min, max], [pad.t + h, pad.t]);
  const step = w / rows.length;
  const bw = Math.max(1.5, step * 0.55);

  for (let i = 0; i <= 4; i++) {
    const v = min + ((max - min) * i) / 4;
    svg.append(svgEl("line", { x1: pad.l, x2: pad.l + w, y1: y(v), y2: y(v), class: "chart-grid-line" }));
    const t = svgEl("text", { x: pad.l - 6, y: y(v) + 3, "text-anchor": "end", class: "chart-axis" });
    t.textContent = formatY(v);
    svg.append(t);
  }

  rows.forEach((r, i) => {
    const cx = pad.l + step * i + step / 2;
    const up = r.close >= r.open;
    const color = up ? "#34e5a4" : "#ff6b7a";
    svg.append(svgEl("line", { x1: cx, x2: cx, y1: y(r.high), y2: y(r.low), stroke: color, "stroke-width": 1 }));
    const top = y(Math.max(r.open, r.close));
    const bottom = y(Math.min(r.open, r.close));
    svg.append(svgEl("rect", { x: cx - bw / 2, y: top, width: bw, height: Math.max(1, bottom - top), fill: color, "fill-opacity": up ? 0.9 : 0.8, rx: 0.8 }));
  });
  return svg;
}

export function emptyChart(width, height, message) {
  const svg = svgEl("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": message });
  const t = svgEl("text", { x: width / 2, y: height / 2, "text-anchor": "middle", fill: "#61748b", "font-size": 11 });
  t.textContent = message;
  svg.append(t);
  return svg;
}

/** Horizontal level bars (support/resistance ladder). levels: [{label, value, tone}] */
export function levelLadder(levels, { width = 320, height = 24 * 5 + 24 } = {}) {
  const svg = svgEl("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": "Price levels" });
  const values = levels.map((l) => l.value);
  const min = Math.min(...values), max = Math.max(...values);
  const x = scale([min, max], [54, width - 54]);
  levels.forEach((l, i) => {
    const yy = 18 + i * 24;
    svg.append(svgEl("line", { x1: 54, x2: width - 54, y1: yy, y2: yy, stroke: "#1c2836", "stroke-width": 1 }));
    svg.append(svgEl("circle", { cx: x(l.value), cy: yy, r: 3, fill: l.tone || "#5b8dff" }));
    const t = svgEl("text", { x: 4, y: yy + 3, fill: "#8b9cb0", "font-size": 9 });
    t.textContent = l.label;
    svg.append(t);
    const v = svgEl("text", { x: width - 4, y: yy + 3, "text-anchor": "end", fill: "#e9eff7", "font-size": 9, "font-family": "ui-monospace, monospace" });
    v.textContent = Number(l.value).toFixed(2);
    svg.append(v);
  });
  return svg;
}
