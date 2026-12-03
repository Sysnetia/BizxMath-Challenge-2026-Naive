import {get,listing} from "./api.js";
import {el,panel,state,fact,select,input,sourceLink,paged,table,chart,fmt,numeric,periodStamp} from "./components.js";

export const titles={macro:"Kinh tế vĩ mô",industry:"Ngành ngân hàng",screener:"Sàng lọc và so sánh ngân hàng",stock:"Phân tích cổ phiếu",reports:"Thư viện báo cáo"};
export const dependencies={
  macro:["indicators","observations","freshness"],industry:["indicators","industry","benchmarks"],
  screener:["banks","screener","compare"],stock:["banks","quotes","prices","financials","ratios","valuations","reports","actions","benchmarks"],
  reports:["reports"]
};
const all=["","Tất cả"];
const unique=values=>Array.from(new Set(values.filter(v=>v!=null && v!==""))).sort().map(v=>[v,v]);
const bankOptions=rows=>rows.map(r=>[r.symbol,r.name&&r.name!==r.symbol?r.symbol+" · "+r.name:r.symbol]);
const known=(items,value)=>items.some(item=>item[0]===value);
export function form(ctx,fields,read) {
  const msg=el("span",{role:"alert"});
  const form=el("form",{class:"filters"},fields,el("button",{class:"primary",type:"submit"},"Áp dụng"),msg);
  form.onsubmit=e=>{
    e.preventDefault();
    const values=Object.fromEntries(new FormData(form));
    if([values.start,values.end].some(value=>value && !Number.isFinite(periodStamp(value)))){
      msg.textContent="Nhập kỳ dạng YYYY, YYYY-Qn, YYYY-MM hoặc YYYY-MM-DD.";return;
    }
    if(values.start&&values.end && periodStamp(values.start)>periodStamp(values.end)){
      msg.textContent="Kỳ đầu phải sớm hơn hoặc bằng kỳ cuối.";return;
    }
    ctx.update({...values,...read?.(form),offset:0});
  };
  return form;
}
function dates(f) {
  return [input("Từ kỳ","start",f.start||""),input("Đến kỳ","end",f.end||"")];
}
const observationColumns=[["Kỳ","period"],["Giá trị",r=>fmt(r.value)],["Đơn vị","unit"],["Nguồn",r=>sourceLink(r.source_url,r.source)],["Tần suất","frequency"],["Kiểm định","validation_status"]];
const headerFacts=(...children)=>el("div",{class:"facts"},children);
function pageNav(ctx,offset,length,total,step) {
  const back=el("button",{type:"button",onclick:()=>ctx.update({offset:Math.max(0,offset-step)})},"Kỳ mới hơn");
  const next=el("button",{type:"button",onclick:()=>ctx.update({offset:offset+step})},"Kỳ cũ hơn");
  back.disabled=offset===0;next.disabled=offset+length>=total;
  return el("div",{class:"pager"},back,el("span",{},total?String(offset+1)+"–"+(offset+length)+" / "+total:"0 quan sát"),next);
}
export async function overview(ctx) {
  const industry=ctx.page==="industry", f=ctx.filters, signal=ctx.signal;
  let catalog=(await listing("indicators",{},signal,400)).items;
  if(industry) {
    catalog=catalog.filter(r=>/banking_system|banking|ngân hàng/i.test([r.scope,r.category,r.code].join(" ")));
  }
  const frequencies=unique(catalog.map(r=>r.frequency));
  const selected=typeof f.frequency==="string"?f.frequency:"";
  const filtered=catalog.filter(r=>!selected||r.frequency===selected);
  const codes=filtered.map(r=>[r.code,r.name||r.code]);
  const code=known(codes,f.code)?f.code:codes[0]?.[0];
  const codeSelect=select("Chỉ tiêu","code",codes,code);
  const frequencySelect=select("Tần suất","frequency",[all,...frequencies],selected,e=>ctx.update({frequency:e.target.value,code:"",offset:0}));
  ctx.controls(form(ctx,[frequencySelect,codeSelect,...dates(f)]));
  const offset=Number(f.offset)||0, step=100;
  const source=industry?"industry":"observations";
  const [data,bench]=await Promise.all([
    code?get(source,{code,start:f.start,end:f.end,frequency:selected,offset,limit:step},signal):{items:[],total:0},
    industry?listing("benchmarks",{start:f.start,end:f.end},signal,2000):null
  ]);
  const selectedMeta=filtered.find(i=>i.code===code)||{};
  const rows=data.items;
  const latest=rows[0]||{};
  const chartTitle=industry?"Thống kê toàn hệ thống":"Diễn biến theo kỳ";
  const out=[headerFacts(fact(offset?"Giá trị đầu trang":"Giá trị cuối khoảng lọc",latest.value==null?"—":fmt(latest.value)+" "+latest.unit),fact("Kỳ quan sát",latest.period),fact("Độ mới của chuỗi",selectedMeta.freshness_status||latest.freshness_status||"Chưa có đánh giá")),
    panel(chartTitle,chart(rows,{label:chartTitle,unit:latest.unit,frequency:latest.frequency}),pageNav(ctx,offset,rows.length,data.total,step)),
    panel("Các quan sát",paged(rows,observationColumns,"Không có quan sát trong khoảng đã chọn."))];
  if(bench){
    const key=r=>[r.code,r.method,r.scope,r.unit].join(" · ");
    const keys=unique(bench.items.map(key));
    const selected=known(keys,f.benchmark)?f.benchmark:keys[0]?.[0];
    const rows=bench.items.filter(r=>key(r)===selected);
    const content=keys.length?[select("Chỉ tiêu, phương pháp và phạm vi","benchmark",keys,selected,e=>ctx.update({benchmark:e.target.value})),
      chart(rows,{label:"Lịch sử benchmark mẫu",unit:rows[0]?.unit}),
      paged(rows,[["Chỉ tiêu","code"],["Kỳ","period"],["Phương pháp","method"],["Giá trị",r=>fmt(r.value)],["Đơn vị","unit"],["Ngân hàng hợp lệ",r=>r.sample_size??r.sample_count],["Phạm vi","scope"]])]:
      [state("Chưa có benchmark của mẫu được duyệt phát hành.")];
    out.push(panel("Benchmark mẫu 27 ngân hàng",...content));
  }
  return out;
}
const metricNames={roe:"ROE",roa:"ROA",nim:"NIM",nim_reported:"NIM công bố",npl:"NPL",casa:"CASA",cir:"CIR",credit_growth:"Tăng trưởng tín dụng",deposit_growth:"Tăng trưởng tiền gửi",pe:"P/E",pb:"P/B",market_cap:"Vốn hóa"};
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
  const metric=Object.hasOwn(metricNames,f.metric)?f.metric:"roe";
  const [master,screen]=await Promise.all([listing("banks",{},signal,100),listing("screener",{code:metric},signal,1000)]);
  const banks=master.items.filter(r=>r.symbol);

  const picks=(f.symbols||"").split(",").filter(s=>banks.some(b=>b.symbol===s));
  const checks=el("fieldset",{},el("legend",{},"Mã so sánh"),el("div",{class:"bank-picks"},banks.map(r=>{
    const check=el("input",{type:"checkbox",name:"pick",value:r.symbol});
    check.checked=picks.includes(r.symbol);
    return el("label",{},check,r.symbol);
  })));
  const found=rowsForMetric(screen.items,metric,f.definition);
  const screenMap=new Map(found.rows.map(r=>[symbolName(r),r]));
  const definitions=found.definitions.length?[select("Kỳ, phạm vi và đơn vị","definition",found.definitions.map(d=>[d,d]),found.chosen)]:[];
  const optional={period:"Kỳ",unit:"Đơn vị",scope:"Phạm vi",definition_version:"Định nghĩa",published_at:"Ngày công bố"};
  const visible=(f.columns??"period,unit").split(",").filter(k=>Object.hasOwn(optional,k));
  const columns=el("fieldset",{},el("legend",{},"Cột hiển thị"),Object.entries(optional).map(([k,v])=>{
    const c=el("input",{type:"checkbox",name:"col",value:k});c.checked=visible.includes(k);return el("label",{},c,v);
  }));
  ctx.controls(form(ctx,[input("Tìm ngân hàng","search",f.search||""),select("Chỉ số xếp hạng","metric",Object.entries(metricNames),metric),
    input("Ngưỡng tối thiểu","min",f.min||"","number"),input("Ngưỡng tối đa","max",f.max||"","number"),select("Thứ tự","order",[["desc","Giảm dần"],["asc","Tăng dần"]],f.order||"desc"),...definitions,checks,columns],
    node=>({symbols:new FormData(node).getAll("pick").join(","),pick:undefined,columns:new FormData(node).getAll("col").join(",")||"none",col:undefined})));
  const needle=(f.search||"").toLocaleLowerCase("vi");
  const filtered=banks.map(row=>({...row,...screenMap.get(row.symbol)}))
    .filter(r=>[r.symbol,r.name].some(s=>String(s||"").toLocaleLowerCase("vi").includes(needle)))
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
  const out=[panel("Danh sách ngân hàng",paged(filtered,[["Hạng",r=>rank.get(r.symbol)],["Mã",r=>el("a",{href:"#/stock?symbol="+encodeURIComponent(r.symbol)},r.symbol)],["Ngân hàng","name"],[metricNames[metric],r=>fmt(valueOf(r,metric))],...visible.map(k=>[optional[k],k])],"Không có ngân hàng đáp ứng bộ lọc."))];
  if(!comparable)out.push(state("Phạm vi BCTC chưa được xác minh. Giá trị từng ngân hàng được hiển thị riêng; xếp hạng và so sánh chờ xác nhận cùng phạm vi."));
  if(screen.total>screen.items.length)out.push(state("Một phần danh mục chưa được nạp. Xếp hạng áp dụng cho số liệu đang hiển thị."));
  if(!found.rows.length) out.push(state("Danh mục mã đã có. Các chỉ số xếp hạng đang chờ dữ liệu tài chính đủ điều kiện phát hành."));
  if(!comparable && picks.length)return out;
  if(!picks.length){out.push(panel("So sánh",state("Chọn các mã ngân hàng rồi áp dụng để so sánh.")));return out;}
  const comparison=(await listing("compare",{symbols:picks.join(","),code:metric,metric},signal,1000)).items;
  const set=rowsForMetric(comparison,metric,found.chosen);
  const comparisonMap=new Map(set.rows.filter(r=>(!found.chosen||set.chosen===found.chosen) && picks.includes(symbolName(r))).map(r=>[symbolName(r),r]));
  const rows=picks.map(symbol=>({symbol,...comparisonMap.get(symbol)}));
  out.push(panel("So sánh · "+metricNames[metric],chart(rows.map(r=>({...r,value:valueOf(r,metric)})),{label:"So sánh "+metricNames[metric],x:"symbol",bar:true,unit:rows.find(r=>r.unit)?.unit||""}),table(rows,[["Mã","symbol"],[metricNames[metric],r=>fmt(valueOf(r,metric))],["Kỳ","period"],["Đơn vị","unit"],["Nguồn","source"]])));return out;
}
