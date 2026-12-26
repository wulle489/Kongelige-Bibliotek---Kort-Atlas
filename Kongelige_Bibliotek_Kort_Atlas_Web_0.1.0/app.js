"use strict";
(() => {
const M=window.KBModel, $=id=>document.getElementById(id);
const state={records:[],rows:[],visibleRows:[],shown:0,markerFilter:null,selected:null,hasData:false,version:0};
const results=$("results"),scroll=$("result-scroll");
const BATCH=32, MAX_UNCOMPRESSED=160*1024*1024;
const localFile=location.protocol==="file:";
let map,markerLayer,updateTimer,thumbObserver,thumbQueue=[],activeImages=0, tileErrors=0;
function element(tag,className,text){const e=document.createElement(tag);if(className)e.className=className;if(text!==undefined)e.textContent=text;return e;}
function link(text,href,className="button secondary"){const a=element("a",className,text);a.href=href;a.target="_blank";a.rel="noopener noreferrer";return a;}
function openDialog(id){const d=$(id);if(!d.open)d.showModal();}
$("credits-button").onclick=()=>openDialog("credits-dialog");
$("rights-link").addEventListener("click",()=>{$("rights-dialog").close();});
async function decodeCatalog(buffer){
 const bytes=new Uint8Array(buffer);let raw;
 if(bytes[0]===31&&bytes[1]===139){
  if(!("DecompressionStream" in window))throw Error("Browseren kan ikke læse gzip. Brug en opdateret browser.");
  const reader=new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip")).getReader();
  let total=0;const chunks=[];
  try{for(;;){const {done,value}=await reader.read();if(done)break;total+=value.byteLength;if(total>MAX_UNCOMPRESSED)throw Error("Kataloget er for stort.");chunks.push(value);}}
  finally{await reader.cancel().catch(()=>{});}
  raw=await new Blob(chunks).text();
 }else{
  if(bytes.byteLength>MAX_UNCOMPRESSED)throw Error("Kataloget er for stort.");raw=new TextDecoder().decode(bytes);
 }
 return M.parseCatalog(JSON.parse(raw));
}
async function autoLoad(){
 const status=$("catalog-status");
 if(localFile){
  $("count").textContent="Katalog ikke indlæst";
  status.hidden=false;
  status.textContent="Åbn siden via Start_lokal_test.bat eller en HTTP(S)-adresse. Browseren kan ikke automatisk hente en lokal katalogfil med file://.";
  return;
 }
 try{
  const response=await fetch("./kb_katalog.json.gz");
  if(response.ok){
   applyCatalog(await decodeCatalog(await response.arrayBuffer()),false);return;
  }
  if(response.status!==404)throw Error("HTTP "+response.status+" fra hovedkataloget.");
  // A deliberately missing catalogue in a fresh test installation may use the demo.
  const demo=await fetch("./demo_katalog.json.gz");
  if(!demo.ok)throw Error("Kataloget mangler.");
  applyCatalog(await decodeCatalog(await demo.arrayBuffer()),true);
 }catch(e){
  $("count").textContent="Katalog kunne ikke indlæses";status.hidden=false;
  status.textContent="Kontrollér, at kb_katalog.json.gz ligger i samme mappe som index.html. "+(e.message||"");
 }
}
function applyCatalog(catalog,demo){
 state.records=catalog.records;state.hasData=true;state.markerFilter=null;state.selected=null;
 const status=$("catalog-status");status.hidden=!demo;
 if(demo)status.textContent="Prøvekatalog · "+catalog.records.length+" kort. Læg kb_katalog.json.gz ved siden af index.html.";
 refresh();
}
function initializeMap(){
 if(!window.L){$("count").textContent="Leaflet kunne ikke indlæses";$("map-error").hidden=false;$("map-error").textContent="Kunne ikke hente Leaflet. Kontrollér internetforbindelsen.";return false;}
 map=L.map("map",{preferCanvas:true,worldCopyJump:true,minZoom:2,maxZoom:19,zoomSnap:0.5}).setView([55.45,10.4],9);
 if(localFile){
  const notice=$("map-error");notice.hidden=false;
  notice.textContent="Start siden via Start_lokal_test.bat eller en HTTP(S)-adresse. OpenStreetMap kræver en gyldig webhenvisning.";
 }else{
 const tiles=L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",{
  maxZoom:19,maxNativeZoom:19,attribution:'© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  updateWhenIdle:true,keepBuffer:1,referrerPolicy:"strict-origin-when-cross-origin"
 }).addTo(map);
 tiles.on("tileerror",()=>{tileErrors++;if(tileErrors>=4){const notice=$("map-error");notice.hidden=false;notice.textContent="Baggrundskortet kunne ikke indlæses. Hvis OpenStreetMap svarer 403, kontrollér browserens Referer-header og adgang til tjenesten.";}});
 tiles.on("tileload",()=>{tileErrors=0;$("map-error").hidden=true;});
 }
 L.control.scale({imperial:false,position:"bottomleft"}).addTo(map);
 markerLayer=L.layerGroup().addTo(map);
 map.on("moveend zoomend",schedule);
 new ResizeObserver(()=>{map.invalidateSize({pan:false});schedule();}).observe($("map"));
 $("map-scale").textContent="Ca. "+M.ratio(M.scaleAt(map.getCenter().lat,map.getZoom()));
 return true;
}
function schedule(){clearTimeout(updateTimer);updateTimer=setTimeout(refresh,120);}
$("search").addEventListener("input",schedule);
$("sort").addEventListener("change",()=>{renderList(true);});
$("clear-marker").onclick=()=>{state.markerFilter=null;renderList(true);};
$("more").onclick=()=>appendPage();
function refresh(){
 if(!map)return;
 const center=map.getCenter(),zoom=map.getZoom(),scale=M.scaleAt(center.lat,zoom);$("map-scale").textContent="Ca. "+M.ratio(scale);
 if(!state.hasData)return;
 const query=$("search").value.trim(),size=map.getSize(),middle=map.project(center,zoom);
 const world=map.options.crs.scale(zoom),cache=new Map();
 function position(r){
  const key=r.lon+"|"+r.lat;
  if(!cache.has(key)){
   const p=map.project([Math.max(-85.05112878,Math.min(85.05112878,r.lat)),r.lon],zoom);
   cache.set(key,{dx:M.wrapDelta(p.x-middle.x,world),dy:p.y-middle.y});
  }return cache.get(key);
 }
 const inside=r=>{const p=position(r);return M.viewportContains(p.dx,p.dy,size.x,size.y);};
 const distance=r=>{const p=position(r);return p.dx*p.dx+p.dy*p.dy;};
 state.rows=M.select(state.records,inside,scale,query,distance);
 state.markerFilter=null;
 renderList(true);renderMarkers(position,size);
}
function renderMarkers(position,size){
 markerLayer.clearLayers();
 const clusters=new Map(),cell=33;
 for(const row of state.rows){
  for(const ref of row.refs){
   const p=position(ref),x=p.dx+size.x/2,y=p.dy+size.y/2;
   if(x<0||x>size.x||y<0||y>size.y)continue;
   const key=Math.floor(x/cell)+","+Math.floor(y/cell);
   if(!clusters.has(key))clusters.set(key,{x:0,y:0,n:0,ids:new Set()});
   const cl=clusters.get(key);cl.x+=x;cl.y+=y;cl.n++;cl.ids.add(row.card.id);
  }
 }
 for(const cl of clusters.values()){
  const loc=map.containerPointToLatLng([cl.x/cl.n,cl.y/cl.n]),n=cl.ids.size;
  const marker=L.circleMarker(loc,{radius:Math.min(14,4+Math.log2(n+1)*1.6),weight:1.6,color:"#fff",fillColor:"#38654f",fillOpacity:.84,opacity:.9});
  marker.bindTooltip(n+" kort",{direction:"top",offset:[0,-4]});marker.on("click",()=>{
   state.markerFilter=cl.ids;renderList(true);
  });marker.addTo(markerLayer);
 }
}
function resetThumbs(){
 if(thumbObserver)thumbObserver.disconnect();
 thumbQueue=[];state.version++;
 // Let already active HTTP requests finish; they don't enqueue new ones.
 thumbObserver=new IntersectionObserver(entries=>{
  for(const entry of entries)if(entry.isIntersecting){
   thumbObserver.unobserve(entry.target);
   thumbQueue.push({box:entry.target,version:state.version,url:entry.target.dataset.url});
  }pumpThumbs();
 },{root:scroll,rootMargin:"80px 0px"});
}
function pumpThumbs(){
 while(activeImages<2&&thumbQueue.length){
  const task=thumbQueue.shift();if(task.version!==state.version||!task.box.isConnected||!task.url)continue;
  activeImages++;const img=new Image();img.alt="Miniature af kort";img.decoding="async";
  let finished=false;
  const complete=ok=>{
   if(finished)return;
   finished=true;clearTimeout(timeout);
   img.onload=null;img.onerror=null;
   if(!ok)img.removeAttribute("src");
   activeImages--;
   if(task.version===state.version&&task.box.isConnected){
    task.box.classList.remove("loading");
    if(ok){task.box.replaceChildren(img);}
    else{task.box.classList.add("failed");task.box.textContent="Miniature ikke tilgængelig";}
   }
   pumpThumbs();
  };
  const timeout=setTimeout(()=>complete(false),20000);
  img.onload=()=>complete(true);img.onerror=()=>complete(false);img.src=task.url;
 }
}
function renderList(reset){
 const base=state.markerFilter?state.rows.filter(r=>state.markerFilter.has(r.card.id)):state.rows;
 state.visibleRows=M.sortResults(base,$("sort").value);
 $("count").textContent=state.visibleRows.length+" resultater";
 $("clear-marker").hidden=!state.markerFilter;
 $("empty").hidden=state.visibleRows.length!==0;
 if(reset){resetThumbs();results.replaceChildren();state.shown=0;scroll.scrollTop=0;}
 appendPage();
}
function appendPage(){
 const end=Math.min(state.visibleRows.length,state.shown+BATCH);
 const fragment=document.createDocumentFragment(),boxes=[];
 for(let i=state.shown;i<end;i++){const card=createCard(state.visibleRows[i]);fragment.append(card.el);if(card.box)boxes.push(card.box);}
 results.append(fragment);for(const box of boxes)thumbObserver.observe(box);
 state.shown=end;$("more").hidden=end>=state.visibleRows.length;
 if(end<state.visibleRows.length)$("more").textContent="Vis flere ("+(state.visibleRows.length-end)+" tilbage)";
}
function selectCard(row){
 state.selected=row.card.id;
 for(const e of results.querySelectorAll(".card"))e.classList.toggle("selected",e.dataset.id===state.selected);
 // Recenter only, so the scale and detail filter remain unchanged.
 map.panTo([row.ref.lat,row.ref.lon],{animate:true});
}
function createCard(row){
 const c=row.card,r=row.ref,el=element("article","card"+(state.selected===c.id?" selected":""));el.dataset.id=c.id;
 const h=element("h3","card-title");h.append(link(c.title,M.catalogLink(c),""));el.append(h);
 const url=M.thumbnail(c);
 const thumb=element("div","thumbnail "+(url?"loading":"failed"),url?"Henter miniature…":"Intet miniaturebillede");
 if(url)thumb.dataset.url=url;el.append(thumb);
 const meta=element("div","meta");
 meta.append(element("span","",[c.date,c.geographic||r.place,M.scaleLabel(c,r)].filter(Boolean).join(" · ")));
 const creator=element("span");creator.append(element("strong","","Ophav: "),document.createTextNode(c.creators||"Ikke angivet"));meta.append(creator);
 el.append(meta);
 const actions=element("div","card-actions");actions.append(link("Åbn hos KB",M.catalogLink(c)));
 const full=M.imageLink(c);
 if(full){
  const a=link("Åbn billede",full);
  if(!M.freeRights(c))a.addEventListener("click",e=>{e.preventDefault();$("rights-text").textContent=c.rights||"Ikke angivet";$("rights-link").href=full;openDialog("rights-dialog");});
  actions.append(a);
 }
 const locate=element("button","button secondary","Vis på kort");locate.type="button";locate.title="Centrér på den geografiske reference";locate.onclick=()=>selectCard(row);actions.append(locate);
 el.append(actions);
 return {el,box:url?thumb:null};
}
if(initializeMap())autoLoad();
})();
