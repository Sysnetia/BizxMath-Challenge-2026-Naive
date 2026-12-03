import {listing} from "./api.js";
import {el, paged, sourceLink} from "./components.js";
import {fold, term} from "./locale.js";

const resourceFor = {quotes:"prices",observations:"indicators",industry:"indicators"};
export async function loadDictionary(signal) {
  const data=await listing("indicator-dictionary",{},signal,2000,500);
  if (data.total!==data.items.length) throw Error("Chưa nạp đủ danh mục chỉ tiêu.");
  const index=new Map();
  for (const entry of data.items) {
    const key=entry.resource+"/"+entry.indicator_code.toLowerCase();
    if (!index.has(key)) index.set(key,[]);
    index.get(key).push(entry);
  }
  function find(resource, row) {
    if (!row) return null;
    const code=String(row.code??row).toLowerCase();
    const entries=index.get((resourceFor[resource]||resource)+"/"+code)||[];
    const version=row.definition_version||row.definition_id;
    const matched=entries.filter(d=>(!version||d.definition_id===version) && (!row.method||d.method===row.method));
    return matched.length===1?matched[0]:null;
  }
  return {items:data.items,find};
}

export function definitionCell(entry) {
  if (!entry) return "Đang đối chiếu định nghĩa";
  const inputs=Object.entries(entry.formula_inputs||{});
  const formula=entry.formula_text;
  const body=el("dl",{class:"definition-body"},
    el("dt",{},"Định nghĩa"),el("dd",{},entry.definition_vi),
    el("dt",{},"Công thức tính"),el("dd",{},formula||(entry.indicator_type==="published"?"Theo công bố của nguồn":"Chưa công bố công thức")));
  for (const [symbol,description] of inputs) body.append(el("dt",{},symbol),el("dd",{},description));
  if (entry.limitations) body.append(el("dt",{},"Lưu ý"),el("dd",{},entry.limitations));
  if (entry.source_url) body.append(el("dt",{},"Nguồn phương pháp"),el("dd",{},sourceLink(entry.source_url)));
  return el("details",{class:"indicator-info","data-indicator-id":entry.indicator_id},
    el("summary",{},entry.name_vi),body);
}

export function glossary(dictionary) {
  const search=el("input",{type:"search","aria-label":"Tra cứu chỉ tiêu",placeholder:"Tên, mã hoặc chữ viết tắt"});
  const results=el("div");
  const historical=el("input",{type:"checkbox"});
  const details=el("details",{class:"panel glossary"},el("summary",{},"Từ điển chỉ tiêu"),
    el("label",{},"Tra cứu chỉ tiêu",search),el("label",{},historical," Hiện cả định nghĩa lưu trữ và tạm hoãn"),results);
  function update() {
    const query=fold(search.value);
    const items=dictionary.items.filter(r=>(historical.checked || !["DEFERRED_BY_MVP_SCOPE","ARCHIVED"].includes(r.mvp_status)) && fold([r.name_vi,r.name_en,r.indicator_code,r.definition_vi].join(" ")).includes(query));
    results.replaceChildren(paged(items,[
      ["Chỉ tiêu",definitionCell],["Định nghĩa","definition_vi"],
      ["Công thức tính",r=>r.formula_text||(r.indicator_type==="published"?"Theo công bố của nguồn":"—")],
      ["Đơn vị",r=>term("unit",r.unit)]],"Không có chỉ tiêu phù hợp."));
  }
  details.addEventListener("toggle",()=>{if(details.open && !results.hasChildNodes())update();});
  search.addEventListener("input",update);
  historical.addEventListener("change",update);
  return details;
}
