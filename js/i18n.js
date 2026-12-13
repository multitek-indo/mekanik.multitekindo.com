"use strict";
(function(root){
 const names={id:"Bahasa Indonesia",en:"English","zh-Hans":"简体中文",ja:"日本語",th:"ไทย",fil:"Filipino",vi:"Tiếng Việt"};
 const own=(o,k)=>Object.prototype.hasOwnProperty.call(o,k);
 function normalize(value){
  const v=String(value||"").toLowerCase();
  if(v==="zh"||/^zh-(cn|sg|hans)(-|$)/.test(v))return "zh-Hans";
  if(v==="zh-hans")return "zh-Hans";
  const first=v.split("-")[0];return first==="tl"?"fil":own(names,first)?first:null;
 }
 function translate(source,locale,catalog){
  const s=String(source);if(locale==="id"||!own(catalog,s))return s;
  const row=catalog[s];return own(row,locale)&&typeof row[locale]==="string"&&row[locale].trim()?row[locale]:s;
 }
 if(typeof module==="object"&&module.exports){module.exports={normalize,translate,names};return;}
 const catalog=root.MTK_TRANSLATIONS||{};
 let saved;try{saved=localStorage.getItem("mtk.locale");}catch{}
 const locale=normalize(saved)||(navigator.languages||[navigator.language]).map(normalize).find(Boolean)||"id";
 const t=s=>translate(s,locale,catalog);
 root.MTKI={locale,t};
 document.documentElement.lang=locale;
 // Run before application scripts: translate only authored UI, not later document/user content.
 const skip="script,style,noscript,svg,code,pre,[data-no-i18n]";
 const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
 let n;
 while((n=walker.nextNode())){
  if(!n.parentElement||n.parentElement.closest(skip))continue;
  const s=n.nodeValue.trim();if(!s)continue;
  const p=n.parentElement;
  if(p.tagName==="OPTION"&&!p.hasAttribute("value"))p.value=p.textContent;
  n.nodeValue=n.nodeValue.replace(s,t(s));
 }
 for(const e of document.body.querySelectorAll("[placeholder],[aria-label],[title]")){
  if(e.closest(skip))continue;
  for(const a of ["placeholder","aria-label","title"])if(e.hasAttribute(a))e.setAttribute(a,t(e.getAttribute(a)));
 }
 const host=document.querySelector("body > header .member-header, body > header .header, body > header .top");
 if(host){
  const select=document.createElement("select");select.id="mtk-language";select.setAttribute("aria-label","Language / Bahasa");
  for(const [key,label] of Object.entries(names))select.add(new Option(label,key));
  select.value=locale;select.addEventListener("change",()=>{
   try{localStorage.setItem("mtk.locale",select.value);}catch{return;}
   location.reload();
  });host.append(select);
 }
})(globalThis);
