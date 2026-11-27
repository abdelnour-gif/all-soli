/* Minimal SVG chart kit (no dependencies). Every function returns an SVG/HTML string.
   Elements with data-tip get a tooltip (see initTooltips). Time axes always run left → right. */
(function () {
  const C = {
    brand: "#7c6cff", brand2: "#a78bfa", cyan: "#38bdf8", green: "#34d399", amber: "#fbbf24", red: "#f87171",
    muted: "#9aa5cf", line: "#26325f", soft: "#1f2a52",
  };
  const PALETTE = [C.brand, C.cyan, C.green, C.amber, C.red, C.brand2, "#f472b6", "#60a5fa"];
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  let uid = 0;

  function niceMax(v) {
    if (!(v > 0)) return 1;
    const p = Math.pow(10, Math.floor(Math.log10(v)));
    const n = v / p;
    return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * p;
  }
  function short(v) {
    const a = Math.abs(v);
    if (a >= 1e6) return (v / 1e6).toFixed(a >= 1e7 ? 0 : 1) + "M";
    if (a >= 1e3) return (v / 1e3).toFixed(a >= 1e4 ? 0 : 1) + "k";
    return Math.round(v).toString();
  }

  function axes(W, H, pad, max, ticks = 4, fmt = short) {
    let s = "";
    for (let i = 0; i <= ticks; i++) {
      const v = (max / ticks) * i;
      const y = H - pad.b - ((H - pad.t - pad.b) * i) / ticks;
      s += `<line class="grid-line" x1="${pad.l}" x2="${W - pad.r}" y1="${y}" y2="${y}"/>`;
      s += `<text x="${pad.l - 6}" y="${y + 4}" text-anchor="end">${fmt(v)}</text>`;
    }
    return s;
  }

  /* bars: [{label, value, tip, color?, ghost?}] */
  function bars(data, o = {}) {
    const W = o.width || 760, H = o.height || 240, pad = { t: 12, r: 10, b: 26, l: 44 };
    const id = "g" + ++uid;
    const max = niceMax(Math.max(...data.map((d) => d.value), o.minMax || 0));
    const n = data.length || 1, bw = (W - pad.l - pad.r) / n;
    let s = `<svg class="chart" viewBox="0 0 ${W} ${H}" dir="ltr" role="img"><defs>
      <linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${o.color2 || C.brand2}"/><stop offset="1" stop-color="${o.color || C.brand}" stop-opacity=".75"/></linearGradient></defs>`;
    s += axes(W, H, pad, max, 4, o.fmt);
    const every = Math.ceil(n / (o.labels || 8));
    data.forEach((d, i) => {
      const h = ((H - pad.t - pad.b) * Math.max(d.value, 0)) / max;
      const x = pad.l + i * bw + bw * 0.16, y = H - pad.b - h, w = bw * 0.68;
      const fill = d.color || `url(#${id})`;
      s += `<rect x="${x}" y="${y}" width="${w}" height="${Math.max(h, 1)}" rx="${Math.min(4, w / 3)}" fill="${fill}" ${d.ghost ? 'fill-opacity=".35" stroke="' + C.brand2 + '" stroke-dasharray="3 3"' : ""} data-tip="${esc(d.tip || d.label + ": " + short(d.value))}"/>`;
      if (i % every === 0) s += `<text x="${x + w / 2}" y="${H - 8}" text-anchor="middle">${esc(d.label)}</text>`;
    });
    return s + "</svg>";
  }

  /* line with optional forecast band. series: [{label, value}] ; fc: [{label, value, lower, upper}] */
  function forecastLine(hist, fc, o = {}) {
    const W = o.width || 760, H = o.height || 260, pad = { t: 14, r: 12, b: 26, l: 44 };
    const all = hist.concat(fc);
    const max = niceMax(Math.max(...all.map((d) => Math.max(d.value, d.upper || 0))));
    const n = all.length, step = (W - pad.l - pad.r) / Math.max(n - 1, 1);
    const X = (i) => pad.l + i * step, Y = (v) => H - pad.b - ((H - pad.t - pad.b) * v) / max;
    let s = `<svg class="chart" viewBox="0 0 ${W} ${H}" dir="ltr" role="img">` + axes(W, H, pad, max, 4, o.fmt);
    if (fc.length) {
      const off = hist.length - 1;
      const top = fc.map((d, i) => `${X(off + 1 + i)},${Y(d.upper)}`);
      const bot = fc.map((d, i) => `${X(off + 1 + i)},${Y(d.lower)}`).reverse();
      const start = hist.length ? [`${X(off)},${Y(hist[off].value)}`] : [];
      s += `<polygon points="${start.concat(top, bot, start).join(" ")}" fill="${C.cyan}" fill-opacity=".14"/>`;
      s += `<line x1="${X(off)}" x2="${X(off)}" y1="${pad.t}" y2="${H - pad.b}" stroke="${C.line}" stroke-dasharray="4 4"/>`;
    }
    const hp = hist.map((d, i) => `${X(i)},${Y(d.value)}`).join(" ");
    s += `<polyline points="${hp}" fill="none" stroke="${C.brand2}" stroke-width="2.2" stroke-linejoin="round"/>`;
    if (fc.length) {
      const fp = [hist.length ? `${X(hist.length - 1)},${Y(hist[hist.length - 1].value)}` : ""]
        .concat(fc.map((d, i) => `${X(hist.length + i)},${Y(d.value)}`)).join(" ");
      s += `<polyline points="${fp}" fill="none" stroke="${C.cyan}" stroke-width="2.2" stroke-dasharray="6 4"/>`;
    }
    const every = Math.ceil(n / (o.labels || 8));
    all.forEach((d, i) => {
      s += `<circle cx="${X(i)}" cy="${Y(d.value)}" r="7" fill="transparent" data-tip="${esc(d.tip || d.label + ": " + short(d.value))}"/>`;
      if (i % every === 0) s += `<text x="${X(i)}" y="${H - 8}" text-anchor="middle">${esc(d.label)}</text>`;
    });
    return s + "</svg>";
  }

  /* multi-line: series [{name, color, values:[...]}], labels [...] */
  function lines(series, labels, o = {}) {
    const W = o.width || 760, H = o.height || 220, pad = { t: 12, r: 12, b: 26, l: 48 };
    const vals = series.flatMap((s) => s.values);
    const minV = Math.min(0, ...vals), max = niceMax(Math.max(...vals));
    const n = labels.length, step = (W - pad.l - pad.r) / Math.max(n - 1, 1);
    const X = (i) => pad.l + i * step, Y = (v) => H - pad.b - ((H - pad.t - pad.b) * (v - minV)) / (max - minV);
    let s = `<svg class="chart" viewBox="0 0 ${W} ${H}" dir="ltr" role="img">`;
    for (let i = 0; i <= 4; i++) {
      const v = minV + ((max - minV) / 4) * i, y = Y(v);
      s += `<line class="grid-line" x1="${pad.l}" x2="${W - pad.r}" y1="${y}" y2="${y}"/><text x="${pad.l - 6}" y="${y + 4}" text-anchor="end">${short(v)}</text>`;
    }
    if (minV < 0) s += `<line x1="${pad.l}" x2="${W - pad.r}" y1="${Y(0)}" y2="${Y(0)}" stroke="${C.muted}" stroke-opacity=".5"/>`;
    series.forEach((se) => {
      s += `<polyline points="${se.values.map((v, i) => `${X(i)},${Y(v)}`).join(" ")}" fill="none" stroke="${se.color}" stroke-width="2" stroke-linejoin="round"/>`;
    });
    const every = Math.ceil(n / (o.labels || 8));
    labels.forEach((l, i) => {
      const tip = esc(l + " — " + series.map((se) => `${se.name}: ${short(se.values[i])}`).join(" · "));
      s += `<rect x="${X(i) - step / 2}" y="${pad.t}" width="${step}" height="${H - pad.t - pad.b}" fill="transparent" data-tip="${tip}"/>`;
      if (i % every === 0) s += `<text x="${X(i)}" y="${H - 8}" text-anchor="middle">${esc(l)}</text>`;
    });
    return s + "</svg>";
  }

  /* donut: [{label, value, color?}] */
  function donut(data, o = {}) {
    const size = o.size || 180, r = size / 2 - 12, cx = size / 2, cy = size / 2, sw = o.stroke || 22;
    const total = data.reduce((a, d) => a + d.value, 0) || 1;
    let acc = 0, s = `<svg viewBox="0 0 ${size} ${size}" width="${size}" height="${size}" dir="ltr" role="img">`;
    s += `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${C.soft}" stroke-width="${sw}"/>`;
    data.forEach((d, i) => {
      const frac = d.value / total, len = 2 * Math.PI * r;
      s += `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${d.color || PALETTE[i % PALETTE.length]}" stroke-width="${sw}"
        stroke-dasharray="${Math.max(frac * len - 2, 0)} ${len}" stroke-dashoffset="${-acc * len}" transform="rotate(-90 ${cx} ${cy})"
        data-tip="${esc(d.label + ": " + Math.round(frac * 100) + "% (" + short(d.value) + ")")}"/>`;
      acc += frac;
    });
    if (o.center) s += `<text x="${cx}" y="${cy + 2}" text-anchor="middle" font-size="24" font-weight="700" fill="#e8ecff">${esc(o.center)}</text>`;
    if (o.sub) s += `<text x="${cx}" y="${cy + 22}" text-anchor="middle" font-size="11" fill="${C.muted}">${esc(o.sub)}</text>`;
    return s + "</svg>";
  }

  function legend(data) {
    return `<div class="legend">${data.map((d, i) => `<span><i style="background:${d.color || PALETTE[i % PALETTE.length]}"></i>${esc(d.label)}</span>`).join("")}</div>`;
  }

  /* horizontal bars as HTML (RTL-friendly): [{label, value, display, color?}] */
  function hbars(data, o = {}) {
    const max = Math.max(...data.map((d) => Math.abs(d.value)), 1e-9);
    return `<div style="display:grid;gap:9px">${data.map((d, i) => `
      <div style="display:grid;grid-template-columns:${o.labelW || "120px"} 1fr auto;gap:10px;align-items:center" data-tip="${esc(d.tip || "")}">
        <span style="font-size:12px;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(d.label)}</span>
        <div class="bar" style="height:8px"><i style="width:${(Math.abs(d.value) / max) * 100}%;background:${d.color || o.color || PALETTE[i % PALETTE.length]}"></i></div>
        <span class="num" style="font-size:12px;min-width:48px;text-align:end">${esc(d.display ?? short(d.value))}</span>
      </div>`).join("")}</div>`;
  }

  function sparkline(values, o = {}) {
    const W = o.width || 110, H = o.height || 34;
    if (!values.length) return "";
    const max = Math.max(...values), min = Math.min(...values), rng = max - min || 1;
    const pts = values.map((v, i) => `${(i / Math.max(values.length - 1, 1)) * W},${H - 3 - ((v - min) / rng) * (H - 6)}`).join(" ");
    return `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" dir="ltr"><polyline points="${pts}" fill="none" stroke="${o.color || C.brand2}" stroke-width="2"/></svg>`;
  }

  /* waterfall: [{label, value}] ; final total appended */
  function waterfall(steps, totalLabel, o = {}) {
    const W = o.width || 760, H = o.height || 260, pad = { t: 16, r: 10, b: 40, l: 54 };
    let run = 0;
    const items = steps.map((s) => { const start = run; run += s.value; return { ...s, start, end: run }; });
    items.push({ label: totalLabel, value: run, start: 0, end: run, total: true });
    const max = niceMax(Math.max(...items.map((d) => Math.max(d.start, d.end))));
    const min = Math.min(0, ...items.map((d) => Math.min(d.start, d.end)));
    const Y = (v) => H - pad.b - ((H - pad.t - pad.b) * (v - min)) / (max - min);
    const bw = (W - pad.l - pad.r) / items.length;
    let s = `<svg class="chart" viewBox="0 0 ${W} ${H}" dir="ltr" role="img">`;
    for (let i = 0; i <= 4; i++) { const v = min + ((max - min) / 4) * i; s += `<line class="grid-line" x1="${pad.l}" x2="${W - pad.r}" y1="${Y(v)}" y2="${Y(v)}"/><text x="${pad.l - 6}" y="${Y(v) + 4}" text-anchor="end">${short(v)}</text>`; }
    items.forEach((d, i) => {
      const x = pad.l + i * bw + bw * 0.18, w = bw * 0.64;
      const y1 = Y(Math.max(d.start, d.end)), y2 = Y(Math.min(d.start, d.end));
      const color = d.total ? C.brand : d.value >= 0 ? C.green : C.red;
      s += `<rect x="${x}" y="${y1}" width="${w}" height="${Math.max(y2 - y1, 1)}" rx="4" fill="${color}" fill-opacity="${d.total ? 1 : .85}" data-tip="${esc(d.label + ": " + short(d.value))}"/>`;
      s += `<text x="${x + w / 2}" y="${y1 - 5}" text-anchor="middle" fill="#e8ecff">${short(d.value)}</text>`;
      s += `<text x="${x + w / 2}" y="${H - 22}" text-anchor="middle">${esc(d.label)}</text>`;
    });
    return s + "</svg>";
  }

  /* funnel as HTML: [{label, value}] */
  function funnel(stages) {
    const max = Math.max(...stages.map((s) => s.value), 1);
    return `<div style="display:grid;gap:8px">${stages.map((s, i) => {
      const w = Math.max((s.value / max) * 100, 6);
      const conv = i ? (stages[i - 1].value ? (s.value / stages[i - 1].value) * 100 : 0) : null;
      return `<div style="display:grid;grid-template-columns:1fr 70px;gap:10px;align-items:center">
        <div style="width:${w}%;margin-inline:auto;background:linear-gradient(90deg,${C.brand},${C.brand2});border-radius:8px;padding:8px 10px;text-align:center;min-width:120px">
          <div style="font-size:11px;opacity:.85">${esc(s.label)}</div><div class="num" style="font-weight:700">${s.value.toLocaleString("en")}</div></div>
        <div class="num" style="font-size:12px;color:var(--muted)">${conv === null ? "" : conv.toFixed(conv < 10 ? 2 : 0) + "%"}</div></div>`;
    }).join("")}</div>`;
  }

  /* gauge 0..1 */
  function gauge(v, label) {
    const W = 220, H = 130, cx = 110, cy = 115, r = 90;
    const ang = Math.PI * (1 - Math.max(0, Math.min(1, v)));
    const x = cx + r * Math.cos(ang), y = cy - r * Math.sin(ang);
    const col = v >= 0.75 ? C.green : v >= 0.6 ? C.amber : C.red;
    return `<svg viewBox="0 0 ${W} ${H}" width="100%" style="max-width:240px" dir="ltr">
      <path d="M ${cx - r} ${cy} A ${r} ${r} 0 0 1 ${cx + r} ${cy}" fill="none" stroke="${C.soft}" stroke-width="16" stroke-linecap="round"/>
      <path d="M ${cx - r} ${cy} A ${r} ${r} 0 0 1 ${x} ${y}" fill="none" stroke="${col}" stroke-width="16" stroke-linecap="round"/>
      <text x="${cx}" y="${cy - 18}" text-anchor="middle" font-size="30" font-weight="700" fill="#e8ecff">${Math.round(v * 100)}%</text>
      <text x="${cx}" y="${cy + 2}" text-anchor="middle" font-size="11" fill="${C.muted}">${esc(label || "")}</text></svg>`;
  }

  /* colour scale for heatmaps */
  function heatColor(t, hue = "brand") {
    t = Math.max(0, Math.min(1, t));
    if (hue === "rg") { // red -> amber -> green
      const r = t < 0.5 ? 248 : Math.round(248 - (t - 0.5) * 2 * (248 - 52));
      const g = t < 0.5 ? Math.round(113 + t * 2 * (191 - 113)) : Math.round(191 + (t - 0.5) * 2 * (211 - 191));
      const b = t < 0.5 ? Math.round(113 - t * 2 * (113 - 36)) : Math.round(36 + (t - 0.5) * 2 * (153 - 36));
      return `rgba(${r},${g},${b},${0.25 + 0.55 * Math.abs(t - 0.5) * 2})`;
    }
    return `rgba(124,108,255,${0.08 + 0.85 * t})`;
  }

  function initTooltips() {
    const tip = document.createElement("div");
    tip.className = "tooltip hidden";
    document.body.appendChild(tip);
    document.addEventListener("mousemove", (e) => {
      const el = e.target.closest && e.target.closest("[data-tip]");
      if (!el || !el.dataset.tip) { tip.classList.add("hidden"); return; }
      tip.textContent = el.dataset.tip;
      tip.classList.remove("hidden");
      const x = Math.min(e.clientX + 14, window.innerWidth - tip.offsetWidth - 8);
      tip.style.left = x + "px";
      tip.style.top = (e.clientY + 14) + "px";
    });
  }

  window.Charts = { bars, forecastLine, lines, donut, legend, hbars, sparkline, waterfall, funnel, gauge, heatColor, initTooltips, short, PALETTE, C, esc };
})();
