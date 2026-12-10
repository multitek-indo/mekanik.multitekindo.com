"use strict";
const test=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs/promises"),os=require("node:os"),path=require("node:path");
const {createPrerender,pauseReason}=require("../js/prerender");
const {createDiskCache}=require("../js/render_disk_cache");
const GiB=1024**3, a="a".repeat(64),b="b".repeat(64);
const png=Buffer.from("89504e470d0a1a0a01020304","hex");
test("Pre-render disabled by default and covers precede first pages; restricted IDs never warm",async()=>{
 const calls=[],options={revision:()=>"r",readCatalog:async()=>({documents:[{id:a,pages:2},{id:b,pages:3}]}),allowed:id=>id===a,guard:()=>null,warm:async(id,cover,valid)=>{assert.ok(valid());calls.push([id,cover]);return "written";}};
 const off=createPrerender(options);await off.tick();assert.deepEqual(calls,[]);
 const engine=createPrerender({...options,enabled:true});
 for(let i=0;i<5;i++)await engine.tick();
 assert.deepEqual(calls,[[a,true],[a,false]]);
 assert.equal(engine.status().state,"complete");assert.equal(engine.status().skipped,2);
});
test("Busy server, policy revocation, and index revision prevent stale warming",async()=>{
 let busy=true,rev="r",publicDoc=true,attempts=0;
 const engine=createPrerender({enabled:true,revision:()=>rev,readCatalog:async()=>({documents:[{id:a,pages:1}]}),allowed:()=>publicDoc,guard:()=>busy?"foreground_busy":null,warm:async(id,cover,valid)=>{attempts++;assert.ok(valid());publicDoc=false;assert.equal(valid(),false);return "deferred";}});
 await engine.tick();assert.equal(attempts,0);assert.equal(engine.status().reason,"foreground_busy");
 busy=false;await engine.tick();assert.equal(engine.status().processed,0);
 rev="r2";await engine.tick();assert.equal(engine.status().skipped,1);
});
test("Concurrent ticks allow only one active background task",async()=>{
 let finish,attempts=0;
 const engine=createPrerender({enabled:true,revision:()=>"r",readCatalog:async()=>({documents:[{id:a,pages:1}]}),allowed:()=>true,guard:()=>null,warm:()=>{attempts++;return new Promise(r=>finish=r);}});
 const first=engine.tick();await Promise.resolve();await engine.tick();assert.equal(attempts,1);
 finish("cached");await first;assert.equal(engine.status().cached,1);
});
test("Resource guard fails closed during OCR or unavailable resources",()=>{
 let status="published",memory=3*GiB/1024,disk=10*GiB,load=0,full=false;
 const io={statSync:()=>{if(!full)throw Object.assign(Error(),{code:"ENOENT"});},readFileSync:p=>p.endsWith("incremental-job.json")?JSON.stringify({status}):"MemAvailable: "+memory+" kB\n",statfsSync:()=>({bavail:disk,bsize:1})};
 const args={index:"/data/manuals.sqlite",cacheDir:"/cache",stats:{enabled:true},busy:false,io,load:()=>load};
 assert.equal(pauseReason(args),null);
 assert.equal(pauseReason({...args,busy:true}),"foreground_busy");
 status="building";assert.equal(pauseReason(args),"incremental_building");
 status="published";full=true;assert.equal(pauseReason(args),"full_ocr");full=false;
 load=4;assert.equal(pauseReason(args),"cpu_load");load=0;
 memory=1024;assert.equal(pauseReason(args),"memory");memory=3*GiB/1024;
 disk=4*GiB;assert.equal(pauseReason(args),"disk_free");disk=10*GiB;
 assert.equal(pauseReason({...args,stats:{enabled:true,bytes:7*GiB}}),"cache_budget");
 assert.equal(pauseReason({...args,io:{...io,readFileSync:()=>{throw Error();}}}),"resource_state_unknown");
});
test("Background cache writes cannot evict visitor entries or exceed budget; no background hit counters",async()=>{
 const dir=await fs.mkdtemp(path.join(os.tmpdir(),"mtk-pre-"));
 try{
  const cache=createDiskCache({dir,maxBytes:88,maxEntries:2});
  assert.ok(await cache.put("visitor",png));
  assert.equal(await cache.put("warm",png,{background:true,budget:44}),false);
  assert.equal(await cache.put("warm",png,{background:true,allowed:()=>false}),false);
  assert.ok(await cache.put("warm",png,{background:true,budget:88}));
  assert.equal(await cache.put("third",png,{background:true,budget:88}),false);
  const before=cache.stats();
  assert.deepEqual(await cache.get("visitor",{background:true}),png);
  assert.equal(cache.stats().hits,before.hits);
  assert.equal(cache.stats().evictions,0);
  assert.deepEqual(await cache.get("visitor"),png);
 }finally{await fs.rm(dir,{recursive:true,force:true});}
});
