"use strict";
const BASE="https://mekanik.multitekindo.com",ID=/^[a-f0-9]{64}$/;
function escape(s){return String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);}
function sitemap(docs){
 const urls=[BASE+"/",...docs.filter(x=>ID.test(x.id)).slice(0,49999).map(x=>BASE+"/manual/"+x.id)];
 return '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'+urls.map(url=>"<url><loc>"+escape(url)+"</loc></url>").join("")+"</urlset>";
}
function detail(d){
 const url=BASE+"/manual/"+d.id,title=d.title+" | Manual Mesin Multitek",desc="Referensi manual "+[d.brand,d.model,d.title].filter(Boolean).join(" · ")+" — "+d.pages+" halaman. Baca online di Multitek Mechanic Hub.";
 return '<!doctype html><html lang="id"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+escape(title)+'</title><meta name="description" content="'+escape(desc)+'"><link rel="canonical" href="'+url+'"><meta property="og:title" content="'+escape(title)+'"><meta property="og:description" content="'+escape(desc)+'"><meta property="og:url" content="'+url+'"><meta property="og:type" content="website"><link rel="icon" href="/assets/emblem.webp"><link rel="stylesheet" href="/css/style.css"></head><body><header><div class="wrap header"><a class="brand" href="/"><img src="/assets/emblem.webp" alt="" width="46" height="46"><span><b>MULTITEK</b><small>MECHANIC HUB</small></span></a></div></header><main class="wrap"><section class="intro"><span class="kicker">MANUAL BOOK · '+escape(d.brand)+'</span><h1>'+escape(d.title)+'</h1><p>'+escape([d.brand,d.model,d.pages+" halaman"].filter(Boolean).join(" · "))+'</p><p>Baca manual secara online. Cocokkan model dan revisi mesin dengan halaman sumber sebelum melakukan perbaikan atau perubahan parameter.</p><a class="primary button" href="/?manual='+d.id+'#library">Baca manual online</a> <a class="secondary button" href="/#library">Kembali ke koleksi</a></section></main></body></html>';
}
module.exports={sitemap,detail};
