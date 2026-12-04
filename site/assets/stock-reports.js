import {get,listing} from "./api.js";
import {el,panel,state,fact,select,input,paged,table,sourceLink,chart,fmt,periodStamp} from "./components.js";
import {form,bankingBenchmarks} from "./pages.js";
import {amount,fold,periodLabel,quarters,term} from "./locale.js";
import {definitionCell} from "./glossary.js";
function infoColumns(dictionary,resource) {
  return [["Chỉ tiêu",r=>definitionCell(dictionary.find(resource,r))],["Kỳ",r=>periodLabel(r.period)],["Giá trị",r=>fmt(r.value)],["Đơn vị",r=>term("unit",r.unit)],["Phạm vi",r=>term("scope",r.scope)],["Ngày công bố",r=>periodLabel(r.published_at)],["Nguồn",r=>sourceLink(r.source_url)]];
}
function originalLinks(row) {
  const path="/api/v1/documents/"+encodeURIComponent(row.document_id)+"/"+encodeURIComponent(row.version)+"/pdf";
  if(row.pdf_path!==path)return null;
  return el("span",{},el("a",{href:path+"?preview=true",target:"_blank",rel:"noopener noreferrer"},"Xem PDF"),
    " · ",el("a",{href:path,download:""},"Tải PDF"));
}
const ocrLabels={native_text:"Có văn bản gốc",review_required:"Cần kiểm tra OCR"};
const refCols=[
  ["Tên tài liệu","title"],["Kỳ",r=>periodLabel(r.reference_period)],["Ngày công bố",r=>periodLabel(r.publication_date)],
  ["Loại",r=>term("report",r.report_type)],["Nhà phát hành",r=>term("publisher",r.publisher)],["Quyền sử dụng",r=>term("rights",r.rights_status)],
  ["OCR / văn bản",r=>ocrLabels[r.ocr_status]||"Chưa có OCR xác minh"],
  ["Tra cứu",r=>sourceLink(r.source_url,"Trang nhà phát hành")],["Tệp gốc",originalLinks],
  ["Ghi nguồn","attribution"],["Giấy phép",r=>sourceLink(r.license_url,"Điều khoản")]
];
const bySeries=r=>[r.code,r.unit,r.scope,r.definition_version||""].join(" · ");
function seriesPanel(title,resource,data,ctx,key,explanation) {
  const keys=data.definitions.map(bySeries), selected=keys.includes(ctx.filters[key])?ctx.filters[key]:keys[0];
  if (!keys.length) return panel(title,state(explanation));
  function label(row) {
    const entry=ctx.dictionary.find(resource,row);
    return [entry?.name_vi||row.code,term("scope",row.scope),term("unit",row.unit)].join(" · ");
  }
  const options=data.definitions.map(row=>[bySeries(row),label(row)]);
  const choose=select("Chuỗi biểu đồ",key,options,selected,e=>ctx.update({[key]:e.target.value}));
  const sample=data.definitions.find(r=>bySeries(r)===selected);
  const entry=ctx.dictionary.find(resource,sample);
  return panel(title,choose,definitionCell(entry),chart(data.items,{label:entry?.name_vi||title,unit:sample.unit}),paged(data.items,infoColumns(ctx.dictionary,resource)));
}
const viewWindow=(latest,years)=>{
  if(!latest||!years||!Number.isFinite(periodStamp(latest)))return "";
  const date=new Date(periodStamp(latest));date.setUTCFullYear(date.getUTCFullYear()-Number(years));return date.toISOString().slice(0,10);
};
async function loadWindow(resource,symbol,start,picked,seed,signal) {
  if(!seed.items.length)return {items:[],truncated:false,definitions:[]};
  const catalog=await get("financial-series",{symbol,resource},signal);
  const definitions=catalog.items;
  const sample=catalog.items.find(row=>bySeries(row)===picked)||catalog.items[0];
  if(!sample)return {items:[],truncated:false,definitions};
  const selected=await listing(resource,{symbol,start,code:sample.code,scope:sample.scope,definition_version:sample.definition_version},signal,3000);
  return {items:selected.items.filter(r=>bySeries(r)===bySeries(sample)),truncated:selected.items.length<selected.total,definitions};
}
export async function stock(ctx) {
  const f=ctx.filters,s=ctx.signal,banks=(await listing("banks",{},s,100)).items;
  const selected=banks.find(b=>b.symbol===f.symbol)||banks[0];
  const symbol=selected?.symbol;
  ctx.controls(form(ctx,[select("Ngân hàng","symbol",banks.map(r=>[r.symbol,r.name?r.symbol+" · "+r.name:r.symbol]),symbol),
    select("Khoảng lịch sử","years",[["1","1 năm"],["3","3 năm"],["5","5 năm"],["10","10 năm"]],f.years||"1")]));
  if(!symbol)return [state("Danh mục ngân hàng chưa có dữ liệu.")];
  const [quotePage,latest,financial,ratios,valuation,events,benchmarks]=await Promise.all(
    ["quotes","prices","financials","ratios","valuations","actions","benchmarks"].map(resource=>
      get(resource,{symbol:resource==="benchmarks"?undefined:symbol,limit:resource==="prices"?1:100,offset:0},s)));
  const start=viewWindow(latest.items[0]?.period,f.years||"1");
  const priceTask=loadWindow("prices",symbol,start,f.priceCode,latest,s);
  const valStart=viewWindow(valuation.items[0]?.period,f.years||"1");
  const [price,val,statements,ratioHistory]=await Promise.all([priceTask,loadWindow("valuations",symbol,valStart,f.valuationCode,valuation,s),
    loadWindow("financials",symbol,"",f.statementCode,financial,s),loadWindow("ratios",symbol,"",f.ratioCode,ratios,s)]);
  const q=quotePage.items.find(r=>/^(close|price|last_price)$/i.test(r.code||""))||quotePage.items[0];
  const stockStatus=q?.market_status==="historical_eod"?"Giá cuối phiên · "+periodLabel(q.period):term("status",q?.market_status||q?.freshness_status||(q?"UNVERIFIED":"SOURCE_UNAVAILABLE"));
  const quoteEntry=ctx.dictionary.find("quotes",q);
  const out=[el("div",{class:"facts"},fact("Ngân hàng",selected.name||symbol),fact("Báo giá mới nhất",q?el("span",{},amount(q.value,q.unit),definitionCell(quoteEntry)):"Chưa có"),fact("Trạng thái báo giá",stockStatus)),
    seriesPanel("Giá, khối lượng và vốn hóa","prices",price,ctx,"priceCode","Chưa có lịch sử thị trường đủ quyền phát hành."),
    seriesPanel("Chỉ số tài chính","ratios",ratioHistory,ctx,"ratioCode","Chưa có chỉ số tài chính đã duyệt."),
    seriesPanel("Báo cáo tài chính theo kỳ","financials",statements,ctx,"statementCode","Chưa có số liệu BCTC đã xác nhận nguồn và phạm vi."),
    seriesPanel("Định giá theo kỳ","valuations",val,ctx,"valuationCode","Chưa có EPS, BVPS, P/E hoặc P/B đã duyệt."),
    panel("Sự kiện doanh nghiệp",paged(events.items,infoColumns(ctx.dictionary,"actions"),"Chưa có sự kiện đã được xác minh."))];
  for(const data of [price,val])if(data.truncated)out.push(state("Dữ liệu vượt giới hạn 3.000 quan sát cho một chuỗi. Chọn cửa sổ ngắn hơn để xem trọn kỳ."));
  const benchmarkCols=[["Chỉ tiêu",r=>definitionCell(ctx.dictionary.find("benchmarks",r))],["Kỳ",r=>periodLabel(r.period)],["Phương pháp",r=>term("method",r.method)],["Giá trị",r=>fmt(r.value)],["Đơn vị",r=>term("unit",r.unit)],["Cỡ mẫu","sample_size"]];
  const banking=benchmarks.items.filter(r=>bankingBenchmarks.has(r.code.toUpperCase()));
  out.push(panel("Chỉ tiêu đại diện mẫu ngân hàng",paged(banking,benchmarkCols,"Chưa có chỉ tiêu đại diện mẫu đủ điều kiện công bố.")));
  const valuations=benchmarks.items.filter(r=>["PE","PB"].includes(r.code.toUpperCase()));
  if (valuations.length) out.push(panel("Trung vị định giá của mẫu",paged(valuations,benchmarkCols)));
  const quality=await get("financial-quality",{symbol,limit:16},s);
  if(quality.total)out.push(panel("Giá trị còn thiếu hoặc chờ xác minh",paged(quality.items,[["Chỉ tiêu",r=>definitionCell(ctx.dictionary.find(r.resource,r))],["Kỳ",r=>periodLabel(r.period)],["Phạm vi",r=>term("scope",r.scope)],["Lý do",r=>term("reason",r.missing_reason)]],undefined,"Các bản ghi mới nhất trong "+fmt(quality.total)+" trường hợp.")));
  const bankReports=(await listing("reports",{symbol},s,100)).items.filter(r=>(r.symbol||r.bank_code)===symbol);
  out.push(panel("Tài liệu của ngân hàng",paged(bankReports,refCols,"Chưa có báo cáo công khai đã gắn với mã "+symbol+".")));
  return out;
}
function quarter(period) {
  const s=String(period||"");
  const q=s.match(/^\d{4}[- ]?Q([1-4])/i);
  if(q)return q[1];
  const m=/^\d{4}-(0[1-9]|1[0-2])(?:$|-)/.exec(s);
  return m?String(Math.ceil(Number(m[1])/3)):"";
}
function driveOriginals(signal) {
  const content=el("div"),search=el("input",{type:"search","aria-label":"Tìm tệp theo tên hoặc đường dẫn"});
  const kind=el("select",{"aria-label":"Định dạng tệp"},el("option",{value:""},"Tất cả định dạng"),
    el("option",{value:"pdf"},"PDF gốc"),el("option",{value:"ocr"},"Văn bản OCR"));
  const filters=el("form",{class:"filter-grid",onsubmit:e=>{e.preventDefault();load(0);}},
    kind,search,el("button",{type:"submit"},"Tìm tệp"));
  const details=el("details",{class:"panel"},el("summary",{},"Kho PDF và OCR nội bộ trên Azure"),filters,content);
  let version=0, loaded=false;
  async function load(offset) {
    const current=++version;
    content.replaceChildren(state("Đang nạp danh mục bản gốc…"));
    try {
      const data=await get("team/drive-originals",{kind:kind.value,search:search.value,offset,limit:25},signal);
      if(signal.aborted || current!==version)return;
      const back=el("button",{type:"button",onclick:()=>load(offset-25)},"Trang trước");
      const next=el("button",{type:"button",onclick:()=>load(offset+25)},"Trang sau");
      back.disabled=offset===0;next.disabled=offset+data.items.length>=data.total;
      content.replaceChildren(table(data.items,[["Đường dẫn","path"],["Phiên bản","version"],
        ["Dung lượng",r=>fmt(r.size)+" byte"],["Bản gốc",r=>el("a",{
          href:"/api/v1/team/drive-originals/"+encodeURIComponent(data.manifest_sha256)+"/"+encodeURIComponent(r.drive_file_id),
          download:""},"Tải "+(r.mime_type==="application/pdf"?"PDF":"văn bản OCR"))]],
        "Chưa có bản gốc phù hợp trong ấn bản đã phát hành."),
        el("div",{class:"pager"},back,el("span",{},fmt(data.total)+" tệp"),next));
    } catch {
      if(!signal.aborted && current===version)content.replaceChildren(state("Chưa thể nạp kho bản gốc.","error"),
        el("button",{type:"button",onclick:()=>load(offset)},"Thử lại"));
    }
  }
  details.addEventListener("toggle",()=>{if(details.open && !loaded){loaded=true;load(0);}});
  return details;
}

export async function reports(ctx) {
  const f=ctx.filters,s=ctx.signal;
  const [catalog,banks]=await Promise.all([listing("reports",{},s,2000,500),listing("banks",{},s,100)]);
  const all=[["","Tất cả"]];
  function options(values,group){return [...all,...Array.from(new Set(values.filter(Boolean))).sort().map(v=>[v,group?term(group,v):v])];}
  const controls=[input("Tìm tiêu đề, đơn vị","search",f.search||""),select("Ngân hàng","symbol",[...all,...banks.items.map(r=>[r.symbol,r.symbol])],f.symbol||""),
    select("Năm tham chiếu","year",options(catalog.items.map(r=>r.reference_period?.match(/^\d{4}/)?.[0])),f.year||""),
    select("Quý tham chiếu","quarter",[...all,...["1","2","3","4"].map(v=>[v,"Quý "+quarters[Number(v)-1]])],f.quarter||""),
    select("Loại báo cáo","type",options(catalog.items.map(r=>r.report_type),"report"),f.type||""),
    select("Nhà phát hành","publisher",options(catalog.items.map(r=>r.publisher),"publisher"),f.publisher||"")];
  ctx.controls(form(ctx,controls));
  const needle=fold(f.search);
  const rows=catalog.items.filter(r=>(!f.symbol||r.symbol===f.symbol||r.bank_code===f.symbol)&&
    (!f.year||String(r.reference_period).startsWith(f.year))&& (!f.quarter||quarter(r.reference_period)===f.quarter)&&
    (!f.type||r.report_type===f.type)&&(!f.publisher||r.publisher===f.publisher)&&
    [r.title,r.publisher,r.report_type,term("report",r.report_type),term("publisher",r.publisher)].some(v=>fold(v).includes(needle)));
  return [...(ctx.cloudResearch?[driveOriginals(s)]:[]),panel("Danh mục tài liệu",paged(rows,refCols,"Không có tài liệu đáp ứng bộ lọc.",fmt(rows.length)+" ấn bản phù hợp"+(catalog.total>catalog.items.length?" trong "+fmt(catalog.items.length)+" ấn bản đã nạp":"")))];
}
