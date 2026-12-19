"use strict";
const test=require("node:test"),assert=require("node:assert/strict");
const {EventEmitter}=require("node:events");
const {translate,protect,sourceTag,generate,service}=require("../js/page_translation");
const {createGuard}=require("../js/content_guard");
const {createServer}=require("../server");
const id="a".repeat(64),sha="b".repeat(64),tag=sourceTag(sha);
const line={text:"请检查 P-23 参数和 CN4 接口",bbox:[.1,.1,.8,.3]};
const layout={blocks:[line,{text:"电压",term:"tegangan",bbox:[.1,.3,.5,.5]}],method:"pdf-text",uncertain:false};
const signal=AbortSignal.timeout(10000);
const engine=async()=>({L0:"Periksa parameter [[T0]] dan konektor [[T1]]"});
test("keep codes, signs, quantities and units exactly; reject altered technical data",()=>{
 for(const token of ["E-07","E013","P-01","P23","CN3","CN4","X1","Y2","DC24V","220 VAC",
   "5 kΩ","JUKI","JACK","A4B","LK-1900","±0.5 mm","-1.25V","10 rpm","90°C","E - 07"]){
  const x=protect("检查"+token+"电压");
  assert.equal(x.masked,"检查[[T0]]电压",token);
  assert.equal(x.restore("Periksa [[T0]]"),"Periksa "+token);
 }
 const p=protect("检查 P-23 和 CN4");
 for(const bad of ["[[T0]]","[[T1]] [[T0]]","[[T0]][[T0]]","[[T0]] [[T1]] E-07","[[T0]] [[T1]] 500","[[T0]] [[T1]]\n"])
  assert.throws(()=>p.restore(bad));
});
test("only translated lines, exact glossary, no raw source, bad Chinese output refused",async()=>{
 const result=await translate(layout,"id",signal,engine);
 assert.equal(result.blocks[0].translated,"Periksa parameter P-23 dan konektor CN4");
 assert.equal(result.blocks[1].translated,"tegangan");
 assert.ok(!JSON.stringify(result).includes("请检查"));
 assert.deepEqual(result.blocks[0].bbox,line.bbox);
 for(const bad of ["检查 [[T0]] 和 [[T1]]","[[T0]] [[T1]]","Periksa konektor [[T0]]"])
  await assert.rejects(translate(layout,"id",signal,async()=>({L0:bad})));
 await assert.rejects(translate(layout,"xx",signal,engine));
});
test("local-only model, bounded structured response, all target languages",async()=>{
 for(const target of ["id","en","zh-Hans","ja","th","fil","vi"]){
  const out=await generate({L0:"检查"},target,signal,async(url,opts)=>{
   assert.equal(url,"http://127.0.0.1:11435/api/generate");
   assert.equal(opts.redirect,"error");
   const body=JSON.parse(opts.body);
   assert.equal(body.keep_alive,"60s");assert.equal(body.options.num_thread,2);
   assert.equal(body.options.num_ctx,4096);
   assert.deepEqual(JSON.parse(opts.body).format.required,["L0"]);
   return Response.json({done:true,response:JSON.stringify({L0:"Check"})});
  });
  assert.equal(out.L0,"Check");
 }
 for(const bad of [{done:false},{done:true,done_reason:"length",response:"{}"},{done:true,response:'{"L1":"bad"}'}])
  await assert.rejects(generate({L0:"检查"},"id",signal,async()=>Response.json(bad)));
});
function harness(extra={}){
 const state={allowed:true,rev:"a",member:null,locked:false,calls:0,sha};
 const fn=service({resolve:async()=>({pages:2,sha:state.sha}),access:{
  indexRevision:()=>state.rev,canRead:()=>state.allowed,member:()=>state.member,
  classification:()=>({locked:state.locked})},json:(res,status,data)=>{res.status=status;res.data=data;},
  blocked:()=>false,accessDenied:()=>false,layout:async()=>layout,
  digest:sha,canRun:()=>true,engine:async()=>{state.calls++;state.during?.();return engine();},...extra});
 return {state,async get(params="target=id",source=tag,action="generate"){
  const res=new EventEmitter();res.setHeader=()=>{};
  await fn({method:"GET",headers:{"x-mtk-source":source,"x-mtk-action":action}},res,new URL("http://localhost/?"+params),id,"1");
  return res;
 }};
}
test("warm public cache still checks ACL and revision; restricted sessions bypass cache",async()=>{
 const {state,get}=harness();
 assert.equal((await get()).status,200);assert.equal((await get()).status,200);
 assert.equal(state.calls,1);state.allowed=false;
 assert.equal((await get()).status,403);state.allowed=true;state.rev="b";
 assert.equal((await get()).status,200);assert.equal(state.calls,1);
 state.locked=true;state.member="member";
 assert.equal((await get()).status,200);assert.equal((await get()).status,200);
 assert.equal(state.calls,3);
 assert.equal((await get("target=id",sourceTag(id))).status,409);
 for(const bad of ["target=xx","target=id&target=id","target=id&mode=x","target=id&path=file"])
  assert.equal((await get(bad)).status,400);
});
test("changes to membership, revision or PDF while translating suppress response",async()=>{
 for(const [key,value,status] of [["allowed",false,403],["rev","b",409],["sha",id,409]]){
  const {state,get}=harness();state.during=()=>{state[key]=value;};
  const res=await get();assert.equal(res.status,status);assert.ok(!res.data.blocks);
 }
});
test("translation budget is separate from PNG navigation",()=>{
 const g=createGuard(),req={socket:{remoteAddress:"127.0.0.1"},headers:{}};
 const res=new EventEmitter();res.setHeader=(k,v)=>{req.headers.cookie=v.split(";")[0];};
 g.issue(req,res);g.check(req,res,"grant",id);
 for(let i=0;i<20;i++){assert.equal(g.check(req,res,"translation",id),null);res.emit("finish");res.emit("close");}
 assert.equal(g.check(req,res,"translation",id).status,429);
 assert.equal(g.check(req,res,"page",id),null);
});
test("feature flag, real session and document grant required before extraction",async t=>{
 const old=process.env.MTK_PDF_TRANSLATE;
 t.after(()=>{if(old===undefined)delete process.env.MTK_PDF_TRANSLATE;else process.env.MTK_PDF_TRANSLATE=old;});
 for(const enabled of ["0","1"]){
  process.env.MTK_PDF_TRANSLATE=enabled;
  const server=createServer();await new Promise(r=>server.listen(0,"127.0.0.1",r));
  try{
   const base="http://127.0.0.1:"+server.address().port,url=base+"/api/document/"+id+"/page/1/translation?target=id";
   const headers={"x-mtk-source":tag};
   assert.equal((await fetch(url,{headers})).status,enabled==="0"?404:401);
   const s=await fetch(base+"/api/session");headers.cookie=s.headers.get("set-cookie").split(";")[0];
   assert.equal((await fetch(url,{headers})).status,enabled==="0"?404:403);
   assert.equal((await fetch(base+"/js/page_translation.js")).status,404);
  }finally{await new Promise(r=>server.close(r));}
 }
});
const budget=require("../js/pdf_budget");
const fs=require("node:fs/promises"),os=require("node:os"),path=require("node:path");
test("watchdog lease is time and digest bound; missing or broken closes the gate",()=>{
 const now=12345;
 for(const [d,until,ok] of [[sha,20000,true],[id,20000,false],[sha,now,false],[sha,30000,false]]){
  assert.equal(budget.permitted(sha,()=>JSON.stringify({digest:d,until}),now),ok);
 }
 assert.equal(budget.permitted(sha,()=>{throw Error();}),false);
 assert.equal(budget.permitted(sha,()=>"oops"),false);
});
test("cache-only visits never enqueue; 100 cold requests share a single generation and resolver",async()=>{
 let count=0,lookups=0;
 const {get}=harness({resolve:async()=>{lookups++;return {pages:2,sha};},engine:async()=>{
  count++;await new Promise(r=>setTimeout(r,20));return engine();
 }});
 assert.equal((await get(undefined,tag,"cache")).status,204);
 assert.equal((await get(undefined,tag,"poll")).status,503);
 assert.equal(count,0);
 lookups=0;
 const results=await Promise.all(Array.from({length:100},()=>get()));
 assert.equal(results.filter(r=>r.status===200).length,100);
 assert.equal(count,1);assert.equal(lookups,2);
 assert.equal((await get(undefined,tag,"cache")).status,200);
});
test("a full queue sheds extra work, runs serially and returns 202 before completion",async()=>{
 let count=0,active=0,peak=0,release;
 const hold=new Promise(r=>{release=r;});
 const {get}=harness({wait:5,engine:async()=>{
  count++;active++;peak=Math.max(peak,active);await hold;active--;return engine();
 }});
 const res=await Promise.all(["id","en","vi","ja","fil","th"].map(t=>get("target="+t)));
 assert.deepEqual(res.map(x=>x.status),[202,202,202,503,503,503]);
 assert.equal(count,1);release();
 await new Promise(r=>setTimeout(r,25));
 assert.equal(peak,1);assert.equal(count,3);
 assert.equal((await get(undefined,tag,"poll")).status,200);
});
test("pressure denies misses, drops an in-flight result and permits warm reads",async()=>{
 let ready=true;
 const {state,get}=harness({canRun:()=>ready});
 assert.equal((await get()).status,200);
 ready=false;
 assert.equal((await get()).status,200);
 assert.equal((await get("target=en")).status,503);
 ready=true;state.during=()=>{ready=false;};
 assert.equal((await get("target=vi")).status,503);
 assert.equal(state.calls,2);
});
test("disk cache survives process replacement, rejects corruption and never stores member results",async t=>{
 const dir=await fs.mkdtemp(path.join(os.tmpdir(),"pdf-reader-"));
 t.after(()=>fs.rm(dir,{recursive:true,force:true}));
 const one=harness({disk:budget.cache(dir)});
 assert.equal((await one.get()).status,200);
 const two=harness({disk:budget.cache(dir),canRun:()=>false});
 two.state.rev="after index publish";
 assert.equal((await two.get()).status,200);
 assert.equal(two.state.calls,0);
 assert.equal((await harness({digest:id,disk:budget.cache(dir),canRun:()=>false}).get()).status,503);
 two.state.allowed=false;
 assert.equal((await two.get()).status,403);
 one.state.member="member";one.state.locked=true;
 assert.equal((await one.get("target=en")).status,200);
 const files=await fs.readdir(dir);assert.equal(files.length,1);
 await fs.writeFile(path.join(dir,files[0]),"bad");
 assert.equal((await harness({disk:budget.cache(dir),canRun:()=>false}).get()).status,503);
});
