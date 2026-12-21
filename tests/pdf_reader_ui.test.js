"use strict";
const test=require("node:test"),assert=require("node:assert/strict");
const fs=require("node:fs"),vm=require("node:vm"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../js/pdf_reader.js"),"utf8");
function harness(){
 const elements=[],requests=[],timers=new Map();
 let seq=0;
 class Element{
  constructor(tag){this.tag=tag;this.children=[];this.style={};this.dataset={};elements.push(this);}
  append(...items){this.children.push(...items);}
  before(){}
  remove(){this.removed=true;}
  setAttribute(){}
  add(o){this.children.push(o);}
  replaceChildren(...items){this.children=items.flatMap(x=>x.tag==="fragment"?x.children:[x]);}
  get selectedOptions(){return this.children.filter(x=>x.value===this.value);}
 }
 class Option{constructor(text,value){this.text=text;this.value=value;}}
 const context={Event,history:{replaceState(state){this.state=state;}},document:{
  getElementById:()=>({dispatchEvent(){context.MTKI.locale=this.value;}}),createElement:t=>new Element(t),createDocumentFragment:()=>new Element("fragment"),
  querySelectorAll:()=>[new Option("Indonesia","id"),new Option("English","en")]},
  MTKI:{locale:"id",t:s=>s},AbortController,URLSearchParams,Option,
  setTimeout(fn,delay){timers.set(++seq,{fn,delay});return seq;},clearTimeout(k){timers.delete(k);}};
 vm.runInNewContext(source,context);
 const s={doc:{id:"a".repeat(64),pages:2},page:1,slots:[0,1].map(()=>({image:{naturalWidth:1400,naturalHeight:2200},
  sourceTag:"b".repeat(64),paper:new Element("div"),state:"loaded"}))};
 const reader=context.MTKPageReader({s,content:new Element("div"),dialog:{open:true},
  allowDocument:async()=>{},protectedFetch:(url,opts)=>new Promise(resolve=>requests.push({url,opts,resolve})),
  jumpPage(n){s.page=n;reader.update();}});
 const [mode,lang]=elements.filter(x=>x.tag==="select");
 const find=cls=>elements.find(e=>e.className===cls);
 const start=async(delay=450)=>{
  for(const [k,t] of [...timers])if(t.delay===delay){timers.delete(k);void t.fn();}
  await new Promise(r=>setImmediate(r));
 };
 const send=async (i,text,tgt="id",n=1)=>{
  requests[i].resolve({status:200,ok:true,json:async()=>({page:n,target:tgt,method:"pdf-text",
   blocks:[{bbox:[0,0,.3,.2],translated:text}]})});await new Promise(r=>setImmediate(r));
 };
 return {s,reader,mode,lang,requests,find,start,send,locale:context.MTKI,history:context.history,body:find("pdf-lines")};
}
test("uses dashboard locale; rapid language switch, jump, stale result and disposal",async()=>{
 const h=harness();h.reader.update();await h.start();
 assert.equal(h.mode.value,"translated");assert.equal(h.lang.value,"id");
 assert.match(h.requests[0].url,/page\/1\/translation\?target=id/);
 h.mode.value="split";h.mode.onchange();
 h.locale.locale="en";h.mode.value="translated";h.reader.update();await h.start();
 assert.equal(h.mode.value,"translated");
 assert.equal(h.requests[0].opts.signal.aborted,true);
 await h.send(1,"Voltage","en");await h.send(0,"tegangan");
 assert.equal(h.body.children[0].textContent,"Voltage");
 h.mode.value="translated";h.mode.onchange();h.body.children[0].onclick();
 assert.equal(h.mode.value,"split");assert.ok(h.find("pdf-correspondence"));
 h.find("pdf-result-head").children[2].onclick();await h.start();
 assert.match(h.requests[2].url,/page\/2\/translation\?target=en/);
 h.reader.dispose();await h.send(2,"too late","en",2);
 assert.equal(h.body.children.length,0);assert.equal(h.find("pdf-stage").removed,true);
});
test("failure leaves image readable and original mode cancels delayed work",async()=>{
 const h=harness();h.reader.update();await h.start();
 h.requests[0].resolve({ok:false,status:503});
 await new Promise(r=>setImmediate(r));
 assert.match(h.find("pdf-notice").textContent,/tidak tersedia/);
 assert.equal(h.find("pdf-stage").dataset.ready,undefined);
 h.reader.update(true);h.mode.value="original";h.mode.onchange();await h.start();
 assert.equal(h.requests.length,1);assert.equal(h.find("pdf-result").hidden,true);
});
test("automatic translation polls without scheduling a second generation",async()=>{
 const h=harness();h.reader.update();await h.start();
 assert.equal(h.requests[0].opts.headers["X-MTK-Action"],"generate");
 h.requests[0].resolve({ok:true,status:202});
 await new Promise(r=>setImmediate(r));
 await h.start(10000);
 assert.equal(h.requests[1].opts.headers["X-MTK-Action"],"poll");
 h.mode.value="original";h.mode.onchange();
 await h.send(1,"stale");assert.equal(h.body.children.length,0);
});
test("reader language change uses dashboard and remembers only the current position",async()=>{
 const h=harness();h.s.page=2;h.lang.value="en";h.lang.onchange();
 assert.equal(h.locale.locale,"en");
 assert.equal(h.history.state.mtkResume.page,2);
 assert.equal(h.history.state.mtkResume.id,h.s.doc.id);
 assert.equal(h.history.state.mtkResume.locale,"en");
});
