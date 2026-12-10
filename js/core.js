"use strict";
const MTK=(()=>{
 const valid=n=>Number.isFinite(n)&&n>=0;
 const fmt=n=>Number(n.toPrecision(8)).toLocaleString("id-ID",{maximumSignificantDigits:8});
 function ohm({v,i,r}){let a=[v,i,r].map(x=>String(x??"").trim()===""?null:Number(x));if(a.filter(x=>x!==null).length!==2||a.some(x=>x!==null&&!valid(x)))throw Error("Isi tepat dua nilai nonnegatif yang valid.");[v,i,r]=a;if(v===null)v=i*r;else if(i===null){if(r===0)throw Error("Resistansi nol: arus tidak dapat ditentukan.");i=v/r;}else{if(i===0)throw Error("Arus nol: resistansi tidak dapat ditentukan.");r=v/i;}if(![v,i,r,v*i].every(valid))throw Error("Nilai di luar rentang.");return {v,i,r,p:v*i};}
 function smd(mark){const s=String(mark).trim().toUpperCase();let n;if(/^\d{3,4}$/.test(s))n=Number(s.slice(0,-1))*10**Number(s.slice(-1));else if(/^(?:\d+R\d*|R\d+)$/.test(s))n=Number(s.replace("R","."));else throw Error("Marking tidak didukung.");if(!valid(n))throw Error("Nilai tidak valid.");return n;}
 function cap(value,unit){const m={pf:1,nf:1000,uf:1000000};const n=Number(value);if(String(value).trim()===""||!valid(n)||!Object.hasOwn(m,unit)||!valid(n*m[unit]))throw Error("Nilai atau satuan tidak valid.");const pf=n*m[unit];return {pf,nf:pf/1000,uf:pf/1000000};}
 function filter(list,q="",brand="",kind=""){const terms=q.trim().toLowerCase().split(/\s+/).filter(Boolean);return list.filter(x=>(!brand||x.brand===brand)&&(!kind||x.kind===kind)&&terms.every(t=>[x.brand,x.model,x.title,x.description,x.code].join(" ").toLowerCase().includes(t)));}
 function repairMessage(d){const kind={repair:"pemeriksaan servis",manual:"request manual book",software:"bantuan software",consultation:"konsultasi teknis perusahaan"}[d.kind]||"pemeriksaan servis";return ["Halo Multitek, saya ingin mengajukan "+kind+".","Mesin: "+String(d.machine).trim(),"Gejala: "+String(d.symptom).trim(),"Kota: "+(String(d.city??"").trim()||"-"),...(String(d.company??"").trim()?["Perusahaan / workshop: "+String(d.company).trim()]:[]),"Mohon informasi ketersediaan dan langkah selanjutnya.","Sumber: Mechanic Hub"].join("\n");}
 function plainClick(e){return e.button===0&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&!e.altKey&&!e.defaultPrevented;}
 function publicUrl(value){try{const u=new URL(value);return u.protocol==="https:"&&!u.username&&!u.password?u.href:null;}catch{return null;}}
 function documentType(x){
 const s=[x.title,x.model].join(" ").normalize("NFKC").toLowerCase();
 for(const [kind,re] of [["Parts Book",/parts?[\s_-]*(?:book|manual|list|catalog|sample)|零件|部品/],["Engineering Manual",/engineer|工学/],["Service Manual",/service|servis|repair|维修/],["Control Box / Parameter",/electronic\s*control|control\s*box|parameter|operation[-_ ]?panel|电控|参数/],["Technical Training",/training|courseware|course|培训|课件/],["Product Catalogue",/leaflet|catalogue|brochure|折页/],["Instruction Manual",/instruction|operation\s*manual|使用说明|说明书|取扱説明|(?:^|[-_])(?:inst|in)(?:[-_. ]|$)/]])if(re.test(s))return kind;
 return "Lainnya / belum terklasifikasi";
 }
 function modelLabel(x){
 if(String(x.model||"").trim())return {name:x.model,source:"folder"};
 const s=String(x.title||"").normalize("NFKC").toUpperCase();
 const m=s.match(/\b(?:DDL|DLN|DNU|AMS|APW|LBH|LK|MO|MF|MH|LU|LH|BAS|KE|BE|HE|RH|S|T|DA|UF|SL|Z|JK)[- _]?\d{3,5}[A-Z]{0,3}\d{0,2}\b/);
 return m?{name:m[0].replace(/[ _]/g,"-"),source:"judul"}:{name:"Model belum diketahui",source:"unknown"};
 }
 const TYPE_ID={"Parts Book":"Katalog suku cadang","Engineering Manual":"Panduan engineering","Service Manual":"Panduan servis","Control Box / Parameter":"Panduan control box / parameter","Technical Training":"Materi pelatihan teknis","Product Catalogue":"Katalog produk","Instruction Manual":"Panduan penggunaan"};
 function manualLabel(x){
  const type=documentType(x),model=modelLabel(x),original=String(x.title||"");
  if(!/[\u3400-\u9fff\u3040-\u30ff]/u.test(original)||!TYPE_ID[type]||model.source==="unknown")return {title:original,original:"",type:TYPE_ID[type]||type};
  // Descriptive metadata label, not a translation of the original document.
  return {title:[x.brand,model.name,TYPE_ID[type]].filter(Boolean).join(" · "),original,type:TYPE_ID[type]};
 }
 function catalogRows(list,{q="",brand="",model="",type="",sort="brand"}={}){
 const terms=q.normalize("NFKC").toLowerCase().split(/\s+/).filter(Boolean);
 const compact=s=>String(s).normalize("NFKC").toLowerCase().replace(/[\s_-]+/g,"");
 const rows=list.filter(x=>{
  if(brand&&x.brand!==brand||model&&x.displayModel!==model||type&&x.docType!==type)return false;
  const hay=[x.title,x.brand,x.displayModel,x.docType,x.displayTitle,x.typeLabel].join(" ").normalize("NFKC").toLowerCase();
  return terms.every(t=>hay.includes(t)||compact(hay).includes(compact(t)));
 });
 const cmp=(a,b)=>String(a).localeCompare(String(b),"id",{numeric:true,sensitivity:"base"});
 return rows.sort((a,b)=>sort==="title"?cmp(a.title,b.title):sort==="pages"?b.pages-a.pages||cmp(a.title,b.title):cmp(a.brand,b.brand)||cmp(a.displayModel,b.displayModel)||cmp(a.title,b.title));
 }
 return {ohm,smd,cap,filter,fmt,repairMessage,plainClick,publicUrl,documentType,modelLabel,manualLabel,catalogRows};
})();
if(typeof module!=="undefined")module.exports=MTK;
