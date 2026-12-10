"use strict";
// Private single-process cache of already watermarked PNGs. Never an HTTP file root.
const fs=require("node:fs"),fsp=fs.promises,path=require("node:path"),crypto=require("node:crypto");
const PNG=Buffer.from([137,80,78,71,13,10,26,10]), MAX=15*1024*1024;
const hash=b=>crypto.createHash("sha256").update(b).digest();
const filename=k=>hash(k).toString("hex")+".bin";
function createDiskCache({dir,maxBytes=10*1024**3,maxEntries=20000,maxPending=64}={}){
 const entries=new Map();let bytes=0,ready=false,failed=false,chain=Promise.resolve(),pending=0,writes=0;
 const stats={hits:0,misses:0,writes:0,evictions:0,errors:0};
 if(!dir)return {get:async()=>null,put:async()=>false,stats:()=>({enabled:false})};
 function run(fn,fallback,write=false){
  if(failed||pending>=maxPending||(write&&writes>=8))return Promise.resolve(fallback);
  pending++;if(write)writes++;
  const task=chain.then(async()=>{if(failed)return fallback;return fn();}).catch(()=>{stats.errors++;return fallback;}).finally(()=>{pending--;if(write)writes--;});
  chain=task.then(()=>undefined);
  return task;
 }
 async function remove(name,eviction=false){
  const e=entries.get(name);if(!e)return;
  try{await fsp.unlink(path.join(dir,name));}catch(err){if(err.code!=="ENOENT")throw err;}
  entries.delete(name);bytes-=e.size;if(eviction)stats.evictions++;
 }
 async function trim(extra=0,newEntry=0){
  while(entries.size+newEntry>maxEntries||bytes+extra>maxBytes){
   const name=entries.keys().next().value;if(!name)break;
   await remove(name,true);
  }
 }
 async function init(){
  if(ready)return;
  try{
   if(!path.isAbsolute(dir))throw Error("Absolute cache path required");
   const s=await fsp.lstat(dir);
   if(!s.isDirectory()||s.isSymbolicLink()||(s.mode&0o077)!==0||(process.getuid&&s.uid!==process.getuid()))throw Error("Cache directory must be private and owned by the service");
   const found=[];
   for(const n of await fsp.readdir(dir)){
    if(!/^[a-f0-9]{64}\.bin$/.test(n)){
     // Only remove our own interrupted atomic writes.
     if(/^\.tmp-[a-f0-9]{32}$/.test(n))await fsp.unlink(path.join(dir,n)).catch(()=>{});
     continue;
    }
    const st=await fsp.lstat(path.join(dir,n));
    if(!st.isFile()||st.isSymbolicLink()||st.size<40||st.size>MAX+32){await fsp.unlink(path.join(dir,n));continue;}
    found.push([n,{size:st.size,mtime:st.mtimeMs}]);
   }
   found.sort((a,b)=>a[1].mtime-b[1].mtime);
   for(const [n,e] of found){entries.set(n,e);bytes+=e.size;}
   await trim();ready=true;
  }catch(e){failed=true;stats.errors++;console.error("Multitek disk cache disabled:",e.code||e.message);}
 }
 function get(key,{background=false}={}){
  return run(async()=>{
   await init();if(failed)return null;
   const n=filename(key),e=entries.get(n);
   if(!e){if(!background)stats.misses++;return null;}
   let fd;
   try{
    fd=await fsp.open(path.join(dir,n),fs.constants.O_RDONLY|fs.constants.O_NOFOLLOW);
    const s=await fd.stat();if(!s.isFile()||s.size!==e.size||s.size>MAX+32)throw Error("Invalid cache entry");
    const data=await fd.readFile(),png=data.subarray(32);
    if(data.length!==s.size||!png.subarray(0,8).equals(PNG)||!hash(png).equals(data.subarray(0,32)))throw Error("Invalid cache checksum");
    if(!background){entries.delete(n);entries.set(n,e);stats.hits++;}
    // Persist recency across restarts. A touch failure does not affect the image.
    if(!background)await fd.utimes(new Date(),new Date()).catch(()=>{});
    return png;
   }catch(err){
    stats.errors++;if(!background)stats.misses++;await remove(n).catch(()=>{});return null;
   }finally{if(fd)await fd.close().catch(()=>{});}
  },null);
 }
 function put(key,png,{background=false,budget=maxBytes,entryBudget=maxEntries,allowed=()=>true}={}){
  if(!Buffer.isBuffer(png)||png.length<8||png.length>MAX||!png.subarray(0,8).equals(PNG)||png.length+32>maxBytes)return Promise.resolve(false);
  return run(async()=>{
   await init();if(failed)return false;
   const n=filename(key);if(entries.has(n))return true;
   const size=png.length+32;
   if(background){
    if(!allowed()||bytes+size>Math.min(budget,maxBytes)||entries.size>=Math.min(entryBudget,maxEntries))return false;
   }else await trim(size,1);
   if(bytes+size>maxBytes||entries.size>=maxEntries)return false;
   const tmp=path.join(dir,".tmp-"+crypto.randomBytes(16).toString("hex"));
   try{
    await fsp.writeFile(tmp,Buffer.concat([hash(png),png]),{flag:"wx",mode:0o600});
    if(background&&!allowed())return false;
    await fsp.rename(tmp,path.join(dir,n));
    entries.set(n,{size,mtime:Date.now()});bytes+=size;stats.writes++;return true;
   }finally{await fsp.unlink(tmp).catch(()=>{});}
  },false,true);
 }
 return {get,put,stats:()=>({enabled:!failed,ready,bytes,entries:entries.size,pending,...stats})};
}
module.exports={createDiskCache};
