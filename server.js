"use strict";
const http=require("node:http"),fs=require("node:fs"),path=require("node:path"),{execFile}=require("node:child_process");
const {gateway}=require("./js/admin_gateway");
const {createAnalytics}=require("./js/analytics"),seo=require("./js/seo"),{catalogCache,revision}=require("./js/catalog_cache");
const {createGuard}=require("./js/content_guard"),{workQueue}=require("./js/work_queue");
const files=new Set(["robots.txt","sitemap.xml","index.html","css/style.css","data/catalog.js","js/core.js","js/main.js","js/outbound.js","assets/emblem.webp","manifest.webmanifest"]);
const mime={".txt":"text/plain; charset=utf-8",".xml":"application/xml; charset=utf-8",".html":"text/html; charset=utf-8",".css":"text/css; charset=utf-8",".js":"text/javascript; charset=utf-8",".json":"application/json; charset=utf-8",".webp":"image/webp",".webmanifest":"application/manifest+json; charset=utf-8"};
function json(res,status,value){res.writeHead(status,{"Content-Type":"application/json; charset=utf-8","Cache-Control":"no-store","X-Content-Type-Options":"nosniff"});res.end(JSON.stringify(value));}
const queryWork=workQueue({workers:6,maxPending:160,maxWait:25000});
function query(args,cb,script="manual_index.py",timeout=10000){
 queryWork(done=>execFile(process.env.MTK_PYTHON||"python3",[path.join(__dirname,"scripts",script),...args],{timeout,maxBuffer:8*1024*1024,windowsHide:true},(err,out)=>{done();if(err)return cb(err);let data;try{data=JSON.parse(out);}catch(e){return cb(e);}cb(null,data);}),cb);
}
let cacheBytes=0;
const renderCache=new Map(), CACHE_MAX=128*1024*1024, renderWork=workQueue({workers:4,lowWorkers:2,maxPending:128,maxWait:45000});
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
function renderPage(req,res,id,page,cover=false){
 // Every request group validates the source, and every new render is checked again.
 const rev=revision(process.env.MTK_INDEX_DB),jobKey=JSON.stringify([rev,id,page,cover]);
 const prior=renderPending.get(jobKey);
 if(prior){if(prior.length>=160){res.setHeader("Retry-After","3");return json(res,503,{error:"Viewer busy; retry"});}prior.push({req,res});return;}
 if(renderPending.size>=160){res.setHeader("Retry-After","3");return json(res,503,{error:"Viewer busy; retry"});}
 const clients=[{req,res}];renderPending.set(jobKey,clients);
 function finish(status,out){
  renderPending.delete(jobKey);
  for(const c of clients){if(c.res.destroyed||c.res.writableEnded)continue;
   if(status===200)sendImage(c.req,c.res,out);
   else{if(status===503)c.res.setHeader("Retry-After","3");json(c.res,status,{error:status===404?"Page unavailable":"Viewer busy; retry"});}
  }
 }
 function unchanged(){return rev===null||revision(process.env.MTK_INDEX_DB)===rev;}
 query(["resolve","--id="+id],(err,record)=>{
  if(err)return finish(err.code===1?404:503);
  if(!unchanged())return finish(503);
  const key=JSON.stringify([rev,id,page,cover,record.dev,record.ino,record.mtime,record.bytes]);
  const cached=getCached(key);if(cached)return finish(200,cached);
  renderWork(done=>{
   if(!unchanged()||clients.every(c=>c.res.destroyed)){done();return finish(503);}
   execFile(process.env.MTK_PYTHON||"python3",[path.join(__dirname,"scripts/render_page.py"),id,page,...(cover?["cover"]:[])],{encoding:"buffer",timeout:30000,maxBuffer:16*1024*1024,windowsHide:true},(err,out)=>{
    done();
    if(err)return finish(err.code===2?404:503);
    if(!Buffer.isBuffer(out)||out.length<8||!out.subarray(0,8).equals(Buffer.from([137,80,78,71,13,10,26,10])))return finish(503);
    query(["resolve","--id="+id],(e,now)=>{
     if(e||!unchanged()||JSON.stringify([rev,id,page,cover,now.dev,now.ino,now.mtime,now.bytes])!==key)return finish(503);
     putCached(key,out);finish(200,out);
    });
   });
  },()=>finish(503),cover);
 });
}
function createServer(){
 const analytics=createAnalytics(), catalogMeta=new Map();
 const guard=createGuard({onDenied:reason=>analytics.record("security",reason)});
 function blocked(req,res,kind,doc){const d=guard.check(req,res,kind,doc);if(!d)return false;if(d.retry)res.setHeader("Retry-After",String(d.retry));json(res,d.status,{error:d.reason});return true;}
 const readCatalog=catalogCache(()=>process.env.MTK_INDEX_DB,cb=>query(["catalog"],cb));
 let lastCatalog=null,catalogBody="";
 function remember(data){if(data===lastCatalog)return;lastCatalog=data;catalogBody=JSON.stringify(data);catalogMeta.clear();for(const doc of data.documents||[])if(/^[a-f0-9]{64}$/.test(doc.id))catalogMeta.set(doc.id,doc);}
 function sendText(req,res,body,type){res.writeHead(200,{"Content-Type":type,"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","Referrer-Policy":"no-referrer"});res.end(req.method==="HEAD"?undefined:body);}
 const server=http.createServer((req,res)=>{
 let url,file;try{url=new URL(req.url,"http://localhost");file=decodeURIComponent(url.pathname).replace(/^\//,"")||"index.html";}catch{res.writeHead(400);return res.end("Bad request");}
 if(file==="admin"||file.startsWith("admin/")){gateway(req,res).catch(()=>{if(!res.headersSent)json(res,503,{error:"Admin unavailable"});else res.destroy();});return;}
 if(file==="api/session"&&req.method==="GET"&&!url.search){const d=guard.issue(req,res);if(d){if(d.retry)res.setHeader("Retry-After",String(d.retry));return json(res,d.status,{error:d.reason});}res.writeHead(204,{"Cache-Control":"no-store"});return res.end();}
 const grant=/^api\/view\/([a-f0-9]{64})$/.exec(file);
 if(grant&&req.method==="GET"&&!url.search){if(blocked(req,res,"grant",grant[1]))return;res.writeHead(204,{"Cache-Control":"no-store"});return res.end();}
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
   query(["--mode="+data.mode,"--question="+data.question,"--brand="+data.brand,"--model="+data.model],(err,result)=>{
    if(err)return json(res,503,{error:"Reference assistant unavailable"});
    if(result.invalid)return json(res,400,result);
    analytics.record("assistant");analytics.search(result.mode,result.query,result);
    return json(res,200,result);
   },"reference_assistant.py");
  });return;
 }
 if(!["GET","HEAD"].includes(req.method)){res.writeHead(405);return res.end();}
 const manual=/^manual\/([a-f0-9]{64})$/.exec(file);
 if(manual&&blocked(req,res,"seo"))return;
 if(manual)return query(["--id="+manual[1]],(err,data)=>{
  if(err)return json(res,503,{error:"Manual unavailable"});
  if(!data.document)return json(res,404,{error:"Manual not found"});
  if(req.method==="GET")analytics.record("page","manual-detail");
  sendText(req,res,seo.detail(data.document),"text/html; charset=utf-8");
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
 if(file==="api/catalog"){if(blocked(req,res,"catalog"))return;return readCatalog((err,data)=>{if(err)return json(res,503,{error:"Index unavailable"});remember(data);return sendText(req,res,catalogBody,"application/json; charset=utf-8");});}
 if(file==="api/technical"){
  const q=url.searchParams.get("q")||"",brand=url.searchParams.get("brand")||"",model=url.searchParams.get("model")||"",mode=url.searchParams.get("mode")||"";
  if(!["errors","parameters"].includes(mode)||!q.trim()||!brand.trim()||q.length>100||brand.length>100||model.length>160||!/[\p{L}\p{N}]/u.test(q))return json(res,400,{error:"Enter mode, brand and code/keyword"});
  if(blocked(req,res,"search"))return;
  return query(["--mode="+mode,"--q="+q,"--brand="+brand,"--model="+model],(err,data)=>{if(err)return json(res,503,{error:"Technical search unavailable"});if(req.method==="GET")analytics.search(mode,q,data);return json(res,200,data);},"technical_tables.py");
 }
 if(file==="api/search"){const q=url.searchParams.get("q")||"",brand=url.searchParams.get("brand")||"",model=url.searchParams.get("model")||"";
 if(!q.trim()||!brand.trim()||q.length>100||brand.length>100||model.length>160||!/[\p{L}\p{N}]/u.test(q))return json(res,400,{error:"Enter brand and code/keyword"});
 if(blocked(req,res,"search"))return;
 return query(["search","--q="+q,"--brand="+brand,"--model="+model],(err,data)=>{if(err)return json(res,503,{error:"Search unavailable"});if(req.method==="GET")analytics.search("reference",q,data);return json(res,200,data);},"search_technical.py");}
 const docSearch=/^api\/document\/([a-f0-9]{64})\/search$/.exec(file);
 if(docSearch){
  const q=url.searchParams.get("q")||"";
  if(!q.trim()||q.length>100||!/[\p{L}\p{N}]/u.test(q))return json(res,400,{error:"Enter a keyword or code"});
  if(blocked(req,res,"search",docSearch[1]))return;
  return query([docSearch[1],q],(err,data)=>err?json(res,err.code===2?404:503,{error:"Document search unavailable"}):json(res,200,data),"search_document.py",15000);
 }
 const coverMatch=/^api\/cover\/([a-f0-9]{64})$/.exec(file);
 if(coverMatch){if(blocked(req,res,"cover"))return;return renderPage(req,res,coverMatch[1],"1",true);}
 const pageMatch=/^api\/page\/([a-f0-9]{64})\/([1-9][0-9]{0,3})$/.exec(file);
 if(pageMatch){if(blocked(req,res,"page",pageMatch[1]))return;return renderPage(req,res,pageMatch[1],pageMatch[2]);}
 if(!files.has(file)){res.writeHead(404);return res.end("Not found");}
 const full=path.join(__dirname,file);try{const real=fs.realpathSync(full),stat=fs.statSync(real);if(real!==full||!stat.isFile())throw Error("invalid file");res.writeHead(200,{"Content-Type":mime[path.extname(file)],"Content-Length":stat.size,"X-Content-Type-Options":"nosniff","Cache-Control":"no-store","Referrer-Policy":"no-referrer"});if(req.method==="HEAD")return res.end();if(file==="index.html")analytics.record("page","portal");const stream=fs.createReadStream(real);stream.on("error",()=>res.destroy());res.on("close",()=>stream.destroy());stream.pipe(res);}catch{res.writeHead(404);res.end("Not found");}
 });server.on("close",()=>analytics.close());return server;}
if(require.main===module){const port=Number(process.env.PORT||8080);createServer().listen(port,"127.0.0.1",()=>console.log("Mechanic Hub: http://localhost:"+port));}module.exports={createServer};
