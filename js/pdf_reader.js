"use strict";
// Created per dialog. Only the document ID and page position survive a language reload.
globalThis.MTKPageReader=function({s,content,dialog,protectedFetch,allowDocument,jumpPage,denied}){
 const make=(tag,cls,text)=>{
  const e=document.createElement(tag);e.className=cls;
  if(text)e.textContent=text;
  return e;
 };
 const button=(title,fn)=>{
  const b=make("button","secondary",title);b.type="button";b.onclick=fn;return b;
 };
 const bar=make("div","pdf-language"),stage=make("div","pdf-stage");
 const panel=make("section","pdf-result"),heading=make("div","pdf-result-head");
 const label=make("strong",""),body=make("div","pdf-lines"),status=make("div","pdf-notice");
 const mode=make("select",""),lang=make("select","");
 const prev=button("←",()=>jumpPage(s.page-1)),next=button("→",()=>jumpPage(s.page+1));
 prev.setAttribute("aria-label",MTKI.t("Halaman sebelumnya"));
 next.setAttribute("aria-label",MTKI.t("Halaman berikutnya"));
 mode.setAttribute("aria-label",MTKI.t("Tampilan PDF"));
 lang.setAttribute("aria-label",MTKI.t("Bahasa terjemahan"));
 for(const [key,text] of [["original",MTKI.t("Asli")],["split",MTKI.t("Berdampingan")],
                         ["translated",MTKI.t("Terjemahan")]])mode.add(new Option(text,key));
 for(const item of document.querySelectorAll("#mtk-language option"))lang.add(new Option(item.text,item.value));
 lang.value=MTKI.locale;mode.value="translated";
 const retry=button(MTKI.t("Coba lagi"),()=>update(true));
 const ocr=button(MTKI.t("Baca ulang dengan OCR"),()=>{forcePage=s.page;update(true);});
 status.setAttribute("role","status");body.tabIndex=0;body.setAttribute("data-no-i18n","");
 // Mirror the dashboard preference. Its existing change handler owns locale storage and reload.
 lang.onchange=()=>{
  const dashboard=document.getElementById("mtk-language");
  if(!dashboard||lang.value===MTKI.locale)return;
  try{
   history.replaceState({...history.state,mtkResume:{id:s.doc.id,page:s.page,locale:lang.value,
    until:Date.now()+60000}},"");
   dashboard.value=lang.value;dashboard.dispatchEvent(new Event("change"));
  }catch{lang.value=MTKI.locale;}
 };
 bar.append(mode,lang,ocr,retry);
 heading.append(prev,label,next);panel.append(heading,status,body);
 content.before(bar,stage);stage.append(content,panel);
 let timer,request,key="",forcePage=0,selected,epoch=0,disposed=false,cooldown=0,paused=false;
 function clearMark(){selected?.remove();selected=null;}
 function cancel(){
  epoch++;clearTimeout(timer);request?.abort();request=null;clearMark();
  body.replaceChildren();status.textContent="";retry.hidden=true;key="";delete stage.dataset.ready;
 }
 function showRegion(page,box){
  if(s.page!==page)return;
  clearMark();
  const slot=s.slots[page-1],img=slot.image;
  if(!img)return;
  // The rendered image has an appended branding footer.
  const footer=Math.max(22,2*Math.min(45,Math.max(9,Math.floor(img.naturalWidth/27))));
  const factor=1-footer/img.naturalHeight;
  selected=make("span","pdf-correspondence");
  const [x,y,r,b]=box;
  Object.assign(selected.style,{left:100*x+"%",top:100*y*factor+"%",
   width:100*(r-x)+"%",height:100*(b-y)*factor+"%"});
  slot.paper.append(selected);
  if(mode.value==="translated"){mode.value="split";stage.dataset.mode="split";}
 }
 function update(force=false){
  if(disposed||s.disposed||paused)return;
  const page=s.page,target=MTKI.locale,slot=s.slots[page-1];
  const variant=forcePage===page?"ocr":"auto";
  const off=mode.value==="original";
  ocr.hidden=off;
  stage.dataset.mode=mode.value;panel.hidden=off;
  if(off){cancel();return;}
  prev.disabled=page<=1;next.disabled=page>=s.doc.pages;
  if(!slot?.image||slot.state!=="loaded"){
   cancel();label.textContent=page+" / "+s.doc.pages;
   status.textContent=MTKI.t("Menunggu halaman asli.");return;
  }
  const wanted=[page,target,variant,slot.sourceTag].join(":");
  if(key===wanted&&!force)return;
  cancel();key=wanted;
  const current=epoch;
  const valid=()=>!disposed&&!s.disposed&&epoch===current&&s.page===page&&dialog.open;
  lang.value=target;
  label.textContent=page+" / "+s.doc.pages+" · "+lang.selectedOptions[0].text;
  body.lang=target;body.scrollTop=0;
  status.textContent=MTKI.t("Menerjemahkan...");
  let action=Date.now()<cooldown?"cache":"generate",polls=0;
  async function load(){
   if(!valid())return;
   const controller=new AbortController();request=controller;
   const timeout=setTimeout(()=>controller.abort(),95000);
   const opts={cache:"no-store",signal:controller.signal,headers:{"X-MTK-Source":slot.sourceTag,"X-MTK-Action":action}};
   try{
    if(action==="generate"&&Date.now()<cooldown)throw {status:429};
    await allowDocument(s);
    if(!valid())return;
    const url="/api/document/"+s.doc.id+"/page/"+page+"/translation?"+new URLSearchParams({target,mode:variant});
    let r=await protectedFetch(url,opts);
    if(!valid())return;
    if(r.status===403){
     await allowDocument(s,true);
     if(!valid())return;
     r=await protectedFetch(url,opts);
    }
    if(!valid())return;
    if(r.status===204)throw {status:503};
    if(r.status===202&&polls++<20){
     action="poll";status.textContent=MTKI.t("Menerjemahkan...");
     timer=setTimeout(load,10000);return;
    }
    if(r.status===429)cooldown=Date.now()+1000*(Number(r.headers.get("Retry-After"))||10);
    if(r.status===503)cooldown=Date.now()+30000;
    if(!r.ok)throw {status:r.status};
    const data=await r.json();
    if(!valid())return;
    if(data.page!==page||data.target!==target||!Array.isArray(data.blocks))throw Error();
    if(data.unchanged){
     status.textContent=MTKI.t("Teks tidak berubah. Lihat halaman asli.");return;
    }
    if(!data.blocks.length)throw Error();
    const fragment=document.createDocumentFragment();
    for(const row of data.blocks){
     const item=button(row.translated,()=>showRegion(page,row.bbox));
     item.className="pdf-line";item.title=MTKI.t("Tandai pada halaman asli");fragment.append(item);
    }
    body.replaceChildren(fragment);body.scrollTop=0;
    status.textContent=(data.method==="ocr"?"OCR · ":"")+(data.uncertain?MTKI.t("Periksa hasil OCR.")+" ":"")+
     MTKI.t("Terjemahan mesin. Cocokkan angka, kode dan instruksi dengan PDF asli.");
    stage.dataset.ready="true";
   }catch(e){
    if(!valid())return;
    if(e.reason==="member_required"||e.status===403){denied();return;}
    status.textContent=e.status===429?MTKI.t("Batas terjemahan tercapai. Coba lagi nanti."):
      e.status===409?MTKI.t("Dokumen berubah. Buka ulang manual."):
      e.status===422?MTKI.t("Teks atau kode tidak dapat diverifikasi. Lihat halaman asli."):
      MTKI.t("Terjemahan tidak tersedia. Halaman asli tetap bisa dibaca.");
    retry.hidden=false;
   }finally{clearTimeout(timeout);}
  }
  timer=setTimeout(load,450);
 }
 mode.onchange=()=>update();
 return {update,pause(){paused=true;cancel();},resume(){paused=false;update();},
  dispose(){disposed=true;cancel();stage.before(content);stage.remove();bar.remove();}};
};
