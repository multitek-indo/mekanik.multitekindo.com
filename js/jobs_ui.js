"use strict";
const el=id=>document.getElementById(id);
const make=(tag,value)=>{const n=document.createElement(tag);n.textContent=value;return n;};
const mode=location.pathname.replace(/\/$/,"");
let page=1,busy=false;
async function request(url,options){const r=await fetch(url,{cache:"no-store",...options});let j;try{j=await r.json();}catch{throw Error("Layanan belum tersedia.");}if(!r.ok)throw Error(j.error||"Permintaan gagal.");return j;}
function safeLink(url){try{const u=new URL(url);return ["https:","http:"].includes(u.protocol)&&!u.username&&!u.password?u.href:"";}catch{return "";}}
function link(label,url){const a=make("a",label);a.href=url;a.className="button secondary";a.rel="noopener noreferrer";a.target="_blank";return a;}
function jobCard(x){
 const card=make("article","");card.className="card job-card"+(x.has_poster?"":" no-poster");
 const content=make("div",""),title=make("h2",x.title||"Lowongan kerja");content.append(title,make("strong",x.company));
 const meta=make("p",new Date(x.created).toLocaleDateString("id-ID",{dateStyle:"medium"})+" · Berlaku hingga "+new Date(x.expires).toLocaleDateString("id-ID",{dateStyle:"medium"}));meta.className="meta";content.append(meta);
 for(const [k,v] of [["Lokasi",x.address],["PIC",x.pic],["Kontak",x.phone]])if(v)content.append(make("p",k+": "+v));
 if(x.description)content.append(make("p",x.description));
 const actions=make("div","");actions.className="job-actions";
 const source=safeLink(x.website);if(source)actions.append(link("Lihat sumber / cara melamar ↗",source));
 const digits=(x.phone||"").replace(/\D/g,"");const phone=digits.startsWith("0")?"62"+digits.slice(1):digits;
 if(/^[1-9]\d{7,14}$/.test(phone))actions.append(link("Hubungi PIC via WhatsApp","https://wa.me/"+phone));
 content.append(actions);card.append(content);
 if(x.has_poster){const a=document.createElement("a"),img=document.createElement("img");a.href="/api/jobs/poster/"+x.id;a.target="_blank";a.rel="noopener noreferrer";img.src=a.href;img.alt="Poster lowongan "+x.company;img.loading="lazy";a.append(img);card.append(a);}
 return card;
}
async function load(){
 if(busy)return;busy=true;el("prev").disabled=el("next").disabled=true;el("list-status").textContent=MTKI.t("Memuat lowongan...");
 try{const x=await request("/api/jobs?page="+page);el("job-list").replaceChildren(...x.rows.map(jobCard));el("list-status").textContent=x.total?x.total+" lowongan aktif":"Belum ada lowongan. Jadilah perusahaan pertama yang memasang lowongan.";el("page-label").textContent="Halaman "+page+" / "+Math.max(1,Math.ceil(x.total/20));el("prev").disabled=page<=1;el("next").disabled=page*20>=x.total;}catch(e){el("list-status").textContent=e.message;}finally{busy=false;}
}
el("prev").onclick=()=>{if(page>1){page--;void load();}};
el("next").onclick=()=>{if(page<10){page++;void load();}};
function base64(file){return new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(String(r.result).split(",")[1]);r.onerror=()=>reject(Error("Gagal membaca poster."));r.readAsDataURL(file);});}
el("job-form").onsubmit=async e=>{
 e.preventDefault();const f=e.currentTarget,button=el("submit-job"),status=el("form-status");if(button.disabled)return;button.disabled=true;status.className="";status.textContent="Memeriksa dan mengirim lowongan...";
 try{
  const data={};for(const k of ["company","title","address","pic","phone","website","description","trap"])data[k]=f.elements[k].value.trim();data.consent=f.elements.consent.checked;
  const file=f.elements.poster.files[0];if(file){if(file.size>10*1024*1024)throw Error("Poster maksimal 10 MB.");data.poster=await base64(file);}
  await request("/api/jobs",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
  f.reset();status.className="success";status.replaceChildren(make("strong","Lowongan berhasil diterbitkan. "),link("Lihat daftar lowongan","/lowongan"));
 }catch(err){status.className="error";status.textContent=err.message;}finally{button.disabled=false;}
};
async function init(){
 if(mode==="/donasi"){
  el("donation").hidden=false;el("nav-donate").setAttribute("aria-current","page");document.title="Traktir kopi developer | Multitek Mechanic Hub";
  try{const x=await request("/api/donation");const u=safeLink(x.url);if(u&&u.startsWith("https://")){el("donate-link").href=u;el("donate-link").hidden=false;el("donate-status").textContent="Terima kasih atas dukungan Anda.";}else el("donate-status").textContent="Link donasi belum diaktifkan oleh pengelola.";}catch(e){el("donate-status").textContent=e.message;}return;
 }
 el("nav-jobs").setAttribute("aria-current","page");
 if(mode==="/lowongan/pasang"){
  el("posting").hidden=false;document.title="Pasang lowongan gratis | Multitek Mechanic Hub";
  try{await request("/api/jobs");el("submit-job").disabled=false;}catch(e){el("form-status").textContent=e.message;}return;
 }
 el("listing").hidden=false;document.title="Lowongan kerja | Multitek Mechanic Hub";await load();
}
void init();
