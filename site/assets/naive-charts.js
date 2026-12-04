import {el, fmt} from "./components.js";

const NS = "http://www.w3.org/2000/svg";

function svgEl(tag, attrs = {}, text) {
  const node = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v !== null && v !== undefined) node.setAttribute(k, String(v));
  }
  if (text !== undefined) node.textContent = text;
  return node;
}

function niceFmt(val, digits = 2) {
  if (val == null || !Number.isFinite(Number(val))) return "—";
  return Number(val).toLocaleString("vi-VN", {maximumFractionDigits: digits});
}

function shortDate(str) {
  const s = String(str || "");
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return `${s.slice(8, 10)}/${s.slice(5, 7)}/${s.slice(2, 4)}`;
  return s;
}

export function multiLineChart({
  points,
  xKey = "date",
  series = [],
  height = 280,
  normalizeBase100 = false,
  unit = "",
  allowSeriesToggle = false,
}) {
  if (!points || !points.length || !series.length) {
    return el("div", {class: "state-box"}, "Chưa có dữ liệu hợp lệ cho biểu đồ.");
  }

  const state = {
    visible: new Set(series.filter(s => s.defaultVisible !== false).map(s => s.key)),
  };
  if (!state.visible.size) state.visible.add(series[0].key);

  const root = el("div", {class: "chart-wrap"});
  const tooltip = el("div", {class: "chart-tooltip mono"});
  const svgHost = el("div");
  const legendHost = el("div", {class: "chart-legend"});
  root.append(svgHost, tooltip, legendHost);

  const W = 780;
  const H = height;
  const pad = {top: 16, right: 16, bottom: 28, left: 62};
  const innerW = W - pad.left - pad.right;
  const innerH = H - pad.top - pad.bottom;

  function draw() {
    const activeSeries = series.filter(s => state.visible.has(s.key));
    if (!activeSeries.length) {
      svgHost.replaceChildren(el("div", {class: "state-box"}, "Chọn ít nhất một chuỗi để hiển thị."));
      return;
    }

    const prepared = activeSeries.map(s => {
      let base = null;
      const vals = points.map(pt => {
        const raw = pt[s.key];
        if (raw == null || !Number.isFinite(Number(raw))) return null;
        const v = Number(raw);
        if (normalizeBase100) {
          if (base === null && v !== 0) base = v;
          return base ? (100 * v) / base : null;
        }
        return v;
      });
      const color = (!s.color || s.color.toUpperCase() === "#0F172A") ? "var(--chart-ink)" : s.color;
      return {...s, color, vals};
    });

    const allNums = prepared.flatMap(s => s.vals.filter(v => v !== null));
    if (!allNums.length) {
      svgHost.replaceChildren(el("div", {class: "state-box"}, "Không có điểm dữ liệu hợp lệ."));
      return;
    }

    let yMin = Math.min(...allNums);
    let yMax = Math.max(...allNums);
    if (yMin === yMax) {
      yMin -= 1;
      yMax += 1;
    } else {
      const span = yMax - yMin;
      yMin -= span * 0.06;
      yMax += span * 0.06;
    }

    const xs = i => (points.length === 1 ? pad.left + innerW / 2 : pad.left + (i * innerW) / (points.length - 1));
    const ys = v => pad.top + ((yMax - v) * innerH) / (yMax - yMin);

    const svg = svgEl("svg", {
      viewBox: `0 0 ${W} ${H}`,
      class: "chart-svg",
      role: "img",
    });

    // Horizontal gridlines (5 ticks)
    for (let t = 0; t <= 4; t++) {
      const val = yMin + ((yMax - yMin) * t) / 4;
      const y = ys(val);
      svg.append(
        svgEl("line", {x1: pad.left, x2: W - pad.right, y1: y, y2: y, stroke: "var(--border)", "stroke-dasharray": "3 3"}),
        svgEl("text", {
          x: pad.left - 8,
          y: y + 4,
          "text-anchor": "end",
          fill: "var(--muted)",
          "font-size": "10.5",
          "font-family": "JetBrains Mono, monospace",
        }, niceFmt(val, normalizeBase100 ? 1 : 2))
      );
    }

    if (yMin < 0 && yMax > 0) {
      const zy = ys(0);
      svg.append(svgEl("line", {x1: pad.left, x2: W - pad.right, y1: zy, y2: zy, stroke: "var(--neu)", "stroke-width": "1"}));
    }

    // X labels
    const labelCount = Math.min(6, points.length);
    for (let i = 0; i < labelCount; i++) {
      const idx = labelCount === 1 ? 0 : Math.round((i * (points.length - 1)) / (labelCount - 1));
      const x = xs(idx);
      svg.append(svgEl("text", {
        x,
        y: H - 6,
        "text-anchor": i === 0 ? "start" : i === labelCount - 1 ? "end" : "middle",
        fill: "var(--muted)",
        "font-size": "10.5",
        "font-family": "JetBrains Mono, monospace",
      }, shortDate(points[idx][xKey])));
    }

    // Series paths
    for (const s of prepared) {
      let d = "";
      let started = false;
      s.vals.forEach((v, i) => {
        if (v === null) {
          started = false;
          return;
        }
        d += `${started ? "L" : "M"}${xs(i).toFixed(2)},${ys(v).toFixed(2)} `;
        started = true;
      });
      svg.append(svgEl("path", {
        d,
        fill: "none",
        stroke: s.color || "#DC1C66",
        "stroke-width": s.primary ? "2.4" : "1.8",
        "stroke-dasharray": s.dashed ? "5 3" : null,
      }));
    }

    // Interactive crosshair overlay
    const crosshair = svgEl("line", {
      x1: 0, x2: 0, y1: pad.top, y2: H - pad.bottom,
      stroke: "var(--text)", "stroke-width": "1", "stroke-dasharray": "2 2",
      visibility: "hidden",
    });
    const dots = prepared.map(s => svgEl("circle", {
      r: "3.5", fill: s.color || "#DC1C66", stroke: "var(--card)", "stroke-width": "1.5",
      visibility: "hidden",
    }));
    const overlay = svgEl("rect", {
      x: pad.left, y: pad.top, width: innerW, height: innerH,
      fill: "transparent", cursor: "crosshair",
    });

    svg.append(crosshair, ...dots, overlay);

    overlay.addEventListener("mousemove", evt => {
      const rect = svg.getBoundingClientRect();
      const relX = ((evt.clientX - rect.left) / rect.width) * W;
      const frac = Math.max(0, Math.min(1, (relX - pad.left) / innerW));
      const idx = Math.round(frac * (points.length - 1));
      const cx = xs(idx);
      crosshair.setAttribute("x1", cx);
      crosshair.setAttribute("x2", cx);
      crosshair.setAttribute("visibility", "visible");

      const lines = [`<strong>${shortDate(points[idx][xKey])}</strong>`];
      prepared.forEach((s, si) => {
        const v = s.vals[idx];
        if (v !== null) {
          dots[si].setAttribute("cx", cx);
          dots[si].setAttribute("cy", ys(v));
          dots[si].setAttribute("visibility", "visible");
          const suffix = normalizeBase100 ? " (Base=100)" : (unit ? ` ${unit}` : "");
          lines.push(`<span style="color:${s.color}">●</span> ${s.label}: <b>${niceFmt(v, 2)}</b>${suffix}`);
        } else {
          dots[si].setAttribute("visibility", "hidden");
        }
      });

      tooltip.innerHTML = lines.join("<br>");
      tooltip.style.display = "block";
      const rootRect = root.getBoundingClientRect();
      const tx = evt.clientX - rootRect.left + 12;
      const ty = Math.max(8, evt.clientY - rootRect.top - 24);
      tooltip.style.left = Math.min(tx, rootRect.width - 210) + "px";
      tooltip.style.top = ty + "px";
    });

    overlay.addEventListener("mouseleave", () => {
      crosshair.setAttribute("visibility", "hidden");
      dots.forEach(d => d.setAttribute("visibility", "hidden"));
      tooltip.style.display = "none";
    });

    svgHost.replaceChildren(svg);
  }

  function drawLegend() {
    legendHost.replaceChildren(...series.map(s => {
      const swatchColor = (!s.color || s.color.toUpperCase() === "#0F172A") ? "var(--chart-ink)" : s.color;
      const on = state.visible.has(s.key);
      if (allowSeriesToggle) {
        const btn = el("button", {
          type: "button",
          class: "legend-toggle" + (on ? "" : " off"),
          onclick: () => {
            if (state.visible.has(s.key) && state.visible.size > 1) state.visible.delete(s.key);
            else state.visible.add(s.key);
            drawLegend();
            draw();
          },
        }, el("span", {class: "legend-swatch", style: `background:${swatchColor}`}), s.label);
        return btn;
      }
      return el("span", {class: "legend-toggle"}, el("span", {class: "legend-swatch", style: `background:${swatchColor}`}), s.label);
    }));
  }

  drawLegend();
  draw();
  return root;
}

export function barChart({
  points,
  xKey = "period",
  yKey = "value",
  height = 240,
  unit = "",
  colorPositive = "#10B981",
  colorNegative = "#EF4444",
  singleColor = null,
}) {
  const valid = (points || []).filter(p => p[yKey] !== null && p[yKey] !== undefined && Number.isFinite(Number(p[yKey])));
  if (!valid.length) return el("div", {class: "state-box"}, "Chưa có dữ liệu hợp lệ.");

  const root = el("div", {class: "chart-wrap"});
  const tooltip = el("div", {class: "chart-tooltip mono"});
  const W = 760;
  const H = height;
  const pad = {top: 14, right: 14, bottom: 28, left: 60};
  const innerW = W - pad.left - pad.right;
  const innerH = H - pad.top - pad.bottom;

  const vals = valid.map(p => Number(p[yKey]));
  let yMin = Math.min(0, ...vals);
  let yMax = Math.max(0, ...vals);
  if (yMin === yMax) { yMin -= 1; yMax += 1; }
  const ys = v => pad.top + ((yMax - v) * innerH) / (yMax - yMin);
  const zeroY = ys(0);

  const barFillSingle = singleColor && singleColor.toUpperCase() === "#0F172A" ? "var(--chart-ink)" : singleColor;
  const svg = svgEl("svg", {viewBox: `0 0 ${W} ${H}`, class: "chart-svg", role: "img"});
  for (let t = 0; t <= 4; t++) {
    const v = yMin + ((yMax - yMin) * t) / 4;
    const y = ys(v);
    svg.append(
      svgEl("line", {x1: pad.left, x2: W - pad.right, y1: y, y2: y, stroke: "var(--border)", "stroke-dasharray": "3 3"}),
      svgEl("text", {x: pad.left - 7, y: y + 4, "text-anchor": "end", fill: "var(--muted)", "font-size": "10.5", "font-family": "JetBrains Mono, monospace"}, niceFmt(v, 1))
    );
  }
  svg.append(svgEl("line", {x1: pad.left, x2: W - pad.right, y1: zeroY, y2: zeroY, stroke: "var(--neu)"}));

  const slotW = innerW / valid.length;
  const barW = Math.max(2, slotW * 0.68);
  valid.forEach((p, i) => {
    const v = Number(p[yKey]);
    const x = pad.left + i * slotW + (slotW - barW) / 2;
    const yTop = v >= 0 ? ys(v) : zeroY;
    const h = Math.max(1.5, Math.abs(ys(v) - zeroY));
    const fill = barFillSingle || (v >= 0 ? colorPositive : colorNegative);
    const rect = svgEl("rect", {x, y: yTop, width: barW, height: h, fill});
    rect.addEventListener("mousemove", evt => {
      tooltip.innerHTML = `<strong>${p[xKey]}</strong><br>${niceFmt(v, 2)}${unit ? " " + unit : ""}`;
      tooltip.style.display = "block";
      const rr = root.getBoundingClientRect();
      tooltip.style.left = Math.min(evt.clientX - rr.left + 10, rr.width - 170) + "px";
      tooltip.style.top = Math.max(6, evt.clientY - rr.top - 28) + "px";
    });
    rect.addEventListener("mouseleave", () => { tooltip.style.display = "none"; });
    svg.append(rect);

    const labelStep = Math.max(1, Math.ceil(valid.length / 7));
    if (i % labelStep === 0 || i === valid.length - 1) {
      svg.append(svgEl("text", {
        x: x + barW / 2, y: H - 6, "text-anchor": "middle",
        fill: "var(--muted)", "font-size": "10", "font-family": "JetBrains Mono, monospace",
      }, String(p[xKey])));
    }
  });

  root.append(svg, tooltip);
  return root;
}

export function scatterChart({points, xLabel, yLabel, height = 250}) {
  const valid = (points || []).filter(p => Number.isFinite(p.x) && Number.isFinite(p.y));
  if (valid.length < 3) return el("div", {class: "state-box"}, "Chưa đủ quan sát chồng lấp để vẽ biểu đồ phân tán.");

  const root = el("div", {class: "chart-wrap"});
  const tooltip = el("div", {class: "chart-tooltip mono"});
  const W = 720;
  const H = height;
  const pad = {top: 16, right: 16, bottom: 34, left: 56};
  const innerW = W - pad.left - pad.right;
  const innerH = H - pad.top - pad.bottom;

  const xsArr = valid.map(p => p.x);
  const ysArr = valid.map(p => p.y);
  let xMin = Math.min(...xsArr), xMax = Math.max(...xsArr);
  let yMin = Math.min(...ysArr), yMax = Math.max(...ysArr);
  if (xMin === xMax) { xMin -= 1; xMax += 1; }
  if (yMin === yMax) { yMin -= 1; yMax += 1; }
  const xPad = (xMax - xMin) * 0.08;
  const yPad = (yMax - yMin) * 0.08;
  xMin -= xPad; xMax += xPad; yMin -= yPad; yMax += yPad;

  const xScale = v => pad.left + ((v - xMin) * innerW) / (xMax - xMin);
  const yScale = v => pad.top + ((yMax - v) * innerH) / (yMax - yMin);

  const svg = svgEl("svg", {viewBox: `0 0 ${W} ${H}`, class: "chart-svg", role: "img"});
  for (let t = 0; t <= 4; t++) {
    const yv = yMin + ((yMax - yMin) * t) / 4;
    const yy = yScale(yv);
    svg.append(
      svgEl("line", {x1: pad.left, x2: W - pad.right, y1: yy, y2: yy, stroke: "var(--border)", "stroke-dasharray": "3 3"}),
      svgEl("text", {x: pad.left - 7, y: yy + 4, "text-anchor": "end", fill: "var(--muted)", "font-size": "10", "font-family": "JetBrains Mono, monospace"}, niceFmt(yv, 1))
    );
    const xv = xMin + ((xMax - xMin) * t) / 4;
    const xx = xScale(xv);
    svg.append(
      svgEl("line", {x1: xx, x2: xx, y1: pad.top, y2: H - pad.bottom, stroke: "var(--bg-subtle)"}),
      svgEl("text", {x: xx, y: H - 16, "text-anchor": "middle", fill: "var(--muted)", "font-size": "10", "font-family": "JetBrains Mono, monospace"}, niceFmt(xv, 1))
    );
  }

  // Linear regression trendline
  const n = valid.length;
  const mx = xsArr.reduce((a, b) => a + b, 0) / n;
  const my = ysArr.reduce((a, b) => a + b, 0) / n;
  const num = valid.reduce((acc, p) => acc + (p.x - mx) * (p.y - my), 0);
  const den = valid.reduce((acc, p) => acc + (p.x - mx) ** 2, 0);
  if (den > 0) {
    const slope = num / den;
    const intercept = my - slope * mx;
    svg.append(svgEl("line", {
      x1: xScale(xMin),
      y1: yScale(slope * xMin + intercept),
      x2: xScale(xMax),
      y2: yScale(slope * xMax + intercept),
      stroke: "var(--chart-ink)",
      "stroke-width": "1.5",
      "stroke-dasharray": "5 3",
    }));
  }

  valid.forEach(p => {
    const dot = svgEl("circle", {
      cx: xScale(p.x), cy: yScale(p.y), r: 4,
      fill: "#DC1C66", "fill-opacity": "0.82", stroke: "var(--card)", "stroke-width": "1",
      cursor: "pointer",
    });
    dot.addEventListener("mousemove", evt => {
      tooltip.innerHTML = `<strong>${p.period}</strong><br>${xLabel}: ${niceFmt(p.x, 2)}<br>${yLabel}: ${niceFmt(p.y, 2)}`;
      tooltip.style.display = "block";
      const rr = root.getBoundingClientRect();
      tooltip.style.left = Math.min(evt.clientX - rr.left + 10, rr.width - 190) + "px";
      tooltip.style.top = Math.max(6, evt.clientY - rr.top - 34) + "px";
    });
    dot.addEventListener("mouseleave", () => { tooltip.style.display = "none"; });
    svg.append(dot);
  });

  svg.append(svgEl("text", {
    x: pad.left + innerW / 2, y: H - 2, "text-anchor": "middle",
    fill: "var(--muted)", "font-size": "10.5", "font-weight": "600",
  }, xLabel));

  root.append(svg, tooltip);
  return root;
}

export function correlationHeatmap(matrix) {
  if (!matrix || !matrix.length) return el("div", {class: "state-box"}, "Chưa đủ dữ liệu tương quan.");
  const tbl = el("table", {class: "corr-table"});
  const head = el("tr", {}, el("th", {}, "Biến số (Pearson r)"), ...matrix.map(m => el("th", {}, m.label.split("(")[0].trim())));
  const body = el("tbody");
  matrix.forEach(row => {
    const tr = el("tr", {}, el("td", {}, row.label));
    row.cells.forEach(cell => {
      const r = cell.r;
      let bg = "var(--bg)";
      const fg = "var(--text)";
      if (r !== null && r !== undefined) {
        const alpha = Math.min(0.42, Math.abs(r) * 0.42).toFixed(2);
        bg = r >= 0 ? `rgba(16, 185, 129, ${alpha})` : `rgba(239, 68, 68, ${alpha})`;
      }
      tr.append(el("td", {
        class: "mono",
        style: `background:${bg};color:${fg}`,
        title: `n = ${cell.n} quan sát`,
      }, r === null ? "—" : `${r >= 0 ? "+" : ""}${r.toFixed(2)}`));
    });
    body.append(tr);
  });
  tbl.append(el("thead", {}, head), body);
  return el("div", {class: "table-scroll"}, tbl);
}

export function formatNum(v, digits = 2) {
  return niceFmt(v, digits);
}
export {fmt};
