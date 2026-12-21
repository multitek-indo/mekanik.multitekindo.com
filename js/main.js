"use strict";
const $=id=>document.getElementById(id), software=globalThis.MTK_SOFTWARE||[], categories=globalThis.MTK_CATEGORIES||[];
let manuals=[], libraryState="loading", indexed=false, catalogPage=1;const PAGE_SIZE=24;
const wa=text=>"https://wa.me/62818292047?text="+encodeURIComponent(text);
let sessionUntil=0,sessionPromise=null,memberName="",pendingDoc=null,viewSeq=0;
async function ensureSession(force=false){
 if(!force&&Date.now()<sessionUntil)return;
 if(!sessionPromise)sessionPromise=fetch("/api/session",{cache:"no-store"}).then(r=>{if(!r.ok)throw Error("Sesi baca belum tersedia. Coba lagi nanti.");sessionUntil=Date.now()+10*60*1000;}).finally(()=>sessionPromise=null);
 return sessionPromise;
}
async function protectedFetch(url,opts={}){
 await ensureSession();
 let r=await fetch(url,opts);
 if(r.status===401){await ensureSession(true);r=await fetch(url,opts);}
 return r;
}
async function allowDocument(s,force=false){
 if(s.grantPromise)return s.grantPromise;
 if(!force&&s.grantUntil>Date.now())return;
 s.cache?.clear();s.grantUntil=0;
 s.grantPromise=(async()=>{
  const r=await protectedFetch("/api/view/"+s.doc.id,{cache:"no-store"});
  if(!r.ok){const e=Error(r.status===429?"Batas akses sementara. Coba lagi nanti.":"Izin baca belum tersedia.");e.status=r.status;try{e.reason=(await r.json()).error;}catch{}throw e;}
  s.grantUntil=Date.now()+25*60*1000;
 })().finally(()=>s.grantPromise=null);
 return s.grantPromise;
}
function event(name){fetch("/api/event/"+name,{method:"POST",keepalive:true,cache:"no-store"}).catch(()=>{});}
function leadLink(a,source){a.dataset.lead=source;return a;}
function readLocal(key){try{const v=JSON.parse(localStorage.getItem(key)||"[]");return Array.isArray(v)?v.filter(x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x)).slice(0,100):[]}catch{return []}}
function saveLocal(key,value){try{localStorage.setItem(key,JSON.stringify(value.slice(0,100)))}catch{}}
let favorites=readLocal("mtk-favorites-v1"),recent=readLocal("mtk-recent-v1"),localMode="";
function updateLocalButtons(){$("favorite-filter").textContent=MTKI.t("Favorit")+" ("+favorites.length+")";$("favorite-filter").setAttribute("aria-pressed",String(localMode==="favorite"));$("recent-filter").setAttribute("aria-pressed",String(localMode==="recent"));}
for(const [id,mode] of [["favorite-filter","favorite"],["recent-filter","recent"]])$(id).onclick=()=>{localMode=localMode===mode?"":mode;catalogPage=1;updateLocalButtons();renderManuals();};
updateLocalButtons();
function el(tag,text="",cls=""){const n=document.createElement(tag);n.textContent=text;if(cls)n.className=cls;return n;}
function link(text,url,cls=""){const a=el("a",text,cls);a.href=url;a.target="_blank";a.rel="noopener noreferrer";return a;}
function options(select,values,first){const old=select.value;select.replaceChildren(new Option(MTKI.t(first),""));for(const v of [...new Set(values)].filter(Boolean).sort())select.add(new Option(v,v));if([...select.options].some(o=>o.value===old))select.value=old;}
function navigate(){const id=location.hash.slice(1),page=["library","errors","parameters","tools","software","assistant","repair","about"].includes(id)?id:"library";document.querySelectorAll("[data-panel]").forEach(x=>x.hidden=x.id!==page);$("top-promo").hidden=page==="repair";$("business-promo").hidden=page==="repair"||page==="about";document.querySelectorAll("[data-page]").forEach(x=>{if(x.dataset.page===page)x.setAttribute("aria-current","page");else x.removeAttribute("aria-current");});}
window.addEventListener("hashchange",navigate);navigate();
$("global-search").addEventListener("submit",e=>{e.preventDefault();localMode="";updateLocalButtons();$("search").value=$("global-q").value;$("brand").value="";syncModels();$("model").value="";$("doc-type").value="";catalogPage=1;location.hash="library";navigate();renderManuals();$("library").scrollIntoView({block:"start"});});
function validRecord(x){return x&&typeof x.title==="string"&&typeof x.brand==="string"&&typeof x.model==="string"&&/^api\/page\/[a-f0-9]{64}$/.test(x.url)&&Number.isInteger(x.pages)&&x.pages>0;}
function syncModels(){options($("model"),manuals.filter(x=>!$("brand").value||x.brand===$("brand").value).map(x=>x.displayModel),"Semua model");}
function countBy(rows,key){const map=new Map();for(const x of rows)map.set(x[key],(map.get(x[key])||0)+1);return [...map].sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0]));}
let directoryKey=null;
function renderDirectories(){
 const key=JSON.stringify([manuals.length,$("brand").value,$("model").value]);if(key===directoryKey)return;directoryKey=key;
 const brands=$("brand-directory"),models=$("model-directory");brands.replaceChildren();models.replaceChildren();const selected=$("brand").value;
 for(const [name,count] of [["",manuals.length],...countBy(manuals,"brand")]){
  const btn=el("button","","directory-tile");btn.type="button";btn.setAttribute("aria-pressed",String(selected===name));btn.append(el("strong",name||"Semua merek"),el("small",count+" PDF"));
  btn.onclick=()=>{$("brand").value=name;syncModels();$("model").value="";catalogPage=1;renderManuals();};brands.append(btn);
 }
 const items=selected?countBy(manuals.filter(x=>x.brand===selected),"displayModel"):[];
 $("model-directory-wrap").hidden=!items.length;
 for(const [name,count] of items.slice(0,30)){
  const btn=el("button",name+" · "+count,"model-chip");btn.type="button";btn.setAttribute("aria-pressed",String($("model").value===name));btn.onclick=()=>{$("model").value=$("model").value===name?"":name;catalogPage=1;renderManuals();};models.append(btn);
 }
 $("model-directory-note").textContent=items.length>30?"30 model teratas; gunakan filter Model untuk daftar lengkap.":"Model berdasarkan folder atau perkiraan judul.";
}
let coverObserver=null,coverQueue=[],coverBusy=false,coverEpoch=0;
function nextCover(){
 if(coverBusy||$("pdf-dialog").open)return;
 const item=coverQueue.shift();if(!item)return;
 if(item.epoch!==coverEpoch||!item.box.isConnected){nextCover();return;}
 coverBusy=true;
 const img=el("img");img.alt="Cover "+item.doc.title;img.decoding="async";img.draggable=false;
 let finished=false,timer;
 const finish=ok=>{if(finished)return;finished=true;clearTimeout(timer);img.onload=null;img.onerror=null;coverBusy=false;
  if(item.box.isConnected&&item.epoch===coverEpoch){if(ok)item.box.replaceChildren(img);else if((item.attempt||0)<1){item.attempt=(item.attempt||0)+1;setTimeout(()=>{if(item.box.isConnected&&item.epoch===coverEpoch){coverQueue.push(item);nextCover();}},1800);}else item.box.textContent="PDF";}
  nextCover();
 };
 img.onload=()=>finish(true);img.onerror=()=>finish(false);timer=setTimeout(()=>finish(false),100000);
 img.src="api/cover/"+item.doc.id;
}
function resetCovers(){
 coverEpoch++;coverQueue=[];if(coverObserver)coverObserver.disconnect();
 coverObserver=typeof IntersectionObserver==="function"?new IntersectionObserver(entries=>{
  for(const e of entries)if(e.isIntersecting){coverObserver.unobserve(e.target);const item=e.target.coverItem;if(item&&item.epoch===coverEpoch){coverQueue.push(item);nextCover();}}
 },{rootMargin:"80px"}):null;
}
function renderManuals(){
 const box=$("results");box.replaceChildren();resetCovers();
 if(libraryState!=="ready"){$("count").textContent=libraryState==="loading"?"Memuat katalog...":"Katalog belum tersedia";$("catalog-pagination").hidden=true;const empty=el("div",libraryState==="loading"?"Memuat koleksi Multitek...":"Koleksi manual belum tersedia. Silakan coba lagi atau request referensi.","empty");if(libraryState==="offline"){const retry=el("button",MTKI.t("Coba lagi"),"primary");retry.type="button";retry.onclick=()=>{libraryState="loading";renderManuals();loadCatalog();};empty.append(retry);}box.append(empty);return;}
 renderDirectories();
 let rows=MTK.catalogRows(manuals,{q:$("search").value,brand:$("brand").value,model:$("model").value,type:$("doc-type").value,sort:$("catalog-sort").value});
 if(localMode==="favorite")rows=rows.filter(x=>favorites.includes(x.id));if(localMode==="recent")rows=rows.filter(x=>recent.includes(x.id)).sort((a,b)=>recent.indexOf(a.id)-recent.indexOf(b.id));
 const totalPages=Math.max(1,Math.ceil(rows.length/PAGE_SIZE));catalogPage=Math.max(1,Math.min(catalogPage,totalPages));const start=(catalogPage-1)*PAGE_SIZE,end=Math.min(start+PAGE_SIZE,rows.length);
 $("count").textContent=(rows.length?(start+1)+"–"+end+" dari "+rows.length:"0")+" dokumen · "+manuals.length+" dalam katalog";$("catalog-pagination").hidden=totalPages===1;$("catalog-prev").disabled=catalogPage===1;$("catalog-next").disabled=catalogPage===totalPages;$("catalog-page").textContent=catalogPage+" / "+totalPages;
 if(!rows.length){const empty=el("div","","empty");if(localMode){empty.append(el("p",localMode==="favorite"?"Belum ada favorit yang cocok. Simpan manual menggunakan tombol Favorit.":"Belum ada riwayat baca yang cocok."));const all=el("button","Lihat semua manual","secondary");all.type="button";all.onclick=()=>{$("catalog-reset").click();};empty.append(all);}else{empty.append(el("p","Manual belum ditemukan. Coba ejaan atau model lain, atau minta bantuan Multitek."));const request=el("a","Request manual ke Multitek","primary button");request.href=wa("Halo Multitek, saya mencari manual "+[$("brand").value,$("model").value,$("search").value].filter(Boolean).join(" ")+". Sumber: Mechanic Hub");request.dataset.lead="manual";request.target="_blank";request.rel="noopener noreferrer";empty.append(request);}box.append(empty);return;}
 for(const x of rows.slice(start,end)){
  const d=el("article","","doc"),info=el("div","","doc-info"),act=el("div","","doc-actions"),open=el("button",x.restricted?"Dokumen terbatas · Buka":"Baca PDF","primary"),cover=el("a","PDF","doc-icon doc-cover");
  cover.coverItem={box:cover,doc:x,epoch:coverEpoch};open.type="button";open.addEventListener("click",()=>view(x));const title=el("h3"),permalink=el("a",x.displayTitle||x.title);for(const a of [cover,permalink]){a.href="/manual/"+x.id;a.addEventListener("click",e=>{if(MTK.plainClick(e)){e.preventDefault();view(x);}});}cover.setAttribute("aria-label","Baca "+x.title);title.append(permalink);info.append(title,el("p",[x.brand,x.displayModel,x.typeLabel||x.docType,x.pages+" hlm"].join(" · ")));if(x.restricted)info.append(el("small","Akses terbatas · akun teknisi","restricted-label"));if(x.originalTitle)info.append(el("small","Judul asli: "+x.originalTitle,"original-title"));
  if(x.modelSource==="judul")info.append(el("small","Model perkiraan dari judul","muted"));
  const fav=el("button",favorites.includes(x.id)?"Tersimpan":"Favorit","secondary");fav.type="button";fav.setAttribute("aria-pressed",String(favorites.includes(x.id)));fav.onclick=()=>{favorites=favorites.includes(x.id)?favorites.filter(id=>id!==x.id):[x.id,...favorites].slice(0,100);saveLocal("mtk-favorites-v1",favorites);updateLocalButtons();renderManuals();};act.append(open,fav,leadLink(link("Konsultasi",wa("Halo Multitek, saya memerlukan bantuan teknis untuk "+x.brand+" "+x.displayModel+". Referensi: "+x.title+". Sumber: Mechanic Hub"),"secondary button"),"library"));d.append(cover,info,act);box.append(d);if(cover.coverItem){if(coverObserver)coverObserver.observe(cover);else{coverQueue.push(cover.coverItem);nextCover();}}
 }
}
// Continuous reader: virtualized decoded images and bounded public page blobs.
// No persistent browser storage; member/restricted documents retain no extra blobs.
let reader=null, renderTimer=0;
function readerBlobCache(maxBytes,maxEntries,ttl=5*60*1000,now=Date.now){
 const entries=new Map();let bytes=0;
 function drop(key){const e=entries.get(key);if(e){entries.delete(key);bytes-=e.blob.size;}}
 return {
  get(key){const e=entries.get(key);if(!e)return null;if(now()-e.time>=ttl){drop(key);return null;}entries.delete(key);entries.set(key,e);return e.blob;},
  put(key,blob){if(!blob||!Number.isFinite(blob.size)||blob.size<=0||blob.size>maxBytes)return;drop(key);entries.set(key,{blob,time:now()});bytes+=blob.size;while(bytes>maxBytes||entries.size>maxEntries)drop(entries.keys().next().value);},
  drop,clear(){entries.clear();bytes=0;},stats(){return {bytes,entries:entries.size};}
 };
}
function readerPagePlan(n,last,low,high){
 const urgent=[],order=[];for(let i=n;i<=last;i++)urgent.push(i);
 order.push(...urgent);for(let i=last+1;i<=high;i++)order.push(i);
 for(let i=n-1;i>=low;i--)order.push(i);return {urgent,order};
}
// A single wake-up per reader; no retry loops during server cooldown.
function readerWake(s,until){
 if(s.disposed||!Number.isFinite(until))return;
 if(s.wakeTimer&&s.wakeAt<=until)return;
 clearTimeout(s.wakeTimer);s.wakeAt=until;
 s.wakeTimer=setTimeout(()=>{s.wakeTimer=null;s.wakeAt=0;if(!s.disposed)queueReader();},Math.max(1,until-Date.now()));
}
function readerRetrySeconds(value,now=Date.now()){
 const raw=String(value??"").trim();
 if(/^\d+$/.test(raw)){const n=Number(raw);if(Number.isSafeInteger(n))return Math.max(1,Math.min(86400,n));}
 const date=raw?Date.parse(raw):NaN;
 return Number.isFinite(date)?Math.max(1,Math.min(86400,Math.ceil((date-now)/1000))):3;
}
function readerWaitText(seconds){
 if(seconds<60)return seconds+" detik";
 const minutes=Math.ceil(seconds/60);
 return minutes<60?minutes+" menit":Math.ceil(minutes/60)+" jam";
}
function canCacheReader(s){return s.doc.restricted===false&&!memberName&&!s.cacheDisabled;}
function disableReaderCache(s){s.cacheDisabled=true;s.cache.clear();}
function disposeReader(s){
 if(!s)return;
 s.translation?.dispose();s.disposed=true;clearTimeout(s.wakeTimer);s.wakeTimer=null;
 for(const job of [...s.inflight.values()])job.cancel();
 s.cache.clear();s.markCache.clear();
 if(s.abort)s.abort.abort();if(s.markAbort)s.markAbort.abort();
}
const content=$("pdf-content"),dialog=$("pdf-dialog");
const panel=$("pdf-find-panel");
function anchorOf(s){
 const node=s.slots[visiblePage(s)-1].node;
 return {node,relative:Math.max(0,Math.min(.99,(content.scrollTop-node.offsetTop)/Math.max(1,node.offsetHeight)))};
}
function restoreAnchor(a){content.scrollTop=a.node.offsetTop+a.relative*a.node.offsetHeight;}
function fitReader(s,a){
 content.style.setProperty("--reader-height",Math.max(100,content.clientHeight-34)+"px");
 content.style.setProperty("--reader-scale",s.zoom/100);
 content.dataset.fit=s.fit;
 $("pdf-fit").textContent=MTKI.t(s.fit==="page"?"Pas halaman":"Pas lebar");
 $("pdf-fit").setAttribute("aria-pressed",String(s.fit==="page"));
 if(a)restoreAnchor(a);queueReader();
}
function setFindPanel(open,focus=false){
 panel.hidden=!open;$("pdf-find-toggle").setAttribute("aria-expanded",String(open));
 if(open&&focus){$("pdf-find-q").focus({preventScroll:true});$("pdf-find-q").select();}
}
function setFocusMode(on){
 const s=reader;if(!s)return;
 const a=anchorOf(s);dialog.classList.toggle("reader-focus",on);
 if(on)setFindPanel(false);
 $("pdf-focus-exit").hidden=!on;
 $("pdf-focus").setAttribute("aria-pressed",String(on));
 fitReader(s,a);
 if(on)$("pdf-focus-exit").focus({preventScroll:true});
 else $("pdf-focus").focus({preventScroll:true});
}
$("pdf-find-toggle").onclick=()=>setFindPanel(panel.hidden,panel.hidden);
$("pdf-find-close").onclick=()=>{setFindPanel(false);$("pdf-find-toggle").focus({preventScroll:true});};
$("pdf-focus").onclick=()=>setFocusMode(true);
$("pdf-focus-exit").onclick=()=>setFocusMode(false);
$("pdf-fit").onclick=()=>{const s=reader;if(!s)return;const a=anchorOf(s);s.fit=s.fit==="page"?"width":"page";s.zoom=100;$("pdf-zoom").textContent="100%";fitReader(s,a);};
$("pdf-excerpt-toggle").onclick=()=>{setFindPanel(true);$("pdf-find-details").open=true;};

function setReaderPage(s,n){
 s.page=n;s.translation?.update();
 if(document.activeElement!==$("pdf-page"))$("pdf-page").value=n;
 $("pdf-status").textContent=n+" / "+s.doc.pages;
 s.anchor=anchorOf(s);
}
function visiblePage(s){
 const top=content.scrollTop;
 let lo=0,hi=s.slots.length-1;
 while(lo<hi){const mid=(lo+hi)>>1;const node=s.slots[mid].node;
  if(node.offsetTop+node.offsetHeight<=top+12)lo=mid+1;else hi=mid;}
 return lo+1;
}
function queueReader(){
 if(renderTimer)return;
 renderTimer=setTimeout(()=>{renderTimer=0;updateReader();},70);
}
function updateReader(){
 const s=reader;if(!s)return;
 const n=visiblePage(s);setReaderPage(s,n);
 const bottom=content.scrollTop+content.clientHeight;
 let last=n;
 while(last<s.slots.length && last<n+12 && s.slots[last].node.offsetTop<bottom)last++;
 const low=Math.max(1,n-2),high=Math.min(s.doc.pages,last+2);
 for(const k of s.loaded){
  if(k<low-3||k>high+3){
   const slot=s.slots[k-1];slot.image.remove();slot.image=null;slot.state="idle";slot.marks?.remove();slot.marks=null;
   slot.note.hidden=false;slot.note.textContent="Halaman "+k;s.loaded.delete(k);
  }
 }
 // Prefer visible pages; cancel obsolete work on long jumps.
 // Only one forward speculative page; no backward prefetch on a jump.
 const {urgent,order}=readerPagePlan(n,last,n,Math.min(s.doc.pages,last+1)),wanted=new Set(order);
 const now=Date.now(),blocked=s.blockedUntil||0,settle=s.scrollUntil||0;
 const urgentSet=new Set(urgent);
 for(const [k,job] of [...s.inflight])if(!wanted.has(k))job.cancel();
 if(urgent.some(k=>s.slots[k-1].state==="idle")&&s.inflight.size>=s.parallel){
  const speculative=[...s.inflight].reverse().find(([k])=>!urgentSet.has(k));
  if(speculative)speculative[1].cancel();
 }
 for(const k of order){
  if(s.inflight.size>=s.parallel)break;
  const slot=s.slots[k-1];if(slot.state!=="idle")continue;
  const cached=canCacheReader(s)&&s.cache.get(k);
  if(!cached&&blocked>now){
   if(urgentSet.has(k))slot.note.textContent="Batas baca sementara. Otomatis mencoba lagi dalam "+readerWaitText(Math.ceil((blocked-now)/1000))+".";
   readerWake(s,blocked);continue;
  }
  if(!cached&&settle>now){readerWake(s,settle);continue;}
  startReaderPage(s,k);
 }
}
function startReaderPage(s,k){
 const slot=s.slots[k-1],img=el("img"),controller=new AbortController();
 slot.state="loading";slot.note.hidden=false;slot.note.textContent="Memuat halaman "+k+"...";
 img.alt=s.doc.title+" — halaman "+k;img.draggable=false;img.decoding="async";img.hidden=true;
 slot.paper.append(img);
 let settled=false,deadline,objectURL,blob,fresh=false,errorMessage="";
 const finish=(ok,cancelled=false)=>{
  if(settled)return;settled=true;clearTimeout(deadline);
  img.onload=null;img.onerror=null;if(objectURL)URL.revokeObjectURL(objectURL);
  s.inflight.delete(k);
  if(reader!==s||s.disposed){img.remove();return;}
  if(cancelled){img.remove();slot.state="idle";slot.note.hidden=false;slot.note.textContent="Halaman "+k;}
  else if(ok&&img.naturalWidth>0&&img.naturalHeight>0){
   if(fresh&&blob&&canCacheReader(s))s.cache.put(k,blob);
   const a=anchorOf(s);
   slot.node.style.setProperty("--page-ratio",img.naturalWidth/img.naturalHeight);
   slot.paper.style.aspectRatio=img.naturalWidth+" / "+img.naturalHeight;
   img.hidden=false;slot.note.hidden=true;slot.image=img;slot.state="loaded";s.loaded.add(k);
   restoreAnchor(a);s.translation?.update();paintMarks(s,k);if(s.focusPending&&s.hits[s.hit]?.page===k)focusMark(s);
  }else{
   s.cache.drop(k);
   img.remove();slot.state="error";slot.note.textContent=errorMessage||("Halaman "+k+" gagal dimuat.");
   const retry=el("button",MTKI.t("Coba lagi"),"secondary");retry.type="button";
   retry.onclick=()=>{if(reader!==s||s.disposed)return;slot.rateAttempts=0;slot.state="idle";slot.note.textContent="Halaman "+k;queueReader();};
   slot.note.append(" ",retry);
  }
  queueReader();
 };
 const cancel=()=>{controller.abort();finish(false,true);};
 s.inflight.set(k,{cancel});
 img.onload=()=>finish(true);img.onerror=()=>finish(false);
 deadline=setTimeout(()=>{controller.abort();finish(false);},100000);
 (async()=>{
  await allowDocument(s);
  if(settled||reader!==s||s.disposed)return;
  const cached=canCacheReader(s)?s.cache.get(k):null;
  if(cached)blob=cached;
  else{
   if((s.blockedUntil||0)>Date.now()){finish(false,true);return;}
   let r=await protectedFetch(s.doc.url+"/"+k,{cache:"no-store",signal:controller.signal});
   if(settled||reader!==s||s.disposed)return;
   if(r.status===403){disableReaderCache(s);await allowDocument(s,true);if(settled||reader!==s||s.disposed)return;r=await protectedFetch(s.doc.url+"/"+k,{cache:"no-store",signal:controller.signal});}
   if(r.status===429){
    const seconds=readerRetrySeconds(r.headers.get("Retry-After"));
    s.blockedUntil=Math.max(s.blockedUntil||0,Date.now()+seconds*1000+150);
    slot.rateAttempts=(slot.rateAttempts||0)+1;
    if(r.body)void r.body.cancel().catch(()=>{});
    if(slot.rateAttempts<=3){finish(false,true);readerWake(s,s.blockedUntil);return;}
    throw Error("Batas baca sementara. Coba kembali setelah "+readerWaitText(seconds)+".");
   }
   if(!r.ok){if(r.status===401||r.status===403)disableReaderCache(s);throw Error("Server sedang memuat manual. Coba lagi.");}
   slot.sourceTag=r.headers.get("X-MTK-Source");
   blob=await r.blob();fresh=true;slot.rateAttempts=0;
  }
  if(settled||reader!==s||s.disposed)return;
  objectURL=URL.createObjectURL(blob);img.src=objectURL;
 })().catch(e=>{
  if(settled||reader!==s||s.disposed)return;
  if(e.status===401||e.status===403||e.reason==="member_required")disableReaderCache(s);
  errorMessage=e.message;finish(false);
  if(e.reason==="member_required"&&reader===s){dialog.close();showMember(s.doc);}
 });
}
content.addEventListener("scroll",()=>{if(reader)reader.scrollUntil=Date.now()+180;queueReader();},{passive:true});
const readerResize=new ResizeObserver(()=>{const s=reader;if(s)fitReader(s,s.anchor);});
readerResize.observe(content);
function jumpPage(n){
 const s=reader;if(!s||!Number.isInteger(n))return;
 n=Math.max(1,Math.min(s.doc.pages,n));
 content.scrollTop=s.slots[n-1].node.offsetTop;
 setReaderPage(s,n);s.scrollUntil=Date.now()+180;queueReader();
}
function resetFind(){
 $("pdf-find-q").value="";$("pdf-find-status").textContent=MTKI.t("Cari kata atau kode dalam manual ini.");
 $("pdf-find-results").replaceChildren();$("pdf-find-results").hidden=true;
 $("pdf-find-prev").disabled=true;$("pdf-find-next").disabled=true;
 $("pdf-find-excerpt").textContent="";clearTranslation();$("pdf-find-details").hidden=true;$("pdf-find-details").open=false;
 $("pdf-hitbar").hidden=true;setFindPanel(false);
}
function showMember(x=null){pendingDoc=x;$("member-context").textContent=x?"Akun teknisi diperlukan untuk membuka "+x.title:"Akun hanya diperlukan untuk dokumen terbatas.";$("member-message").textContent="";$("member-form").reset();if(!$("member-dialog").open)$("member-dialog").showModal();}
async function updateMember(){try{const r=await fetch("/api/member/status",{cache:"no-store"});memberName=(await r.json()).username||"";}catch{memberName="";}$("member-button").textContent=MTKI.t(memberName?"Logout teknisi":"Login teknisi");}
$("member-close").onclick=()=>{$("member-dialog").close();pendingDoc=null;};
$("member-button").onclick=async()=>{if(!memberName){showMember();return;}try{const r=await fetch("/api/member/logout",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});if(!r.ok)throw Error("Logout gagal");if($("pdf-dialog").open)$("pdf-dialog").close();location.reload();}catch(e){alert(e.message);}};
$("member-form").onsubmit=async e=>{e.preventDefault();const button=e.target.querySelector('button[type="submit"]');button.disabled=true;$("member-message").textContent="Memeriksa akun...";const data=Object.fromEntries(new FormData(e.target));try{const r=await protectedFetch("/api/member/login",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});if(!r.ok)throw Error(r.status===429?"Terlalu banyak percobaan. Coba lagi nanti.":"Login gagal. Periksa akun dan password.");const x=pendingDoc;pendingDoc=null;e.target.reset();$("member-dialog").close();await updateMember();if(x)view(x);}catch(err){$("member-message").textContent=err.message;e.target.elements.password.value="";}finally{button.disabled=false;}};
async function view(x){
 const seq=++viewSeq,s={doc:x};
 try{await allowDocument(s,true);if(seq!==viewSeq)return;}
 catch(e){if(seq!==viewSeq)return;if(e.reason==="member_required"){await updateMember();if(seq===viewSeq)showMember(x);}else alert(e.message);return;}
 openReader(x,s.grantUntil);
}
function openReader(x,grantUntil){

 if(/^[a-f0-9]{64}$/.test(x.id)){event("manual/"+x.id);recent=[x.id,...recent.filter(id=>id!==x.id)].slice(0,100);saveLocal("mtk-recent-v1",recent);}
 $("pdf-consult").href=wa("Halo Multitek, saya sedang membaca "+x.title+" ("+x.brand+" "+x.model+"). Mohon bantuan teknis. Sumber: Mechanic Hub");$("pdf-share").textContent=MTKI.t("Bagikan");
 const mobile=matchMedia("(max-width: 700px)").matches||((navigator.deviceMemory||8)<=4);
 const publicCache=x.restricted===false&&!memberName;
 const s={doc:x,grantUntil,page:1,zoom:100,fit:matchMedia("(max-width: 700px)").matches?"width":"page",slots:[],loaded:new Set(),hits:[],hit:-1,seq:0,anchor:null,markQuery:"",markCache:new Map(),markIndex:0,markSeq:0,markAbort:null,focusPending:false,inflight:new Map(),parallel:publicCache?2:1,cache:readerBlobCache((mobile?64:192)*1024*1024,mobile?96:160),disposed:false,blockedUntil:0,scrollUntil:0,wakeTimer:null,wakeAt:0};
 disposeReader(reader);
 reader=s;dialog.classList.remove("reader-focus");$("pdf-focus-exit").hidden=true;$("pdf-focus").setAttribute("aria-pressed","false");content.replaceChildren();
 $("pdf-zoom").textContent="100%";$("pdf-title").textContent=x.title;
 $("pdf-page").max=x.pages;$("pdf-total").textContent="/ "+x.pages;
 resetFind();
 const fragment=document.createDocumentFragment();
 for(let n=1;n<=x.pages;n++){
  const node=el("section","","reader-page"),paper=el("div","","reader-paper"),note=el("div","Halaman "+n,"reader-placeholder");
  paper.append(note);node.append(paper,el("div","Halaman "+n,"reader-page-label"));fragment.append(node);
  s.slots.push({node,paper,note,state:"idle",image:null});
 }
 content.append(fragment);
 s.translation=globalThis.MTKPageReader?.({s,content,dialog,protectedFetch,allowDocument,jumpPage,
  denied:()=>{disableReaderCache(s);dialog.close();showMember(s.doc);}});
 dialog.showModal();fitReader(s);content.scrollLeft=0;jumpPage(x.page||1);content.focus({preventScroll:true});
}
$("pdf-jump").onsubmit=e=>{e.preventDefault();const n=Number($("pdf-page").value);content.focus({preventScroll:true});jumpPage(n);};
function changeZoom(delta){
 const s=reader;if(!s)return;
 const a=anchorOf(s);
 s.zoom=Math.max(50,Math.min(250,s.zoom+delta));$("pdf-zoom").textContent=s.zoom+"%";fitReader(s,a);
}
$("pdf-minus").onclick=()=>changeZoom(-25);$("pdf-plus").onclick=()=>changeZoom(25);
$("pdf-close").addEventListener("click",()=>$("pdf-dialog").close());
$("pdf-share").onclick=async()=>{if(!reader)return;const url=location.origin+"/manual/"+reader.doc.id;try{if(navigator.share){await navigator.share({title:reader.doc.title,url});event("share");}else if(navigator.clipboard){await navigator.clipboard.writeText(url);event("share");$("pdf-share").textContent="Link disalin";}else prompt("Salin link manual:",url);}catch(e){if(e.name!=="AbortError")prompt("Salin link manual:",url);}};
$("pdf-dialog").addEventListener("close",()=>{if(dialog.open)return;const old=reader;reader=null;disposeReader(old);content.replaceChildren();nextCover();});
window.addEventListener("pagehide",()=>{if(reader){reader.translation?.pause();disableReaderCache(reader);clearTimeout(reader.wakeTimer);reader.wakeTimer=null;for(const job of [...reader.inflight.values()])job.cancel();}});
window.addEventListener("pageshow",()=>reader?.translation?.resume());
function paintMarks(s,page){
 const slot=s.slots[page-1],data=s.markCache.get(page);
 if(!slot)return false;slot.marks?.remove();slot.marks=null;
 if(!slot.image||!data?.boxes?.length)return false;
 // Original content ends before the watermark footer appended by render_page.py.
 const w=slot.image.naturalWidth,h=slot.image.naturalHeight,sourceHeight=w*data.ratio;
 const footer=h-sourceHeight;
 if(!Number.isFinite(footer)||footer<12||footer>110)return false;
 const factor=sourceHeight/h,layer=el("div","","reader-word-marks");
 layer.setAttribute("aria-hidden","true");
 data.boxes.forEach((b,i)=>{
  const mark=el("span","","reader-word-mark"+(s.hits[s.hit]?.page===page&&i===s.markIndex?" active":""));
  mark.style.left=(100*b[0])+"%";mark.style.top=(100*b[1]*factor)+"%";mark.style.width=(100*(b[2]-b[0]))+"%";mark.style.height=(100*(b[3]-b[1])*factor)+"%";layer.append(mark);
 });
 slot.paper.append(layer);slot.marks=layer;return true;
}
function markStatus(s){
 const hit=s.hits[s.hit];if(!hit)return;
 const data=s.markCache.get(hit.page),count=data?.boxes?.length||0;
 const label=(s.hit+1)+"/"+s.hits.length+" · Hlm "+hit.page;
 const suffix=count?" · kata "+(s.markIndex+1)+"/"+count:data?" · posisi belum tersedia":" · mencari posisi...";
 $("pdf-hit-count").textContent=label+suffix;
 $("pdf-find-status").textContent="Hasil "+label+suffix+(data?.method==="ocr"?" (OCR, perkiraan posisi)":"");
 $("pdf-find-prev").disabled=s.hit===0&&s.markIndex===0;
 $("pdf-find-next").disabled=s.hit===s.hits.length-1&&s.markIndex>=count-1;
}
function focusMark(s){
 const hit=s.hits[s.hit];if(!hit||reader!==s)return;
 const slot=s.slots[hit.page-1],data=s.markCache.get(hit.page);
 if(!data?.boxes?.length||!slot.image)return;
 if(!paintMarks(s,hit.page)){
  $("pdf-find-status").textContent="Halaman ditemukan, tetapi posisi kata belum dapat dipetakan dengan aman.";
  return;
 }
 const mark=slot.marks?.children[s.markIndex];if(!mark)return;
 s.focusPending=false;
 const a=mark.getBoundingClientRect(),b=content.getBoundingClientRect();
 content.scrollTop+=a.top-b.top-(content.clientHeight-a.height)/2;
 if(a.left<b.left||a.right>b.right)content.scrollLeft+=a.left-b.left-(content.clientWidth-a.width)/2;
 queueReader();
}
async function loadMarks(s,page,fromEnd=false){
 if(s.markAbort)s.markAbort.abort();
 const seq=++s.markSeq;
 if(s.markCache.has(page)){
  const data=s.markCache.get(page);s.markIndex=fromEnd?Math.max(0,data.boxes.length-1):0;markStatus(s);focusMark(s);return;
 }
 const abort=new AbortController();s.markAbort=abort;markStatus(s);
 try{
  await allowDocument(s);
  const url="/api/document/"+s.doc.id+"/highlight?"+new URLSearchParams({page,q:s.hits[s.hit]?.matched_query||s.markQuery}),opts={cache:"no-store",signal:abort.signal};
  let r=await protectedFetch(url,opts);if(r.status===403){await allowDocument(s,true);r=await protectedFetch(url,opts);}
  if(!r.ok)throw Error("Highlight unavailable");
  const data=await r.json();if(reader!==s||seq!==s.markSeq||s.hits[s.hit]?.page!==page)return;
  const boxes=(Array.isArray(data.boxes)?data.boxes:[]).filter(b=>Array.isArray(b)&&b.length===4&&b.every(v=>Number.isFinite(v)&&v>=0&&v<=1)&&b[2]>b[0]&&b[3]>b[1]).slice(0,160);
  const ratio=Number(data.ratio);if(!Number.isFinite(ratio)||ratio<=0||ratio>20)boxes.length=0;
  if(s.markCache.size>=64)s.markCache.delete(s.markCache.keys().next().value);
  s.markCache.set(page,{boxes,ratio,method:data.method});s.markIndex=fromEnd?Math.max(0,boxes.length-1):0;
  markStatus(s);focusMark(s);
 }catch(err){if(reader===s&&seq===s.markSeq&&err.name!=="AbortError"){
  if(err.reason==="member_required"){dialog.close();showMember(s.doc);return;}
  $("pdf-find-status").textContent="Halaman ditemukan; highlight sementara tidak tersedia. Pilih halaman ini lagi untuk mencoba ulang.";
  $("pdf-hit-count").textContent=(s.hit+1)+"/"+s.hits.length+" · Hlm "+page+" · posisi belum tersedia";
  $("pdf-find-prev").disabled=s.hit===0;$("pdf-find-next").disabled=s.hit===s.hits.length-1;
 }}
}

var translationEpoch=0;
function clearTranslation(){
 translationEpoch++;
 $("pdf-translation").textContent="";
 $("pdf-translation-status").textContent="";
 $("pdf-translate").disabled=false;
}
$("pdf-translate").onclick=async()=>{
 const s=reader,hit=s?.hits[s.hit];if(!hit||!hit.excerpt)return;
 const seq=++translationEpoch, button=$("pdf-translate"),status=$("pdf-translation-status");
 const current=()=>reader===s&&s.hits[s.hit]===hit&&seq===translationEpoch&&dialog.open;
 $("pdf-translation").textContent="";button.disabled=true;status.textContent=MTKI.t("Menerjemahkan...");
 let detector,translator;
 try{
  if(!globalThis.LanguageDetector||!globalThis.Translator)throw Error("unsupported");
  detector=await LanguageDetector.create();const guesses=await detector.detect(hit.excerpt);
  const source=guesses[0]?.detectedLanguage,target=MTKI.locale==="zh-Hans"?"zh":MTKI.locale;
  if(!source||guesses[0].confidence<0.5)throw Error("unknown source");
  if(source===target){if(current()){$("pdf-translation").textContent=hit.excerpt;status.textContent=MTKI.t("Terjemahan mesin — periksa teks asli.");}return;}
  const options={sourceLanguage:source,targetLanguage:target};
  if(!current()||await Translator.availability(options)==="unavailable")throw Error("unsupported");
  translator=await Translator.create(options);
  const translated=await translator.translate(hit.excerpt);
  if(current()){$("pdf-translation").textContent=translated;status.textContent=MTKI.t("Terjemahan mesin — periksa teks asli.");}
 }catch{if(current())status.textContent=MTKI.t("Terjemahan perangkat tidak tersedia untuk bahasa ini.");}
 finally{detector?.destroy?.();translator?.destroy?.();if(current())button.disabled=false;}
};
dialog.addEventListener("close",clearTranslation);

function selectHit(i,fromEnd=false){
 const s=reader;if(!s||i<0||i>=s.hits.length)return;
 const old=s.hits[s.hit]?.page;s.hit=i;s.markIndex=0;s.focusPending=true;const hit=s.hits[i];if(old&&old!==hit.page)paintMarks(s,old);
 $("pdf-find-results").value=String(i);
 $("pdf-hitbar").hidden=false;$("pdf-find-details").hidden=false;
 $("pdf-find-excerpt").textContent=hit.excerpt;clearTranslation();
 markStatus(s);jumpPage(hit.page);loadMarks(s,hit.page,fromEnd);
}
function stepHit(delta){
 const s=reader,hit=s?.hits[s.hit];if(!hit)return;
 const data=s.markCache.get(hit.page),next=s.markIndex+delta;
 if(data&&next>=0&&next<data.boxes.length){s.markIndex=next;s.focusPending=true;markStatus(s);focusMark(s);return;}
 selectHit(s.hit+delta,delta<0);
}
$("pdf-find-prev").onclick=()=>stepHit(-1);
$("pdf-find-next").onclick=()=>stepHit(1);
$("pdf-find-results").onchange=e=>selectHit(Number(e.target.value));
$("pdf-find-q").addEventListener("input",()=>{if(reader&&!$("pdf-find-q").value.trim()&&reader.markQuery)$("pdf-find-form").dispatchEvent(new Event("submit",{cancelable:true}));});
$("pdf-find-form").onsubmit=async e=>{
 e.preventDefault();const s=reader,q=$("pdf-find-q").value.trim();if(!s)return;
 if(s.abort)s.abort.abort();if(s.markAbort)s.markAbort.abort();s.markSeq++;s.markCache.clear();s.markQuery=q;s.markIndex=0;s.focusPending=false;
 for(const slot of s.slots){slot.marks?.remove();slot.marks=null;}
 const abort=new AbortController();s.abort=abort;const seq=++s.seq;
 for(const hit of s.hits)s.slots[hit.page-1].node.classList.remove("reader-match");
 s.hits=[];s.hit=-1;$("pdf-find-results").hidden=true;$("pdf-find-excerpt").textContent="";clearTranslation();$("pdf-hitbar").hidden=true;$("pdf-find-details").hidden=true;
 $("pdf-find-prev").disabled=true;$("pdf-find-next").disabled=true;
 if(!q){$("pdf-find-status").textContent=MTKI.t("Cari kata atau kode dalam manual ini.");return;}
 $("pdf-find-status").textContent=MTKI.t("Mencari dalam seluruh manual...");
 try{
  await allowDocument(s);const url="api/document/"+encodeURIComponent(s.doc.id)+"/search?"+new URLSearchParams({q}),opts={cache:"no-store",signal:abort.signal};let r=await protectedFetch(url,opts);if(r.status===403){await allowDocument(s,true);r=await protectedFetch(url,opts);}
  if(!r.ok)throw Error("Search unavailable");const data=await r.json();if(reader!==s||seq!==s.seq)return;
  s.hits=data.results.filter(h=>Number.isInteger(h.page)&&h.page>=1&&h.page<=s.doc.pages&&typeof h.excerpt==="string");
  $("pdf-find-status").textContent=s.hits.length+" halaman ditemukan.";
  if(!s.hits.length){$("pdf-find-status").textContent=MTKI.t("Tidak ditemukan dalam teks terindeks. Coba kata lain atau periksa hasil OCR.");return;}
  const select=$("pdf-find-results");select.replaceChildren();
  s.hits.forEach((hit,i)=>{select.add(new Option("Halaman "+hit.page,String(i)));s.slots[hit.page-1].node.classList.add("reader-match");});
  select.hidden=false;setFindPanel(false);content.focus({preventScroll:true});selectHit(0);
 }catch(err){if(reader===s&&seq===s.seq&&err.name!=="AbortError")$("pdf-find-status").textContent=MTKI.t("Pencarian gagal. Silakan coba lagi.");}
};
dialog.addEventListener("keydown",e=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="f"){e.preventDefault();if(dialog.classList.contains("reader-focus"))setFocusMode(false);setFindPanel(true,true);}else if(e.key==="Escape"&&!panel.hidden){e.preventDefault();setFindPanel(false);$("pdf-find-toggle").focus({preventScroll:true});}});

let catalogInputTimer;
function resetCatalog(){clearTimeout(catalogInputTimer);catalogPage=1;renderManuals();}
$("search").addEventListener("input",()=>{clearTimeout(catalogInputTimer);catalogInputTimer=setTimeout(resetCatalog,160);});
$("brand").addEventListener("change",()=>{syncModels();$("model").value="";resetCatalog();});
for(const id of ["model","doc-type","catalog-sort"])$(id).addEventListener("change",resetCatalog);
function paginate(delta){catalogPage+=delta;renderManuals();$("count").scrollIntoView({block:"start"});}
$("catalog-prev").onclick=()=>paginate(-1);$("catalog-next").onclick=()=>paginate(1);
$("catalog-reset").onclick=()=>{localMode="";updateLocalButtons();$("search").value="";$("brand").value="";syncModels();$("model").value="";$("doc-type").value="";resetCatalog();};
async function loadCatalog(){
 let data;
 try{const r=await protectedFetch("api/catalog",{cache:"no-store"});if(!r.ok)throw Error("API unavailable");data=await r.json();if(!Array.isArray(data.documents))throw Error("Invalid catalog");indexed=true;}catch{libraryState="offline";renderManuals();}
 if(data){directoryKey=null;manuals=data.documents.filter(validRecord).map(x=>{const model=MTK.modelLabel(x);const label=MTK.manualLabel(x);return {...x,displayModel:model.name,modelSource:model.source,docType:MTK.documentType(x),displayTitle:label.title,originalTitle:label.original,typeLabel:label.type};});options($("brand"),manuals.map(x=>x.brand),"Semua merek");syncModels();options($("doc-type"),manuals.map(x=>x.docType),"Semua kategori");libraryState="ready";const params=new URLSearchParams(location.search),brand=params.get("brand"),modelName=params.get("model");if(brand&&[...$("brand").options].some(o=>o.value===brand)){$("brand").value=brand;syncModels();if(modelName&&[...$("model").options].some(o=>o.value===modelName))$("model").value=modelName;}renderManuals();const resume=globalThis.history?.state?.mtkResume;
 if(resume){const {mtkResume,...rest}=history.state;history.replaceState(rest,"");}
 const back=resume&&resume.locale===MTKI.locale&&resume.until>Date.now()&&Number.isInteger(resume.page);
 const id=back?resume.id:params.get("manual");if(id){const doc=manuals.find(x=>x.id===id);if(doc){location.hash="library";navigate();view(back?{...doc,page:resume.page}:doc);}else $("count").textContent="Manual yang diminta tidak tersedia.";}}
 for(const mode of ["errors","parameters","assistant"]){const form=$(mode+"-form");options(form.elements.brand,manuals.map(x=>x.brand),"Pilih merek");if(!indexed)$(mode+"-status").textContent="Indeks isi PDF belum tersedia. Jalankan npm start pada server dengan indeks aktif.";}
}
const FIELD_LABELS={error:"Kode error",parameter:"Nomor parameter",description:"Deskripsi / fungsi asli",cause:"Penyebab (teks sumber)",action:"Tindakan (teks sumber)",range:"Rentang",minimum:"Minimum",maximum:"Maksimum",default:"Default",unit:"Satuan",number:"Nomor",remark:"Catatan asli",unlabeled:"Kolom sumber (fungsi belum dipastikan)",unlabeled_value:"Nilai setelah rentang (belum pasti default)"};
function technicalRow(row,mode){
 const fields=row?.fields;if(!fields||typeof fields!=="object"||!["unverified","reviewed"].includes(row.verification))return null;
 const primary=mode==="errors"?"error":"parameter";
 if(typeof fields[primary]!=="string"||typeof fields.description!=="string")return null;
 const section=el("section","","technical-row");
 const top=el("div","","technical-row-head");top.append(el("strong",fields[primary],"technical-code"),el("span",row.verification==="reviewed"?"Ditinjau administrator":row.method==="layout-table-candidate"?"Kandidat tabel · belum terverifikasi":"Kandidat baris · kolom belum terverifikasi",row.verification==="reviewed"?"technical-tag reviewed-tag":"technical-tag"));section.append(top,el("p",fields.description,"technical-description"));
 const dl=el("dl","","technical-fields");
 for(const key of ["cause","action","range","minimum","maximum","default","unit","remark","unlabeled_value","unlabeled"]){
  if(typeof fields[key]==="string"&&fields[key]){const group=el("div");group.append(el("dt",FIELD_LABELS[key]),el("dd",fields[key]));dl.append(group);}
 }
 if(dl.children.length)section.append(dl);
 if(typeof fields.context_note==="string")section.append(el("small",fields.context_note,"muted"));
 if(row.verification==="reviewed"){section.append(el("small","Ditinjau: "+String(row.reviewed_at||"").slice(0,10)+" · Cocokkan revisi mesin sebelum mengubah setting.","muted"));}else{const raw=el("details","","technical-source");raw.append(el("summary","Lihat baris tabel asli"),el("pre",[row.source_header,row.source_row].filter(x=>typeof x==="string").join("\n"),"excerpt"));section.append(raw);}
 return section;
}
for(const mode of ["errors","parameters"]){
 const form=$(mode+"-form"),box=$(mode+"-results"),status=$(mode+"-status");let seq=0,controller=null;
 form.addEventListener("submit",async e=>{
  e.preventDefault();const id=++seq;if(controller)controller.abort();controller=new AbortController();box.replaceChildren();
  if(!indexed){status.textContent="Indeks isi PDF belum tersedia.";return;}
  status.textContent="Mencari halaman dan baris tabel...";const data=Object.fromEntries(new FormData(form));data.mode=mode;
  try{
   const r=await protectedFetch("api/technical?"+new URLSearchParams(data),{cache:"no-store",signal:controller.signal});
   if(!r.ok)throw Error("Search unavailable");const result=await r.json();if(id!==seq)return;
   const rows=result.results.filter(x=>validRecord(x)&&Number.isInteger(x.page)&&x.page>0&&x.page<=x.pages);
   const structured=rows.filter(x=>Array.isArray(x.technical_rows)&&x.technical_rows.length);
   const fallback=rows.filter(x=>!structured.includes(x));
   status.textContent=rows.length+" halaman kandidat · "+(result.structured_rows||0)+" baris tabel belum terverifikasi"+(result.expanded?.length?" · sinonim: "+result.expanded.join(", "):"");
   const reviewed=(result.reviewed_results||[]).filter(x=>validRecord(x)&&Number.isInteger(x.page)&&x.page>0&&x.page<=x.pages&&x.verification==="reviewed");
   if(reviewed.length){status.textContent=reviewed.length+" data ditinjau administrator · "+status.textContent;box.append(el("h3","Ditinjau administrator Multitek","technical-section-title"));for(const x of reviewed){const card=el("article","","card evidence technical-card reviewed-card");card.append(el("h3",x.title),el("p",[x.brand,x.model,"Halaman PDF "+x.page].filter(Boolean).join(" · ")));const node=technicalRow({fields:x.fields,verification:"reviewed",reviewed_at:x.reviewed_at},mode);if(node)card.append(node);const open=el("button",MTKI.t("Baca halaman sumber"),"primary");open.type="button";open.onclick=()=>view(x);const actions=el("div","","technical-actions");actions.append(open,leadLink(link("Tanya Multitek",wa("Halo Multitek, saya membutuhkan bantuan "+data.q+" untuk "+x.brand+" "+x.model+". Referensi: "+x.title+", halaman PDF "+x.page+". Sumber: Mechanic Hub"),"secondary button"),mode));card.append(actions);box.append(card);}}
   if(!rows.length){if(!reviewed.length)box.append(el("div","Tidak ditemukan dalam indeks. Periksa ejaan, model, atau manual yang belum terbaca OCR.","empty"),leadLink(link("Tanyakan referensi ke Multitek",wa("Halo Multitek, saya membutuhkan referensi "+data.brand+" "+data.model+" terkait "+data.q+". Sumber: Mechanic Hub"),"primary button"),mode));return;}
   if(structured.length)box.append(el("h3","Kandidat tabel teknis","technical-section-title"));
   for(const x of [...structured,...fallback]){
    if(x===fallback[0])box.append(el("h3","Halaman referensi lainnya","technical-section-title"));
    const card=el("article","","card evidence technical-card");
    card.append(el("h3",x.title),el("p",[x.brand,x.model,"Halaman PDF "+x.page,x.method==="ocr"?"OCR — perlu cek visual":x.method==="partial"?"Ekstraksi sebagian":"Teks PDF"].filter(Boolean).join(" · ")));
    if(x.matched_query)card.append(el("small","Kata pencarian: "+x.matched_query,"muted"));
    for(const row of (Array.isArray(x.technical_rows)?x.technical_rows:[])){const node=technicalRow(row,mode);if(node)card.append(node);}
    const detail=el("details","","technical-source");detail.open=!x.technical_rows?.length;
    detail.append(el("summary",x.technical_rows?.length?"Cuplikan halaman sumber":"Teks sumber — tabel belum dapat dipisahkan"),el("pre",x.excerpt,"excerpt"));card.append(detail);
    const actions=el("div","","technical-actions"),open=el("button","Baca halaman "+x.page,"primary");open.type="button";open.onclick=()=>view(x);
    actions.append(open,link("Konsultasi teknis",wa("Halo Multitek, saya memerlukan bantuan "+(mode==="errors"?"error code":"parameter")+" "+data.q+" untuk "+x.brand+" "+(data.model||x.model)+". Referensi: "+x.title+", halaman PDF "+x.page+". Sumber: Mechanic Hub"),"secondary button"));card.append(actions);box.append(card);
   }
  }catch(err){if(id===seq&&err.name!=="AbortError"){status.textContent="Pencarian sementara gagal. Silakan coba lagi.";box.append(leadLink(link("Tanya langsung ke Multitek",wa("Halo Multitek, saya membutuhkan bantuan "+data.brand+" "+data.model+" terkait "+data.q+". Sumber: Mechanic Hub"),"secondary button"),mode));}}
 });
}
let assistantSeq=0,assistantAbort=null;
$("assistant-form").onsubmit=async e=>{
 e.preventDefault();const seq=++assistantSeq;if(assistantAbort)assistantAbort.abort();assistantAbort=new AbortController();
 const box=$("assistant-results"),status=$("assistant-status"),data=Object.fromEntries(new FormData(e.target));
 box.replaceChildren();status.textContent="Mencari bukti dari manual...";
 try{
  const r=await protectedFetch("/api/assistant",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data),signal:assistantAbort.signal,cache:"no-store"});
  const result=await r.json();if(seq!==assistantSeq)return;if(!r.ok||result.invalid)throw Error(result.invalid||"Pencarian tidak tersedia");
  const rows=(result.results||[]).filter(x=>validRecord(x)&&Number.isInteger(x.page)&&x.page>=1&&x.page<=x.pages);
  status.textContent=rows.length?rows.length+" referensi · kata kunci "+result.query+" · "+result.reviewed_count+" ditinjau administrator":"Belum ditemukan referensi yang sesuai. Periksa model atau kata kunci.";
  for(const x of rows){
   const card=el("article","","card evidence technical-card");card.append(el("h3",x.title),el("p",[x.brand,x.model,"Halaman PDF "+x.page,x.verification==="reviewed"?"Ditinjau administrator":"Kandidat otomatis"].filter(Boolean).join(" · ")));
   for(const row of x.technical_rows||[]){const n=technicalRow(row,result.mode);if(n)card.append(n);}
   if(x.excerpt)card.append(el("pre",x.excerpt,"excerpt"));
   const open=el("button",MTKI.t("Baca halaman sumber"),"primary");open.type="button";open.onclick=()=>view(x);card.append(open);box.append(card);
  }
  const contact=el("div","","notice");contact.append(el("strong",rows.length?"Masih membutuhkan bantuan pemeriksaan?":"Referensi belum tersedia?"),el("p","Tim Multitek dapat membantu memeriksa kebutuhan Anda."),leadLink(link("Konsultasi dengan Multitek",wa("Halo Multitek, saya membutuhkan bantuan terkait "+data.brand+" "+data.model+". Pertanyaan: "+data.question+". Sumber: Asisten Referensi Mechanic Hub"),"primary button"),"assistant"));box.append(contact);
 }catch(err){if(seq===assistantSeq&&err.name!=="AbortError")status.textContent=err.message;}
};
$("share-portal").onclick=async()=>{const url=location.origin+"/";try{if(navigator.share){await navigator.share({title:"Multitek Mechanic Hub — Referensi teknisi garment gratis",url});event("share");}else if(navigator.clipboard){await navigator.clipboard.writeText(url);event("share");$("share-portal").textContent="Link disalin";}else prompt("Salin link Mechanic Hub:",url);}catch(e){if(e.name!=="AbortError")prompt("Salin link Mechanic Hub:",url);}};
for(const a of document.querySelectorAll("[data-service-kind]"))a.addEventListener("click",()=>{const form=$("service");form.elements.kind.value=a.dataset.serviceKind;form.dispatchEvent(new Event("input"));});
updateMember();loadCatalog();
$("manual-request").addEventListener("click",e=>{e.currentTarget.href=wa("Halo Multitek, saya ingin request manual book "+[$("brand").value,$("model").value,$("search").value].filter(Boolean).join(" ")+". Sumber: Mechanic Hub");});
function renderSoftware(){const q=$("software-q").value.trim().toLowerCase(),b=$("software-brand").value,box=$("software-results");box.replaceChildren();const rows=software.filter(x=>(!b||b===x.brand)&&[x.title,x.brand].join(" ").toLowerCase().includes(q));for(const x of rows){const card=el("article","","card software-card"),preview=el("div","","preview"),fallback=el("div","","preview-fallback");fallback.textContent="▣  Preview belum tersedia";preview.append(fallback);if(x.image){const img=document.createElement("img");img.alt="Visual referensi "+x.title;img.loading="lazy";img.referrerPolicy="no-referrer";img.hidden=true;img.addEventListener("load",()=>{img.hidden=false;fallback.hidden=true;});img.addEventListener("error",()=>{img.remove();fallback.hidden=false;});img.src=x.image;preview.append(img);}const body=el("div","","software-body");body.append(el("small",x.brand),el("h3",x.title),el("p",x.note));if(x.source)body.append(link(x.credit||"Sumber visual",x.source,"muted"));body.append(link("Request informasi ↗",wa("Halo Multitek, saya ingin menanyakan "+x.title+" ("+x.brand+"). Mohon informasi kecocokan mesin dan dukungan teknis."),"primary button"));card.append(preview,body);box.append(card);}if(!rows.length)box.append(el("div","Belum ada nama software yang cocok. Pilih kategori atau request pengecekan.","empty"));$("software-categories").replaceChildren();for(const c of categories.filter(x=>(!b||b===x)&&(!q||x.toLowerCase().includes(q)||rows.some(y=>y.brand===x))))$("software-categories").append(link(c+" ↗",wa("Halo Multitek, saya ingin menanyakan kebutuhan software kategori "+c+". Mohon bantuan pengecekan.")));}
options($("software-brand"),categories,"Semua kategori");$("software-q").addEventListener("input",renderSoftware);$("software-brand").addEventListener("change",renderSoftware);renderSoftware();
function bind(id,out,calc){$(id).addEventListener("submit",e=>{e.preventDefault();try{$(out).textContent=calc(Object.fromEntries(new FormData(e.currentTarget)));}catch(err){$(out).textContent=err.message;}});}
bind("ohm","ohm-out",d=>{const x=MTK.ohm(d);return MTK.fmt(x.v)+" V · "+MTK.fmt(x.i)+" A · "+MTK.fmt(x.r)+" Ω · "+MTK.fmt(x.p)+" W";});bind("smd","smd-out",d=>MTK.fmt(MTK.smd(d.mark))+" Ω");bind("cap","cap-out",d=>{const x=MTK.cap(d.value,d.unit);return MTK.fmt(x.pf)+" pF · "+MTK.fmt(x.nf)+" nF · "+MTK.fmt(x.uf)+" µF";});
$("service").addEventListener("submit",e=>{e.preventDefault();const d=Object.fromEntries(new FormData(e.currentTarget));if(!d.machine.trim()||!d.symptom.trim()){ $("service-out").textContent="Lengkapi model dan kebutuhan.";return;}const a=$("wa-link");a.href=wa(MTK.repairMessage(d));a.dataset.lead=d.kind;a.hidden=false;$("service-out").textContent="Pesan siap. Buka WhatsApp lalu tekan Kirim.";});$("service").addEventListener("input",()=>{$("wa-link").hidden=true;$("wa-link").removeAttribute("href");$("service-out").textContent="Siapkan ulang pesan.";});
