import {get,listing} from "./api.js";
import {el,panel,state,fact,select,input,sourceLink,paged,table,chart,fmt,numeric,periodStamp} from "./components.js";

import {amount, fold, numberFilter, periodFilter, periodLabel, term} from "./locale.js";
import {definitionCell} from "./glossary.js";
export const bankingBenchmarks=new Set(["CASA","NPL","ROA","ROE","CIR","CREDIT_GROWTH","DEPOSIT_GROWTH"]);

export const titles={macro:"Tổng quan kinh tế vĩ mô",industry:"Tổng quan ngành ngân hàng",screener:"Bộ lọc và so sánh cổ phiếu",stock:"Phân tích và định giá cổ phiếu",reports:"Thư viện báo cáo"};
export const dependencies={
  macro:["indicators","observations","freshness"],industry:["indicators","industry","benchmarks"],
  screener:["banks","screener","compare"],stock:["banks","quotes","prices","financials","ratios","valuations","reports","actions","benchmarks"],
  reports:["reports"]
};
const all=["","Tất cả"];
const unique=values=>Array.from(new Set(values.filter(v=>v!=null && v!==""))).sort().map(v=>[v,v]);
const known=(items,value)=>items.some(item=>item[0]===value);
export function form(ctx,fields,read) {
  const msg=el("span",{role:"alert"});
  const form=el("form",{class:"filters"},fields,el("button",{class:"primary",type:"submit"},"Áp dụng"),msg);
  form.onsubmit=e=>{
    e.preventDefault();
    const values=Object.fromEntries(new FormData(form));
    for (const key of ["start","end"]) {
      if (!(key in values)) continue;
      values[key]=periodFilter(values[key]);
      if (values[key]===null) {msg.textContent="Nhập năm, tháng/năm, ngày/tháng/năm hoặc quý, ví dụ Quý III/2026.";return;}
    }
    for (const key of ["min","max"]) {
      if (!(key in values)) continue;
      values[key]=numberFilter(values[key]);
      if (values[key]===null) {msg.textContent="Dùng dấu phẩy cho phần thập phân, ví dụ 12,35.";return;}
    }
    if(values.start&&values.end && periodStamp(values.start)>periodStamp(values.end)){
      msg.textContent="Kỳ đầu phải sớm hơn hoặc bằng kỳ cuối.";return;
    }
    ctx.update({...values,...read?.(form),offset:0});
  };
  return form;
}
function dates(f) {
  return [input("Từ kỳ","start",f.start?periodLabel(f.start):""),input("Đến kỳ","end",f.end?periodLabel(f.end):"")];
}
const observationColumns=[["Kỳ",r=>periodLabel(r.period)],["Giá trị",r=>fmt(r.value)],["Đơn vị",r=>term("unit",r.unit)],["Nguồn",r=>sourceLink(r.source_url,term("publisher",r.source))],["Tần suất",r=>term("frequency",r.frequency)],["Kiểm định",r=>term("status",r.validation_status)],["Ngày công bố",r=>periodLabel(r.published_at)],["Ngày thu thập",r=>periodLabel(r.retrieved_at)]];
const headerFacts=(...children)=>el("div",{class:"facts"},children);
function pageNav(ctx,offset,length,total,step) {
  const back=el("button",{type:"button",onclick:()=>ctx.update({offset:Math.max(0,offset-step)})},"Kỳ mới hơn");
  const next=el("button",{type:"button",onclick:()=>ctx.update({offset:offset+step})},"Kỳ cũ hơn");
  back.disabled=offset===0;next.disabled=offset+length>=total;
  return el("div",{class:"pager"},back,el("span",{},total?fmt(offset+1)+"–"+fmt(offset+length)+" / "+fmt(total):"0 quan sát"),next);
}
function sbvResearch(ctx) {
  const output=el("div"), chooser=el("div");
  const details=el("details",{class:"panel"},el("summary",{},"Quan sát nghiên cứu của Ngân hàng Nhà nước"),chooser,output);
  const families={"1":"Tỷ giá trung tâm","404":"Giao dịch liên ngân hàng","403":"Lãi suất điều hành",
    "382":"Tín dụng","354":"Tiền gửi khách hàng","353":"Tổng phương tiện thanh toán",
    "363":"Nợ xấu","22":"Liên ngân hàng tuần","23":"Lãi suất huy động và cho vay"};
  let code="", revision=0, initialized=false;
  async function show(offset) {
    const current=++revision;
    output.replaceChildren(state("Đang nạp quan sát nghiên cứu…"));
    try {
      const data=await get("team/sbv-observations",{code,limit:25,offset},ctx.signal);
      if(current!==revision || ctx.signal.aborted)return;
      const prev=el("button",{type:"button",onclick:()=>show(offset-25)},"Trang trước");
      const next=el("button",{type:"button",onclick:()=>show(offset+25)},"Trang sau");
      prev.disabled=!offset;
      next.disabled=offset+data.items.length>=data.total;
      output.replaceChildren(table(data.items,[["Kỳ",r=>periodLabel(r.period)],["Giá trị",r=>fmt(r.value)],
        ["Đơn vị",r=>term("unit",r.unit)],["Phân tổ",r=>r.dimension||"—"],
        ["Kiểm định",r=>term("status",r.validation_status)],["Nguồn",r=>sourceLink(r.source_url,"NHNN")]],
        "Chưa có quan sát nghiên cứu cho chuỗi này."),
        el("div",{class:"pager"},prev,el("span",{},fmt(data.total)+" quan sát"),next));
    } catch(error) {
      if(!ctx.signal.aborted && current===revision)output.replaceChildren(state("Chưa thể đọc quan sát NHNN.","error"),
        el("button",{type:"button",onclick:()=>show(offset)},"Thử lại"));
    }
  }
  details.addEventListener("toggle",async()=>{
    if(!details.open || initialized)return;
    initialized=true;
    try {
      const rows=(await listing("team/sbv-series",{},ctx.signal,1000,100)).items;
      if(!rows.length){output.replaceChildren(state("Chưa có chuỗi nghiên cứu NHNN."));return;}
      code=rows[0].code;
      const options=rows.map(r=>[r.code,(families[r.dataset_id]||"Chỉ tiêu NHNN")+" · "+r.code]);
      chooser.replaceChildren(select("Chuỗi nghiên cứu NHNN","sbv_code",options,code,e=>{code=e.target.value;show(0);}));
      await show(0);
    } catch(error) {
      initialized=false;
      if(!ctx.signal.aborted)output.replaceChildren(state("Chưa thể nạp danh mục chuỗi NHNN. Đóng và mở lại để thử lại.","error"));
    }
  });
  return details;
}
export async function overview(ctx) {
  const industry=ctx.page==="industry", f=ctx.filters, signal=ctx.signal;
  let catalog=(await listing("indicators",{},signal,400)).items;
  catalog=catalog.filter(r=>industry ? r.scope==="banking_system" : r.scope==="macro" || r.code===f.code);
  const frequencies=unique(catalog.map(r=>r.frequency));
  const selected=typeof f.frequency==="string"?f.frequency:"";
  const filtered=catalog.filter(r=>!selected||r.frequency===selected);
  const codes=filtered.map(r=>[r.code,ctx.dictionary.find("indicators",r)?.name_vi||r.name]);
  const initial=industry?"banking_npl_gross_pct_a":"gdp_real_growth_yoy_sa_q";
  const code=known(codes,f.code)?f.code:known(codes,initial)?initial:codes[0]?.[0];
  const codeSelect=select("Chỉ tiêu","code",codes,code);
  const frequencySelect=select("Tần suất","frequency",[all,...frequencies.map(([v])=>[v,term("frequency",v)])],selected,e=>ctx.update({frequency:e.target.value,code:"",offset:0}));
  ctx.controls(form(ctx,[frequencySelect,codeSelect,...dates(f)]));
  const offset=Number(f.offset)||0, step=100;
  const source=industry?"industry":"observations";
  const [data,bench,fresh]=await Promise.all([
    code?get(source,{code,start:f.start,end:f.end,frequency:selected,offset,limit:step},signal):{items:[],total:0},
    industry?listing("benchmarks",{start:f.start,end:f.end},signal,2000):null,
    code?get("freshness",{code,limit:1},signal):null
  ]);
  const selectedMeta=filtered.find(i=>i.code===code)||{};
  const rows=data.items;
  const latest=rows[0]||{};
  const chartTitle=industry?"Thống kê toàn hệ thống":"Diễn biến theo kỳ";
  const entry=ctx.dictionary.find("indicators",code);
  const health=fresh?.items?.[0]||selectedMeta;
  const out=[headerFacts(fact(offset?"Giá trị đầu trang":"Giá trị cuối khoảng lọc",latest.value==null?"—":el("span",{},amount(latest.value,latest.unit),definitionCell(entry))),
    fact("Kỳ quan sát",periodLabel(latest.period)),fact("Tình trạng công bố",term("status",health.publication_status||health.freshness_status)),
    fact("Ngày cập nhật dữ liệu",periodLabel(health.updated_at)),fact("Kiểm tra nguồn gần nhất",periodLabel(health.checked_at))),
    panel(chartTitle,definitionCell(entry),chart(rows,{label:entry?.name_vi||chartTitle,unit:latest.unit,frequency:latest.frequency}),pageNav(ctx,offset,rows.length,data.total,step)),
    panel("Các quan sát",paged(rows,observationColumns,"Không có quan sát trong khoảng đã chọn."))];
  if(bench){
    const key=r=>JSON.stringify([r.code,r.method,r.scope,r.unit,r.definition_version,r.basis]);
    const available=bench.items.filter(r=>bankingBenchmarks.has(r.code.toUpperCase()));
    const options=new Map(available.map(r=>[key(r),[ctx.dictionary.find("benchmarks",r)?.name_vi||r.code,term("method",r.method),term("scope",r.scope),term("unit",r.unit)].join(" · ")]));
    const selected=options.has(f.benchmark)?f.benchmark:options.keys().next().value;
    const series=available.filter(r=>key(r)===selected);
    const meta=ctx.dictionary.find("benchmarks",series[0]);
    const content=options.size?[select("Chỉ tiêu, phương pháp và phạm vi","benchmark",[...options],selected,e=>ctx.update({benchmark:e.target.value})),
      definitionCell(meta),chart(series,{label:meta?.name_vi||"Lịch sử chỉ tiêu đại diện mẫu",unit:series[0]?.unit}),
      paged(series,[["Chỉ tiêu",r=>ctx.dictionary.find("benchmarks",r)?.name_vi||r.code],["Kỳ",r=>periodLabel(r.period)],["Phương pháp",r=>term("method",r.method)],["Giá trị",r=>fmt(r.value)],["Đơn vị",r=>term("unit",r.unit)],["Ngân hàng hợp lệ",r=>r.sample_size??r.sample_count],["Phạm vi",r=>term("scope",r.scope)]])]:
      [state("Chưa có chỉ tiêu đại diện mẫu được duyệt phát hành.")];
    out.push(panel("Chỉ tiêu đại diện mẫu 27 ngân hàng",...content));
  }
  if(ctx.cloudResearch && !industry)out.push(sbvResearch(ctx));
  return out;
}
const metricResources={roe:"ratios",roa:"ratios",npl:"ratios",casa:"ratios",cir:"ratios",credit_growth:"ratios",deposit_growth:"ratios",pe:"valuations",pb:"valuations",market_cap:"prices"};
function valueOf(row,key){return row[key]??row.metrics?.[key]??null;}
function symbolName(r){return r.symbol||r.bank_code||r.ticker;}
function rowsForMetric(rows,metric,requestedDefinition) {
  // Keep fiscal period, unit, scope and definition identical for all ranked observations.
  const facts=rows.filter(row=>String(row.code||"").toLowerCase()===metric && numeric(row.value));
  const key=row=>[row.period,row.scope,row.unit,row.definition_version||""].join(" · ");
  const definitions=Array.from(new Set(facts.map(key))).sort().reverse();
  const chosen=definitions.includes(requestedDefinition)?requestedDefinition:definitions[0];
  const selected=facts.filter(row=>key(row)===chosen).map(row=>({...row,[metric]:row.value}));
  return {rows:selected,definitions,chosen};
}
export async function screener(ctx) {
  const f=ctx.filters,signal=ctx.signal;
  const metric=Object.hasOwn(metricResources,f.metric)?f.metric:"roe";
  const [master,screen]=await Promise.all([listing("banks",{},signal,100),listing("screener",{code:metric},signal,1000)]);
  const banks=master.items.filter(r=>r.symbol);
  const metricEntry=ctx.dictionary.find(metricResources[metric],screen.items[0]||metric);
  const metricName=metricEntry?.name_vi||metric.toUpperCase();
  const metricOptions=Object.entries(metricResources).map(([code,resource])=>[code,ctx.dictionary.find(resource,code)?.name_vi||code.toUpperCase()]);

  const picks=(f.symbols||"").split(",").filter(s=>banks.some(b=>b.symbol===s));
  const checks=el("fieldset",{},el("legend",{},"Mã so sánh"),el("div",{class:"bank-picks"},banks.map(r=>{
    const check=el("input",{type:"checkbox",name:"pick",value:r.symbol});
    check.checked=picks.includes(r.symbol);
    return el("label",{},check,r.symbol);
  })));
  const found=rowsForMetric(screen.items,metric,f.definition);
  const screenMap=new Map(found.rows.map(r=>[symbolName(r),r]));
  const definitions=found.definitions.length?[select("Kỳ, phạm vi và đơn vị","definition",found.definitions.map(d=>{const [p,scope,unit,version]=d.split(" · ");return [d,[periodLabel(p),term("scope",scope),term("unit",unit),version].filter(Boolean).join(" · ")];}),found.chosen)]:[];
  const optional={period:"Kỳ",unit:"Đơn vị",scope:"Phạm vi",definition_version:"Định nghĩa",published_at:"Ngày công bố"};
  const visible=(f.columns??"period,unit").split(",").filter(k=>Object.hasOwn(optional,k));
  const columns=el("fieldset",{},el("legend",{},"Cột hiển thị"),Object.entries(optional).map(([k,v])=>{
    const c=el("input",{type:"checkbox",name:"col",value:k});c.checked=visible.includes(k);return el("label",{},c,v);
  }));
  ctx.controls(form(ctx,[input("Tìm ngân hàng","search",f.search||""),select("Chỉ số xếp hạng","metric",metricOptions,metric),
    input("Ngưỡng tối thiểu","min",f.min?fmt(f.min):""),input("Ngưỡng tối đa","max",f.max?fmt(f.max):""),select("Thứ tự","order",[["desc","Giảm dần"],["asc","Tăng dần"]],f.order||"desc"),...definitions,checks,columns],
    node=>({symbols:new FormData(node).getAll("pick").join(","),pick:undefined,columns:new FormData(node).getAll("col").join(",")||"none",col:undefined})));
  const needle=fold(f.search);
  const filtered=banks.map(row=>({...row,...screenMap.get(row.symbol)}))
    .filter(r=>[r.symbol,r.name].some(s=>fold(s).includes(needle)))
    .filter(r=>f.min==null||f.min===""||numeric(valueOf(r,metric))&&Number(valueOf(r,metric))>=Number(f.min))
    .filter(r=>f.max==null||f.max===""||numeric(valueOf(r,metric))&&Number(valueOf(r,metric))<=Number(f.max));
  const dir=f.order==="asc"?1:-1;
  filtered.sort((a,b)=>{
    const av=valueOf(a,metric),bv=valueOf(b,metric);
    if(numeric(av)&&numeric(bv)) return dir*(Number(av)-Number(bv))||a.symbol.localeCompare(b.symbol);
    return Number(numeric(bv))-Number(numeric(av))||a.symbol.localeCompare(b.symbol);
  });
  const rank=new Map();
  let last=null,position=0;
  const comparable=!found.rows.some(r=>r.scope==="scope_unverified");
  if(comparable)filtered.forEach((r,i)=>{const v=valueOf(r,metric);if(numeric(v)){if(Number(v)!==last)position=i+1;last=Number(v);rank.set(r.symbol,position);}});
  const out=[panel("Danh sách ngân hàng",definitionCell(metricEntry),paged(filtered,[["Hạng",r=>rank.get(r.symbol)],["Mã",r=>el("a",{href:"#/stock?symbol="+encodeURIComponent(r.symbol)},r.symbol)],["Ngân hàng","name"],[metricName,r=>fmt(valueOf(r,metric))],...visible.map(k=>[optional[k],r=>k==="period"||k==="published_at"?periodLabel(r[k]):k==="scope"||k==="unit"?term(k,r[k]):r[k]])],"Không có ngân hàng đáp ứng bộ lọc."))];
  if(!comparable)out.push(state("Phạm vi báo cáo tài chính đang chờ xác minh. Có thể xem giá trị của từng ngân hàng. Xếp hạng và so sánh cần thống nhất phạm vi."));
  if(screen.total>screen.items.length)out.push(state("Một phần danh mục chưa được nạp. Xếp hạng áp dụng cho số liệu đang hiển thị."));
  if(!found.rows.length) out.push(state("Danh mục mã đã có. Các chỉ số xếp hạng đang chờ dữ liệu tài chính đủ điều kiện phát hành."));
  if(!comparable && picks.length)return out;
  if(!picks.length){out.push(panel("So sánh",state("Chọn các mã ngân hàng rồi áp dụng để so sánh.")));return out;}
  const comparison=(await listing("compare",{symbols:picks.join(","),code:metric,metric},signal,1000)).items;
  const set=rowsForMetric(comparison,metric,found.chosen);
  const comparisonMap=new Map(set.rows.filter(r=>(!found.chosen||set.chosen===found.chosen) && picks.includes(symbolName(r))).map(r=>[symbolName(r),r]));
  const rows=picks.map(symbol=>({symbol,...comparisonMap.get(symbol)}));
  out.push(panel("So sánh · "+metricName,chart(rows.map(r=>({...r,value:valueOf(r,metric)})),{label:"So sánh "+metricName,x:"symbol",bar:true,unit:rows.find(r=>r.unit)?.unit||""}),table(rows,[["Mã","symbol"],[metricName,r=>fmt(valueOf(r,metric))],["Kỳ",r=>periodLabel(r.period)],["Đơn vị",r=>term("unit",r.unit)],["Nguồn",r=>sourceLink(r.source_url,r.source?term("publisher",r.source):"Nguồn công bố")]])));return out;
}
