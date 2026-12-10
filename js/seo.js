"use strict";
const BASE="https://mekanik.multitekindo.com",ID=/^[a-f0-9]{64}$/;
const {createHash}=require("node:crypto"),MTK=require("./core");
function escape(s){return String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);}
function groups(docs){
 const brands=new Map(),models=new Map();
 for(const d of docs){
  if(!ID.test(d.id)||typeof d.brand!=="string"||!d.brand.trim())continue;
  const b=hash([d.brand]),m=MTK.modelLabel(d);
  if(!brands.has(b))brands.set(b,{name:d.brand,docs:[],models:new Set()});
  const group=brands.get(b);group.docs.push(d);
  if(m.source!=="unknown"){
   const key=hash([d.brand,m.name]);if(!models.has(key))models.set(key,{name:m.name,brand:d.brand,brandId:b,docs:[],inferred:false});
   const model=models.get(key);model.docs.push(d);model.inferred||=m.source==="judul";group.models.add(key);
  }
 }
 return {brands,models};
}
function hash(values){return createHash("sha256").update(JSON.stringify(values)).digest("hex");}
function sitemap(docs){
 const {brands,models}=groups(docs);
 const urls=[BASE+"/",BASE+"/directory",...Array.from(brands.keys(),k=>BASE+"/brand/"+k),...Array.from(models.keys(),k=>BASE+"/model/"+k),...docs.filter(x=>ID.test(x.id)).map(x=>BASE+"/manual/"+x.id)].slice(0,50000);
 return '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'+urls.map(url=>"<url><loc>"+escape(url)+"</loc></url>").join("")+"</urlset>";
}
function channels(){return "<a class=\"channel-wa button\" href=\"https://wa.me/62818292047?text=Halo%20Multitek%20Indonesia%2C%20saya%20mengetahui%20Multitek%20dari%20Mechanic%20Hub.%20Mohon%20bantuan%20teknis.\" data-lead=\"landing\" target=\"_blank\" rel=\"noopener noreferrer\">Chat WhatsApp</a><a class=\"channel-site button\" href=\"https://multitekindo.com/\" target=\"_blank\" rel=\"noopener noreferrer\">Website Multitek ↗</a><a class=\"channel-yt button\" href=\"https://www.youtube.com/@MultitekIndonesia\" target=\"_blank\" rel=\"noopener noreferrer\">YouTube Multitek ↗</a>";}
function detail(d){
 const url=BASE+"/manual/"+d.id,title=d.title+" | Manual Mesin Multitek",desc="Referensi manual "+[d.brand,d.model,d.title].filter(Boolean).join(" · ")+" — "+d.pages+" halaman. Baca online di Multitek Mechanic Hub.";
 return '<!doctype html><html lang="id"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+escape(title)+'</title><meta name="description" content="'+escape(desc)+'"><link rel="canonical" href="'+url+'"><meta property="og:title" content="'+escape(title)+'"><meta property="og:description" content="'+escape(desc)+'"><meta property="og:url" content="'+url+'"><meta property="og:type" content="website"><link rel="icon" href="/assets/emblem.webp"><link rel="stylesheet" href="/css/style.css"><script defer src="/js/outbound.js"></script></head><body><header><div class="wrap header"><a class="brand" href="/"><img src="/assets/emblem.webp" alt="" width="46" height="46"><span><b>MULTITEK</b><small>MECHANIC HUB</small></span></a></div></header><main class="wrap"><section class="intro"><span class="kicker">MANUAL BOOK · '+escape(d.brand)+'</span><h1>'+escape(d.title)+'</h1><p>'+escape([d.brand,d.model,d.pages+" halaman"].filter(Boolean).join(" · "))+'</p><p>Baca manual gratis, tanpa akun. Cocokkan model dan revisi mesin dengan halaman sumber sebelum melakukan perbaikan atau perubahan parameter.</p><a class="primary button" href="/?manual='+d.id+'#library">Baca manual online</a> <a class="secondary button" href="/#library">Kembali ke koleksi</a></section><div class="quick-trust"><div><strong>Multitek Indonesia</strong> · Hubungi tim atau lihat konten teknis kami.</div><div class="direct-channels">'+channels()+'</div></div><section class="panel manual-detail-preview"><img class="manual-detail-cover" src="/api/cover/'+d.id+'" alt="Cover manual" loading="lazy"><div><h2>Informasi dokumen</h2><p>'+escape([d.brand,d.model,d.pages+" halaman"].filter(Boolean).join(" · "))+'</p><p>Disediakan melalui Multitek Mechanic Hub sebagai referensi teknisi garment.</p><a class="primary button" href="/?manual='+d.id+'#library">Buka pembaca manual</a></div></section><section class="business-strip"><div><small>MULTITEK INDONESIA</small><h2>Butuh dukungan teknis?</h2><p>Konsultasi PCB, servo, control box dan kebutuhan mesin garment.</p></div><div class="business-actions direct-channels">'+channels()+'</div></section></main><footer class="wrap footer">© Multitek Indonesia</footer></body></html>';
}
function directory(docs,file){
 const {brands,models}=groups(docs),[type,key]=file.split("/");
 const group=type==="brand"?brands.get(key):type==="model"?models.get(key):null;
 if(type!=="directory"&&!group)return null;
 const title=type==="directory"?"Direktori manual mesin garment":type==="brand"?"Manual "+group.name:"Manual "+group.brand+" "+group.name;
 const desc=title+" — referensi teknis gratis dari Multitek Indonesia.";
 const cmp=(a,b)=>a.localeCompare(b,"id",{numeric:true,sensitivity:"base"});
 const row=(url,label,extra)=>'<li><a href="'+escape(url)+'">'+escape(label)+'</a> <small>'+escape(extra)+'</small></li>';
 let body="";
 if(type==="directory"){
  body='<h2>Jelajahi merek</h2><ul class="seo-directory">'+[...brands].sort((a,b)=>cmp(a[1].name,b[1].name)).map(([k,g])=>row("/brand/"+k,g.name,g.docs.length+" manual")).join("")+"</ul>";
 }else{
  const filter=type==="brand"?{brand:group.name}:{brand:group.brand,model:group.name};
  body='<p>'+group.docs.length+' dokumen dalam indeks produksi. Model sebagian berdasarkan metadata/judul; cocokkan revisi mesin.</p><a class="primary button" href="/?'+escape(new URLSearchParams(filter).toString())+'#library">Buka katalog terfilter</a>';
  if(type==="brand")body+='<h2>Model mesin</h2><ul class="seo-directory">'+[...group.models].sort((a,b)=>cmp(models.get(a).name,models.get(b).name)).map(k=>row("/model/"+k,models.get(k).name,models.get(k).docs.length+" manual")).join("")+"</ul>";
  else body+='<p><a href="/brand/'+group.brandId+'">Kembali ke merek '+escape(group.brand)+'</a></p>';
  body+='<h2>Manual tersedia</h2><ul class="seo-directory">'+group.docs.slice(0,500).map(d=>row("/manual/"+d.id,MTK.manualLabel(d).title,d.pages+" halaman")).join("")+"</ul>";
  if(group.docs.length>500)body+='<p>Menampilkan 500 manual pertama. Gunakan katalog terfilter untuk melihat semuanya.</p>';
 }
 return '<!doctype html><html lang="id"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+escape(title)+' | Multitek Mechanic Hub</title><meta name="description" content="'+escape(desc)+'"><link rel="canonical" href="'+BASE+'/'+escape(file)+'"><link rel="stylesheet" href="/css/style.css"><script defer src="/js/outbound.js"></script></head><body><header><div class="wrap header"><a class="brand" href="/"><img src="/assets/emblem.webp" width="46" height="46" alt=""><span><b>MULTITEK</b><small>MECHANIC HUB</small></span></a><a class="channel-wa button" href="https://wa.me/62818292047?text=Halo%20Multitek%20Indonesia%2C%20saya%20mengetahui%20Multitek%20dari%20Mechanic%20Hub.%20Mohon%20bantuan%20teknis." target="_blank" rel="noopener noreferrer" data-lead="landing">Chat WhatsApp</a></div></header><main class="wrap"><section class="intro"><h1>'+escape(title)+'</h1><p>'+escape(desc)+'</p><a class="primary button" href="/">Cari manual</a> <a class="secondary button" href="/directory">Semua merek</a></section><div class="quick-trust"><strong>Multitek Indonesia · Dukungan teknis garment</strong><div class="direct-channels">'+channels()+'</div></div><section class="panel">'+body+'</section><section class="business-strip"><div><h2>Multitek Indonesia</h2><p>Dukungan teknis PCB, servo, control box dan mesin garment.</p></div><div class="business-actions direct-channels">'+channels()+'</div></section></main></body></html>';
}
module.exports={sitemap,detail,directory,groups};
