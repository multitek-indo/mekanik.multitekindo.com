"use strict";
const test=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs"),os=require("node:os"),path=require("node:path"),http=require("node:http"),{DatabaseSync}=require("node:sqlite");
const {createJobs,fields,imageBytes}=require("../js/jobs");
const ORIGIN="https://mekanik.multitekindo.com";
async function fixture(t){
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),"mtk-jobs-"));fs.chmodSync(dir,0o700);
 const filename=path.join(dir,"jobs.sqlite");let clock=Date.now(),jobs,server,base;
 async function start(){
  jobs=createJobs({filename,now:()=>clock,trust:true,secure:false});
  server=http.createServer((req,res)=>{void jobs.handle(req,res,new URL(req.url,"http://localhost"));});
  await new Promise(r=>server.listen(0,"127.0.0.1",r));base="http://127.0.0.1:"+server.address().port;
 }
 async function stop(){if(server){await new Promise(r=>server.close(r));jobs.close();server=null;}}
 await start();t.after(async()=>{await stop();fs.rmSync(dir,{recursive:true,force:true});});
 async function cookie(ip){const r=await fetch(base+"/api/jobs",{headers:{"cf-connecting-ip":ip}});assert.equal(r.status,200);return r.headers.get("set-cookie").split(";")[0];}
 async function post(ip,cookie,body,origin=ORIGIN){return fetch(base+"/api/jobs",{method:"POST",headers:{"content-type":"application/json",origin,cookie,"cf-connecting-ip":ip},body:JSON.stringify(body)});}
 return {filename,cookie,post,get:p=>fetch(base+p),restart:async()=>{await stop();await start();},advance:ms=>{clock+=ms;}};
}
const job=(company,title="Mekanik")=>({company,title,consent:true,trap:""});
test("public jobs publish immediately, optional fields, duplicate and same-network spam persist across restart",async t=>{
 const f=await fixture(t),ip="192.0.2.1",cookie=await f.cookie(ip);
 assert.equal((await f.post(ip,cookie,job("PT Contoh"),"https://other.example")).status,403);
 const first=await f.post(ip,cookie,job("PT Contoh"));assert.equal(first.status,201);
 const {id}=await first.json();assert.match(id,/^[a-f0-9]{32}$/);
 const list=await (await f.get("/api/jobs")).json();assert.equal(list.total,1);assert.equal(list.rows[0].company,"PT Contoh");
 assert.equal((await f.post(ip,cookie,job("PT Contoh"))).status,409);
 assert.equal((await f.post(ip,cookie,job("PT Kedua"))).status,429);
 await f.restart();assert.equal((await f.post(ip,cookie,job("PT Ketiga"))).status,429);
 const db=new DatabaseSync(f.filename);
 try{const block=db.prepare("SELECT actor,kind,reason FROM blocks").get();assert.equal(block.kind,"ip");assert.match(block.actor,/^[a-f0-9]{64}$/);assert.ok(!JSON.stringify(block).includes(ip));assert.equal(db.prepare("SELECT count(*) n FROM jobs").get().n,1);}
 finally{db.close();}
 f.advance(86400001);assert.equal((await f.post(ip,cookie,job("PT Ketiga"))).status,201);
});
test("contact and browser signals catch changing IPs; invalid uploads and URLs are rejected",async t=>{
 const f=await fixture(t),browser=await f.cookie("192.0.2.10");
 assert.equal((await f.post("192.0.2.10",browser,job("PT A"))).status,201);
 assert.equal((await f.post("192.0.2.11",browser,job("PT B"))).status,201);
 assert.equal((await f.post("192.0.2.12",browser,job("PT C"))).status,429);
 for(let i=0;i<4;i++){
  const ip="198.51.100."+(i+1),c=await f.cookie(ip);
  const r=await f.post(ip,c,{...job("PT Contact "+i),phone:"+62 812 3456 7890"});
  assert.equal(r.status,i<3?201:429);
 }
 assert.throws(()=>fields({...job("PT X"),website:"javascript:alert(1)"}));
 assert.throws(()=>fields({company:"",title:"Mekanik",consent:true}));
 assert.throws(()=>fields({company:"PT X",consent:true}));
 assert.throws(()=>imageBytes("a=="));
 assert.throws(()=>imageBytes("A".repeat(14*1024*1024)));
 const invalidIp="203.0.113.1",c=await f.cookie(invalidIp);
 assert.equal((await f.post(invalidIp,c,{...job("PT Invalid"),poster:Buffer.from("<svg onload=alert(1)>").toString("base64")})).status,400);
});
test("poster re-encoding, hidden/expired posts and donation destination",async t=>{
 const f=await fixture(t),ip="192.0.2.20",c=await f.cookie(ip);
 const png=require("node:child_process").execFileSync(process.env.MTK_PYTHON||"python3",["-c","from PIL import Image;import sys;Image.new('RGB',(40,30),'blue').save(sys.stdout.buffer,format='PNG')"]);
 const r=await f.post(ip,c,{...job("PT Poster"),poster:png.toString("base64")});assert.equal(r.status,201,await r.clone().text());const {id}=await r.json();
 const img=await f.get("/api/jobs/poster/"+id);assert.equal(img.status,200);assert.equal(img.headers.get("content-type"),"image/jpeg");assert.equal(Buffer.from(await img.arrayBuffer())[0],255);
 assert.equal((await (await f.get("/api/donation")).json()).url,"");
 const db=new DatabaseSync(f.filename);try{db.prepare("UPDATE jobs SET status='hidden' WHERE id=?").run(id);db.prepare("INSERT INTO settings VALUES('donation_url',?)").run("https://example.org/coffee");}finally{db.close();}
 assert.equal((await f.get("/api/jobs/poster/"+id)).status,404);assert.equal((await (await f.get("/api/jobs")).json()).total,0);
 assert.equal((await (await f.get("/api/donation")).json()).url,"https://example.org/coffee");
 const db2=new DatabaseSync(f.filename);try{db2.prepare("UPDATE jobs SET status='active' WHERE id=?").run(id);}finally{db2.close();}
 f.advance(31*86400000);assert.equal((await f.get("/api/jobs/poster/"+id)).status,404);
});
test("new pages are public, private endpoints are not exposed and unconfigured jobs fail closed",async()=>{
 const prev=process.env.MTK_JOBS_DB;delete process.env.MTK_JOBS_DB;
 const {createServer}=require("../server");const server=createServer();
 try{await new Promise(r=>server.listen(0,"127.0.0.1",r));const base="http://127.0.0.1:"+server.address().port;
 for(const p of ["/lowongan","/lowongan/pasang","/donasi","/js/jobs_ui.js","/css/jobs.css"])assert.equal((await fetch(base+p)).status,200,p);
 assert.equal((await fetch(base+"/api/jobs")).status,503);
 for(const p of ["/js/jobs.js","/scripts/jobs_admin.py","/jobs/jobs.sqlite","/api/jobs/manage","/admin/api/jobs/list"])assert.equal((await fetch(base+p)).status,404,p);
 }finally{await new Promise(r=>server.close(r));if(prev!==undefined)process.env.MTK_JOBS_DB=prev;}
});
