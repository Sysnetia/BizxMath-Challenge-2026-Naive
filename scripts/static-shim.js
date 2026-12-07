/* Static-hosting shim: answers fetch("/api/v1/...") from pre-exported JSON in ./data/.
 * Loaded BEFORE the app modules. File naming must match slug() in export_static_site.py. */
(() => {
  const realFetch = window.fetch.bind(window);
  const BASE = new URL("data/", document.baseURI);          // works under /<repo>/ sub-paths
  const LISTINGS = new Set(["banks", "reports", "indicator-dictionary", "indicators"]);
  const IGNORED = new Set(["refresh", "limit", "offset"]);

  const slug = (name, params) => {
    let s = name.replace(/^\/+|\/+$/g, "").replace(/\//g, "__");
    const q = Object.keys(params).sort().map(k => `${k}=${params[k]}`).join("&");
    if (q) s += "@" + q;
    return s.replace(/[^A-Za-z0-9_.@=&,-]/g, "_") + ".json";
  };
  const json = (body, status = 200) => new Response(JSON.stringify(body), {
    status, headers: {"Content-Type": "application/json", "Cache-Control": "no-cache"}
  });
  const load = async file => {
    const r = await realFetch(new URL(file, BASE), {cache: "no-store"});
    return r.ok ? r.json() : null;
  };

  window.fetch = async (input, init) => {
    const raw = typeof input === "string" ? input : input.url;
    const url = new URL(raw, document.baseURI);
    const m = url.pathname.match(/\/api\/v1\/(.+)$/);
    if (!m) return realFetch(input, init);

    const name = m[1];
    const q = url.searchParams;
    try {
      if (LISTINGS.has(name)) {                              // paginated list -> slice merged file
        const all = await load(slug(name, {}));
        if (!all) return json({detail: "not exported"}, 404);
        const off = Number(q.get("offset") || 0), lim = Number(q.get("limit") || all.items.length);
        return json({items: all.items.slice(off, off + lim), total: all.total});
      }
      const params = {};
      for (const [k, v] of q) if (!IGNORED.has(k)) params[k] = v;
      let body = await load(slug(name, params));
      if (!body && Object.keys(params).length) body = await load(slug(name, {})); // graceful fallback
      if (body) return json(body);
      // Live-only features (RSS proxy, team drive, PDFs...) are not available statically
      return json({detail: "Không có trong bản tĩnh (static)."}, name.includes("news") ? 503 : 404);
    } catch (e) {
      return json({detail: String(e)}, 500);
    }
  };

  // Live-update stream is not available on static hosting: make it a no-op.
  window.EventSource = class { constructor() { setTimeout(() => this.onerror && this.onerror(), 0); } close() {} addEventListener() {} };
})();
