"use strict";
const {randomBytes,createHmac,timingSafeEqual}=require("node:crypto");
const {isIP}=require("node:net");
const MIN=60000,HOUR=60*MIN,DAY=24*HOUR,GRANT=30*MIN;
// Permit sustained interactive reading while retaining network, grant and in-flight limits.
const SESSION={translation:[20,MIN,500,DAY],page:[120,MIN,3000,DAY],cover:[80,MIN,1500,DAY],search:[20,MIN,250,DAY],catalog:[12,MIN,120,DAY],login:[6,10*MIN,30,DAY],grant:[40,HOUR,100,DAY]};
const NETWORK={translation:[180,MIN,3000,DAY],page:[1800,MIN,25000,DAY],cover:[2400,MIN,30000,DAY],search:[600,MIN,6000,DAY],catalog:[400,MIN,4000,DAY],login:[120,10*MIN,500,DAY],grant:[1000,HOUR,5000,DAY],issue:[180,10*MIN,800,DAY],seo:[600,MIN,12000,DAY]};
function createGuard({now=Date.now,secret=randomBytes(32),trustCF=process.env.MTK_TRUST_CF_IP==="1",secure=process.env.NODE_ENV==="production",onDenied=()=>{}}={}){
 const sessions=new Map(),networks=new Map();let swept=0;
 const mac=v=>createHmac("sha256",secret).update(v).digest("hex");
 function network(req){
  let ip=req.socket.remoteAddress||"unknown";
  if(trustCF&&["127.0.0.1","::1","::ffff:127.0.0.1"].includes(ip)){
   const cf=req.headers["cf-connecting-ip"];if(typeof cf==="string"&&isIP(cf))ip=cf;
  }
  if(ip.startsWith("::ffff:")&&isIP(ip.slice(7))===4)ip=ip.slice(7);
  // No raw IP stored. IPv6 addresses are normalized and grouped by /64.
  if(isIP(ip)===6){
   try{let s=new URL("http://["+ip+"]/").hostname.slice(1,-1);const [left,right]=s.split("::");const a=left?left.split(":"):[],b=right?right.split(":"):[];if(right!==undefined)a.push(...Array(8-a.length-b.length).fill("0"),...b);ip=a.slice(0,4).map(x=>parseInt(x,16).toString(16)).join(":");}catch{}
  }
  return mac("ip:"+ip);
 }
 function sweep(t){
  if(t-swept<MIN)return;swept=t;
  for(const [k,s] of sessions)if(s.expires<=t&&!s.inflight)sessions.delete(k);
  for(const [k,s] of networks)if(s.last+DAY<=t)networks.delete(k);
 }
 function state(req,t){
  sweep(t);const key=network(req);let n=networks.get(key);
  if(!n){if(networks.size>=16000)return null;n={last:t,limits:new Map()};networks.set(key,n);}n.last=t;return n;
 }
 function session(req,t){
  const cookie=String(req.headers.cookie||"").split(";").map(x=>x.trim()).find(x=>x.startsWith("mtk_read="));
  const value=cookie?.slice(9)||"",match=/^([a-f0-9]{48})\.([a-f0-9]{64})$/.exec(value);
  if(!match||!timingSafeEqual(Buffer.from(match[2],"hex"),Buffer.from(mac("session:"+match[1]),"hex")))return null;
  const s=sessions.get(match[1]);return s&&s.expires>t?s:null;
 }
 function counters(s,k,limits,t){
  let b=s.limits.get(k);const [short,span,long,period]=limits,first=Math.floor(t/span),second=Math.floor(t/period);
  if(!b){b={first,second,a:0,b:0};s.limits.set(k,b);}
  if(b.first!==first){b.first=first;b.a=0;}if(b.second!==second){b.second=second;b.b=0;}
  const retry=Math.max(b.a>=short?Math.ceil(((first+1)*span-t)/1000):0,b.b>=long?Math.ceil(((second+1)*period-t)/1000):0);
  return {b,retry};
 }
 function deny(status,reason,retry=0){onDenied(reason);return {status,reason,retry};}
 function charge(n,s,k,t){
  const a=counters(n,k,NETWORK[k],t),b=s?counters(s,k,SESSION[k],t):null;
  const retry=Math.max(a.retry,b?.retry||0);
  if(retry)return deny(429,"rate_"+k,retry);
  a.b.a++;a.b.b++;if(b){b.b.a++;b.b.b++;}return null;
 }
 function cross(req){const site=req.headers["sec-fetch-site"];return site==="cross-site"||site==="same-site";}
 function issue(req,res){
  if(cross(req))return deny(403,"cross_site");
  const t=now(),n=state(req,t);if(!n)return deny(503,"capacity",10);
  let s=session(req,t);if(s)return null;
  if(sessions.size>=30000)return deny(503,"capacity",10);
  const limited=charge(n,null,"issue",t);if(limited)return limited;
  const id=randomBytes(24).toString("hex");s={expires:t+DAY,limits:new Map(),grants:new Map(),inflight:0};sessions.set(id,s);
  res.setHeader("Set-Cookie","mtk_read="+id+"."+mac("session:"+id)+"; Path=/; Max-Age=86400; HttpOnly; SameSite=Lax"+(secure?"; Secure":""));
  return null;
 }
 function check(req,res,k,doc){
  if(cross(req)&&k!=="seo")return deny(403,"cross_site");
  const t=now(),n=state(req,t);if(!n)return deny(503,"capacity",10);
  const s=session(req,t);
  if(!s&&k!=="cover"&&k!=="seo")return deny(401,"session_required");
  if(doc&&k!=="grant"&&(!s||!(s.grants.get(doc)>t)))return deny(403,"document_required");
  if(k==="grant"){
   for(const [key,exp] of s.grants)if(exp<=t)s.grants.delete(key);
   if(s.grants.get(doc)>t+5*MIN)return null;
   // An existing grant may be renewed without consuming another distinct-document quota.
   if(s.grants.has(doc)){s.grants.set(doc,t+GRANT);return null;}
  }
  if(s&&["page","cover","search","translation"].includes(k)&&s.inflight>=4)return deny(429,"parallel",2);
  const limited=charge(n,s&&k!=="seo"?s:null,k,t);if(limited)return limited;
  if(k==="grant")s.grants.set(doc,t+GRANT);
  if(s&&["page","cover","search","translation"].includes(k)){
   s.inflight++;let released=false;const release=()=>{if(!released){released=true;s.inflight--;}};res.once("finish",release);res.once("close",release);
  }
  return null;
 }
 return {issue,check};
}
module.exports={createGuard};
