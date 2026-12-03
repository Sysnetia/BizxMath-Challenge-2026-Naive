import {get,invalidate,subscribe} from "./api.js";
import {el,state} from "./components.js";
import {periodLabel} from "./locale.js";
import {loadDictionary,glossary} from "./glossary.js";
import {titles,dependencies,overview,screener} from "./pages.js";
import {stock,reports} from "./stock-reports.js";

const byId=id=>document.getElementById(id);
const pages={macro:overview,industry:overview,screener,stock,reports};
const remembered=new Map();
let cloudResearch=false;
let active,revision=0,controller,subscription,releaseId="",notice="";
function current() {
  const [path,query=""]=location.hash.replace(/^#\/?/,"").split("?");
  const page=Object.hasOwn(pages,path)?path:"macro";
  const explicit=Object.fromEntries(new URLSearchParams(query));
  return {page,filters:query?explicit:{...(remembered.get(page)||{})}};
}
function update(next) {
  const {page,filters}=current();
  const merged={...filters,...next};
  const q=new URLSearchParams();
  for(const [k,v] of Object.entries(merged))if(v!=="" && v!=null && !(k==="offset"&&!Number(v)))q.set(k,v);
  remembered.set(page,Object.fromEntries(q));
  history.replaceState(null,"","#/"+page+(q.size?"?"+q:""));
  render();
}
async function render(live=false) {
  controller?.abort();controller=new AbortController();
  const {signal}=controller,tag=++revision,{page,filters}=current();
  const changed=page!==active;
  active=page;remembered.set(page,filters);
  for(const a of document.querySelectorAll("nav a")) {
    if(a.hash==="#/"+page)a.setAttribute("aria-current","page");else a.removeAttribute("aria-current");
  }
  document.title=titles[page]+" · BIZMATH";byId("title").textContent=titles[page];
  if(changed)byId("filters").replaceChildren();
  if(!live)byId("results").replaceChildren(state("Đang nạp dữ liệu…"));
  byId("results").setAttribute("aria-busy","true");
  try {
    const dictionary=await loadDictionary(signal);
    const rows=await pages[page]({page,filters,signal,dictionary,cloudResearch,update,controls(node){
      if(tag===revision && (!live||!byId("filters").firstChild))byId("filters").replaceChildren(node);
    }});
    if(tag===revision)byId("results").replaceChildren(...rows,glossary(dictionary));
  } catch(error) {
    if(signal.aborted||tag!==revision)return;
    byId("results").replaceChildren(state("Chưa thể nạp dữ liệu. "+(error instanceof TypeError?"Vui lòng kiểm tra kết nối với máy chủ.":error.message),"error"),
      el("button",{type:"button",onclick:()=>render()},"Thử lại"));
  } finally {
    if(tag===revision)byId("results").setAttribute("aria-busy","false");
  }
}
function status(){byId("release").textContent=[releaseId?"Bản "+releaseId.slice(0,8):"",notice].filter(Boolean).join(" · ");}
let timer,lastSeq=0;
function startEvents() {
  const receive=(msg,kind,seq)=>{
    let resources=msg.changed_resources||(kind==="quote"?["quotes"]:[]);
    if(kind==="release") {
      if(seq && seq<lastSeq)return;
      if(!msg.release_id||msg.release_id===releaseId)return;
      // A browser that slept through multiple releases must invalidate every missed change.
      if(!seq || (lastSeq && seq>lastSeq+1))resources=[];
      lastSeq=seq||0;
      releaseId=msg.release_id;status();
    }
    const views={observations:["observations","industry"],indicators:["indicators","freshness","indicator-dictionary"],financial_facts:["quotes","prices","financials","ratios","valuations","actions","screener","compare"]};
    resources=[...new Set(resources.flatMap(resource=>views[resource]||[resource]))];
    invalidate(resources);
    if(resources.length&&!resources.some(x=>dependencies[active]?.includes(x)))return;
    if(kind==="quote"&&msg.symbol&&current().filters.symbol&&msg.symbol!==current().filters.symbol)return;
    clearTimeout(timer);timer=setTimeout(()=>render(true),200);
  };
  subscription=subscribe(receive,message=>{notice=message;status();},async()=>{
    // The SSE server sends events after it subscribes. Read its head on each reconnect
    // to cover releases already committed while this tab was hidden or offline.
    invalidate(["release"]);
    try {const head=await get("release");receive(head,"release",head.seq);} catch {}
  });
}
async function boot() {
  try {
    const health=await get("health"),mode=byId("audience");
    const privateMode=health.audience==="authenticated_team";
    cloudResearch=privateMode && health.storage==="postgresql";
    const storage=health.storage==="sqlite_snapshot"?"SQLite":"PostgreSQL";
    const edition=privateMode?"Nội bộ nhóm · Tài chính theo quyền":"Công khai · Dữ liệu đã phát hành";
    mode.textContent=edition+" · "+storage+(storage==="SQLite"&&health.snapshot_created_at?" · "+periodLabel(health.snapshot_created_at):"");
    if(privateMode){
      const logout=el("button",{type:"button",onclick:async()=>{await fetch("/auth/logout",{method:"POST"});location.replace("/login");}},"Đăng xuất");
      mode.append(" ",logout);
    }
  }catch{}
  try {const release=await get("release");releaseId=release.release_id||"";lastSeq=release.seq||0;} catch {}
  status();if(document.visibilityState!=="hidden")startEvents();
}
for (const a of document.querySelectorAll("nav a")) a.textContent=titles[a.hash.slice(2)];
document.querySelector(".skip").addEventListener("click",e=>{e.preventDefault();byId("content").focus();});
window.addEventListener("hashchange",()=>render());
window.addEventListener("pagehide",()=>{subscription?.close();controller?.abort();clearTimeout(timer);});
window.addEventListener("pageshow",e=>{if(e.persisted){startEvents();render(true);}});
document.addEventListener("visibilitychange",()=>{
  if(document.hidden){subscription?.close();subscription=null;}
  else if(!subscription)startEvents();
});
boot().finally(()=>render());
