import {el, fmt} from "./components.js";
import {fold} from "./locale.js";
import {
  barChart,
  correlationHeatmap,
  formatNum,
  multiLineChart,
  scatterChart,
} from "./naive-charts.js";
import {statusBadge} from "./naive-news.js";

function deltaClass(v) {
  if (v == null || !Number.isFinite(Number(v))) return "muted";
  const n = Number(v);
  if (n > 0) return "pos";
  if (n < 0) return "neg";
  return "neu";
}

function fmtSigned(v, digits = 2, suffix = "") {
  if (v == null || !Number.isFinite(Number(v))) return "—";
  const n = Number(v);
  const sign = n > 0 ? "+" : "";
  return `${sign}${formatNum(n, digits)}${suffix}`;
}

function kpiCard({title, value, unit = "", delta = null, deltaPct = null, changeLabel = "", asOf = "", dataStatus = "HISTORICAL", note = "", primary = false}) {
  const isNa = value == null;
  const displayVal = isNa ? "Chưa có dữ liệu" : (typeof value === "string" ? value : formatNum(value, 2));
  let deltaText = "—";
  let dCls = "muted";
  if (deltaPct != null || delta != null) {
    dCls = deltaClass(deltaPct ?? delta);
    const parts = [];
    if (delta != null) parts.push(fmtSigned(delta, 2));
    if (deltaPct != null) parts.push(`(${fmtSigned(deltaPct, 2, "%")})`);
    if (changeLabel) parts.unshift(changeLabel + ":");
    deltaText = parts.join(" ");
  } else if (note && isNa) {
    deltaText = note.replace(/\s*\(vnstock.*?\)/i, "");
  }

  return el("div", {class: "kpi-card" + (primary ? " is-primary" : "") + (isNa ? " is-na" : ""), title: note || ""},
    el("div", {class: "kpi-top"},
      el("span", {class: "kpi-label"}, title),
      statusBadge(dataStatus, true)
    ),
    el("div", {class: "kpi-value" + (isNa ? " is-na" : "")},
      el("span", {class: "kpi-num"}, displayVal),
      !isNa && unit ? el("span", {class: "kpi-unit"}, unit) : null
    ),
    el("div", {class: "kpi-sub"},
      el("span", {class: `mono kpi-delta ${dCls}`}, deltaText),
      (!isNa || asOf) ? el("span", {class: "mono kpi-date"}, asOf || "—") : null
    )
  );
}

async function fetchJson(url, signal) {
  const res = await fetch(url, {signal});
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

/* =========================================================================
   TAB 1 — INTRODUCTION
   ========================================================================= */
export async function renderIntroduction({bootstrap}) {
  const t = bootstrap?.telemetry || {};
  const r27 = t.financialReport27 || {};

  const hero = el("section", {class: "hero-card"},
    el("div", {class: "hero-top"},
      el("div", {},
        el("div", {class: "hero-eyebrow"}, "VIETNAM QUANTITATIVE RESEARCH TERMINAL"),
        el("h1", {class: "hero-title"}, "NaiveLab - MARKET & MACRO TERMINAL"),
        el("p", {class: "hero-desc"},
          "Tổng hợp dữ liệu thị trường chứng khoán, chỉ báo kinh tế vĩ mô và báo cáo tài chính 27 ngân hàng Việt Nam trong một giao diện phân tích thống nhất."
        )
      )
    ),
    el("div", {class: "hero-telemetry"},
      el("div", {class: "telemetry-item"},
        el("strong", {}, fmt(t.observations || 5229)),
        el("span", {class: "telemetry-label"}, "QUAN SÁT VĨ MÔ"),
        el("small", {}, `${t.indicators || 36} chỉ tiêu chuẩn hóa`)
      ),
      el("div", {class: "telemetry-item"},
        el("strong", {}, fmt(r27.row_count || 297)),
        el("span", {class: "telemetry-label"}, "BẢN GHI BCTC"),
        el("small", {}, `27 ngân hàng (${r27.year_min || 2015}–${r27.year_max || 2025})`)
      ),
      el("div", {class: "telemetry-item"},
        el("strong", {}, fmt(t.reports || 118)),
        el("span", {class: "telemetry-label"}, "BÁO CÁO THAM CHIẾU"),
        el("small", {}, "NHNN · NSO · BCTC")
      ),
      el("div", {class: "telemetry-item"},
        el("strong", {}, t.marketIndexLatestDate || t.eodLatestDate || "2026-12-03"),
        el("span", {class: "telemetry-label"}, "CẬP NHẬT GẦN NHẤT"),
        el("small", {}, "Dữ liệu sàn & EOD")
      )
    )
  );

  const modules = [
    {
      num: "01",
      title: "EQUITY MARKET INTELLIGENCE",
      desc: "Theo dõi VN-INDEX, VN30, HNX-INDEX, UPCOM-INDEX, thanh khoản khớp lệnh/thỏa thuận và độ rộng toàn thị trường.",
      href: "#/overview",
      cta: "Mở Overview →",
    },
    {
      num: "02",
      title: "MACROECONOMIC ANALYTICS",
      desc: "Chuỗi GDP thực, lạm phát CPI, tỷ giá USD/VND, lãi suất, tăng trưởng tín dụng, cán cân thương mại và tương quan vĩ mô.",
      href: "#/macro",
      cta: "Mở Macro →",
    },
    {
      num: "03",
      title: "BANKING FINANCIAL RESEARCH",
      desc: "Phân tích 14 nhóm ngành ICB và chi tiết BCTC 11 năm (2015–2025) của 27 ngân hàng cùng các chỉ số ROE, CASA, CIR, NPL.",
      href: "#/industries",
      cta: "Mở Industries →",
    },
    {
      num: "04",
      title: "DATA TRANSPARENCY",
      desc: "118 tài liệu tham khảo về vĩ mô và vi mô.",
      href: "#/reports",
      cta: "Xem 118 Báo cáo →",
    },
  ];

  const capabilities = el("section", {},
    el("div", {class: "section-heading"},
      el("h2", {}, "Phạm vi phân tích")
    ),
    el("div", {class: "cap-grid"},
      ...modules.map(m => el("div", {class: "cap-card"},
        el("div", {class: "cap-head"},
          el("span", {class: "cap-num mono"}, m.num),
          el("h3", {class: "cap-title"}, m.title)
        ),
        el("p", {class: "cap-desc"}, m.desc),
        el("div", {class: "cap-foot"},
          el("a", {href: m.href, class: "cap-link"}, m.cta)
        )
      ))
    )
  );

  return [hero, capabilities];
}

/* =========================================================================
   TAB 2 — OVERVIEW
   ========================================================================= */
export async function renderOverview({filters, update, signal, forceRefresh}) {
  const timeframe = filters.timeframe || "1Y";
  const normalize = filters.norm !== "0";
  const moverTab = filters.moverTab || "gainers";
  const breadthTab = filters.breadthTab || "hose";
  const search = filters.q || "";

  const data = await fetchJson(
    `/api/v1/terminal/overview?timeframe=${encodeURIComponent(timeframe)}&refresh=${forceRefresh ? "true" : "false"}`,
    signal
  );

  const summaryGrid = el("section", {},
    el("div", {class: "section-heading"},
      el("h2", {}, "Tổng quan thị trường"),
      el("span", {class: "mono muted", style: "font-size:11.5px"},
        `Phiên sàn: ${data.asOf || "—"} · EOD Ngân hàng: ${data.eodAsOf || "—"}`
      )
    ),
    el("div", {class: "kpi-grid"},
      ...data.summaryCards.map(c => kpiCard({
        title: c.title,
        value: c.value,
        unit: c.unit,
        delta: c.change,
        deltaPct: c.changePct,
        changeLabel: c.changeLabel || "",
        asOf: c.asOf,
        dataStatus: c.dataStatus,
        note: c.note,
        primary: c.id === "vnindex",
      }))
    )
  );

  // Market Performance Line Chart
  const timeframes = ["1D", "1W", "1M", "3M", "6M", "1Y", "YTD", "All"];
  const tfBar = el("div", {class: "btn-group"},
    ...timeframes.map(tf => el("button", {
      type: "button",
      class: "btn-compact" + (timeframe.toUpperCase() === tf.toUpperCase() ? " active" : ""),
      onclick: () => update({timeframe: tf}),
    }, tf))
  );

  const normLabel = el("label", {style: "display:inline-flex;align-items:center;gap:6px;font-size:12px;color:var(--text);cursor:pointer"},
    (() => {
      const cb = el("input", {type: "checkbox"});
      cb.checked = normalize;
      cb.onchange = () => update({norm: cb.checked ? "1" : "0"});
      return cb;
    })(),
    "Base = 100"
  );

  const perfSeries = data.performanceChart.seriesMeta.map(s => ({
    ...s,
    primary: s.key === "vnindex",
    dashed: s.key === "banking27",
  }));

  const perfCard = el("section", {class: "card"},
    el("div", {class: "card-header"},
      el("div", {},
        el("h3", {class: "card-title"}, "Diễn biến chỉ số thị trường"),
        el("p", {class: "card-subtitle"}, "VN-INDEX, VN30, HNX-INDEX, UPCOM-INDEX & Banking-27")
      ),
      el("div", {style: "display:flex;align-items:center;gap:12px;flex-wrap:wrap"}, normLabel, tfBar)
    ),
    multiLineChart({
      points: data.performanceChart.points,
      xKey: "date",
      series: perfSeries,
      normalizeBase100: normalize,
      allowSeriesToggle: true,
      height: 300,
    })
  );

  // Breadth (with Exchange switcher) + Real Trading Activity
  const mb = data.marketBreadth || {banking27: data.breadth};
  const breadthTabs = [
    ["hose", "HOSE"],
    ["hnx", "HNX"],
    ["upcom", "UPCoM"],
    ["banking27", "27 Ngân hàng"],
  ];
  const activeBreadth = mb[breadthTab] || data.breadth;
  const advW = activeBreadth.total ? (100 * activeBreadth.advancing) / activeBreadth.total : 0;
  const uncW = activeBreadth.total ? (100 * activeBreadth.unchanged) / activeBreadth.total : 0;
  const decW = activeBreadth.total ? (100 * activeBreadth.declining) / activeBreadth.total : 0;

  const ta = data.tradingActivity || {};
  const taSeries = ta.series || [];

  const breadthAndFlow = el("section", {class: "grid-2"},
    el("div", {class: "card"},
      el("div", {class: "card-header"},
        el("div", {},
          el("h3", {class: "card-title"}, `Độ rộng thị trường · ${activeBreadth.label || "HOSE"}`),
          el("p", {class: "card-subtitle"}, `Phiên ${activeBreadth.asOf || "—"}`)
        ),
        el("div", {class: "btn-group"},
          ...breadthTabs.map(([id, lbl]) => el("button", {
            type: "button",
            class: "btn-compact" + (breadthTab === id ? " active" : ""),
            onclick: () => update({breadthTab: id}),
          }, lbl))
        )
      ),
      el("div", {class: "breadth-bar", title: `Tăng ${activeBreadth.advancing} · Đứng giá ${activeBreadth.unchanged} · Giảm ${activeBreadth.declining}`},
        el("div", {class: "breadth-adv", style: `width:${advW}%`}),
        el("div", {class: "breadth-unc", style: `width:${uncW}%`}),
        el("div", {class: "breadth-dec", style: `width:${decW}%`})
      ),
      el("div", {class: "kpi-grid kpi-grid-2", style: "margin-top:12px;margin-bottom:0"},
        el("div", {class: "kpi-card", style: "padding:10px 12px"},
          el("span", {class: "kpi-label"}, "Tăng / Tham chiếu / Giảm"),
          el("div", {class: "kpi-value", style: "font-size:16px"},
            el("span", {class: "pos"}, `${activeBreadth.advancing}`), " / ",
            el("span", {class: "neu"}, `${activeBreadth.unchanged}`), " / ",
            el("span", {class: "neg"}, `${activeBreadth.declining}`)
          ),
          activeBreadth.ceilingStocks != null
            ? el("span", {class: "mono muted", style: "font-size:11px"}, `Trần: ${activeBreadth.ceilingStocks} · Sàn: ${activeBreadth.floorStocks ?? 0}`)
            : null
        ),
        el("div", {class: "kpi-card", style: "padding:10px 12px"},
          el("span", {class: "kpi-label"}, "Tỷ lệ A/D & Tâm lý"),
          el("div", {class: "kpi-value", style: "font-size:16px"},
            `${activeBreadth.advanceDeclineRatio ?? "—"}x `,
            el("span", {style: "font-size:12px;font-weight:600;color:var(--muted)"}, `(${activeBreadth.sentiment})`)
          ),
          el("span", {class: "mono muted", style: "font-size:11px"}, `Tổng ${activeBreadth.total} mã`)
        )
      )
    ),
    el("div", {class: "card"},
      el("div", {class: "card-header"},
        el("div", {},
          el("h3", {class: "card-title"}, "Thanh khoản HOSE (30 phiên · Tỷ VND)"),
          el("p", {class: "card-subtitle"},
            ta.hoseValueBillionVnd != null
              ? `HOSE: ${formatNum(ta.hoseValueBillionVnd, 1)} tỷ · HNX: ${formatNum(ta.hnxValueBillionVnd, 1)} tỷ · UPCoM: ${formatNum(ta.upcomValueBillionVnd, 1)} tỷ`
              : "Chưa tải được chuỗi GTGD sàn"
          )
        ),
        statusBadge(ta.dataStatus || "UNAVAILABLE", true)
      ),
      taSeries.length
        ? barChart({
            points: taSeries,
            xKey: "date",
            yKey: "valueBillionVnd",
            unit: "tỷ VND",
            singleColor: "#DC1C66",
            height: 175,
          })
        : el("div", {class: "state-box"}, "Chưa có dữ liệu thanh khoản HOSE."),
      ta.hoseNmBillionVnd != null
        ? el("div", {class: "kpi-sub", style: "margin-top:8px"},
            el("span", {class: "muted"}, `Khớp lệnh: ${formatNum(ta.hoseNmBillionVnd, 1)} tỷ · Thỏa thuận: ${formatNum(ta.hosePtBillionVnd, 1)} tỷ`),
            el("span", {class: "mono muted"}, `${formatNum(ta.hoseVolumeMillionShares, 1)} tr CP`)
          )
        : null
    )
  );

  // Top Market Movers
  const moverTabs = [
    ["gainers", "Top Gainers"],
    ["losers", "Top Losers"],
    ["all", "27 Ngân hàng"],
  ];
  const rawList = moverTab === "losers" ? data.movers.topLosers
    : moverTab === "all" ? data.movers.largestCap.concat(data.movers.allBanks.filter(b => !data.movers.largestCap.some(x => x.symbol === b.symbol)))
    : data.movers.topGainers;

  const qFold = fold(search);
  let rows = rawList.filter(r => !qFold || fold(r.symbol).includes(qFold) || fold(r.name).includes(qFold));

  const sortCol = filters.sort || (moverTab === "losers" ? "changePct" : moverTab === "all" ? "marketCapTrillionVnd" : "changePct");
  const sortDir = filters.dir || (moverTab === "losers" ? "asc" : "desc");
  rows = [...rows].sort((a, b) => {
    const va = a[sortCol], vb = b[sortCol];
    if (va == null && vb == null) return a.symbol.localeCompare(b.symbol);
    if (va == null) return 1;
    if (vb == null) return -1;
    const cmp = typeof va === "string" ? va.localeCompare(vb) : Number(va) - Number(vb);
    return sortDir === "asc" ? cmp : -cmp;
  });

  function thSort(label, col, numericCol = false) {
    const active = sortCol === col;
    const arrow = active ? (sortDir === "asc" ? " ▲" : " ▼") : "";
    return el("th", {
      class: "sortable" + (numericCol ? " th-num" : ""),
      onclick: () => update({
        sort: col,
        dir: active && sortDir === "desc" ? "asc" : "desc",
      }),
    }, label + arrow);
  }

  const searchBox = el("input", {
    type: "search",
    placeholder: "Tìm mã (VCB, TCB, MBB...)",
    value: search,
    oninput: e => update({q: e.target.value}),
    style: "min-width:200px",
  });

  const moversCard = el("section", {class: "card"},
    el("div", {class: "card-header"},
      el("div", {},
        el("h3", {class: "card-title"}, "Biến động cổ phiếu Ngân hàng"),
        el("p", {class: "card-subtitle"}, "Chọn mã để xem BCTC 2015–2025 ở tab Industries")
      )
    ),
    el("div", {class: "toolbar"},
      el("div", {class: "btn-group"},
        ...moverTabs.map(([id, lbl]) => el("button", {
          type: "button",
          class: "btn-compact" + (moverTab === id ? " active" : ""),
          onclick: () => update({moverTab: id, sort: "", dir: ""}),
        }, lbl))
      ),
      el("div", {class: "toolbar-spacer"}),
      searchBox
    ),
    el("div", {class: "table-scroll"},
      el("table", {},
        el("thead", {},
          el("tr", {},
            thSort("Mã", "symbol"),
            thSort("Ngân hàng", "name"),
            thSort("Sàn", "exchange"),
            thSort("Giá (VND)", "lastPrice", true),
            thSort("Thay đổi", "change", true),
            thSort("% Ngày", "changePct", true),
            thSort("Vốn hóa (Nghìn tỷ)", "marketCapTrillionVnd", true),
            thSort("P/B", "pb", true),
            thSort("P/E", "pe", true),
            thSort("ROE %", "roePct", true)
          )
        ),
        el("tbody", {},
          ...rows.map(r => el("tr", {
            class: "clickable-row",
            onclick: () => { location.hash = `#/industries?symbol=${encodeURIComponent(r.symbol)}`; },
          },
            el("td", {}, el("strong", {style: "color:var(--accent)"}, r.symbol)),
            el("td", {}, r.name),
            el("td", {class: "muted"}, r.exchange),
            el("td", {class: "td-num"}, r.lastPrice != null ? formatNum(r.lastPrice, 0) : "—"),
            el("td", {class: `td-num ${deltaClass(r.change)}`}, fmtSigned(r.change, 0)),
            el("td", {class: `td-num ${deltaClass(r.changePct)}`}, fmtSigned(r.changePct, 2, "%")),
            el("td", {class: "td-num"}, r.marketCapTrillionVnd != null ? formatNum(r.marketCapTrillionVnd, 2) : "—"),
            el("td", {class: "td-num"}, r.pb != null ? formatNum(r.pb, 2) + "x" : "—"),
            el("td", {class: "td-num"}, r.pe != null ? formatNum(r.pe, 2) + "x" : "—"),
            el("td", {class: "td-num"}, r.roePct != null ? formatNum(r.roePct, 2) + "%" : "—")
          ))
        )
      )
    )
  );

  // Market Insights
  const insightsCard = el("section", {class: "card"},
    el("div", {class: "card-header"},
      el("div", {},
        el("h3", {class: "card-title"}, "Tổng hợp số liệu chính")
      )
    ),
    el("div", {class: "insight-list"},
      ...data.insights.map(ins => el("div", {class: "insight-item"},
        el("h4", {}, el("span", {}, ins.title)),
        el("p", {}, ins.body)
      ))
    )
  );

  return [summaryGrid, perfCard, breadthAndFlow, moversCard, insightsCard];
}

/* =========================================================================
   TAB 3 — MACRO
   ========================================================================= */
export async function renderMacro({filters, update, signal}) {
  const scatterKey = filters.scatter || "b27VsCpi";
  const data = await fetchJson("/api/v1/terminal/macro", signal);

  const kpiGrid = el("section", {},
    el("div", {class: "section-heading"},
      el("h2", {}, "Chỉ số Kinh tế Vĩ mô Việt Nam")
    ),
    el("div", {class: "kpi-grid kpi-grid-4"},
      ...data.kpis.map(k => kpiCard({
        title: k.title,
        value: k.value,
        unit: k.unit,
        delta: k.delta,
        deltaPct: k.deltaPct,
        asOf: k.asOf,
        dataStatus: k.dataStatus,
        note: k.source,
      }))
    )
  );

  const growthSection = el("section", {class: "grid-2"},
    el("div", {class: "card"},
      el("div", {class: "card-header"},
        el("div", {},
          el("h3", {class: "card-title"}, "Tăng trưởng GDP thực theo Quý (YoY %, SA)"),
          el("p", {class: "card-subtitle"}, "40 quý đến 2026-Q2")
        )
      ),
      multiLineChart({
        points: data.charts.gdpQuarterly,
        xKey: "period",
        series: [{key: "value", label: "GDP Thực Quý YoY (%)", color: "#DC1C66", primary: true}],
        unit: "%",
        height: 230,
      })
    ),
    el("div", {class: "card"},
      el("div", {class: "card-header"},
        el("div", {},
          el("h3", {class: "card-title"}, "Tăng trưởng GDP thực theo Năm (%)"),
          el("p", {class: "card-subtitle"}, "20 năm đến 2025")
        )
      ),
      barChart({
        points: data.charts.gdpAnnual,
        xKey: "period",
        yKey: "value",
        unit: "%",
        singleColor: "#0F172A",
        height: 230,
      })
    )
  );

  const inflationMonetary = el("section", {class: "grid-2"},
    el("div", {class: "card"},
      el("div", {class: "card-header"},
        el("div", {},
          el("h3", {class: "card-title"}, "Lạm phát CPI theo Tháng (YoY & MoM %)"),
          el("p", {class: "card-subtitle"}, "Đến 2026-07")
        )
      ),
      multiLineChart({
        points: data.charts.cpiMonthly,
        xKey: "period",
        series: [
          {key: "yoy", label: "CPI YoY (%)", color: "#DC1C66", primary: true},
          {key: "mom", label: "CPI MoM (%)", color: "#64748B", dashed: true},
        ],
        allowSeriesToggle: true,
        unit: "%",
        height: 230,
      })
    ),
    el("div", {class: "card"},
      el("div", {class: "card-header"},
        el("div", {},
          el("h3", {class: "card-title"}, "Lãi suất Cho vay & Tiền gửi (%)"),
          el("p", {class: "card-subtitle"}, "Bình quân năm (IFS / WDI)")
        )
      ),
      multiLineChart({
        points: data.charts.ratesAnnual,
        xKey: "period",
        series: [
          {key: "lending", label: "Lãi suất cho vay (%)", color: "#DC1C66", primary: true},
          {key: "deposit", label: "Lãi suất tiền gửi (%)", color: "#10B981"},
        ],
        allowSeriesToggle: true,
        unit: "%",
        height: 230,
      })
    )
  );

  const externalSection = el("section", {class: "grid-2"},
    el("div", {class: "card"},
      el("div", {class: "card-header"},
        el("div", {},
          el("h3", {class: "card-title"}, "Tỷ giá USD/VND hàng ngày"),
          el("p", {class: "card-subtitle"}, "260 phiên đến 2026-12-02")
        )
      ),
      multiLineChart({
        points: data.charts.usdDaily,
        xKey: "period",
        series: [{key: "value", label: "USD/VND", color: "#0F172A", primary: true}],
        unit: "VND",
        height: 230,
      })
    ),
    el("div", {class: "card"},
      el("div", {class: "card-header"},
        el("div", {},
          el("h3", {class: "card-title"}, "Cán cân Thương mại hàng tháng"),
          el("p", {class: "card-subtitle"}, "Xuất FOB − Nhập CIF · 60 tháng đến 2026-07 (triệu USD)")
        )
      ),
      barChart({
        points: data.charts.tradeMonthly,
        xKey: "period",
        yKey: "balance",
        unit: "triệu USD",
        height: 230,
      })
    )
  );

  // Macro-Market Quantitative Relationships
  const scatters = data.relationships.scatters;
  const scatterOptions = [
    ["b27VsCpi", "Banking-27 Return (%M) vs CPI YoY (%)", "CPI YoY (%)", "Banking-27 (%M)"],
    ["b27VsUsd", "Banking-27 Return (%M) vs USD/VND (%M)", "Biến động USD/VND (%M)", "Banking-27 (%M)"],
    ["b27VsGdp", `Banking-27 Return (%Q) vs GDP Thực YoY (%) (r=${scatters.b27VsGdpStats?.r ?? "—"}, n=${scatters.b27VsGdpStats?.n ?? 0})`, "GDP Thực Quý YoY (%)", "Banking-27 (%Q)"],
  ];
  const activeScat = scatterOptions.find(o => o[0] === scatterKey) || scatterOptions[0];

  const relationshipSection = el("section", {class: "card"},
    el("div", {class: "card-header"},
      el("div", {},
        el("h3", {class: "card-title"}, "Tương quan Vĩ mô – Thị trường"),
        el("p", {class: "card-subtitle"}, "Chỉ số Banking-27 (2015–2026) và chuỗi vĩ mô")
      )
    ),
    el("h4", {style: "margin:0 0 8px;font-size:12.5px"}, "Ma trận tương quan Pearson (r)"),
    correlationHeatmap(data.relationships.correlationMatrix),
    el("div", {class: "grid-2", style: "margin-top:14px;margin-bottom:0"},
      el("div", {},
        el("h4", {style: "margin:0 0 8px;font-size:12.5px"}, "Tương quan trượt 12 tháng"),
        multiLineChart({
          points: data.relationships.rolling12M.b27VsCpi.map((pt, i) => ({
            period: pt.period,
            cpiCorr: pt.value,
            usdCorr: data.relationships.rolling12M.b27VsUsd[i]?.value ?? null,
          })),
          xKey: "period",
          series: [
            {key: "cpiCorr", label: "Corr(B27, CPI YoY)", color: "#DC1C66", primary: true},
            {key: "usdCorr", label: "Corr(B27, USD/VND %)", color: "#0F172A"},
          ],
          allowSeriesToggle: true,
          height: 245,
        })
      ),
      el("div", {},
        el("div", {style: "display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;flex-wrap:wrap"},
          el("h4", {style: "margin:0;font-size:12.5px"}, "Phân tán & Hồi quy tuyến tính"),
          el("div", {class: "btn-group"},
            ...scatterOptions.map(([id, , xLbl]) => el("button", {
              type: "button",
              class: "btn-compact" + (activeScat[0] === id ? " active" : ""),
              onclick: () => update({scatter: id}),
            }, xLbl.split("(")[0].trim()))
          )
        ),
        scatterChart({
          points: scatters[activeScat[0]],
          xLabel: activeScat[2],
          yLabel: activeScat[3],
          height: 245,
        })
      )
    )
  );

  const creditSection = el("section", {class: "card"},
    el("div", {class: "card-header"},
      el("div", {},
        el("h3", {class: "card-title"}, "Tăng trưởng tín dụng toàn hệ thống (%)"),
        el("p", {class: "card-subtitle"}, "Niên giám Thống kê 2020–2025")
      )
    ),
    barChart({
      points: data.charts.creditAndNpl,
      xKey: "period",
      yKey: "creditGrowth",
      unit: "%",
      singleColor: "#DC1C66",
      height: 220,
    })
  );

  return [kpiGrid, growthSection, inflationMonetary, externalSection, relationshipSection, creditSection];
}

/* =========================================================================
   TAB 4 — INDUSTRIES & 27-BANK BCTC EXPLORER (financial_report_27.csv)
   ========================================================================= */
export async function renderIndustries({filters, update, signal}) {
  const selectedYear = filters.year ? Number(filters.year) : undefined;
  const sectorFilter = filters.sectorFilter || "all";
  const selectedTier = filters.tier || "ALL";
  const search = filters.q || "";
  const selectedSymbol = (filters.symbol || "VCB").toUpperCase();
  const unitMode = filters.unit || "trillion"; // trillion | million
  const sectorChartMode = filters.sectorChart || "scale";

  const url = "/api/v1/terminal/industries" + (selectedYear ? `?fiscal_year=${selectedYear}` : "");
  const [ind, bankDetail] = await Promise.all([
    fetchJson(url, signal),
    fetchJson(`/api/v1/terminal/bank/${encodeURIComponent(selectedSymbol)}?years=${encodeURIComponent(filters.pxYears || "5")}`, signal).catch(() => null),
  ]);

  const r27 = ind.report27Summary || {};

  // Section 1: 14-Sector Modular Registry
  const visibleSectors = sectorFilter === "active"
    ? ind.sectors.filter(s => s.status === "HISTORICAL")
    : ind.sectors;

  const sectorRegistryCard = el("section", {class: "card"},
    el("div", {class: "card-header"},
      el("div", {},
        el("h3", {class: "card-title"}, "Phân tích Ngành (14 nhóm ICB)"),
        el("p", {class: "card-subtitle"}, "Ngân hàng (27 mã) đã có dữ liệu lịch sử 2015–2025")
      ),
      el("div", {class: "btn-group"},
        el("button", {type: "button", class: "btn-compact" + (sectorFilter === "all" ? " active" : ""), onclick: () => update({sectorFilter: "all"})}, "Tất cả 14 ngành"),
        el("button", {type: "button", class: "btn-compact" + (sectorFilter === "active" ? " active" : ""), onclick: () => update({sectorFilter: "active"})}, "Có dữ liệu (1)")
      )
    ),
    el("div", {class: "sector-grid"},
      ...visibleSectors.map(sec => {
        const isBank = sec.id === "banking";
        return el("div", {
          class: "sector-tile" + (isBank ? " active-sector" : " is-unavailable"),
          title: sec.notes,
        },
          el("div", {style: "display:flex;align-items:center;justify-content:space-between;gap:6px"},
            el("strong", {style: "font-size:12.5px"}, sec.nameVi),
            statusBadge(sec.status, true)
          ),
          isBank
            ? el("div", {class: "mono", style: "font-size:11.5px;color:var(--text)"},
                `27 mã · 1Y: `,
                el("span", {class: deltaClass(sec.return1Y)}, fmtSigned(sec.return1Y, 2, "%")),
                ` · P/B ${sec.pbMedian ?? "—"}x · P/E ${sec.peMedian ?? "—"}x`
              )
            : el("div", {style: "font-size:11px;color:var(--muted)"}, `ICB ${sec.icbCode} · Chưa có dữ liệu`),
          isBank
            ? el("div", {class: "mono", style: "font-size:11px;color:var(--muted)"}, `Vốn hóa: ${formatNum(sec.marketCapTrillionVnd, 1)} nghìn tỷ`)
            : null
        );
      })
    )
  );

  // Section 2: Banking Sector Historical Aggregates from financial_report_27.csv (2015-2025)
  const shPoints = ind.sectorHistory;
  const chartConfigs = {
    scale: {
      title: "Quy mô bảng cân đối 27 Ngân hàng (Nghìn tỷ VND)",
      series: [
        {key: "assetsTrillionVnd", label: "Tổng tài sản", color: "#0F172A", primary: true},
        {key: "loansTrillionVnd", label: "Cho vay KH gộp", color: "#DC1C66"},
        {key: "depositsTrillionVnd", label: "Tiền gửi KH", color: "#10B981"},
      ],
      unit: "nghìn tỷ",
    },
    profit: {
      title: "Lợi nhuận sau thuế & Tổng nợ xấu (Nghìn tỷ VND)",
      series: [
        {key: "patTrillionVnd", label: "Lợi nhuận sau thuế", color: "#10B981", primary: true},
        {key: "nplTrillionVnd", label: "Tổng nợ xấu (nhóm 3–5)", color: "#EF4444"},
      ],
      unit: "nghìn tỷ",
    },
    ratios: {
      title: "Hiệu suất & Chất lượng tài sản (%)",
      series: [
        {key: "roePct", label: "ROE (%)", color: "#DC1C66", primary: true},
        {key: "casaPct", label: "CASA (%)", color: "#10B981"},
        {key: "cirPct", label: "CIR (%)", color: "#0F172A"},
        {key: "nplPct", label: "Tỷ lệ Nợ xấu (%)", color: "#EF4444"},
      ],
      unit: "%",
    },
  };
  const activeSectorChart = chartConfigs[sectorChartMode] || chartConfigs.scale;

  const sectorTrendsCard = el("section", {class: "card"},
    el("div", {class: "card-header"},
      el("div", {},
        el("h3", {class: "card-title"}, activeSectorChart.title),
        el("p", {class: "card-subtitle"}, `Tổng hợp BCTC 27 ngân hàng (${r27.year_min || 2015}–${r27.year_max || 2025})`)
      ),
      el("div", {class: "btn-group"},
        el("button", {type: "button", class: "btn-compact" + (sectorChartMode === "scale" ? " active" : ""), onclick: () => update({sectorChart: "scale"})}, "Quy mô"),
        el("button", {type: "button", class: "btn-compact" + (sectorChartMode === "profit" ? " active" : ""), onclick: () => update({sectorChart: "profit"})}, "LNST & Nợ xấu"),
        el("button", {type: "button", class: "btn-compact" + (sectorChartMode === "ratios" ? " active" : ""), onclick: () => update({sectorChart: "ratios"})}, "ROE / CASA / CIR / NPL")
      )
    ),
    multiLineChart({
      points: shPoints,
      xKey: "fiscalYear",
      series: activeSectorChart.series,
      allowSeriesToggle: true,
      unit: activeSectorChart.unit,
      height: 260,
    })
  );

  // Section 3: 27-Bank Ranking & Cross-Sectional Comparison Table
  const qFold = fold(search);
  let bankRows = ind.bankingConstituents.filter(b =>
    (selectedTier === "ALL" || b.tier === selectedTier) &&
    (!qFold || fold(b.symbol).includes(qFold) || fold(b.name).includes(qFold) || fold(b.fullName).includes(qFold))
  );

  const sortCol = filters.sort || "assetsTrillionVnd";
  const sortDir = filters.dir || "desc";
  bankRows = [...bankRows].sort((a, b) => {
    const va = a[sortCol], vb = b[sortCol];
    if (va == null && vb == null) return a.symbol.localeCompare(b.symbol);
    if (va == null) return 1;
    if (vb == null) return -1;
    const cmp = typeof va === "string" ? va.localeCompare(vb) : Number(va) - Number(vb);
    return sortDir === "asc" ? cmp : -cmp;
  });

  function thBank(label, col, numCol = false) {
    const active = sortCol === col;
    const arrow = active ? (sortDir === "asc" ? " ▲" : " ▼") : "";
    return el("th", {
      class: "sortable" + (numCol ? " th-num" : ""),
      onclick: () => update({sort: col, dir: active && sortDir === "desc" ? "asc" : "desc"}),
    }, label + arrow);
  }

  const yearSelect = el("select", {
    onchange: e => update({year: e.target.value}),
    "aria-label": "Năm BCTC",
  }, ...(ind.availableYears || []).slice().reverse().map(y =>
    el("option", {value: String(y), selected: y === ind.fiscalYear ? "selected" : null}, `Năm BCTC ${y}`)
  ));

  const tierSelect = el("select", {
    onchange: e => update({tier: e.target.value}),
    "aria-label": "Phân nhóm ngân hàng",
  }, ...[["ALL", "Tất cả nhóm (27)"], ["SOE Big-4", "Quốc doanh Big-4"], ["Large Private", "TMCP Lớn"], ["Mid Private", "TMCP Trung bình"], ["Small Private", "TMCP Nhỏ"]].map(([v, lbl]) =>
    el("option", {value: v, selected: v === selectedTier ? "selected" : null}, lbl)
  ));

  const comparisonCard = el("section", {class: "card"},
    el("div", {class: "card-header"},
      el("div", {},
        el("h3", {class: "card-title"}, `So sánh 27 Ngân hàng · Năm ${ind.fiscalYear}`),
        el("p", {class: "card-subtitle"}, "Chọn ngân hàng để xem chi tiết BCTC bên dưới")
      )
    ),
    el("div", {class: "toolbar"},
      yearSelect,
      tierSelect,
      el("input", {
        type: "search",
        placeholder: "Lọc theo mã hoặc tên ngân hàng...",
        value: search,
        oninput: e => update({q: e.target.value}),
        style: "min-width:210px",
      })
    ),
    el("div", {class: "table-scroll"},
      el("table", {},
        el("thead", {},
          el("tr", {},
            thBank("Mã", "symbol"),
            thBank("Ngân hàng", "name"),
            thBank("Nhóm", "tier"),
            thBank("Tài sản (Nghìn tỷ)", "assetsTrillionVnd", true),
            thBank("Cho vay (Nghìn tỷ)", "loansTrillionVnd", true),
            thBank("LNST (Nghìn tỷ)", "patTrillionVnd", true),
            thBank("ROE %", "roePct", true),
            thBank("ROA %", "roaPct", true),
            thBank("NPL %", "nplPct", true),
            thBank("Bao phủ Nợ xấu %", "nplCoveragePct", true),
            thBank("CASA %", "casaPct", true),
            thBank("CIR %", "cirPct", true),
            thBank("P/B", "pb", true),
            thBank("P/E", "pe", true)
          )
        ),
        el("tbody", {},
          ...bankRows.map(b => el("tr", {
            class: "clickable-row" + (b.symbol === selectedSymbol ? " selected-row" : ""),
            onclick: () => update({symbol: b.symbol}),
          },
            el("td", {}, el("strong", {style: "color:var(--accent)"}, b.symbol)),
            el("td", {}, b.name),
            el("td", {class: "muted"}, b.tier),
            el("td", {class: "td-num"}, formatNum(b.assetsTrillionVnd, 1)),
            el("td", {class: "td-num"}, formatNum(b.loansTrillionVnd, 1)),
            el("td", {class: "td-num"}, formatNum(b.patTrillionVnd, 2)),
            el("td", {class: "td-num"}, b.roePct != null ? formatNum(b.roePct, 2) + "%" : "—"),
            el("td", {class: "td-num"}, b.roaPct != null ? formatNum(b.roaPct, 2) + "%" : "—"),
            el("td", {class: "td-num"}, b.nplPct != null ? formatNum(b.nplPct, 2) + "%" : "—"),
            el("td", {class: "td-num"}, b.nplCoveragePct != null ? formatNum(b.nplCoveragePct, 1) + "%" : "—"),
            el("td", {class: "td-num"}, b.casaPct != null ? formatNum(b.casaPct, 2) + "%" : "—"),
            el("td", {class: "td-num"}, b.cirPct != null ? formatNum(b.cirPct, 2) + "%" : "—"),
            el("td", {class: "td-num"}, b.pb != null ? formatNum(b.pb, 2) + "x" : "—"),
            el("td", {class: "td-num"}, b.pe != null ? formatNum(b.pe, 2) + "x" : "—")
          ))
        )
      )
    )
  );

  // Section 4: Selected Bank Deep-Dive & 11-Year BCTC Statement from financial_report_27.csv
  let deepDiveCard = el("div", {class: "state-box"}, "Không tìm thấy hồ sơ chi tiết cho mã này.");
  if (bankDetail) {
    const lm = bankDetail.latestMarket || {};
    const divisor = unitMode === "million" ? 1.0 : 1e6;
    const unitLabel = unitMode === "million" ? "triệu VND" : "nghìn tỷ VND";
    const digits = unitMode === "million" ? 0 : 2;
    const stmtsAsc = [...bankDetail.statements].sort((a, b) => a.fiscal_year - b.fiscal_year);
    const ratsAsc = [...bankDetail.ratios].sort((a, b) => a.fiscal_year - b.fiscal_year);
    const metricsOrder = bankDetail.availableMetrics || [
      "assets", "deposits", "loans", "equity", "nii", "opex", "pat",
      "toi", "ppop", "pbt", "fees", "provision", "casa", "npl",
    ];
    const labelsVi = bankDetail.fieldLabelsVi || {};

    const bankPicker = el("select", {
      onchange: e => update({symbol: e.target.value}),
      "aria-label": "Chọn ngân hàng phân tích sâu",
    }, ...ind.bankingConstituents.map(b =>
      el("option", {value: b.symbol, selected: b.symbol === selectedSymbol ? "selected" : null}, `${b.symbol} · ${b.name}`)
    ));

    const unitSwitch = el("div", {class: "btn-group"},
      el("button", {type: "button", class: "btn-compact" + (unitMode === "trillion" ? " active" : ""), onclick: () => update({unit: "trillion"})}, "Nghìn tỷ VND"),
      el("button", {type: "button", class: "btn-compact" + (unitMode === "million" ? " active" : ""), onclick: () => update({unit: "million"})}, "Triệu VND")
    );

    const pxYearsBar = el("div", {class: "btn-group"},
      ...[["1", "1Y"], ["3", "3Y"], ["5", "5Y"], ["0", "All"]].map(([yv, lbl]) => el("button", {
        type: "button",
        class: "btn-compact" + ((filters.pxYears || "5") === yv ? " active" : ""),
        onclick: () => update({pxYears: yv}),
      }, lbl))
    );

    const reportFiles = bankDetail.reportFiles || [];
    let reportDownloadBox = null;
    if (reportFiles.length) {
      const initialReport = reportFiles.find(rf => rf.year === ind.fiscalYear) || reportFiles[0];
      const previewLink = el("a", {
        class: "btn-compact report-dl-btn",
        href: initialReport.previewUrl,
        target: "_blank",
        rel: "noopener noreferrer",
      }, "Xem PDF");
      const downloadLink = el("a", {
        class: "btn-compact report-dl-btn report-dl-primary",
        href: initialReport.downloadUrl,
        download: `${bankDetail.symbol}_BCTC_${initialReport.year || initialReport.filename}.pdf`,
      }, "↓ Tải PDF");
      const yearPicker = el("select", {
        "aria-label": `Chọn năm BCTC gốc ${bankDetail.symbol}`,
        onchange: e => {
          const picked = reportFiles.find(rf => rf.filename === e.target.value) || reportFiles[0];
          previewLink.href = picked.previewUrl;
          downloadLink.href = picked.downloadUrl;
          downloadLink.download = `${bankDetail.symbol}_BCTC_${picked.year || picked.filename}.pdf`;
        },
      }, ...reportFiles.map(rf =>
        el("option", {
          value: rf.filename,
          selected: rf.filename === initialReport.filename ? "selected" : null,
        }, `${rf.label} (${rf.sizeMb} MB)`)
      ));

      const driveFolderBtn = bankDetail.reportDriveFolderUrl
        ? el("a", {
            class: "btn-compact report-dl-btn",
            href: bankDetail.reportDriveFolderUrl,
            target: "_blank",
            rel: "noopener noreferrer",
            title: `Mở thư mục Google Drive BCTC ${bankDetail.symbol}`,
          }, "Thư mục Drive ↗")
        : null;
      const isDriveSource = reportFiles.every(rf => rf.source === "google_drive");
      const sourceNote = isDriveSource
        ? `${reportFiles.length} tệp BCTC gốc · Kho Google Drive (PDF)`
        : `${reportFiles.length} tệp BCTC gốc tại kho dữ liệu ngân hàng`;

      reportDownloadBox = el("div", {class: "report-download-box"},
        el("div", {class: "report-download-head"},
          el("div", {},
            el("h4", {style: "margin:0;font-size:12.5px"}, `Tải Báo cáo tài chính gốc · ${bankDetail.symbol} (PDF)`),
            el("p", {class: "card-subtitle", style: "margin-top:2px"}, sourceNote)
          ),
          el("div", {class: "report-download-controls"}, yearPicker, previewLink, downloadLink, driveFolderBtn)
        ),
        el("div", {class: "report-dl-chips"},
          ...reportFiles.map(rf => el("a", {
            class: "btn-compact report-dl-chip",
            href: rf.downloadUrl,
            download: `${bankDetail.symbol}_BCTC_${rf.year || rf.filename}.pdf`,
            rel: "noopener noreferrer",
            title: `Tải ${rf.label} (${rf.sizeMb ?? "—"} MB)`,
          },
            el("span", {}, `↓ ${rf.year || rf.filename}`),
            rf.sizeMb != null ? el("span", {class: "report-dl-size mono"}, `${rf.sizeMb} MB`) : null
          ))
        )
      );
    } else if (lm.reportUrl) {
      reportDownloadBox = el("div", {class: "report-download-box"},
        el("div", {class: "report-download-head", style: "margin-bottom:0"},
          el("div", {},
            el("h4", {style: "margin:0;font-size:12.5px"}, `Báo cáo tài chính gốc · ${bankDetail.symbol} (PDF)`),
            el("p", {class: "card-subtitle", style: "margin-top:2px"}, "Bản tĩnh GitHub Pages không đóng gói kho ~2.5 GB PDF (2015–2025); bấm để mở trực tiếp BCTC kiểm toán 2025 công bố trên sàn (chạy localhost để tải đủ 2015–2025).")
          ),
          el("div", {class: "report-download-controls"},
            el("a", {
              class: "btn-compact report-dl-btn report-dl-primary",
              href: lm.reportUrl,
              target: "_blank",
              rel: "noopener noreferrer",
            }, "Mở BCTC 2025 (PDF) ↗")
          )
        )
      );
    } else {
      reportDownloadBox = el("div", {class: "report-download-box is-empty"},
        el("span", {class: "muted", style: "font-size:12px"}, `Kho BCTC gốc 2015–2025 của ${bankDetail.symbol} (~2.5 GB PDF) khả dụng khi chạy server cục bộ (localhost), không đóng gói trên bản tĩnh GitHub Pages.`)
      );
    }

    deepDiveCard = el("section", {class: "card", style: "border-top:2px solid var(--accent)"},
      el("div", {class: "card-header"},
        el("div", {},
          el("h3", {class: "card-title"}, `${bankDetail.symbol} · ${bankDetail.profile.full_name} (${bankDetail.profile.exchange})`),
          el("p", {class: "card-subtitle"}, "Báo cáo tài chính 2015–2025 & Lịch sử giá EOD")
        ),
        el("div", {style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap"}, bankPicker, unitSwitch)
      ),
      el("div", {class: "kpi-grid kpi-grid-4"},
        kpiCard({title: "Giá đóng cửa EOD", value: lm.closeVnd, unit: "VND", delta: lm.changeVnd, deltaPct: lm.changePct, asOf: lm.asOf, dataStatus: "HISTORICAL", primary: true}),
        kpiCard({title: "Vốn hóa thị trường", value: lm.marketCapTrillionVnd, unit: "nghìn tỷ VND", asOf: lm.asOf, dataStatus: "HISTORICAL"}),
        kpiCard({title: "Định giá P/B · BVPS", value: lm.pb != null ? `${formatNum(lm.pb, 2)}x` : null, unit: lm.bvpsVnd ? `BVPS ${formatNum(lm.bvpsVnd, 0)}đ` : "", asOf: lm.valuationStatus, dataStatus: lm.pb != null ? "HISTORICAL" : "UNAVAILABLE"}),
        kpiCard({title: "Định giá P/E · EPS năm", value: lm.pe != null ? `${formatNum(lm.pe, 2)}x` : null, unit: lm.epsAnnualVnd ? `EPS ${formatNum(lm.epsAnnualVnd, 0)}đ` : "", asOf: lm.valuationStatus, dataStatus: lm.pe != null ? "HISTORICAL" : "UNAVAILABLE"})
      ),
      el("div", {style: "margin-bottom:14px"},
        el("div", {style: "display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;gap:8px;flex-wrap:wrap"},
          el("h4", {style: "margin:0;font-size:12.5px"}, `Diễn biến giá đóng cửa ${bankDetail.symbol} (VND)`),
          pxYearsBar
        ),
        multiLineChart({
          points: bankDetail.priceHistory,
          xKey: "date",
          series: [{key: "close", label: `${bankDetail.symbol} Close (VND)`, color: "#DC1C66", primary: true}],
          unit: "VND",
          height: 220,
        })
      ),
      reportDownloadBox,
      el("h4", {style: "margin:0 0 8px;font-size:12.5px"}, `Bảng Báo cáo tài chính lịch sử 2015–2025 (${unitLabel})`),
      el("div", {class: "table-scroll", style: "margin-bottom:14px"},
        el("table", {},
          el("thead", {},
            el("tr", {},
              el("th", {}, "Chỉ tiêu BCTC"),
              ...stmtsAsc.map(s => el("th", {class: "th-num"}, String(s.fiscal_year)))
            )
          ),
          el("tbody", {},
            ...metricsOrder.map(code => el("tr", {},
              el("td", {}, el("strong", {}, labelsVi[code] || code)),
              ...stmtsAsc.map(s => {
                const raw = s[code];
                return el("td", {class: "td-num"}, raw == null ? "—" : formatNum(raw / divisor, digits));
              })
            ))
          )
        )
      ),
      el("h4", {style: "margin:0 0 8px;font-size:12.5px"}, "Các tỷ số tài chính & tăng trưởng tính từ BCTC 2015–2025 (%)"),
      el("div", {class: "table-scroll"},
        el("table", {},
          el("thead", {},
            el("tr", {},
              el("th", {}, "Tỷ số (%)"),
              ...ratsAsc.map(r => el("th", {class: "th-num"}, String(r.fiscal_year)))
            )
          ),
          el("tbody", {},
            ...[
              ["roe_pct", "ROE (%)"],
              ["roa_pct", "ROA (%)"],
              ["npl_pct", "Tỷ lệ Nợ xấu NPL (%)"],
              ["npl_coverage_pct", "Bao phủ Nợ xấu (%)"],
              ["casa_pct", "Tỷ lệ CASA (%)"],
              ["cir_pct", "Tỷ lệ Chi phí/Thu nhập CIR (%)"],
              ["ldr_pct", "Tỷ lệ Cho vay/Tiền gửi LDR (%)"],
              ["asset_growth_pct", "Tăng trưởng Tổng tài sản (%)"],
              ["loan_growth_pct", "Tăng trưởng Cho vay (%)"],
              ["deposit_growth_pct", "Tăng trưởng Tiền gửi (%)"],
              ["pat_growth_pct", "Tăng trưởng LNST (%)"],
            ].map(([field, label]) => el("tr", {},
              el("td", {}, el("strong", {}, label)),
              ...ratsAsc.map(r => {
                const v = r[field];
                return el("td", {class: "td-num"}, v == null ? "—" : formatNum(v, 2) + "%");
              })
            ))
          )
        )
      )
    );
  }

  return [sectorRegistryCard, sectorTrendsCard, comparisonCard, deepDiveCard];
}
