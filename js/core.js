"use strict";
const MTK=(()=>{
 const valid=n=>Number.isFinite(n)&&n>=0;
 const fmt=n=>Number(n.toPrecision(8)).toLocaleString("id-ID",{maximumSignificantDigits:8});
 function ohm({v,i,r}){let a=[v,i,r].map(x=>String(x??"").trim()===""?null:Number(x));if(a.filter(x=>x!==null).length!==2||a.some(x=>x!==null&&!valid(x)))throw Error("Isi tepat dua nilai nonnegatif yang valid.");[v,i,r]=a;if(v===null)v=i*r;else if(i===null){if(r===0)throw Error("Resistansi nol: arus tidak dapat ditentukan.");i=v/r;}else{if(i===0)throw Error("Arus nol: resistansi tidak dapat ditentukan.");r=v/i;}if(![v,i,r,v*i].every(valid))throw Error("Nilai di luar rentang.");return {v,i,r,p:v*i};}
 function smd(mark){const s=String(mark).trim().toUpperCase();let n;if(/^\d{3,4}$/.test(s))n=Number(s.slice(0,-1))*10**Number(s.slice(-1));else if(/^(?:\d+R\d*|R\d+)$/.test(s))n=Number(s.replace("R","."));else throw Error("Marking tidak didukung.");if(!valid(n))throw Error("Nilai tidak valid.");return n;}
 function cap(value,unit){const m={pf:1,nf:1000,uf:1000000};const n=Number(value);if(String(value).trim()===""||!valid(n)||!Object.hasOwn(m,unit)||!valid(n*m[unit]))throw Error("Nilai atau satuan tidak valid.");const pf=n*m[unit];return {pf,nf:pf/1000,uf:pf/1000000};}
 function filter(list,q="",brand="",kind=""){const terms=q.trim().toLowerCase().split(/\s+/).filter(Boolean);return list.filter(x=>(!brand||x.brand===brand)&&(!kind||x.kind===kind)&&terms.every(t=>[x.brand,x.model,x.title,x.description,x.code].join(" ").toLowerCase().includes(t)));}
 function repairMessage(d){return ["Halo Multitek, saya ingin mengajukan pemeriksaan servis.","Mesin: "+String(d.machine).trim(),"Gejala: "+String(d.symptom).trim(),"Kota: "+(String(d.city??"").trim()||"-"),"Mohon informasi pemeriksaan dan estimasi biaya.","Sumber: Mechanic Hub"].join("\n");}
 function publicUrl(value){try{const u=new URL(value);return u.protocol==="https:"&&!u.username&&!u.password?u.href:null;}catch{return null;}}
 return {ohm,smd,cap,filter,fmt,repairMessage,publicUrl};
})();
if(typeof module!=="undefined")module.exports=MTK;
