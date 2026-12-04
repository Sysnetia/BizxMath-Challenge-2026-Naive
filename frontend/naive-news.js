import {el} from "./components.js";

const SOURCES = [
  ["all", "All"],
  ["cafef", "CafeF"],
  ["vnexpress", "VnExpress"],
  ["vietstock", "Vietstock"],
];

export function statusBadge(status, compact = false) {
  const s = String(status || "UNAVAILABLE").toUpperCase();
  const cls = s === "LIVE" ? "badge-live"
    : s === "HISTORICAL" ? "badge-historical"
    : s === "SIMULATED" ? "badge-simulated"
    : "badge-unavailable";
  const label = compact
    ? (s === "HISTORICAL" ? "HIST" : s === "UNAVAILABLE" ? "N/A" : s)
    : s;
  return el("span", {class: `badge ${cls}`, title: s}, label);
}

export function mountNewsSidebar(container) {
  let activeSource = "all";
  let loading = false;
  let lastData = null;

  const titleRow = el("div", {class: "news-header"},
    el("div", {style: "display:flex;align-items:center;gap:8px"},
      el("h2", {class: "news-title"}, "FINANCIAL NEWS"),
      el("span", {id: "news-status-slot"}, statusBadge("LIVE"))
    ),
    el("button", {
      type: "button",
      class: "btn-compact",
      id: "news-refresh-btn",
      onclick: () => load(true),
      title: "Làm mới tin tức",
    }, "↻")
  );

  const tabsRow = el("div", {class: "news-tabs"});
  const listHost = el("div", {class: "news-list"});
  const footRow = el("div", {class: "news-foot"},
    el("span", {id: "news-foot-info"}, "Đang tải tin...")
  );

  container.replaceChildren(titleRow, tabsRow, listHost, footRow);

  function renderTabs() {
    tabsRow.replaceChildren(...SOURCES.map(([id, label]) => el("button", {
      type: "button",
      class: "btn-compact" + (activeSource === id ? " active" : ""),
      onclick: () => {
        activeSource = id;
        renderTabs();
        load(false);
      },
    }, label)));
  }

  function showSkeleton() {
    const blocks = [];
    for (let i = 0; i < 6; i++) {
      blocks.push(el("div", {style: "padding:6px 0;border-bottom:1px solid var(--border)"},
        el("div", {class: "skeleton-line", style: "width:42%"}),
        el("div", {class: "skeleton-line", style: "width:96%"}),
        el("div", {class: "skeleton-line", style: "width:78%"})
      ));
    }
    listHost.replaceChildren(...blocks);
  }

  function buildThumb(item) {
    const box = el("div", {class: "news-thumb"});
    const fallback = () => {
      box.classList.add("is-empty");
      box.replaceChildren(el("span", {class: "news-thumb-fallback mono"}, "RSS"));
    };
    if (!item.imageUrl) {
      fallback();
      return box;
    }
    const img = el("img", {
      src: item.imageUrl,
      alt: item.title || "",
      loading: "lazy",
      decoding: "async",
      referrerpolicy: "no-referrer",
      onerror: fallback,
    });
    box.append(img);
    return box;
  }

  function renderArticles(data) {
    const slot = document.getElementById("news-status-slot");
    if (slot) slot.replaceChildren(statusBadge(data.dataStatus));

    const footInfo = document.getElementById("news-foot-info");
    if (footInfo) footInfo.textContent = `${data.total || 0} bản tin`;

    const items = data.items || [];
    if (!items.length) {
      const failed = (data.sources || []).filter(s => s.dataStatus !== "LIVE").map(s => s.source).join(", ");
      listHost.replaceChildren(
        el("div", {class: "state-box"},
          "Hiện chưa tải được tin tức RSS",
          failed ? ` (${failed}).` : ".",
          el("div", {style: "margin-top:8px"},
            el("button", {type: "button", class: "btn-compact", onclick: () => load(true)}, "Thử lại")
          )
        )
      );
      return;
    }

    listHost.replaceChildren(...items.map(item =>
      el("a", {
        class: "news-card",
        href: item.originalUrl,
        target: "_blank",
        rel: "noopener noreferrer",
      },
        el("div", {class: "news-meta-row"},
          el("span", {class: "news-source"}, item.source),
          el("span", {class: "mono"}, item.relativeTime || "—")
        ),
        el("div", {class: "news-body"},
          buildThumb(item),
          el("div", {class: "news-text"},
            el("h3", {class: "news-headline"}, item.title),
            item.summary ? el("p", {class: "news-summary"}, item.summary) : null
          )
        )
      )
    ));
  }

  async function load(forceRefresh = false) {
    if (loading) return;
    loading = true;
    if (!lastData || forceRefresh) showSkeleton();
    try {
      const url = `/api/v1/terminal/news?source=${encodeURIComponent(activeSource)}&refresh=${forceRefresh ? "true" : "false"}`;
      const res = await fetch(url);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      lastData = data;
      renderArticles(data);
    } catch (err) {
      const slot = document.getElementById("news-status-slot");
      if (slot) slot.replaceChildren(statusBadge("UNAVAILABLE"));
      listHost.replaceChildren(
        el("div", {class: "state-box is-error"},
          `Không kết nối được RSS proxy (${err.message}). `,
          el("button", {type: "button", class: "btn-compact", onclick: () => load(true)}, "Thử lại")
        )
      );
    } finally {
      loading = false;
    }
  }

  renderTabs();
  load(false);
  return {refresh: () => load(true)};
}
