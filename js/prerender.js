"use strict";
const fs=require("node:fs"),path=require("node:path"),os=require("node:os");
const GiB=1024**3, ID=/^[a-f0-9]{64}$/;

// Fail closed on unknown resource state. No shell, network or index writes.
function pauseReason({index,cacheDir,stats,busy,io=fs,load=()=>os.loadavg()[0],budget=7*GiB}){
 if(!index||!cacheDir||!stats.enabled)return "cache_or_index_unavailable";
 if(busy)return "foreground_busy";
 try{
  const base=path.dirname(index);
  try{io.statSync(path.join(base,"full-ocr-stage.sqlite.work.sqlite"));return "full_ocr";}catch(e){if(e.code!=="ENOENT")return "ocr_state_unknown";}
  const job=JSON.parse(io.readFileSync(path.join(base,"incremental-job.json"),"utf8"));
  if(!["idle","published","discarded"].includes(job.status))return "incremental_"+(typeof job.status==="string"&&/^[a-z_]{1,30}$/.test(job.status)?job.status:"unknown");
  if(load()>=4)return "cpu_load";
  const mem=/^MemAvailable:\s+(\d+)\s+kB$/m.exec(io.readFileSync("/proc/meminfo","utf8"));
  if(!mem||Number(mem[1])*1024<2*GiB)return "memory";
  const disk=io.statfsSync(cacheDir);
  if(disk.bavail*disk.bsize<5*GiB)return "disk_free";
  if((stats.bytes||0)>=budget||(stats.entries||0)>=16000)return "cache_budget";
 }catch{return "resource_state_unknown";}
 return null;
}

// Single asynchronous task; no synthetic visitor sessions or public endpoints.
// Restart scans the catalog again, skipping verified cached images.
function createPrerender({enabled=false,interval=1000,revision,readCatalog,allowed,guard,warm,report=()=>{}}){
 let timer=null,closed=false,running=false,rev=null,docs=[],cursor=0,loaded=false;
 const state={state:enabled?"standby":"disabled",reason:null,processed:0,total:0,written:0,cached:0,skipped:0,errors:0};
 function emit(status,reason=null){state.state=status;state.reason=reason;try{report({...state});}catch{}}
 async function tick(){
  if(!enabled||closed||running)return;
  running=true;
  try{
   const why=guard();if(why)return emit("paused",why);
   const current=revision();if(!current)return emit("paused","index_unavailable");
   if(current!==rev||!loaded){
    const data=await readCatalog();
    if(closed||revision()!==current)return emit("paused","index_changed");
    if(!Array.isArray(data?.documents))throw Error("Invalid catalog");
    docs=data.documents.filter(d=>ID.test(d.id)&&Number.isInteger(d.pages)&&d.pages>0).map(d=>d.id);
    cursor=0;rev=current;loaded=true;
    Object.assign(state,{processed:0,total:docs.length*2,written:0,cached:0,skipped:0,errors:0});
   }
   if(cursor>=state.total)return emit("complete");
   const blocked=guard();if(blocked)return emit("paused",blocked);
   // All covers first, then full first pages.
   const id=docs[cursor%docs.length],cover=cursor<docs.length;
   if(!allowed(id)){cursor++;state.processed++;state.skipped++;return emit("running");}
   const valid=()=>!closed&&revision()===current&&!guard()&&allowed(id);
   const outcome=await warm(id,cover,valid);
   if(closed)return;
   if(outcome==="deferred")return emit("paused",guard()||"deferred");
   cursor++;state.processed++;
   if(outcome==="written")state.written++;
   else if(outcome==="cached")state.cached++;
   else state.errors++;
   emit("running");
  }catch{emit("paused","operation_error");}
  finally{running=false;}
 }
 function start(){if(enabled&&!closed&&!timer){timer=setInterval(()=>void tick(),interval);timer.unref?.();}}
 function stop(){closed=true;if(timer)clearInterval(timer);timer=null;emit("stopped");}
 return {start,stop,tick,status:()=>({...state})};
}
module.exports={createPrerender,pauseReason};
