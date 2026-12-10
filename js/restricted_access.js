"use strict";
const fs=require("node:fs"),path=require("node:path"),crypto=require("node:crypto"),{DatabaseSync}=require("node:sqlite");
const {revision}=require("./catalog_cache");
const ID=/^[a-f0-9]{64}$/;
function jsonFile(file){
 let key=null,value=null;
 return ()=>{
  try{
   const stat=fs.statSync(file,{bigint:true}),next=[stat.dev,stat.ino,stat.size,stat.mtimeNs,stat.ctimeNs].join(":");
   if(next!==key){if(!stat.isFile()||stat.size>20000000n)throw Error("Invalid access file");value=JSON.parse(fs.readFileSync(file,"utf8"));if(value?.schema!==1)throw Error("Invalid schema");key=next;}
   return value;
  }catch{key=null;value=null;return null;}
 };
}
function createAccess(index=process.env.MTK_INDEX_DB||path.join(__dirname,"../private/manuals.sqlite"),{now=Date.now,secure=process.env.NODE_ENV==="production"}={}){
 const policy=jsonFile(path.join(path.dirname(index),"document-access.json")),accounts=jsonFile(path.join(path.dirname(index),"member-accounts.json"));
 let rev=null,docs=new Map(),active=0;const tokens=new Map(),attempts=new Map(),TTL=8*3600000;
 function metadata(){
  const current=revision(index);
  if(!current){rev=null;if(docs.size)docs=new Map();return docs;}
  if(current!==rev){
   let db;
   try{db=new DatabaseSync(index,{readOnly:true});const next=new Map();for(const d of db.prepare("SELECT id,sha,brand,model,title,pages,missing,config FROM docs").all())next.set(d.id,d);if(revision(index)!==current)throw Error("Revision changed");docs=next;rev=current;}
   catch{docs=new Map();rev=null;}
   finally{db?.close();}
  }
  return docs;
 }
 let lastDocs=null,lastPolicy=undefined,states=new Map(),lastCatalog=null,lastStates=null,catalogBody="";
 function state(){
  const all=metadata(),p=policy();
  if(all===lastDocs&&p===lastPolicy)return states;
  lastDocs=all;lastPolicy=p;states=new Map();
  const valid=p&&Array.isArray(p.matches)&&Array.isArray(p.manual)&&Array.isArray(p.covers)&&Array.isArray(p.verified_incomplete);
  const disabled=valid&&p.enabled===false&&Array.isArray(p.keywords)&&p.keywords.length===0&&p.matches.length===0;
  const matches=new Set(valid?p.matches:[]),manual=new Set(valid?p.manual:[]),covers=new Set(valid?p.covers:[]),verified=new Set(valid?p.verified_incomplete:[]);
  for(const [id,d] of all){
   const key=id+":"+d.sha,entry=p?.checked?.[key],identity=JSON.stringify([d.brand,d.model,d.title,d.pages,d.missing,d.config]);
   const checked=valid&&(JSON.stringify(entry)===identity||(Array.isArray(entry)&&entry.some(v=>Array.isArray(v)&&JSON.stringify(v)===identity)));
   states.set(id,{exists:true,locked:!disabled&&(!checked||matches.has(d.sha)||manual.has(d.sha)||(p?.lock_incomplete!==false&&d.missing>0&&!verified.has(key))),cover:!!checked&&covers.has(d.sha)});
  }
  return states;
 }
 function classification(id){return state().get(id)||{exists:false,locked:true,cover:false};}
 function catalog(data){
  const s=state();
  if(data!==lastCatalog||s!==lastStates){lastCatalog=data;lastStates=s;catalogBody=JSON.stringify({documents:data.documents.map(d=>({...d,restricted:s.get(d.id)?.locked!==false}))});}
  return catalogBody;
 }
 function cookie(req){return String(req.headers.cookie||"").split(";").map(v=>v.trim()).find(v=>v.startsWith("mtk_member="))?.slice(11)||"";}
 function member(req){
  const key=cookie(req);if(!ID.test(key))return null;
  const s=tokens.get(key),a=s&&accounts()?.users?.[s.username];
  if(!s||s.until<=now()||a?.active!==true||a.version!==s.version){tokens.delete(key);return null;}
  return s.username;
 }
 function setCookie(res,value,age){res.setHeader("Set-Cookie","mtk_member="+value+"; Path=/; HttpOnly; SameSite=Lax; Max-Age="+age+(secure?"; Secure":""));}
 function logout(req,res){tokens.delete(cookie(req));setCookie(res,"",0);}
 async function login(req,res,data){
  const u=data?.username,p=data?.password;
  if(typeof u!=="string"||!/^[a-z0-9][a-z0-9_.-]{2,39}$/.test(u)||typeof p!=="string"||p.length>128||Buffer.byteLength(p)>512)return false;
  if(active>=4)return null;
  const a=accounts()?.users?.[u],valid=a?.active===true&&/^[a-f0-9]{32}$/.test(a.salt)&&ID.test(a.hash);
  const window=Math.floor(now()/600000);for(const [key,v] of attempts)if(v.window!==window)attempts.delete(key);
  if(valid){let b=attempts.get(u);if(!b){b={window,count:0};attempts.set(u,b);}if(b.count>=12)return null;b.count++;}
  active++;
  try{
   const hash=await new Promise((resolve,reject)=>crypto.scrypt(p,Buffer.from(valid?a.salt:"0".repeat(32),"hex"),32,{N:16384,r:8,p:1},(e,b)=>e?reject(e):resolve(b)));
   if(!valid||!crypto.timingSafeEqual(hash,Buffer.from(a.hash,"hex"))||accounts()?.users?.[u]?.version!==a.version)return false;
   for(const [k,v] of tokens)if(v.until<=now())tokens.delete(k);
   if(tokens.size>=10000)return null;
   attempts.delete(u);tokens.delete(cookie(req));const token=crypto.randomBytes(32).toString("hex");tokens.set(token,{username:u,version:a.version,until:now()+TTL});setCookie(res,token,TTL/1000);return true;
  }finally{active--;}
 }
 function canRead(req,id){const d=classification(id);return d.exists&&(!d.locked||!!member(req));}
 function canCover(id){const d=classification(id);return d.exists&&(!d.locked||d.cover);}
 function annotate(doc){return {...doc,restricted:classification(doc.id).locked};}
 function filter(req,result){
  // Strip all evidence for restricted/unknown documents, including reviewed rows.
  const out={...result},s=state(),authorized=!!member(req);
  for(const k of ["results","reviewed_results"])if(Array.isArray(out[k]))out[k]=out[k].filter(x=>s.has(x.id)&&(!s.get(x.id).locked||authorized)).map(x=>({...x,restricted:s.get(x.id).locked}));
  if("structured_rows" in out)out.structured_rows=(out.results||[]).reduce((n,x)=>n+(x.technical_rows||[]).length,0);
  if("reviewed_count" in out)out.reviewed_count=(out.results||[]).filter(x=>x.verification==="reviewed").length;
  return out;
 }
 return {classification,member,login,logout,canRead,canCover,annotate,catalog,filter,indexRevision:()=>revision(index)};
}
module.exports={createAccess};
