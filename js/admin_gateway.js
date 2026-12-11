"use strict";
const http=require("node:http"),crypto=require("node:crypto");
const HOST="mekanik.multitekindo.com",ORIGIN="https://"+HOST;
const ROUTES=new Map([["/admin/","/"],["/admin/api/status","/api/status"],["/admin/api/auto-index/review","/api/auto-index/review"],["/admin/api/document-pipeline","/api/document-pipeline"],["/admin/api/backup","/api/backup"],["/admin/api/publish","/api/publish"],["/admin/api/password","/api/password"],["/admin/api/review/search","/api/review/search"],["/admin/api/review/save","/api/review/save"],["/admin/api/review/revoke","/api/review/revoke"],["/admin/api/incremental/approve","/api/incremental/approve"],["/admin/api/incremental/publish","/api/incremental/publish"],["/admin/api/incremental/discard","/api/incremental/discard"],...["list","manage","unblock","donation","poster"].map(x=>["/admin/api/jobs/"+x,"/api/jobs/"+x]),...["list","classify","document","account"].map(x=>["/admin/api/access/"+x,"/api/access/"+x])]);
const configured=()=>process.env.MTK_ADMIN_WEB==="1";
function config(){
 const issuer=(process.env.MTK_CF_TEAM_DOMAIN||"").replace(/\/$/,""),aud=process.env.MTK_CF_ADMIN_AUD||"";
 if(!/^https:\/\/[a-z0-9-]+\.cloudflareaccess\.com$/.test(issuer)||!/^[a-f0-9]{64}$/i.test(aud))throw Error("Invalid Access configuration");
 return {issuer,aud};
}
function decode(token){
 if(typeof token!=="string"||token.length>16384||!/^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/.test(token))throw Error("Invalid token");
 const [h,p,s]=token.split(".");
 const header=JSON.parse(Buffer.from(h,"base64url")),payload=JSON.parse(Buffer.from(p,"base64url"));
 if(!header||header.alg!=="RS256"||typeof header.kid!=="string"||header.kid.length>128)throw Error("Invalid algorithm");
 return {header,payload,signature:Buffer.from(s,"base64url"),message:h+"."+p};
}
function verifyToken(token,{issuer,aud},keys,now=Math.floor(Date.now()/1000)){
 const {header,payload,signature,message}=decode(token);
 if(!payload||payload.iss!==issuer||!Array.isArray(payload.aud)||!payload.aud.includes(aud)||!Number.isFinite(payload.exp)||payload.exp<=now||
 (payload.nbf!==undefined&&(!Number.isFinite(payload.nbf)||payload.nbf>now))||typeof payload.sub!=="string"||!payload.sub||typeof payload.email!=="string"||!payload.email)throw Error("Invalid claims");
 const jwk=keys.find(k=>k.kid===header.kid&&k.kty==="RSA"&&(!k.alg||k.alg==="RS256")&&(!k.use||k.use==="sig"));
 if(!jwk||!crypto.verify("RSA-SHA256",Buffer.from(message),crypto.createPublicKey({key:jwk,format:"jwk"}),signature))throw Error("Invalid signature");
 return payload;
}
let cached=null,pending=null;
async function getKeys(issuer){
 if(cached?.issuer===issuer&&cached.until>Date.now())return cached.keys;
 if(pending)return pending;
 pending=(async()=>{
  const response=await fetch(issuer+"/cdn-cgi/access/certs",{redirect:"error",signal:AbortSignal.timeout(5000)});
  if(!response.ok)throw Error("Access keys unavailable");
  const data=await response.json();
  if(!Array.isArray(data.keys)||!data.keys.length||data.keys.length>32)throw Error("Invalid key set");
  cached={issuer,keys:data.keys,until:Date.now()+300000};return cached.keys;
 })();
 try{return await pending;}finally{pending=null;}
}
function deny(res,status,message){
 res.writeHead(status,{"Content-Type":"application/json; charset=utf-8","Cache-Control":"no-store","X-Robots-Tag":"noindex, nofollow","X-Content-Type-Options":"nosniff"});res.end(JSON.stringify({error:message}));
}
async function gateway(req,res){
 const raw=req.url, p=raw.split("?",1)[0], landing=p==="/admin"||p==="/admin/";
 if(!configured())return deny(res,404,"Not found");
 // Ignore query strings only on the exact landing paths. API routes remain exact.
 // Never normalize or decode raw paths, forward query parameters, or trust a redirect target from the client.
 if((p!=="/admin"&&!ROUTES.has(p))||(!landing&&raw!==p))return deny(res,404,"Not found");
 const target=ROUTES.get(p),post=target==="/api/backup"||target==="/api/publish"||target==="/api/password"||target?.startsWith("/api/review/")||target?.startsWith("/api/incremental/")||(target==="/api/auto-index/review"||target==="/api/document-pipeline")||target?.startsWith("/api/access/")||target?.startsWith("/api/jobs/");
 if(req.method!==(post?"POST":"GET"))return deny(res,405,"Method not allowed");
 if(req.headers.host!==HOST)return deny(res,403,"Forbidden host");
 let conf,token=req.headers["cf-access-jwt-assertion"];
 try{conf=config();decode(token);}catch{return deny(res,403,"Cloudflare Access required");}
 try{verifyToken(token,conf,await getKeys(conf.issuer));}catch{return deny(res,403,"Cloudflare Access validation failed");}
 if(landing&&raw!=="/admin/"){res.writeHead(308,{"Location":"/admin/","Cache-Control":"no-store","X-Robots-Tag":"noindex, nofollow"});return res.end();}
 const headers={host:"127.0.0.1:8081"};
 if(typeof req.headers.authorization==="string")headers.authorization=req.headers.authorization;
 if(post){
  const n=req.headers["content-length"], max=(target.startsWith("/api/jobs/")||(target==="/api/auto-index/review"||target==="/api/document-pipeline"))?2048:target.startsWith("/api/access/")?16384:target.startsWith("/api/incremental/")?65536:target.startsWith("/api/review/")?16384:target==="/api/password"?2048:256;
  if(req.headers.origin!==ORIGIN||req.headers["x-mtk-admin"]!=="1"||req.headers["content-type"]!=="application/json"||
     req.headers["transfer-encoding"]||typeof n!=="string"||!/^\d{1,5}$/.test(n)||Number(n)<1||Number(n)>max)return deny(res,403,"Invalid admin request");
  Object.assign(headers,{"origin":"http://127.0.0.1:8081","x-mtk-admin":"1","content-type":"application/json","content-length":n});
 }
 const upstream=http.request({host:"127.0.0.1",port:8081,path:target,method:req.method,headers,timeout:110000},reply=>{
  const out={"Cache-Control":"no-store","X-Robots-Tag":"noindex, nofollow"};
  for(const name of ["content-type","content-length","content-disposition","www-authenticate","x-content-type-options","x-frame-options","referrer-policy","content-security-policy"])if(reply.headers[name]!==undefined)out[name]=reply.headers[name];
  res.writeHead(reply.statusCode||502,out);reply.on("error",()=>res.destroy());reply.pipe(res);
 });
 upstream.on("timeout",()=>upstream.destroy(new Error("Admin timeout")));
 upstream.on("error",()=>{if(!res.headersSent)deny(res,502,"Admin service unavailable; check status before repeating an action");else res.destroy();});
 res.on("close",()=>upstream.destroy());
 if(post)req.pipe(upstream);else upstream.end();
}
module.exports={gateway,verifyToken};
