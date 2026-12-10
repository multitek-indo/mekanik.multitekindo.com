const test=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs"),os=require("node:os"),path=require("node:path");
const {catalogCache,revision}=require("../js/catalog_cache");
test("Catalog metadata coalesces requests, invalidates on atomic replacement and bypasses WAL",async()=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),"mtk-catalog-")),file=path.join(dir,"manuals.sqlite");
 try{
  fs.writeFileSync(file,"first");let calls=0,finish;
  const read=catalogCache(()=>file,cb=>{calls++;finish=cb;});
  const get=()=>new Promise((resolve,reject)=>read((e,x)=>e?reject(e):resolve(x)));
  const a=get(),b=get();assert.equal(calls,1);finish(null,{documents:[{id:"first"}]});assert.deepEqual(await a,await b);
  assert.equal((await get()).documents[0].id,"first");assert.equal(calls,1);
  const tmp=file+".new";fs.writeFileSync(tmp,"second");fs.renameSync(tmp,file);
  const c=get();assert.equal(calls,2);finish(null,{documents:[{id:"second"}]});assert.equal((await c).documents[0].id,"second");
  fs.writeFileSync(file+"-wal","");assert.equal(revision(file),null);const d=get();assert.equal(calls,3);finish(null,{documents:[]});await d;
  fs.unlinkSync(file+"-wal");const e=get();assert.equal(calls,4);finish(null,{documents:[{id:"fresh"}]});assert.equal((await e).documents[0].id,"fresh");
 }finally{fs.rmSync(dir,{recursive:true,force:true});}
});
test("A changed production revision during loading is not cached or served",async()=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),"mtk-revision-")),file=path.join(dir,"manuals.sqlite");
 try{
  fs.writeFileSync(file,"a");let finish;
  const read=catalogCache(()=>file,cb=>{finish=cb;});
  const promise=new Promise((resolve,reject)=>read((e,x)=>e?reject(e):resolve(x)));
  fs.writeFileSync(file,"different");finish(null,{documents:[]});
  await assert.rejects(promise,/revision changed/);
 }finally{fs.rmSync(dir,{recursive:true,force:true});}
});

test("Cold catalog coalesces 100 simultaneous visitors",async()=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),"mtk-catalog-load-")),file=path.join(dir,"manuals.sqlite");
 try{
  fs.writeFileSync(file,"index");let calls=0,finish;
  const read=catalogCache(()=>file,cb=>{calls++;finish=cb;});
  const all=Array.from({length:100},()=>new Promise((resolve,reject)=>read((e,x)=>e?reject(e):resolve(x))));
  assert.equal(calls,1);finish(null,{documents:[]});assert.equal((await Promise.all(all)).length,100);
 }finally{fs.rmSync(dir,{recursive:true,force:true});}
});
