"use strict";
// Controlled loopback only: 100 distinct anonymous browser sessions, one page each.
// Run after normal tests; measures actual server and watermarked renderer, not a capacity guarantee.
const base="http://127.0.0.1:"+(process.env.PORT||8080),count=100;
async function request(path,cookie){return fetch(base+path,{headers:cookie?{cookie}:{},signal:AbortSignal.timeout(110000)});}
async function main(){
 let documents=0;
 const start=Date.now(),results=await Promise.all(Array.from({length:count},async(_,i)=>{
  const t=Date.now();
  try{
   const s=await request("/api/session");if(!s.ok)return {status:"session:"+s.status,ms:Date.now()-t};
   const c=s.headers.get("set-cookie").split(";")[0];
   const catalog=await request("/api/catalog",c);if(!catalog.ok)return {status:"catalog:"+catalog.status,ms:Date.now()-t};
   const docs=(await catalog.json()).documents.filter(d=>!d.restricted);if(!docs.length)return {status:"no_public_documents",ms:Date.now()-t};documents=docs.length;
   const doc=docs[i%docs.length];
   const g=await request("/api/view/"+doc.id,c);if(!g.ok)return {status:"grant:"+g.status,ms:Date.now()-t};
   const r=await request("/api/page/"+doc.id+"/1",c);const data=Buffer.from(await r.arrayBuffer());
   return {status:r.ok&&data.subarray(0,8).equals(Buffer.from([137,80,78,71,13,10,26,10]))?"ok":"page:"+r.status,ms:Date.now()-t};
  }catch(e){return {status:"error:"+e.name,ms:Date.now()-t};}
 }));
 const counts={};for(const r of results)counts[r.status]=(counts[r.status]||0)+1;
 const times=results.map(x=>x.ms).sort((a,b)=>a-b);
 console.log(JSON.stringify({users:count,documents:Math.min(count,documents),elapsed_ms:Date.now()-start,counts,p50_ms:times[49],p95_ms:times[94],max_ms:times[99]},null,2));
 if(counts.ok!==count)process.exitCode=1;
}
main().catch(e=>{console.error(e.message);process.exitCode=1;});
