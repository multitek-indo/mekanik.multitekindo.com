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
   assert.equal(url,"http://127.0.0.1:11434/api/generate");
   assert.equal(opts.redirect,"error");
   assert.deepEqual(JSON.parse(opts.body).format.required,["L0"]);
   return Response.json({done:true,response:JSON.stringify({L0:"Check"})});
  });
  assert.equal(out.L0,"Check");
 }
 for(const bad of [{done:false},{done:true,done_reason:"length",response:"{}"},{done:true,response:'{"L1":"bad"}'}])
  await assert.rejects(generate({L0:"检查"},"id",signal,async()=>Response.json(bad)));
});
function harness(){
 const state={allowed:true,rev:"a",member:null,locked:false,calls:0,sha};
 const fn=service({resolve:async()=>({pages:2,sha:state.sha}),access:{
  indexRevision:()=>state.rev,canRead:()=>state.allowed,member:()=>state.member,
  classification:()=>({locked:state.locked})},json:(res,status,data)=>{res.status=status;res.data=data;},
  blocked:()=>false,accessDenied:()=>false,layout:async()=>layout,
  engine:async()=>{state.calls++;state.during?.();return engine();}});
 return {state,async get(params="target=id",source=tag){
  const res=new EventEmitter();res.setHeader=()=>{};
  await fn({method:"GET",headers:{"x-mtk-source":source}},res,new URL("http://localhost/?"+params),id,"1");
  return res;
 }};
}
test("warm public cache still checks ACL and revision; restricted sessions bypass cache",async()=>{
 const {state,get}=harness();
 assert.equal((await get()).status,200);assert.equal((await get()).status,200);
 assert.equal(state.calls,1);state.allowed=false;
 assert.equal((await get()).status,403);state.allowed=true;state.rev="b";
 assert.equal((await get()).status,200);assert.equal(state.calls,2);
 state.locked=true;state.member="member";
 assert.equal((await get()).status,200);assert.equal((await get()).status,200);
 assert.equal(state.calls,4);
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
