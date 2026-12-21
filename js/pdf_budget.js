"use strict";
const fs=require("node:fs"),fsp=fs.promises,path=require("node:path"),crypto=require("node:crypto");
const sha=s=>crypto.createHash("sha256").update(s).digest("hex");
const validDigest=s=>typeof s==="string"&&/^[a-f0-9]{64}$/.test(s);
const ready="/run/multitek-pdf-pilot/ready.json";
// Only the root watchdog can open the gate. Loss of the watchdog, including reboot, closes it.
function permitted(digest,read=()=>fs.readFileSync(ready,"utf8"),now=Date.now()){
 try{
  const lease=JSON.parse(read());
  return validDigest(digest)&&lease.digest===digest&&Number.isSafeInteger(lease.until)&&
   lease.until>now&&lease.until<=now+12000;
 }catch{return false;}
}
function cache(dir){
 // Direct mapped, 2048 slots x 64 KiB. Collisions only evict. Never scan/touch files on hit.
 const max=65536;
 async function file(key){
  if(!dir||!path.isAbsolute(dir))throw Error();
  const st=await fsp.lstat(dir);
  if(!st.isDirectory()||st.uid!==process.getuid()||(st.mode&0o077))throw Error();
  return path.join(dir,"pdf-v2-slot-"+(parseInt(key.slice(0,3),16)%2048));
 }
 return {
  async get(key){
   let fd;
   try{
    fd=await fsp.open(await file(key),fs.constants.O_RDONLY|fs.constants.O_NOFOLLOW|fs.constants.O_NONBLOCK);
    const s=await fd.stat();
    if(!s.isFile()||s.size>max||s.uid!==process.getuid()||(s.mode&0o077))return null;
    const raw=await fd.readFile("utf8");
    if(raw.slice(0,64)!==sha(key+raw.slice(64)))return null;
    const value=JSON.parse(raw.slice(64));
    if(value.key===key&&value.until>Date.now())return value.data;
   }catch{}finally{await fd?.close().catch(()=>{});}
   return null;
  },
  async put(key,data,check){
   let tmp;
   try{
    const raw=JSON.stringify({key,until:Date.now()+7*86400000,data});
    if(Buffer.byteLength(raw)+64>max)return;
    const dest=await file(key);
    const st=await fsp.statfs(dir);
    if(st.bavail*st.bsize<2*1024**3)return;
    // Single hub, one writer. Reuse only this cache's private staging name.
    tmp=path.join(dir,".pdf-v2-writing");
    await fsp.unlink(tmp).catch(()=>{});
    await fsp.writeFile(tmp,sha(key+raw)+raw,{flag:"wx",mode:0o600});
    check();
    await fsp.rename(tmp,dest);
   }catch{}finally{if(tmp)await fsp.unlink(tmp).catch(()=>{});}
  }
 };
}
module.exports={permitted,cache,sha,validDigest};
