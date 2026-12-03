import {get,listing} from "./api.js";
import {el,panel,state,fact,select,input,paged,sourceLink,chart,fmt,periodStamp} from "./components.js";
import {form} from "./pages.js";
const infoColumns=[["Chỉ tiêu","code"],["Kỳ","period"],["Giá trị",r=>fmt(r.value)],["Đơn vị","unit"],["Phạm vi","scope"],["Ngày công bố","published_at"],["Nguồn",r=>sourceLink(r.source_url)]];
function originalLinks(row) {
  const path="/api/v1/documents/"+encodeURIComponent(row.document_id)+"/"+encodeURIComponent(row.version)+"/pdf";
  if(row.pdf_path!==path)return null;
  return el("span",{},el("a",{href:path+"?preview=true",target:"_blank",rel:"noopener noreferrer"},"Xem PDF"),
    " · ",el("a",{href:path,download:""},"Tải PDF"));
}
const ocrLabels={native_text:"Có văn bản gốc",review_required:"Cần kiểm tra OCR"};
const refCols=[
  ["Tên tài liệu","title"],["Kỳ","reference_period"],["Ngày công bố","publication_date"],
  ["Loại","report_type"],["Đơn vị","publisher"],["Quyền","rights_status"],
  ["OCR / văn bản",r=>ocrLabels[r.ocr_status]||"Chưa có OCR xác minh"],
  ["Tra cứu",r=>sourceLink(r.source_url,"Trang nhà phát hành")],["Tệp gốc",originalLinks],
  ["Ghi nguồn","attribution"],["Giấy phép",r=>sourceLink(r.license_url,"Điều khoản")]
];
const bySeries=r=>[r.code,r.unit,r.scope,r.definition_version||""].join(" · ");
const groups=rows=>[...new Set(rows.map(bySeries))].sort();
function seriesPanel(title,rows,ctx,key,explanation,definitions=groups(rows)) {
  const keys=definitions,selected=keys.includes(ctx.filters[key])?ctx.filters[key]:keys[0];
  const filtered=rows.filter(r=>bySeries(r)===selected);
  const choose=select("Chuỗi biểu đồ",key,keys.map(k=>[k,k]),selected,e=>ctx.update({[key]:e.target.value}));
  return panel(title,...(keys.length?[choose,chart(filtered,{label:title,unit:filtered[0]?.unit,frequency:filtered[0]?.frequency}),paged(rows,infoColumns)]:[state(explanation)]));
}
const viewWindow=(latest,years)=>{
  if(!latest||!years||!Number.isFinite(periodStamp(latest)))return "";
  const date=new Date(periodStamp(latest));date.setUTCFullYear(date.getUTCFullYear()-Number(years));return date.toISOString().slice(0,10);
};
async function loadWindow(resource,symbol,start,picked,seed,signal) {
  if(!seed.items.length)return {items:[],truncated:false,definitions:[]};
  const catalog=await get("financial-series",{symbol,resource},signal);
  const definitions=catalog.items.map(bySeries);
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
  const stockStatus=q?.market_status==="historical_eod"?"END_OF_DAY · "+q.period:q?.market_status||q?.freshness_status||(q?"Chưa xác định độ trễ":"SOURCE_UNAVAILABLE");
  const out=[el("div",{class:"facts"},fact("Ngân hàng",selected.name||symbol),fact("Báo giá mới nhất",q?q.code+" · "+fmt(q.value)+" "+q.unit:"Chưa có"),fact("Trạng thái báo giá",stockStatus)),
    seriesPanel("Giá, khối lượng và vốn hóa",price.items,ctx,"priceCode","Chưa có lịch sử thị trường đủ quyền phát hành.",price.definitions),
    seriesPanel("Chỉ số tài chính",ratioHistory.items,ctx,"ratioCode","Chưa có chỉ số tài chính đã duyệt.",ratioHistory.definitions),
    seriesPanel("Báo cáo tài chính theo kỳ",statements.items,ctx,"statementCode","Chưa có số liệu BCTC đã xác nhận nguồn và phạm vi.",statements.definitions),
    seriesPanel("Định giá theo kỳ",val.items,ctx,"valuationCode","Chưa có EPS, BVPS, P/E hoặc P/B đã duyệt.",val.definitions),
    panel("Sự kiện doanh nghiệp",paged(events.items,infoColumns,"Chưa có sự kiện đã được xác minh."))];
  for(const data of [price,val])if(data.truncated)out.push(state("Dữ liệu vượt giới hạn 3.000 quan sát cho một chuỗi. Chọn cửa sổ ngắn hơn để xem trọn kỳ."));
  out.push(panel("Benchmark nhóm ngân hàng",paged(benchmarks.items,[["Chỉ tiêu","code"],["Kỳ","period"],["Phương pháp","method"],["Giá trị",r=>fmt(r.value)],["Đơn vị","unit"],["Cỡ mẫu","sample_size"]],"Chưa có benchmark nhóm đủ điều kiện công bố.")));
  const quality=await get("financial-quality",{symbol,limit:16},s);
  if(quality.total)out.push(panel("Giá trị còn thiếu hoặc chờ xác minh",paged(quality.items,[["Chỉ tiêu","code"],["Kỳ","period"],["Phạm vi","scope"],["Lý do","missing_reason"]],undefined,"Các bản ghi mới nhất trong "+quality.total+" trường hợp.")));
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
export async function reports(ctx) {
  const f=ctx.filters,s=ctx.signal;
  const [catalog,banks]=await Promise.all([listing("reports",{},s,500),listing("banks",{},s,100)]);
  const all=[["","Tất cả"]];
  function options(values){return [...all,...Array.from(new Set(values.filter(Boolean))).sort().map(v=>[v,v])];}
  const controls=[input("Tìm tiêu đề, đơn vị","search",f.search||""),select("Ngân hàng","symbol",[...all,...banks.items.map(r=>[r.symbol,r.symbol])],f.symbol||""),
    select("Năm tham chiếu","year",options(catalog.items.map(r=>r.reference_period?.match(/^\d{4}/)?.[0])),f.year||""),
    select("Quý tham chiếu","quarter",[...all,...["1","2","3","4"].map(v=>[v,"Quý "+v])],f.quarter||""),
    select("Loại báo cáo","type",options(catalog.items.map(r=>r.report_type)),f.type||""),
    select("Nhà phát hành","publisher",options(catalog.items.map(r=>r.publisher)),f.publisher||"")];
  ctx.controls(form(ctx,controls));
  const term=(f.search||"").toLocaleLowerCase("vi");
  const rows=catalog.items.filter(r=>(!f.symbol||r.symbol===f.symbol||r.bank_code===f.symbol)&&
    (!f.year||String(r.reference_period).startsWith(f.year))&& (!f.quarter||quarter(r.reference_period)===f.quarter)&&
    (!f.type||r.report_type===f.type)&&(!f.publisher||r.publisher===f.publisher)&&
    [r.title,r.publisher,r.report_type].some(v=>String(v||"").toLocaleLowerCase("vi").includes(term)));
  return [panel("Danh mục tài liệu",paged(rows,refCols,"Không có tài liệu đáp ứng bộ lọc.",rows.length+" ấn bản phù hợp"+(catalog.total>catalog.items.length?" trong "+catalog.items.length+" ấn bản đã nạp":"")))];
}
