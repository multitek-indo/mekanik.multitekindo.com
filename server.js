"use strict";
const http=require("node:http"),fs=require("node:fs"),path=require("node:path"),{execFile}=require("node:child_process");
const {gateway}=require("./js/admin_gateway");
const {createJobs}=require("./js/jobs");
const {createPrerender,pauseReason}=require("./js/prerender");
const crypto=require("node:crypto"),{createDiskCache}=require("./js/render_disk_cache");
const {createAnalytics}=require("./js/analytics"),seo=require("./js/seo"),{catalogCache,revision}=require("./js/catalog_cache");
const {createGuard}=require("./js/content_guard"),{workQueue}=require("./js/work_queue"),{createAccess}=require("./js/restricted_access");
const {service:translationService,sourceTag}=require("./js/page_translation");
const files=new Set(["js/pdf_reader.js","data/i18n.js","js/i18n.js","robots.txt","sitemap.xml","index.html","css/style.css","data/catalog.js","js/core.js","js/main.js","js/outbound.js","assets/emblem.webp","manifest.webmanifest","jobs.html","js/jobs_ui.js","css/jobs.css"]);
const mime={".txt":"text/plain; charset=utf-8",".xml":"application/xml; charset=utf-8",".html":"text/html; charset=utf-8",".css":"text/css; charset=utf-8",".js":"text/javascript; charset=utf-8",".json":"application/json; charset=utf-8",".webp":"image/webp",".webmanifest":"application/manifest+json; charset=utf-8"};
function json(res,status,value){res.writeHead(status,{"Content-Type":"application/json; charset=utf-8","Cache-Control":"no-store","X-Content-Type-Options":"nosniff"});res.end(JSON.stringify(value));}
const queryWork=workQueue({workers:6,maxPending:160,maxWait:25000});
// OCR word geometry is isolated from normal readers and search workers.
const highlightWork=workQueue({workers:1,maxPending:24,maxWait:12000});
function query(args,cb,script="manual_index.py",timeout=10000,publicSearch=false){
 queryWork(done=>execFile(process.env.MTK_PYTHON||"python3",[path.join(__dirname,"scripts",script),...args],{timeout,maxBuffer:8*1024*1024,windowsHide:true,env:{...process.env,MTK_PUBLIC_SEARCH:publicSearch?"1":"0"}},(err,out)=>{done();if(err)return cb(err);let data;try{data=JSON.parse(out);}catch(e){return cb(e);}cb(null,data);}),cb);
}
let cacheBytes=0;
// Bounded settings; measure on the target VPS before increasing.
function boundedEnv(name,fallback,min,max){const n=Number(process.env[name]);return Number.isInteger(n)&&n>=min&&n<=max?n:fallback;}
const renderWorkers=boundedEnv("MTK_RENDER_WORKERS",4,2,8);
const renderCache=new Map(), CACHE_MAX=boundedEnv("MTK_RENDER_CACHE_MIB",128,64,512)*1024*1024, renderWork=workQueue({workers:renderWorkers,lowWorkers:2,maxPending:128,maxWait:45000});
const rendererFingerprint=crypto.createHash("sha256").update("render-cache-v1:"+String(process.env.MTK_RENDER_CACHE_EPOCH||"1")).update(fs.readFileSync(path.join(__dirname,"scripts/render_page.py"))).digest("hex");
const diskCache=createDiskCache({dir:process.env.MTK_RENDER_DISK_CACHE_DIR,maxBytes:boundedEnv("MTK_RENDER_DISK_CACHE_GIB",10,1,20)*1024**3});
function cacheKey(id,page,cover,record){return JSON.stringify([rendererFingerprint,id,page,cover,record.sha,record.pages,record.path,record.dev,record.ino,record.mtime,record.bytes]);}
function getCached(key){const b=renderCache.get(key);if(b){renderCache.delete(key);renderCache.set(key,b);}return b;}
function putCached(key,b){
 if(b.length>CACHE_MAX)return;
 if(renderCache.has(key))cacheBytes-=renderCache.get(key).length;
 renderCache.delete(key);renderCache.set(key,b);cacheBytes+=b.length;
 while(cacheBytes>CACHE_MAX||renderCache.size>240){const k=renderCache.keys().next().value;cacheBytes-=renderCache.get(k).length;renderCache.delete(k);}
}
function sendImage(req,res,out){
 res.writeHead(200,{"Content-Type":"image/png","Content-Length":out.length,"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","Referrer-Policy":"no-referrer","X-Robots-Tag":"noindex, noimageindex"});
 res.end(req.method==="HEAD"?undefined:out);
}
const renderPending=new Map();
const PNG_HEADER=Buffer.from([137,80,78,71,13,10,26,10]);
function resolveRecord(id){return new Promise((resolve,reject)=>query(["resolve","--id="+id],(err,data)=>err?reject(err):resolve(data)));}
function warmPage(id,cover,valid){
 const rev=revision(process.env.MTK_INDEX_DB),page="1";
 const current=()=>!!rev&&revision(process.env.MTK_INDEX_DB)===rev&&valid();
 return (async()=>{
  if(!current())return "deferred";
  const rec=await resolveRecord(id);
  if(!current())return "deferred";
  if(!Number.isInteger(rec.pages)||rec.pages<1||!/^[a-f0-9]{64}$/.test(rec.sha))return "error";
  const key=cacheKey(id,page,cover,rec);
  const existing=await diskCache.get(key,{background:true});
  if(!current())return "deferred";
  if(!diskCache.stats().ready)return "deferred";
  if(existing)return "cached";
  return new Promise(resolve=>renderWork(done=>{
   if(!current()){done();return resolve("deferred");}
   execFile("nice",["-n","19","ionice","-c","3",process.env.MTK_PYTHON||"python3",path.join(__dirname,"scripts/render_page.py"),id,page,...(cover?["cover"]:[])],{encoding:"buffer",timeout:30000,maxBuffer:16*1024*1024,windowsHide:true},async(err,out)=>{
    done();
    if(!current())return resolve("deferred");
    if(err||!Buffer.isBuffer(out)||!out.subarray(0,8).equals(PNG_HEADER))return resolve("error");
    try{
     const now=await resolveRecord(id);
     if(!current()||cacheKey(id,page,cover,now)!==key)return resolve("deferred");
     const ok=await diskCache.put(key,out,{background:true,budget:7*1024**3,entryBudget:16000,allowed:current});
     resolve(ok?"written":current()?"error":"deferred");
    }catch{resolve("error");}
   });
  },()=>resolve("deferred"),true));
 })().catch(()=> "error");
}
function renderPage(req,res,id,page,cover=false,allowed=()=>true){
 // Every request group validates the source, and every new render is checked again.
 const rev=revision(process.env.MTK_INDEX_DB),jobKey=JSON.stringify([rev,id,page,cover]);
 const prior=renderPending.get(jobKey);
 if(prior){if(prior.length>=160){res.setHeader("Retry-After","3");return json(res,503,{error:"Viewer busy; retry"});}prior.push({req,res,allowed});return;}
 if(renderPending.size>=160){res.setHeader("Retry-After","3");return json(res,503,{error:"Viewer busy; retry"});}
 let tag;
 const clients=[{req,res,allowed}];renderPending.set(jobKey,clients);
 function finish(status,out){
  renderPending.delete(jobKey);
  for(const c of clients){if(c.res.destroyed||c.res.writableEnded)continue;
   if(status===200){if(!c.allowed())json(c.res,403,{error:"Restricted document"});else {if(tag&&!cover)c.res.setHeader("X-MTK-Source",tag);sendImage(c.req,c.res,out);}}
   else{if(status===503)c.res.setHeader("Retry-After","3");json(c.res,status,{error:status===404?"Page unavailable":"Viewer busy; retry"});}
  }
 }
 function unchanged(){return rev===null||revision(process.env.MTK_INDEX_DB)===rev;}
 query(["resolve","--id="+id],(err,record)=>{
  if(err)return finish(err.code===1?404:503);
  if(!unchanged())return finish(503);
  if(!Number.isInteger(record.pages)||Number(page)<1||Number(page)>record.pages||Number(page)>5000||!(/^[a-f0-9]{64}$/.test(record.sha)))return finish(404);
  tag=sourceTag(record.sha);
  const key=cacheKey(id,page,cover,record);
  const cached=rev&&getCached(key);if(cached)return finish(200,cached);
  function recheck(out,fromDisk=false){
   query(["resolve","--id="+id],(e,now)=>{
    if(e||!unchanged()||cacheKey(id,page,cover,now)!==key)return finish(503);
    if(rev){putCached(key,out);if(!fromDisk)void diskCache.put(key,out);}
    finish(200,out);
   });
  }
  function render(){
   if(!unchanged())return finish(503);
   renderWork(done=>{
   if(!unchanged()||clients.every(c=>c.res.destroyed)){done();return finish(503);}
   execFile(process.env.MTK_PYTHON||"python3",[path.join(__dirname,"scripts/render_page.py"),id,page,...(cover?["cover"]:[])],{encoding:"buffer",timeout:30000,maxBuffer:16*1024*1024,windowsHide:true},(err,out)=>{
    done();
    if(err)return finish(err.code===2?404:503);
    if(!Buffer.isBuffer(out)||out.length<8||!out.subarray(0,8).equals(Buffer.from([137,80,78,71,13,10,26,10])))return finish(503);
    recheck(out);
   });
  },()=>finish(503),cover);
  }
  if(!rev)return render();
  diskCache.get(key).then(out=>{
   if(!unchanged())return finish(503);
   if(out)return recheck(out,true);
   render();
  },()=>render());
 });
}
function createServer({access=createAccess()}={}){
 const analytics=createAnalytics(), catalogMeta=new Map(),jobs=createJobs();
 const guard=createGuard({onDenied:reason=>analytics.record("security",reason)});
 function blocked(req,res,kind,doc){const d=guard.check(req,res,kind,doc);if(!d)return false;if(d.retry)res.setHeader("Retry-After",String(d.retry));json(res,d.status,{error:d.reason});return true;}
 function accessDenied(req,res,id){if(access.canRead(req,id))return false;const d=access.classification(id);json(res,d.exists?403:404,{error:d.exists?"member_required":"Document unavailable"});return true;}
 function protectedResult(req,res,start,result,callback){if(!start||access.indexRevision()!==start)return json(res,503,{error:"Index changed; retry"});const filtered=access.filter(req,result);callback(filtered);}
 const translatePage=process.env.MTK_PDF_TRANSLATE==="1"?translationService({resolve:resolveRecord,access,json,blocked,accessDenied,
  report:stats=>console.log("PDF-pilot",JSON.stringify(stats))}):null;
 const readCatalog=catalogCache(()=>process.env.MTK_INDEX_DB,cb=>query(["catalog"],cb));
 let lastCatalog=null,lastVisitor=Date.now(),lastReport=0,lastReason="";
 const cacheDir=process.env.MTK_RENDER_DISK_CACHE_DIR;
 const pre=createPrerender({
  enabled:process.env.MTK_PRERENDER_ENABLED==="1",
  revision:()=>revision(process.env.MTK_INDEX_DB),
  readCatalog:()=>new Promise((resolve,reject)=>readCatalog((e,d)=>e?reject(e):resolve(d))),
  allowed:id=>{const d=access.classification(id);return d.exists&&!d.locked;},
  guard:()=>pauseReason({index:process.env.MTK_INDEX_DB,cacheDir,stats:diskCache.stats(),busy:renderPending.size>0||Date.now()-lastVisitor<2000}),
  warm:warmPage,
  report:s=>{
   const key=s.state+":"+s.reason,now=Date.now();
   if(key!==lastReason||now-lastReport>=20000){
    if(key!==lastReason)console.log("Multitek prerender",key);
    lastReason=key;lastReport=now;
    if(cacheDir&&diskCache.stats().ready){
     const tmp=path.join(cacheDir,".prerender-"+crypto.randomBytes(16).toString("hex"));
     try{fs.writeFileSync(tmp,JSON.stringify({...s,updated_at:Math.floor(now/1000)}),{flag:"wx",mode:0o600});fs.renameSync(tmp,path.join(cacheDir,"prerender-status.json"));}
     catch{}finally{try{fs.unlinkSync(tmp);}catch{}}
    }
   }
  }
 });
 function remember(data){if(data===lastCatalog)return;lastCatalog=data;catalogMeta.clear();for(const doc of data.documents||[])if(/^[a-f0-9]{64}$/.test(doc.id))catalogMeta.set(doc.id,doc);}
 function sendText(req,res,body,type){res.writeHead(200,{"Content-Type":type,"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","Referrer-Policy":"no-referrer"});res.end(req.method==="HEAD"?undefined:body);}
 const server=http.createServer((req,res)=>{
 let url,file;try{url=new URL(req.url,"http://localhost");file=decodeURIComponent(url.pathname).replace(/^\//,"")||"index.html";}catch{res.writeHead(400);return res.end("Bad request");}
 if(file!=="admin"&&!file.startsWith("admin/"))lastVisitor=Date.now();
 if(file==="admin"||file.startsWith("admin/")){gateway(req,res).catch(()=>{if(!res.headersSent)json(res,503,{error:"Admin unavailable"});else res.destroy();});return;}
 if(file==="api/jobs"||file==="api/donation"||/^api\/jobs\/poster\/[a-f0-9]{32}$/.test(file)){
  if(req.method==="GET"||req.method==="HEAD"){if(blocked(req,res,"seo"))return;}
  void jobs.handle(req,res,url);return;
 }
 if(["lowongan","lowongan/pasang","donasi"].includes(file.replace(/\/$/,"")))file="jobs.html";
 if(file==="api/session"&&req.method==="GET"&&!url.search){const d=guard.issue(req,res);if(d){if(d.retry)res.setHeader("Retry-After",String(d.retry));return json(res,d.status,{error:d.reason});}res.writeHead(204,{"Cache-Control":"no-store"});return res.end();}
 const account=/^api\/member\/(login|logout|status)$/.exec(file);
 if(account){
  if(url.search)return json(res,400,{error:"Invalid request"});
  if(account[1]==="status"&&req.method==="GET")return json(res,200,{username:access.member(req)});
  if(req.method!=="POST"||req.headers.origin!=="https://mekanik.multitekindo.com"||req.headers["sec-fetch-site"]==="cross-site"||req.headers["sec-fetch-site"]==="same-site"||req.headers["content-type"]!=="application/json"||req.headers["transfer-encoding"])return json(res,403,{error:"Invalid request"});
  const n=Number(req.headers["content-length"]||0);if(!Number.isInteger(n)||n<2||n>2048)return json(res,413,{error:"Invalid request size"});
  if(account[1]==="login"&&blocked(req,res,"login"))return;
  let size=0;const chunks=[];req.setTimeout(10000,()=>req.destroy());req.on("data",b=>{size+=b.length;if(size>2048)req.destroy();else chunks.push(b);});req.on("end",async()=>{if(size!==n||res.destroyed)return;try{const data=JSON.parse(Buffer.concat(chunks));if(account[1]==="logout"){access.logout(req,res);return json(res,200,{ok:true});}if(account[1]!=="login")return json(res,405,{error:"Method not allowed"});const ok=await access.login(req,res,data);return json(res,ok===null?503:ok?200:401,ok?{ok:true}:{error:ok===null?"Login busy":"Username atau password salah"});}catch{return json(res,400,{error:"Invalid login request"});}});return;
 }
 const grant=/^api\/view\/([a-f0-9]{64})$/.exec(file);
 if(grant&&req.method==="GET"&&!url.search){if(blocked(req,res,"grant",grant[1])||accessDenied(req,res,grant[1]))return;res.writeHead(204,{"Cache-Control":"no-store"});return res.end();}
 const event=/^api\/event\/(whatsapp(?:\/(?:library|reader|errors|parameters|software|repair|manual|consultation|assistant|landing))?|company|youtube|share|service_panel|manual\/[a-f0-9]{64})$/.exec(file);
 if(event){
  if(req.method!=="POST"||req.headers.origin!=="https://mekanik.multitekindo.com"||url.search||req.headers["transfer-encoding"]||Number(req.headers["content-length"]||0)!==0)return json(res,403,{error:"Invalid event"});
  if(event[1]==="whatsapp"||event[1].startsWith("whatsapp/")){analytics.record("whatsapp");analytics.record("lead_source",event[1].split("/")[1]||"unknown");}
  else if(["company","youtube","share","service_panel"].includes(event[1]))analytics.record(event[1]);
  else {const doc=catalogMeta.get(event[1].slice(7));if(doc)analytics.manual(doc);}
  res.writeHead(204,{"Cache-Control":"no-store"});return res.end();
 }
 if(file==="api/assistant"){
  if(req.method!=="POST"||req.headers.origin!=="https://mekanik.multitekindo.com"||url.search||req.headers["content-type"]!=="application/json"||req.headers["transfer-encoding"])return json(res,403,{error:"Invalid request"});
  const length=Number(req.headers["content-length"]||0);
  if(!Number.isInteger(length)||length<1||length>4096)return json(res,413,{error:"Question too large"});
  const chunks=[];let bytes=0,aborted=false;req.setTimeout(10000,()=>req.destroy());
  req.on("data",chunk=>{bytes+=chunk.length;if(bytes>4096){aborted=true;req.destroy();}else chunks.push(chunk);});
  req.on("end",()=>{
   if(aborted)return;
   let data;try{data=JSON.parse(Buffer.concat(chunks).toString("utf8"));}catch{return json(res,400,{error:"Invalid JSON"});}
   if(!data||Object.keys(data).sort().join(",")!=="brand,mode,model,question"||Object.values(data).some(x=>typeof x!=="string")||!["auto","errors","parameters","reference"].includes(data.mode)||!data.brand.trim()||data.brand.length>100||data.model.length>160||!data.question.trim()||data.question.length>300)return json(res,400,{error:"Invalid question"});
   if(blocked(req,res,"search"))return;
   const start=access.indexRevision();query(["--mode="+data.mode,"--question="+data.question,"--brand="+data.brand,"--model="+data.model],(err,result)=>{
    if(err)return json(res,503,{error:"Reference assistant unavailable"});
    if(result.invalid)return json(res,400,result);
    return protectedResult(req,res,start,result,filtered=>{analytics.record("assistant");analytics.search(filtered.mode,filtered.query,filtered);json(res,200,filtered);});
   },"reference_assistant.py",10000,!access.member(req));
  });return;
 }
 if(!["GET","HEAD"].includes(req.method)){res.writeHead(405);return res.end();}
 const manual=/^manual\/([a-f0-9]{64})$/.exec(file);
 if(manual&&blocked(req,res,"seo"))return;
 if(manual)return query(["--id="+manual[1]],(err,data)=>{
  if(err)return json(res,503,{error:"Manual unavailable"});
  if(!data.document)return json(res,404,{error:"Manual not found"});
  if(req.method==="GET")analytics.record("page","manual-detail");
  sendText(req,res,seo.detail(access.annotate(data.document)),"text/html; charset=utf-8");
 },"seo_catalog.py");
 const directory=/^(?:directory|(?:brand|model)\/[a-f0-9]{64})$/.test(file);
 if(directory&&blocked(req,res,"seo"))return;
 if(directory)return readCatalog((err,data)=>{
  if(err)return json(res,503,{error:"Directory unavailable"});
  const html=seo.directory(data.documents||[],file);
  if(!html)return json(res,404,{error:"Directory not found"});
  if(req.method==="GET")analytics.record("page","directory");
  sendText(req,res,html,"text/html; charset=utf-8");
 });
 if(file==="sitemap.xml")return readCatalog((err,data)=>{
  // Do not advertise a truncated production sitemap on temporary database failure.
  if(err&&process.env.MTK_INDEX_DB){res.setHeader("Retry-After","60");return json(res,503,{error:"Sitemap temporarily unavailable"});}
  sendText(req,res,seo.sitemap(err?[]:data.documents||[]),"application/xml; charset=utf-8");
 });
 if(file==="api/catalog"){if(blocked(req,res,"catalog"))return;return readCatalog((err,data)=>{if(err)return json(res,503,{error:"Index unavailable"});remember(data);return sendText(req,res,access.catalog(data),"application/json; charset=utf-8");});}
 if(file==="api/technical"){
  const q=url.searchParams.get("q")||"",brand=url.searchParams.get("brand")||"",model=url.searchParams.get("model")||"",mode=url.searchParams.get("mode")||"";
  if(!["errors","parameters"].includes(mode)||!q.trim()||!brand.trim()||q.length>100||brand.length>100||model.length>160||!/[\p{L}\p{N}]/u.test(q))return json(res,400,{error:"Enter mode, brand and code/keyword"});
  if(blocked(req,res,"search"))return;
  const start=access.indexRevision();return query(["--mode="+mode,"--q="+q,"--brand="+brand,"--model="+model],(err,data)=>{if(err)return json(res,503,{error:"Technical search unavailable"});return protectedResult(req,res,start,data,filtered=>{if(req.method==="GET")analytics.search(mode,q,filtered);json(res,200,filtered);});},"technical_tables.py",10000,!access.member(req));
 }
 if(file==="api/search"){const q=url.searchParams.get("q")||"",brand=url.searchParams.get("brand")||"",model=url.searchParams.get("model")||"";
 if(!q.trim()||!brand.trim()||q.length>100||brand.length>100||model.length>160||!/[\p{L}\p{N}]/u.test(q))return json(res,400,{error:"Enter brand and code/keyword"});
 if(blocked(req,res,"search"))return;
 const start=access.indexRevision();return query(["search","--q="+q,"--brand="+brand,"--model="+model],(err,data)=>{if(err)return json(res,503,{error:"Search unavailable"});return protectedResult(req,res,start,data,filtered=>{if(req.method==="GET")analytics.search("reference",q,filtered);json(res,200,filtered);});},"search_technical.py",10000,!access.member(req));}
 if(file==="js/pdf_reader.js"&&!translatePage)return sendText(req,res,"/* PDF translation disabled */",mime[".js"]);
 const translation=/^api\/document\/([a-f0-9]{64})\/page\/([1-9][0-9]{0,3})\/translation$/.exec(file);
 if(translation&&translatePage)return void translatePage(req,res,url,translation[1],translation[2]).catch(()=>{
  if(!res.destroyed&&!res.headersSent)json(res,503,{error:"Translation unavailable"});
 });
 const markMatch=/^api\/document\/([a-f0-9]{64})\/highlight$/.exec(file);
 if(markMatch){
  const id=markMatch[1],q=url.searchParams.get("q")||"",page=url.searchParams.get("page")||"";
  if(req.method!=="GET"||!q.trim()||q.length>100||!/[\p{L}\p{N}]/u.test(q)||!(/^[1-9][0-9]{0,3}$/).test(page)||Number(page)>5000)return json(res,400,{error:"Invalid highlight request"});
  if(blocked(req,res,"search",id)||accessDenied(req,res,id))return;
  const start=access.indexRevision();
  return highlightWork(done=>{
   if(res.destroyed){done();return;}
   if(!start||access.indexRevision()!==start){done();return json(res,503,{error:"Index changed; retry"});}
   if(accessDenied(req,res,id)){done();return;}
   execFile(process.env.MTK_PYTHON||"python3",[path.join(__dirname,"scripts/page_highlight.py"),id,page,q],{timeout:35000,maxBuffer:256*1024,windowsHide:true,env:{...process.env,OMP_THREAD_LIMIT:"1"}},(err,out)=>{
    done();if(res.destroyed)return;
    if(err)return json(res,err.code===2?404:503,{error:"Highlight unavailable"});
    if(access.indexRevision()!==start)return json(res,503,{error:"Index changed; retry"});
    if(accessDenied(req,res,id))return;
    let data;try{data=JSON.parse(out);}catch{return json(res,503,{error:"Highlight unavailable"});}
    json(res,200,data);
   });
  },()=>{if(!res.destroyed){res.setHeader("Retry-After","3");json(res,503,{error:"Highlight busy; retry"});}});
 }
 const docSearch=/^api\/document\/([a-f0-9]{64})\/search$/.exec(file);
 if(docSearch){
  const q=url.searchParams.get("q")||"";
  if(!q.trim()||q.length>100||!/[\p{L}\p{N}]/u.test(q))return json(res,400,{error:"Enter a keyword or code"});
  if(blocked(req,res,"search",docSearch[1])||accessDenied(req,res,docSearch[1]))return;
  const start=access.indexRevision();
  return query([docSearch[1],q],(err,data)=>{if(err)return json(res,err.code===2?404:503,{error:"Document search unavailable"});if(!start||access.indexRevision()!==start)return json(res,503,{error:"Index changed; retry"});if(accessDenied(req,res,docSearch[1]))return;json(res,200,data);},"search_document.py",15000);
 }
 const coverMatch=/^api\/cover\/([a-f0-9]{64})$/.exec(file);
 if(coverMatch){if(blocked(req,res,"cover"))return;const id=coverMatch[1],d=access.classification(id);if(!d.exists)return json(res,404,{error:"Document unavailable"});if(!access.canCover(id)){res.writeHead(200,{"Content-Type":"image/svg+xml","Cache-Control":"no-store","X-Content-Type-Options":"nosniff","X-Robots-Tag":"noindex, noimageindex"});return res.end(req.method==="HEAD"?undefined:'<svg xmlns="http://www.w3.org/2000/svg" width="240" height="320" viewBox="0 0 240 320"><rect width="240" height="320" fill="#173d50"/><rect x="94" y="105" width="52" height="43" rx="6" fill="#f1c76e"/><path d="M103 105V91a17 17 0 0 1 34 0v14" fill="none" stroke="#f1c76e" stroke-width="8"/><g fill="white" text-anchor="middle" font-family="sans-serif"><text x="120" y="53" font-size="23" font-weight="bold">MULTITEK</text><text x="120" y="177" font-size="17">DOKUMEN TERBATAS</text><text x="120" y="202" font-size="13">Akses akun terdaftar</text><text x="120" y="294" font-size="13">multitekindo.com</text></g></svg>');}return renderPage(req,res,id,"1",true,()=>access.canCover(id));}
 const pageMatch=/^api\/page\/([a-f0-9]{64})\/([1-9][0-9]{0,3})$/.exec(file);
 if(pageMatch){const id=pageMatch[1];if(blocked(req,res,"page",id)||accessDenied(req,res,id))return;return renderPage(req,res,id,pageMatch[2],false,()=>access.canRead(req,id));}
 if(!files.has(file)){res.writeHead(404);return res.end("Not found");}
 const full=path.join(__dirname,file);try{const real=fs.realpathSync(full),stat=fs.statSync(real);if(real!==full||!stat.isFile())throw Error("invalid file");res.writeHead(200,{...(file==="jobs.html"?{"Content-Security-Policy":"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"}:{}),"Content-Type":mime[path.extname(file)],"Content-Length":stat.size,"X-Content-Type-Options":"nosniff","Cache-Control":"no-store","Referrer-Policy":"no-referrer"});if(req.method==="HEAD")return res.end();if(file==="index.html")analytics.record("page","portal");const stream=fs.createReadStream(real);stream.on("error",()=>res.destroy());res.on("close",()=>stream.destroy());stream.pipe(res);}catch{res.writeHead(404);res.end("Not found");}
 });server.on("listening",()=>{jobs.init();pre.start();});server.on("close",()=>{pre.stop();analytics.close();jobs.close();});return server;}
if(require.main===module){const port=Number(process.env.PORT||8080);createServer().listen(port,"127.0.0.1",()=>console.log("Mechanic Hub: http://localhost:"+port));}module.exports={createServer};
