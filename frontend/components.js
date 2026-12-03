const number = new Intl.NumberFormat("vi-VN",{maximumFractionDigits:6});
export const numeric = v => v !== null && v !== undefined && v !== "" && Number.isFinite(Number(v));
export const fmt = value => numeric(value) ? number.format(Number(value)) : "—";
export function el(tag, props={}, ...children) {
  const node=document.createElement(tag);
  for(const [key,value] of Object.entries(props)) {
    if(key==="class") node.className=value;
    else if(key.startsWith("on") && typeof value==="function") node.addEventListener(key.slice(2),value);
    else if(value!==null && value!==undefined) node.setAttribute(key,String(value));
  }
  node.append(...children.flat().filter(v=>v!==null && v!==undefined));
  return node;
}
export const panel=(title,...children)=>el("section",{class:"panel"},el("h2",{},title),...children);
export const state=(message,type="quiet")=>el("p",{class:"state "+type,role:type==="error"?"alert":"status"},message);
export const fact=(label,value)=>el("div",{class:"fact"},el("small",{},label),el("strong",{},value??"—"));
export function select(label,name,options,value,onchange) {
  const input=el("select",{name,"aria-label":label,class:"wide",onchange});
  options.forEach(([v,title])=>input.append(el("option",{value:v},title||v)));
  input.value=value;
  return el("label",{},label,input);
}
export function input(label,name,value,type="text") {
  return el("label",{},label,el("input",{name,value,type,"aria-label":label,step:type==="number"?"any":null}));
}
export function sourceLink(url,label="Nguồn công bố") {
  try {
    const link=new URL(url);
    if(["https:","http:"].includes(link.protocol)) return el("a",{href:link.href,target:"_blank",rel:"noopener noreferrer"},label);
  } catch {}
  return "—";
}
export function table(rows,columns,empty="Chưa có dữ liệu đã phát hành.",caption="") {
  if(!rows.length) return state(empty);
  const t=el("table");
  if(caption) t.append(el("caption",{},caption));
  t.append(el("thead",{},el("tr",{},columns.map(([label])=>el("th",{scope:"col"},label)))));
  const body=el("tbody");
  for(const row of rows) body.append(el("tr",{},columns.map(([,field])=>{
    const value=typeof field==="function"?field(row):row[field];
    return el("td",{},value===null || value===undefined || value===""?"—":value);
  })));
  t.append(body);
  return el("div",{class:"table-scroll",tabindex:"0","aria-label":caption||"Bảng dữ liệu"},t);
}
export function paged(rows,columns,empty,caption="",pageSize=12) {
  let page=0;
  const container=el("div");
  function draw() {
    container.replaceChildren(table(rows.slice(page*pageSize,(page+1)*pageSize),columns,empty,caption));
    if(rows.length<=pageSize)return;
    const prev=el("button",{type:"button",onclick:()=>{page--;draw();}},"Trước");
    const next=el("button",{type:"button",onclick:()=>{page++;draw();}},"Sau");
    prev.disabled=page===0;next.disabled=(page+1)*pageSize>=rows.length;
    container.append(el("div",{class:"pager"},prev,el("span",{},"Trang "+(page+1)+"/"+Math.ceil(rows.length/pageSize)),next));
  }
  draw();
  return container;
}
const NS="http://www.w3.org/2000/svg";
function svg(tag,attrs,text) {
  const node=document.createElementNS(NS,tag);
  for(const [key,value] of Object.entries(attrs))node.setAttribute(key,String(value));
  if(text!==undefined)node.textContent=text;
  return node;
}
export function periodStamp(period) {
  const s=String(period);
  const q=/^(\d{4})-?Q([1-4])$/i.exec(s);
  if(q)return Date.UTC(Number(q[1]),3*(Number(q[2])-1),1);
  if(/^\d{4}$/.test(s))return Date.UTC(Number(s),0,1);
  if(/^\d{4}-\d{2}$/.test(s))return Date.parse(s+"-01T00:00:00Z");
  return Date.parse(s);
}
export const chartStyle = {width:740,height:225,left:95,right:20,top:20,bottom:38};
export function chart(rows,{label,x="period",y="value",unit="",bar=false,frequency=""}={}) {
  const points=rows.filter(r=>numeric(r[y])&&(bar||Number.isFinite(periodStamp(r[x]))))
    .map(r=>({label:String(r[x]),x:bar?0:periodStamp(r[x]),y:Number(r[y])}));
  if(!points.length)return state("Chưa có quan sát hợp lệ cho biểu đồ này.");
  if(!bar)points.sort((a,b)=>a.x-b.x);
  const c=chartStyle,W=c.width,H=c.height;
  const graph=svg("svg",{viewBox:"0 0 "+W+" "+H,role:"img","aria-label":label});
  graph.append(svg("title",{},label));
  const values=points.map(p=>p.y);
  const low=bar?Math.min(0,...values):Math.min(...values), high=bar?Math.max(0,...values):Math.max(...values);
  const ys=v=>high===low?(H-c.bottom+c.top)/2:c.top+(high-v)*(H-c.bottom-c.top)/(high-low);
  const width=W-c.left-c.right;
  const xs=(p,i)=>bar?c.left+(i+.5)*width/points.length:
    points[0].x===points.at(-1).x?c.left+width/2:c.left+(p.x-points[0].x)*width/(points.at(-1).x-points[0].x);
  for(const y of new Set([low,(low+high)/2,high]))graph.append(svg("line",{x1:c.left,x2:W-c.right,y1:ys(y),y2:ys(y),class:"grid"}),svg("text",{x:c.left-7,y:ys(y)+4,"text-anchor":"end"},fmt(y)));
  const stepDays={A:367,Q:93,M:32,W:8}[frequency];
  let path="";
  points.forEach((p,i)=>{
    const left=xs(p,i),top=ys(p.y);
    const gap=!i || !stepDays || p.x-points[i-1].x>stepDays*86400000;
    path+=(gap?"M":"L")+left+","+top+" ";
    const mark=bar?svg("rect",{class:"bar",x:left-width/points.length*.3,y:Math.min(top,ys(0)),width:width/points.length*.6,height:Math.max(Math.abs(top-ys(0)),1)}):svg("circle",{class:"point",cx:left,cy:top,r:points.length>80?1.35:3.1});
    mark.append(svg("title",{},p.label+" · "+fmt(p.y)+" "+unit));graph.append(mark);
    if(bar || i===0 || i===points.length-1)graph.append(svg("text",{x:left,y:H-12,"text-anchor":bar?"middle":i===0?"start":"end"},p.label));
  });
  if(!bar)graph.prepend(svg("path",{class:"trace",d:path}));
  return el("figure",{},graph,el("figcaption",{},[unit,points.length+(bar?" ngân hàng":" quan sát")].filter(Boolean).join(" · ")));
}
