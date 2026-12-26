/* Shared catalogue format and selection logic, matching KB Kort & Atlas QGIS. */
(function(root) {
"use strict";
const DETAIL={
 sted:[1,1e6,"Sted"],lokalt:[1,250000,"Lokalt kort"],omraade:[5000,6e6,"Område"],
 region:[50000,20e6,"Større område"],land:[500000,150e6,"Land"],kontinent:[2e6,Infinity,"Kontinent / ocean"]
};
const rank={lokalt:0,sted:1,omraade:2,region:3,land:4,kontinent:5};
const norm=v=>String(v??"").normalize("NFKC").toLowerCase().trim().replace(/\s+/g," ");
const str=v=>typeof v==="string"?v:"";
const ratio=n=>"1:"+Math.round(n).toLocaleString("da-DK");
const year=v=>{const m=String(v??"").match(/(?:^|[^0-9?])([0-9][0-9?]{3})(?![0-9])/);return m?Number(m[1].replace(/\?/g,"0")):null;};
const collator=new Intl.Collator("da",{sensitivity:"base"});
function parseCatalog(obj) {
 if(!obj||obj.format!=="kb-kort-atlas"||obj.schema!==1||!Array.isArray(obj.records))throw Error("Ukendt katalogformat. Eksportér kataloget fra QGIS-pluginet.");
 const records=[],seen=new Set();
 for(const r of obj.records){
  if(!r||!/^object\d+$/.test(r.id)||seen.has(r.id)||!Array.isArray(r.refs))throw Error("Kataloget indeholder et ugyldigt eller gentaget KB-id.");
  seen.add(r.id);
  const c={id:r.id,title:str(r.title)||r.id,date:str(r.date),geographic:str(r.geographic),topics:str(r.topics),
   thumbnail:str(r.thumbnail),url:str(r.url),scales:Array.isArray(r.scales)?r.scales.map(Number).filter(x=>Number.isSafeInteger(x)&&x>0&&x<=1e9):[],
   scale_text:str(r.scale_text),genre:str(r.genre),creators:str(r.creators),rights:str(r.rights),image:str(r.image),refs:[]};
  for(const p of r.refs){
   if(!Array.isArray(p)||p.length<8||!Number.isFinite(p[0])||!Number.isFinite(p[1])||
      p[0]<-180||p[0]>180||p[1]<-90||p[1]>90||!Object.hasOwn(DETAIL,p[2]))throw Error("Ugyldig geografisk reference.");
   c.refs.push({lon:p[0],lat:p[1],kind:p[2],place:str(p[3]),country:str(p[4]),review:p[5]===true,code:str(p[6]),explanation:str(p[7]),source:str(p[8])});
  }
  if(!c.refs.length)continue;
  c.search=norm([c.title,c.date,c.geographic,c.topics,c.id,c.genre,c.creators,...c.refs.map(p=>p.place)].join(" "));
  c.scales.sort((a,b)=>a-b);c.year=year(c.date);
  c.localGenre=/\b(matrikelkort|matrikelplan|car[r]?é.planer|kvarter|bygningsplan|grundplan|grundrids|grundtrÿß|sognekort|landsbykort)\b/u.test(norm([c.title,c.topics,c.genre].join(" ")));
  records.push(c);
 }
 if(!records.length)throw Error("Kataloget indeholder ingen kort med geografiske referencer.");
 return {records,info:obj.info||{},created:str(obj.created_utc)};
}
const kind=(r,c)=>r.kind==="sted"&&c.localGenre?"lokalt":r.kind;
function scaleAt(lat,zoom) {
 // 96 dpi nominal CSS pixel. Web Mercator ground resolution depends on latitude.
 return Math.max(1,156543.03392804097*Math.cos(Math.min(85.05112878,Math.abs(lat))*Math.PI/180)/2**zoom/(0.0254/96));
}
function select(cards,inside,scale,query="",distance=()=>0){
 const s=Math.max(1,Number(scale)),terms=norm(query).split(" ").filter(Boolean),out=[];
 for(const c of cards){
  if(terms.length&&!terms.every(t=>c.search.includes(t)))continue;
  const refined=new Set(c.refs.filter(r=>!["land","kontinent"].includes(r.kind)&&r.country).map(r=>r.country));
  let local=c.refs.filter(r=>!(r.kind==="land"&&refined.has(r.country))&&inside(r));
  local=local.filter(r=>!["land","kontinent"].includes(r.kind)||s>=DETAIL[r.kind][0]);
  if(!local.length)continue;
  const scales=c.scales.filter(d=>s/10<=d&&d<=s*10);
  if(c.scales.length&&!scales.length)continue;
  if(!c.scales.length) local=local.filter(r=>DETAIL[kind(r,c)][0]<=s&&s<=DETAIL[kind(r,c)][1]);
  if(!local.length)continue;
  local.sort((a,b)=>rank[kind(a,c)]-rank[kind(b,c)]||Number(a.review)-Number(b.review)||distance(a)-distance(b));
  const ref=local[0]; const closest=scales.length?Math.min(...scales.map(d=>Math.abs(Math.log10(d/s)))):3;
  out.push({card:c,ref,refs:local,relevance:[scales.length?0:1,closest,rank[kind(ref,c)],Number(ref.review),distance(ref)]});
 }
 out.sort((a,b)=>{for(let i=0;i<5;i++){const diff=a.relevance[i]-b.relevance[i];if(diff)return diff;}return collator.compare(a.card.title,b.card.title)||a.card.id.localeCompare(b.card.id);});
 return out;
}
function sortResults(rows,mode){
 if(!mode||mode==="relevance")return rows.slice();
 const [field,direction]=mode.split("-"),sign=direction==="desc"?-1:1;
 return rows.slice().sort((a,b)=>{
  const x=field==="date"?a.card.year:field==="scale"?a.card.scales[0]??null:a.card.title;
  const y=field==="date"?b.card.year:field==="scale"?b.card.scales[0]??null:b.card.title;
  if(x==null)return y==null?0:1;if(y==null)return -1;
  return sign*(field==="title"?collator.compare(x,y):x-y);
 });
}
function viewportContains(dx,dy,width,height) {
 return Math.abs(dx)<=width/2 && Math.abs(dy)<=height/2;
}
function wrapDelta(x,world){return ((x+world/2)%world+world)%world-world/2;}
function kbUrl(value,host){
 try{const u=new URL(value);if(!["http:","https:"].includes(u.protocol)||u.hostname!==host||u.username||u.password||!["","80","443"].includes(u.port))return "";
  u.protocol="https:";u.port="";u.hash="";return u.href;
 }catch{return "";}
}
function thumbnail(c){return kbUrl(c.thumbnail,"kb-images.kb.dk");}
function catalogLink(c){return kbUrl(c.url,"digitalesamlinger.kb.dk")||"https://digitalesamlinger.kb.dk/maps/kortsa/2012/jul/kortatlas/"+c.id+"/da";}
function imageLink(c){
 let link=kbUrl(c.image,"kb-images.kb.dk");
 if(link&&/\/full\/full\/0\/native\.jpg$/i.test(new URL(link).pathname))return link;
 link=thumbnail(c);if(!link)return "";
 const u=new URL(link);if(!/\/full\/[^/]+\/0\/native\.jpg$/i.test(u.pathname))return "";
 u.pathname=u.pathname.replace(/\/full\/[^/]+\/0\/native\.jpg$/i,"/full/full/0/native.jpg");return u.href;
}
function scaleLabel(c,r){return c.scales.length?c.scales.slice(0,3).map(ratio).join(" / ")+(c.scales.length>3?" …":""):DETAIL[kind(r,c)][2]+" · ukendt målestok";}
function freeRights(c){return c.rights.trim()==="Materialet er fri af ophavsret";}
const api={DETAIL,norm,ratio,year,parseCatalog,scaleAt,select,sortResults,viewportContains,wrapDelta,thumbnail,catalogLink,imageLink,scaleLabel,freeRights};
if(typeof module!=="undefined"&&module.exports)module.exports=api;else root.KBModel=api;
})(globalThis);
