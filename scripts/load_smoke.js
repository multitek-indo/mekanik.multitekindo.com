"use strict";
// Loopback only: 1–100 distinct sessions. Not a capacity guarantee.
const base="http://127.0.0.1:"+(process.env.PORT||8080),count=Number(process.argv[2]||100);
if(!Number.isInteger(count)||count<1||count>100){console.error("Usage: node scripts/load_smoke.js [1..100]");process.exit(2);}
const {performance}=require("node:perf_hooks");
const now=()=>performance.now();
async function request(path,cookie){return fetch(base+path,{headers:cookie?{cookie}:{},signal:AbortSignal.timeout(110000)});}
function stats(values){if(!values.length)return null;const a=values.slice().sort((x,y)=>x-y),p=n=>Math.round(a[Math.max(0,Math.ceil(n*a.length)-1)]);return {samples:a.length,p50_ms:p(.5),p95_ms:p(.95),max_ms:p(1)};}
async function main(){
 let documents=0;
 const start=now(),results=await Promise.all(Array.from({length:count},async(_,i)=>{
  const t=now(),stages={};let phase=t;
  const mark=k=>{const n=now();stages[k]=n-phase;phase=n;};
  const finish=status=>({status,ms:now()-t,stages});
  try{
   const s=await request("/api/session");mark("session");if(!s.ok)return finish("session:"+s.status);
   const c=s.headers.get("set-cookie").split(";")[0];
   const catalog=await request("/api/catalog",c);if(!catalog.ok)return finish("catalog:"+catalog.status);
   const docs=(await catalog.json()).documents.filter(d=>!d.restricted);mark("catalog");if(!docs.length)return finish("no_public_documents");documents=docs.length;
   const doc=docs[i%docs.length];
   const g=await request("/api/view/"+doc.id,c);mark("grant");if(!g.ok)return finish("grant:"+g.status);
   const r=await request("/api/page/"+doc.id+"/1",c);const data=Buffer.from(await r.arrayBuffer());mark("page");
   return finish(r.ok&&data.subarray(0,8).equals(Buffer.from([137,80,78,71,13,10,26,10]))?"ok":"page:"+r.status);
  }catch(e){return finish("error:"+e.name);}
 }));
 const counts={};for(const r of results)counts[r.status]=(counts[r.status]||0)+1;
 const stages={};for(const k of ["session","catalog","grant","page"])stages[k]=stats(results.filter(r=>r.status==="ok"&&Number.isFinite(r.stages[k])).map(r=>r.stages[k]));
 console.log(JSON.stringify({users:count,documents:Math.min(count,documents),elapsed_ms:Math.round(now()-start),counts,...stats(results.map(x=>x.ms)),stages},null,2));
 if(counts.ok!==count)process.exitCode=1;
}
main().catch(e=>{console.error(e.message);process.exitCode=1;});
