const prefix = "/api/v1/";
const cache = new Map();
export function invalidate(resources) {
  for (const key of cache.keys()) {
    if (!resources?.length || resources.some(resource => key.startsWith(prefix + resource + "?"))) cache.delete(key);
  }
}
export async function get(resource, params = {}, signal) {
  const query = new URLSearchParams();
  for (const [k,v] of Object.entries(params)) if (v !== "" && v != null) query.set(k, v);
  const key = prefix + resource + "?" + query;
  const cached = cache.get(key);
  if (cached && performance.now() - cached.time < 25000) return cached.body;
  const headers = cached?.etag ? {"If-None-Match":cached.etag} : {};
  const reply = await fetch(key, {headers, signal});
  if (reply.status === 304 && cached) { cached.time = performance.now(); return cached.body; }
  if (reply.status === 401) { location.replace("/login"); throw Error("Phiên đăng nhập đã hết hạn."); }
  if (!reply.ok) throw Error("Máy chủ trả về mã HTTP " + reply.status + ".");
  const body = await reply.json();
  if (/\bno-store\b/i.test(reply.headers.get("cache-control") || "")) {
    cache.delete(key);
    return body;
  }
  if (cache.size > 150) cache.delete(cache.keys().next().value);
  cache.set(key,{time:performance.now(),body,etag:reply.headers.get("etag")});
  return body;
}
export async function listing(resource, params, signal, max = 100, pageSize = 100) {
  // Always bound browser requests; the server owns the source and its request budget.
  const items = [];
  const size = Math.min(pageSize,500,max);
  let total;
  do {
    const page = await get(resource,{...params,limit:Math.min(size,max-items.length),offset:items.length},signal);
    if (!Array.isArray(page.items) || !Number.isInteger(page.total)) throw Error("Danh sách từ máy chủ sai định dạng.");
    total = page.total;
    items.push(...page.items);
    if (!page.items.length) break;
  } while (items.length < total && items.length < max);
  return {items,total};
}
export function subscribe(onChange, onStatus, onOpen) {
  const stream = new EventSource(prefix + "events");
  const handler = event => {
    try { onChange(JSON.parse(event.data), event.type, Number(event.lastEventId)); }
    catch { onStatus("Sự kiện chưa đọc được"); }
  };
  stream.addEventListener("release",handler);
  stream.addEventListener("quote",handler);
  stream.onopen=()=>{onStatus("Đã kết nối thông báo");onOpen();};
  stream.onerror=()=>onStatus("Đang nối lại thông báo");
  return stream;
}
