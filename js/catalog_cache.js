"use strict";
const fs=require("node:fs");
// Only public catalog metadata, never PDF pages, technical answers or admin data.
function revision(file){
 if(!file)return null;
 try{
  for(const suffix of ["-wal","-shm","-journal"]){
   try{fs.statSync(file+suffix);return null;}catch(e){if(e.code!=="ENOENT")return null;}
  }
  const s=fs.statSync(file,{bigint:true});
  return s.isFile()?[file,s.dev,s.ino,s.size,s.mtimeNs,s.ctimeNs].join(":"):null;
 }catch{return null;}
}
function catalogCache(getFile,load){
 let cached=null,pending=null;
 return function read(cb){
  const key=revision(getFile());
  if(!key){cached=null;return load(cb);}
  if(cached?.key===key)return cb(null,cached.data);
  if(pending){
   if(pending.key!==key||pending.waiters.length>=192)return cb(new Error("Catalog busy"));
   pending.waiters.push(cb);return;
  }
  const job={key,waiters:[cb]};pending=job;
  load((err,data)=>{
   pending=null;
   if(!err&&revision(getFile())!==key)err=new Error("Catalog revision changed");
   if(!err&&!Array.isArray(data?.documents))err=new Error("Invalid catalog");
   if(!err)cached={key,data};else cached=null;
   for(const waiter of job.waiters)waiter(err,err?undefined:data);
  });
 };
}
module.exports={revision,catalogCache};
