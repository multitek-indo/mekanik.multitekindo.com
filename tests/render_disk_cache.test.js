"use strict";
const test=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs/promises"),os=require("node:os"),path=require("node:path");
const {createDiskCache}=require("../js/render_disk_cache");
const png=Buffer.from("89504e470d0a1a0a01020304","hex");
test("Private disk cache persists, checks checksum and evicts oldest entries",async()=>{
 const dir=await fs.mkdtemp(path.join(os.tmpdir(),"mtk-cache-"));
 try{
  const c=createDiskCache({dir,maxBytes:88,maxEntries:2});
  assert.equal(await c.get("missing"),null);
  assert.equal(await c.put("a",png),true);
  assert.equal(await c.put("b",png),true);
  assert.deepEqual(await c.get("a"),png);
  assert.equal(await c.put("c",png),true);
  assert.equal(await c.get("b"),null);
  assert.equal(c.stats().entries,2);
  assert.ok(c.stats().bytes<=88);
  const reopened=createDiskCache({dir,maxBytes:88,maxEntries:2});
  assert.deepEqual(await reopened.get("a"),png);
  for(const name of await fs.readdir(dir))await fs.writeFile(path.join(dir,name),Buffer.alloc(44));
  assert.equal(await reopened.get("a"),null);
  assert.ok(reopened.stats().errors>=1);
 }finally{await fs.rm(dir,{recursive:true,force:true});}
});
test("Cache disabled by default and rejects nonprivate directory",async()=>{
 const off=createDiskCache();assert.equal(await off.get("a"),null);assert.equal(await off.put("a",png),false);
 const dir=await fs.mkdtemp(path.join(os.tmpdir(),"mtk-cache-"));
 try{await fs.chmod(dir,0o755);const c=createDiskCache({dir});assert.equal(await c.put("a",png),false);assert.equal(c.stats().enabled,false);}
 finally{await fs.rm(dir,{recursive:true,force:true});}
});
