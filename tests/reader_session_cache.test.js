"use strict";
// Execute the real frontend functions, with a deterministic minimal DOM/HTTP harness.
const test=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../js/main.js"),"utf8");
function section(start,end){const a=source.indexOf(start),b=source.indexOf(end,a);assert(a>=0&&b>a);return source.slice(a,b);}
const helpers=section("function readerBlobCache(","const content=");
const scheduler=section("function updateReader(){",'content.addEventListener("scroll"');
function harness({restricted=false,member="",fetcher}={}){
 let requests=[],revoked=[],timers=new Set(),calls=0,clock=0,scrollPage=1,queued=0;
 const fakeURL={createObjectURL:()=> "blob:test-"+(++calls),revokeObjectURL:v=>revoked.push(v)};
 function element(tag){return {tag,naturalWidth:100,naturalHeight:140,style:{setProperty(){}},append(){},remove(){this.removed=true;},set src(v){this.url=v;queueMicrotask(()=>this.onload?.());}};}
 const slots=Array.from({length:120},(_,i)=>({node:{offsetTop:i*100,offsetHeight:100,style:{setProperty(){}}},paper:element("div"),note:element("div"),state:"idle",image:null}));
 const state={doc:{restricted,title:"Fixture",url:"api/page/fixture",pages:120},slots,loaded:new Set(),inflight:new Map(),markCache:new Map(),parallel:2,disposed:false,hits:[],hit:-1};
 const content={get scrollTop(){return (scrollPage-1)*100;},clientHeight:95};
 const env={state,member,content,URL:fakeURL,AbortController,el:element,MTKI:{t:s=>s},
  Date:{now:()=>clock,parse:Date.parse},setTimeout(fn,delay){const x={fn,at:clock+delay};timers.add(x);return x;},clearTimeout(x){timers.delete(x);},
  visiblePage(){return scrollPage;},setReaderPage(){},anchorOf(){return {};},restoreAnchor(){},paintMarks(){},focusMark(){},queueReader(){queued++;},
  allowDocument:async()=>{},protectedFetch:async(url,options)=>{requests.push({url,options});return fetcher?fetcher(url,options):{ok:true,status:200,headers:{get:()=>null},blob:async()=>({size:4})};},
  dialog:{close(){}},showMember(){}};
 const make=new Function(...Object.keys(env), "let reader=state,memberName=member;"+helpers+scheduler+";return {readerBlobCache,readerPagePlan,readerRetrySeconds,readerWaitText,canCacheReader,disposeReader,updateReader,startReaderPage};");
 const api=make(...Object.values(env));state.cache=api.readerBlobCache(64,16,100,()=>clock);
 return {...api,state,requests,revoked,timers,at(n){scrollPage=n;},tick(n){clock=n;for(const t of [...timers])if(t.at<=clock){timers.delete(t);t.fn();}},queued:()=>queued};
}
const flush=async()=>{for(let i=0;i<12;i++)await Promise.resolve();};
test("LRU respects byte/entry limits, TTL, oversize and clear",()=>{
 const h=harness(),c=h.readerBlobCache(10,2,100,()=>0),a={size:4},b={size:4},d={size:4};
 c.put(1,a);c.put(2,b);assert.equal(c.get(1),a);c.put(3,d);assert.equal(c.get(2),null);assert.equal(c.get(1),a);
 c.put(4,{size:11});assert.equal(c.get(4),null);c.put(4,{size:7});assert.equal(c.stats().bytes,7);assert.equal(c.stats().entries,1);
 c.clear();assert.deepEqual(c.stats(),{bytes:0,entries:0});
});
test("reader revisits public page 10 after page 100 without transferring it again",async()=>{
 const h=harness();h.at(10);h.startReaderPage(h.state,10);await flush();
 assert.equal(h.state.slots[9].state,"loaded");assert.equal(h.requests.length,1);
 h.at(100);h.updateReader();await flush();assert.equal(h.state.slots[9].state,"idle");assert(h.state.loaded.has(100));
 const before=h.requests.filter(r=>r.url.endsWith("/10")).length;
 h.at(10);h.updateReader();await flush();assert.equal(h.state.slots[9].state,"loaded");
 assert.equal(h.requests.filter(r=>r.url.endsWith("/10")).length,before);assert(h.revoked.length>=3);
 h.disposeReader(h.state);assert.equal(h.state.cache.stats().bytes,0);assert.equal(h.state.inflight.size,0);assert.equal(h.timers.size,0);
});
test("expiry is measured from network fetch, not refreshed by cache hits",async()=>{
 const h=harness();h.startReaderPage(h.state,10);await flush();h.state.slots[9].state="idle";
 h.tick(90);h.startReaderPage(h.state,10);await flush();assert.equal(h.requests.length,1);
 h.tick(100);h.state.slots[9].state="idle";h.startReaderPage(h.state,10);await flush();assert.equal(h.requests.length,2);
});
test("distant navigation cancels pending old pages and starts visible page",async()=>{
 const h=harness({fetcher:()=>new Promise(()=>{})});h.at(10);h.updateReader();await flush();
 assert.equal(h.state.inflight.size,2);const old=h.requests.slice();h.at(100);h.updateReader();await flush();
 assert(old.every(x=>x.options.signal.aborted));assert.equal(h.state.slots[9].state,"idle");
 assert(h.state.inflight.has(100));assert.equal(h.state.inflight.size,2);
 h.disposeReader(h.state);assert.equal(h.timers.size,0);assert.equal(h.state.inflight.size,0);
});
test("restricted, unknown classification and signed-in readers do not retain blobs",async()=>{
 for(const opts of [{restricted:true},{restricted:null},{member:"technician"}]){
  const h=harness(opts);h.startReaderPage(h.state,1);await flush();assert.equal(h.state.cache.stats().entries,0);assert.equal(h.state.slots[0].state,"loaded");
 }
});
test("403 purges and disables the cache for the reader",async()=>{
 const h=harness({fetcher:async()=>({ok:false,status:403,headers:{get:()=>null}})});
 h.state.cache.put(1,{size:4});h.startReaderPage(h.state,2);await flush();
 assert.equal(h.state.cache.stats().entries,0);assert.equal(h.state.cacheDisabled,true);
 assert.equal(h.state.slots[1].state,"error");
});
test("visible pages are scheduled ahead of nearby speculative pages",()=>{
 const h=harness();assert.deepEqual(h.readerPagePlan(100,101,98,103),{urgent:[100,101],order:[100,101,102,103,99,98]});
});

test("429 pauses all new network loads, permits cached visible page and retries after Retry-After",async()=>{
 let reject=true;const h=harness({fetcher:async()=>reject?{ok:false,status:429,headers:{get:()=> "2"}}:{ok:true,status:200,headers:{get:()=>null},blob:async()=>({size:4})}});
 h.state.cache.put(1,{size:4});h.at(10);h.startReaderPage(h.state,10);await flush();
 assert.equal(h.requests.length,1);assert.equal(h.state.blockedUntil,2150);assert.equal(h.state.slots[9].state,"idle");
 h.updateReader();await flush();assert.equal(h.requests.length,1);assert(h.state.slots[9].note.textContent.includes("detik"));
 h.at(1);h.updateReader();await flush();assert.equal(h.state.slots[0].state,"loaded");assert.equal(h.requests.length,1);
 reject=false;h.at(10);h.tick(2149);h.updateReader();await flush();assert.equal(h.requests.length,1);
 h.tick(2150);h.updateReader();await flush();assert.equal(h.state.slots[9].state,"loaded");assert(h.requests.length>1);
 h.disposeReader(h.state);assert.equal(h.timers.size,0);
});
test("rapid scroll defers network until viewport settles and loads only one forward prefetch",async()=>{
 const h=harness();h.at(10);h.state.scrollUntil=180;h.updateReader();await flush();assert.equal(h.requests.length,0);
 h.at(100);h.tick(100);h.state.scrollUntil=280;h.updateReader();await flush();assert.equal(h.requests.length,0);
 h.tick(280);h.updateReader();await flush();assert.deepEqual(h.requests.map(r=>r.url),["api/page/fixture/100","api/page/fixture/101"]);
 h.disposeReader(h.state);assert.equal(h.timers.size,0);
});
test("retry parser uses seconds, HTTP dates, fallback and bounded long wait",()=>{
 const h=harness();assert.equal(h.readerRetrySeconds("2",0),2);assert.equal(h.readerWaitText(2),"2 detik");
 assert.equal(h.readerRetrySeconds("Thu, 01 Jan 1970 00:00:05 GMT",0),5);
 assert.equal(h.readerRetrySeconds("",0),3);assert.equal(h.readerRetrySeconds("999999",0),86400);
});
test("four consecutive 429s stop automatic retry and close clears cooldown timer",async()=>{
 const h=harness({fetcher:async()=>({ok:false,status:429,headers:{get:()=> "2"}})});
 for(let i=0;i<4;i++){h.tick(i*2150);h.startReaderPage(h.state,10);await flush();}
 assert.equal(h.requests.length,4);assert.equal(h.state.slots[9].state,"error");assert.equal(h.state.slots[9].rateAttempts,4);
 h.disposeReader(h.state);assert.equal(h.timers.size,0);
});
