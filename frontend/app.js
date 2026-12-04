import {el} from "./components.js?v=20261204j";
import {loadDictionary, glossary} from "./glossary.js?v=20261204j";
import {formatNum} from "./naive-charts.js?v=20261204j";
import {mountNewsSidebar, statusBadge} from "./naive-news.js?v=20261204j";
import {renderIntroduction, renderOverview, renderMacro, renderIndustries} from "./naive-pages.js?v=20261204j";
import {reports} from "./stock-reports.js?v=20261204j";

const byId = id => document.getElementById(id);
const PRIMARY_TABS = new Set(["introduction", "overview", "macro", "industries"]);
const ROUTES = {
  introduction: renderIntroduction,
  overview: renderOverview,
  macro: renderMacro,
  industries: renderIndustries,
  reports: null,
};

const TITLES = {
  introduction: "Introduction",
  overview: "Overview",
  macro: "Macro",
  industries: "Industries",
  reports: "Thư viện 118 báo cáo",
};

const remembered = new Map();
let bootstrapData = null;
let newsControl = null;
let revision = 0;
let controller = null;

function parseHash() {
  const raw = location.hash.replace(/^#\/?/, "");
  const [pathRaw, query = ""] = raw.split("?");
  let page = pathRaw || "introduction";
  if (page === "industry") page = "industries";
  if (page === "stock") page = "industries";
  if (!Object.hasOwn(ROUTES, page)) page = "introduction";
  const explicit = Object.fromEntries(new URLSearchParams(query));
  return {page, filters: query ? explicit : {...(remembered.get(page) || {})}};
}

function update(next) {
  const {page, filters} = parseHash();
  const merged = {...filters, ...next};
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(merged)) {
    if (v !== "" && v != null && !(k === "offset" && !Number(v))) q.set(k, v);
  }
  remembered.set(page, Object.fromEntries(q));
  history.replaceState(null, "", "#/" + page + (q.size ? "?" + q : ""));
  render();
}

function buildTickerItem(it) {
  const isNa = it.value == null;
  const digits = it.id === "usd_vnd" ? 0 : 2;
  const unitSuffix = it.id === "sjc_gold" && !isNa ? " tr" : "";
  const valStr = isNa ? "—" : formatNum(it.value, digits) + unitSuffix;
  const chgCls = it.changePct > 0 ? "pos" : it.changePct < 0 ? "neg" : "neu";
  let chgStr = "";
  if (it.change != null && it.changePct != null) {
    const sign = it.change > 0 ? "+" : "";
    const pSign = it.changePct > 0 ? "+" : "";
    chgStr = `${sign}${formatNum(it.change, digits)} (${pSign}${formatNum(it.changePct, 2)}%)`;
  } else if (it.changePct != null) {
    chgStr = `${it.changePct > 0 ? "+" : ""}${formatNum(it.changePct, 2)}%`;
  }

  return el("div", {
    class: "ticker-item" + (isNa ? " is-na" : ""),
    title: `${it.label}${it.unit ? " (" + it.unit + ")" : ""}${it.asOf ? " · " + it.asOf : ""}${it.note ? " · " + it.note : ""}`,
  },
    el("span", {class: "ticker-symbol"}, it.label),
    el("span", {class: "ticker-val" + (isNa ? " muted" : "")}, valStr),
    chgStr ? el("span", {class: `ticker-chg ${chgCls}`}, chgStr) : null,
    statusBadge(it.dataStatus, true)
  );
}

function renderTickerStrip(data) {
  const strip = byId("ticker-strip");
  const updated = byId("ticker-updated");
  if (!strip || !data) return;

  const items = (data.tickerStrip || []).filter(it => it.id !== "interbank_on");
  if (data.upcomIndex) {
    items.splice(3, 0, data.upcomIndex);
  }

  // Place LIVE & HISTORICAL active tickers first so primary indices remain visible
  const rank = it => (it.dataStatus === "LIVE" ? 0 : it.dataStatus === "HISTORICAL" ? 1 : 2);
  items.sort((a, b) => rank(a) - rank(b));

  const primaryGroup = el("div", {class: "ticker-group"}, ...items.map(buildTickerItem));
  const cloneGroup = el("div", {class: "ticker-group", "aria-hidden": "true"}, ...items.map(buildTickerItem));
  strip.replaceChildren(el("div", {class: "ticker-track"}, primaryGroup, cloneGroup));

  if (updated) {
    const mktTs = data.telemetry?.marketIndexLatestDate;
    const eodTs = data.telemetry?.eodLatestDate;
    updated.textContent = mktTs ? `Cập nhật: ${mktTs}` : `EOD: ${eodTs || "—"}`;
  }
}

async function renderLegacyReports(ctx) {
  const controlsSlot = el("div");
  const head = el("section", {class: "card"},
    el("div", {class: "card-header"},
      el("div", {},
        el("h1", {class: "card-title", style: "font-size:17px"}, "Thư viện tài liệu & Báo cáo tham chiếu (118 ấn bản)"),
        el("p", {class: "card-subtitle"}, "Danh mục tài liệu vĩ mô NHNN/NSO/IMF/ADB/WB và tham chiếu công bố BCTC 27 ngân hàng")
      ),
      el("a", {href: "#/industries", class: "btn-compact"}, "← Quay lại Industries")
    )
  );
  const dictionary = await loadDictionary(ctx.signal);
  const nodes = await reports({
    ...ctx,
    dictionary,
    cloudResearch: false,
    controls(node) { controlsSlot.replaceChildren(node); },
  });
  return [head, controlsSlot, ...nodes, glossary(dictionary)];
}

async function render(forceRefresh = false) {
  controller?.abort();
  controller = new AbortController();
  const {signal} = controller;
  const tag = ++revision;
  const {page, filters} = parseHash();
  remembered.set(page, filters);

  // Sync active nav highlight & close mobile drawer
  for (const a of document.querySelectorAll("#primary-nav a")) {
    if (a.dataset.tab === page) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
  const nav = byId("primary-nav");
  const navBtn = byId("mobile-nav-btn");
  if (nav?.classList.contains("open")) {
    nav.classList.remove("open");
    navBtn?.setAttribute("aria-expanded", "false");
  }

  document.title = `${TITLES[page] || "Terminal"} · NaiveLab - MARKET & MACRO TERMINAL`;
  const root = byId("view-root");
  root.replaceChildren(
    el("div", {class: "card"},
      el("div", {class: "skeleton-line", style: "width:35%"}),
      el("div", {class: "skeleton-line", style: "width:85%"}),
      el("div", {class: "skeleton-line", style: "width:65%"})
    )
  );

  try {
    if (!bootstrapData) {
      const res = await fetch("/api/v1/terminal/bootstrap", {signal});
      if (res.ok) {
        bootstrapData = await res.json();
        renderTickerStrip(bootstrapData);
      }
    }
    const ctx = {page, filters, update, signal, bootstrap: bootstrapData, forceRefresh};
    const nodes = page === "reports"
      ? await renderLegacyReports(ctx)
      : await ROUTES[page](ctx);
    if (tag === revision) {
      root.replaceChildren(...nodes);
    }
  } catch (err) {
    if (signal.aborted || tag !== revision) return;
    root.replaceChildren(
      el("div", {class: "state-box is-error"},
        `Không thể nạp dữ liệu cho mục ${TITLES[page] || page}: ${err.message}. `,
        el("button", {type: "button", class: "btn-compact", onclick: () => render()}, "Thử lại")
      )
    );
  }
}

async function refreshBootstrap(force = false) {
  try {
    const res = await fetch(`/api/v1/terminal/bootstrap?refresh=${force ? "true" : "false"}`);
    if (res.ok) {
      bootstrapData = await res.json();
      renderTickerStrip(bootstrapData);
    }
  } catch {}
}

function initThemeToggle() {
  const btn = byId("theme-toggle-btn");
  const label = byId("theme-toggle-label");
  if (!btn) return;

  const sync = theme => {
    const isDark = theme === "dark";
    if (isDark) document.documentElement.setAttribute("data-theme", "dark");
    else document.documentElement.removeAttribute("data-theme");
    btn.setAttribute("aria-pressed", String(isDark));
    btn.title = isDark ? "Chuyển sang giao diện Sáng" : "Chuyển sang giao diện Tối";
    if (label) label.textContent = isDark ? "LIGHT" : "DARK";
  };

  let initial = "light";
  try {
    initial = localStorage.getItem("naive_terminal_theme") === "dark" ? "dark" : "light";
  } catch {}
  sync(initial);

  btn.addEventListener("click", () => {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    try { localStorage.setItem("naive_terminal_theme", next); } catch {}
    sync(next);
  });
}

function initHeaderControls() {
  const navBtn = byId("mobile-nav-btn");
  const nav = byId("primary-nav");
  if (navBtn && nav) {
    navBtn.addEventListener("click", () => {
      const open = nav.classList.toggle("open");
      navBtn.setAttribute("aria-expanded", String(open));
    });
  }
  const refreshBtn = byId("ticker-refresh-btn");
  if (refreshBtn) {
    refreshBtn.addEventListener("click", async () => {
      await refreshBootstrap(true);
      newsControl?.refresh();
      render(true);
    });
  }
}

initThemeToggle();
initHeaderControls();
const newsHost = byId("news-sidebar-root");
if (newsHost) newsControl = mountNewsSidebar(newsHost);

window.addEventListener("hashchange", () => render());
window.addEventListener("pagehide", () => controller?.abort());
refreshBootstrap(false).finally(() => render());
