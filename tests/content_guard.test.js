const test=require("node:test"),assert=require("node:assert/strict"),{EventEmitter}=require("node:events");
const {createGuard}=require("../js/content_guard"),{workQueue}=require("../js/work_queue");
const id="a".repeat(64);
function req(cookie="",ip="127.0.0.1",headers={}){return {socket:{remoteAddress:ip},headers:{cookie,...headers}};}
function res(){const r=new EventEmitter();r.headers={};r.setHeader=(k,v)=>r.headers[k]=v;return r;}
function issue(g,ip="127.0.0.1"){const r=res();assert.equal(g.issue(req("",ip),r),null);return r.headers["Set-Cookie"].split(";")[0];}
function check(g,c,k,doc){const r=res(),v=g.check(req(c),r,k,doc);r.emit("finish");return v;}
test("Anonymous signed sessions enforce per-document grants, rate, and expiry",()=>{
 let now=100000000;const g=createGuard({now:()=>now,secure:true});const c=issue(g);
 assert.equal(check(g,"","page",id).status,401);assert.equal(check(g,c,"page",id).status,403);
 assert.equal(check(g,c,"grant",id),null);assert.equal(check(g,c,"page","b".repeat(64)).status,403);
 for(let i=0;i<120;i++)assert.equal(check(g,c,"page",id),null);
 assert.equal(check(g,c,"page",id).status,429);
 assert.equal(check(g,c.slice(0,-1)+(c.endsWith("a")?"b":"a"),"page",id).status,401);
 now+=31*60000;assert.equal(check(g,c,"page",id).status,403);assert.equal(check(g,c,"grant",id),null);
 assert.equal(check(g,c,"page",id),null);
 now+=24*3600000;assert.equal(check(g,c,"page",id).status,401);
});
test("100 sessions on shared network can read normally; cross-site and excess parallel requests denied",()=>{
 const g=createGuard(),cookies=Array.from({length:100},()=>issue(g));
 for(const c of cookies){assert.equal(check(g,c,"grant",id),null);for(let j=0;j<8;j++)assert.equal(check(g,c,"page",id),null);}
 const c=cookies[0],r=res();assert.equal(g.check(req(c,"127.0.0.1",{"sec-fetch-site":"cross-site"}),r,"page",id).status,403);
 const outstanding=Array.from({length:4},()=>res());for(const x of outstanding)assert.equal(g.check(req(c),x,"page",id),null);
 assert.equal(g.check(req(c),res(),"page",id).status,429);for(const x of outstanding)x.emit("close");
 assert.equal(check(g,c,"page",id),null);
});
test("Bounded queue completes 100 queued jobs within worker limits and favors reading",async()=>{
 const enqueue=workQueue({workers:4,lowWorkers:2,maxPending:128,maxWait:5000});let active=0,peak=0;
 await Promise.all(Array.from({length:100},(_,i)=>new Promise((resolve,reject)=>enqueue(done=>{active++;peak=Math.max(peak,active);setTimeout(()=>{active--;done();resolve();},2);},reject,i%2===0))));
 assert.equal(peak,4);
});

test("Network session issuance budget resists rotating anonymous cookies",()=>{
 const g=createGuard({trustCF:false});for(let i=0;i<180;i++)assert.equal(g.issue(req("","192.0.2.1",{"cf-connecting-ip":"198.51.100."+((i%200)+1)}),res()),null);
 assert.equal(g.issue(req("","192.0.2.1",{"cf-connecting-ip":"203.0.113.1"}),res()).status,429);
 assert.equal(g.issue(req("","192.0.2.2"),res()),null);
});

test("107-page manual fits minute budget; 121st request is blocked until next window",()=>{
 let now=60000;const g=createGuard({now:()=>now});const c=issue(g);
 assert.equal(check(g,c,"grant",id),null);
 for(let i=0;i<120;i++)assert.equal(check(g,c,"page",id),null);
 const denied=check(g,c,"page",id);assert.equal(denied.status,429);assert.equal(denied.reason,"rate_page");assert.equal(denied.retry,60);
 now+=60000;assert.equal(check(g,c,"page",id),null);
});
test("daily page budget remains bounded at 3000 and resets next UTC window",()=>{
 let now=60000;const g=createGuard({now:()=>now});const c=issue(g);
 assert.equal(check(g,c,"grant",id),null);
 for(let m=0;m<25;m++){for(let i=0;i<120;i++)assert.equal(check(g,c,"page",id),null);now+=60000;}
 const d=check(g,c,"page",id);assert.equal(d.status,429);assert.equal(d.reason,"rate_page");assert(d.retry>60);
 now=86400000;assert.equal(check(g,c,"grant",id),null);assert.equal(check(g,c,"page",id),null);
});
test("shared-network page budget is still 1800/min despite larger session budget",()=>{
 const g=createGuard({now:()=>60000});const cookies=Array.from({length:16},()=>issue(g));
 for(const c of cookies)assert.equal(check(g,c,"grant",id),null);
 for(const c of cookies.slice(0,15))for(let i=0;i<120;i++)assert.equal(check(g,c,"page",id),null);
 assert.equal(check(g,cookies[15],"page",id).reason,"rate_page");
});
