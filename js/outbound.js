"use strict";
(()=>{
 const sources=new Set(["library","reader","errors","parameters","software","repair","manual","consultation","assistant","landing"]);
 function classify(href,source,section){
  let u;try{u=new URL(href);}catch{return null;}
  if(u.protocol!=="https:"||u.username||u.password||u.port)return null;
  if(u.hostname==="wa.me"&&u.pathname==="/62818292047")return "whatsapp/"+(sources.has(source)?source:sources.has(section)?section:"repair");
  if(u.hostname==="multitekindo.com"||u.hostname==="www.multitekindo.com")return "company";
  if((u.hostname==="www.youtube.com"||u.hostname==="youtube.com")&&u.pathname.replace(/\/$/,"")==="/@MultitekIndonesia")return "youtube";
  if(u.origin==="https://mekanik.multitekindo.com"&&source==="service_panel")return "service_panel";
  return null;
 }
 if(typeof module!=="undefined")module.exports={classify};
 if(typeof document==="undefined")return;
 function track(e){
  const a=e.target.closest?.("a[href]");if(!a)return;
  const type=classify(a.href,a.dataset.lead,a.closest("[data-panel]")?.id);
  if(type)fetch("/api/event/"+type,{method:"POST",keepalive:true,cache:"no-store"}).catch(()=>{});
 }
 document.addEventListener("click",track);
 document.addEventListener("auxclick",e=>{if(e.button===1)track(e);});
})();
