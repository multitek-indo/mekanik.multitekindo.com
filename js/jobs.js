"use strict";
const fs=require("node:fs"),path=require("node:path"),crypto=require("node:crypto"),{isIP}=require("node:net"),{execFile}=require("node:child_process");
// Load SQLite lazily so manual portal remains available if jobs storage is disabled.

const MIN=60000,DAY=86400000,MAX_IMAGE=10*1024*1024,MAX_BODY=14*1024*1024,MAX_POSTER=768*1024;
const ORIGIN="https://mekanik.multitekindo.com";
const SCHEMA=String.raw`
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,created INTEGER NOT NULL,expires INTEGER NOT NULL,status TEXT NOT NULL CHECK(status IN ('active','hidden')),company TEXT NOT NULL,address TEXT NOT NULL,pic TEXT NOT NULL,phone TEXT NOT NULL,website TEXT NOT NULL,title TEXT NOT NULL,description TEXT NOT NULL,poster BLOB,fingerprint TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS jobs_public ON jobs(status,expires,created);
CREATE INDEX IF NOT EXISTS jobs_fingerprint ON jobs(fingerprint,created);
CREATE TABLE IF NOT EXISTS attempts(t INTEGER NOT NULL,ip TEXT NOT NULL,browser TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS attempts_time ON attempts(t);
CREATE INDEX IF NOT EXISTS attempts_ip ON attempts(ip,t);
CREATE INDEX IF NOT EXISTS attempts_browser ON attempts(browser,t);
CREATE TABLE IF NOT EXISTS identities(t INTEGER NOT NULL,actor TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS identities_actor ON identities(actor,t);
CREATE TABLE IF NOT EXISTS blocks(actor TEXT PRIMARY KEY,kind TEXT NOT NULL,until INTEGER NOT NULL,reason TEXT NOT NULL,first_seen INTEGER NOT NULL,last_seen INTEGER NOT NULL,hits INTEGER NOT NULL);
`;
function text(v,max,required=false){
 if(v===undefined)v="";
 if(typeof v!=="string"||v.length>max||/[\u0000-\u0008\u000b-\u001f\u007f]/.test(v))throw Error("Isian tidak valid atau terlalu panjang.");
 v=v.trim();if(required&&!v)throw Error("Nama perusahaan wajib diisi.");return v;
}
function website(value){
 if(!value)return "";
 try{const u=new URL(value);if(u.protocol!=="https:"&&u.protocol!=="http:"||u.username||u.password||!u.hostname)throw Error();return u.href;}catch{throw Error("Gunakan link website http:// atau https:// yang valid.");}
}
function phoneKey(value){const digits=value.replace(/\D/g,"");return digits.startsWith("0")?"62"+digits.slice(1):digits;}
function fields(obj){
 if(!obj||typeof obj!=="object"||Array.isArray(obj)||Object.keys(obj).some(k=>!["company","address","pic","phone","website","title","description","poster","consent","trap"].includes(k)))throw Error("Formulir tidak valid.");
 if(obj.consent!==true||obj.trap!==""&&obj.trap!==undefined)throw Error("Konfirmasi hak publikasi diperlukan.");
 const x={company:text(obj.company,120,true),address:text(obj.address,240),pic:text(obj.pic,100),phone:text(obj.phone,40),website:website(text(obj.website,500)),title:text(obj.title,120),description:text(obj.description,2500)};
 if(x.phone&&(!/^[0-9+().\s-]{5,40}$/.test(x.phone)||!/^\d{5,15}$/.test(phoneKey(x.phone))))throw Error("Nomor PIC tidak valid.");
 if(!x.title&&!x.description&&!x.website&&!obj.poster)throw Error("Tambahkan posisi, deskripsi, link sumber atau poster lowongan.");
 return x;
}
function imageBytes(v){
 if(v===undefined||v==="")return null;
 if(typeof v!=="string"||v.length>Math.ceil(MAX_IMAGE/3)*4||v.length%4!==0||!/^[A-Za-z0-9+/]+={0,2}$/.test(v))throw Error("Poster tidak valid (maksimal 10 MB).");
 const b=Buffer.from(v,"base64");if(!b.length||b.length>MAX_IMAGE||b.toString("base64")!==v)throw Error("Poster tidak valid (maksimal 10 MB).");return b;
}
function sanitize(b){
 if(!b)return Promise.resolve(null);
 return new Promise((resolve,reject)=>{
  const p=execFile(process.env.MTK_PYTHON||"python3",[path.join(__dirname,"../scripts/job_poster.py")],{encoding:"buffer",timeout:15000,maxBuffer:MAX_POSTER+4096},(err,out)=>{
   if(err||!out||out.length>MAX_POSTER||out[0]!==255||out[1]!==216)return reject(Error("Poster tidak dapat diproses. Gunakan JPG, PNG atau WebP yang valid."));
   resolve(out);
  });
  p.stdin.on("error",()=>{});p.stdin.end(b);
 });
}
function ipIdentity(req,trust){
 let ip=req.socket.remoteAddress||"unknown";
 if(trust&&["127.0.0.1","::1","::ffff:127.0.0.1"].includes(ip)){
  const cf=req.headers["cf-connecting-ip"];if(typeof cf==="string"&&isIP(cf))ip=cf;
 }
 if(ip.startsWith("::ffff:")&&isIP(ip.slice(7))===4)ip=ip.slice(7);
 if(isIP(ip)===6)try{
  const s=new URL("http://["+ip+"]/").hostname.slice(1,-1),[l,r]=s.split("::"),a=l?l.split(":"):[],b=r?r.split(":"):[];
  if(r!==undefined)a.push(...Array(8-a.length-b.length).fill("0"),...b);ip=a.slice(0,4).map(x=>parseInt(x,16).toString(16)).join(":");
 }catch{}
 return ip;
}
function readBody(req,n){
 return new Promise((resolve,reject)=>{
  let size=0,chunks=[],done=false;
  const finish=(err,val)=>{if(done)return;done=true;clearTimeout(timer);if(err){req.pause();reject(err);}else resolve(val);};
  const timer=setTimeout(()=>finish(Error("Waktu unggah habis.")),30000);timer.unref();
  req.on("data",b=>{size+=b.length;if(size>n||size>MAX_BODY)finish(Error("Ukuran unggah melebihi batas."));else if(!done)chunks.push(b);});
  req.on("end",()=>{if(size!==n)return finish(Error("Unggahan tidak lengkap."));try{finish(null,JSON.parse(Buffer.concat(chunks,size).toString("utf8")));}catch{finish(Error("Formulir tidak valid."));}});
  req.on("error",()=>finish(Error("Koneksi terputus.")));req.on("aborted",()=>finish(Error("Koneksi terputus.")));
 });
}
function createJobs({filename=process.env.MTK_JOBS_DB,now=Date.now,trust=process.env.MTK_TRUST_CF_IP==="1",secure=process.env.NODE_ENV==="production",convert=sanitize}={}){
 let db,secret,inflight=0;
 function open(){
  if(db)return db;
  if(!filename||!path.isAbsolute(filename)||path.basename(filename)!=="jobs.sqlite")throw Error("Jobs not configured");
  const dir=path.dirname(filename),st=fs.lstatSync(dir);
  if(!st.isDirectory()||st.isSymbolicLink()||fs.realpathSync(dir)!==dir||st.uid!==process.getuid()||(st.mode&0o077))throw Error("Unsafe jobs directory");
  try{const s=fs.lstatSync(filename);if(!s.isFile()||s.isSymbolicLink()||s.uid!==process.getuid()||(s.mode&0o077))throw Error("Unsafe jobs database");}catch(e){if(e.code!=="ENOENT")throw e;}
  const {DatabaseSync}=require("node:sqlite");
  const c=new DatabaseSync(filename);
  try{
   fs.chmodSync(filename,0o600);
   c.exec("PRAGMA busy_timeout=1500; PRAGMA journal_mode=DELETE; PRAGMA max_page_count=65536;"+SCHEMA);
   c.prepare("INSERT OR IGNORE INTO settings(key,value) VALUES('identity_secret',?)").run(crypto.randomBytes(32).toString("hex"));
   secret=Buffer.from(c.prepare("SELECT value FROM settings WHERE key='identity_secret'").get().value,"hex");
   if(secret.length!==32)throw Error("Invalid jobs secret");
   db=c;return db;
  }catch(e){c.close();throw e;}
 }
 const mac=s=>crypto.createHmac("sha256",secret).update(s).digest("hex");
 function cookie(req,res,issue=false){
  const v=String(req.headers.cookie||"").split(";").map(x=>x.trim()).find(x=>x.startsWith("mtk_jobs="))?.slice(9)||"";
  const m=/^([a-f0-9]{32})\.([a-f0-9]{64})$/.exec(v);
  if(m&&crypto.timingSafeEqual(Buffer.from(m[2],"hex"),Buffer.from(mac("cookie:"+m[1]),"hex")))return mac("browser:"+m[1]);
  if(!issue)return null;
  const id=crypto.randomBytes(16).toString("hex");
  res.setHeader("Set-Cookie","mtk_jobs="+id+"."+mac("cookie:"+id)+"; Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax"+(secure?"; Secure":""));
  return mac("browser:"+id);
 }
 function tx(fn){db.exec("BEGIN IMMEDIATE");try{const r=fn();db.exec("COMMIT");return r;}catch(e){db.exec("ROLLBACK");throw e;}}
 function report(actor,kind,reason,t,until=t+DAY){
  // Keep the incident table bounded. Existing incidents are aggregated, not logged per hit.
  const exists=db.prepare("SELECT until,last_seen FROM blocks WHERE actor=?").get(actor);
  if(exists){
   if(exists.last_seen+MIN<=t||exists.until<t)db.prepare("UPDATE blocks SET until=?,reason=?,last_seen=?,hits=hits+1 WHERE actor=?").run(Math.max(exists.until,until),reason,t,actor);
   return;
  }
  if(db.prepare("SELECT count(*) n FROM blocks").get().n>=2000)return;
  db.prepare("INSERT INTO blocks VALUES(?,?,?,?,?,?,1)").run(actor,kind,until,reason,t,t);
 }
 function blocked(actor,t){return db.prepare("SELECT until FROM blocks WHERE actor=? AND until>?").get(actor,t);}
 function gate(ip,browser,t){
  return tx(()=>{
   db.prepare("DELETE FROM attempts WHERE t<?").run(t-DAY);
   db.prepare("DELETE FROM identities WHERE t<?").run(t-DAY);
   db.prepare("DELETE FROM blocks WHERE until<? AND last_seen<?").run(t,t-30*DAY);
   for(const [actor,kind,col] of [[ip,"ip","ip"],[browser,"browser","browser"]]){
    const b=blocked(actor,t);if(b){report(actor,kind,"Posting berulang saat diblokir",t,b.until);return Math.ceil((b.until-t)/1000);}
    const counts=db.prepare("SELECT count(*) n,coalesce(sum(t>?),0) recent FROM attempts WHERE "+col+"=?").get(t-10*MIN,actor);
    if(counts.recent>=2||counts.n>=5){report(actor,kind,"Posting beruntun",t);return 86400;}
   }
   const total=db.prepare("SELECT count(*) n,coalesce(sum(t>?),0) recent FROM attempts").get(t-60*MIN);
   if(total.recent>=40||total.n>=150){const wait=total.n>=150?DAY:60*MIN;report("global","global","Batas pengiriman portal tercapai",t,t+wait);return wait/1000;}
   db.prepare("INSERT INTO attempts VALUES(?,?,?)").run(t,ip,browser);return 0;
  });
 }
 function identityGate(x,t){
  return tx(()=>{
   const norm=s=>s.normalize("NFKC").toLowerCase().replace(/[^\p{L}\p{N}]/gu,"");
   const ids=[["company",mac("company:"+norm(x.company))]];
   if(x.phone)ids.push(["contact",mac("contact:"+phoneKey(x.phone))]);
   for(const [kind,actor] of ids){
    const b=blocked(actor,t);if(b){report(actor,kind,"Posting berulang saat diblokir",t,b.until);return Math.ceil((b.until-t)/1000);}
    const n=db.prepare("SELECT count(*) n,coalesce(sum(t>?),0) recent FROM identities WHERE actor=?").get(t-10*MIN,actor);
    if(n.recent>=3||n.n>=8){report(actor,kind,"Identitas posting berulang",t);return 86400;}
   }
   for(const [,actor] of ids)db.prepare("INSERT INTO identities VALUES(?,?)").run(t,actor);
   return 0;
  });
 }
 function save(x,poster,t){
  return tx(()=>{
   db.prepare("DELETE FROM jobs WHERE created<?").run(t-90*DAY);
   const finger=crypto.createHash("sha256").update(JSON.stringify(x)).update(poster||Buffer.alloc(0)).digest("hex");
   if(db.prepare("SELECT 1 FROM jobs WHERE fingerprint=? AND created>?").get(finger,t-DAY))return {duplicate:true};
   const cap=db.prepare("SELECT count(*) n,coalesce(sum(length(poster)),0) bytes FROM jobs").get();
   if(cap.n>=200||cap.bytes+(poster?.length||0)>128*1024*1024)return {capacity:true};
   const id=crypto.randomBytes(16).toString("hex");
   db.prepare("INSERT INTO jobs VALUES(?,?,?,'active',?,?,?,?,?,?,?,?,?)").run(id,t,t+30*DAY,x.company,x.address,x.pic,x.phone,x.website,x.title,x.description,poster,finger);
   return {id};
  });
 }
 function reply(res,status,obj){res.writeHead(status,{"Content-Type":"application/json; charset=utf-8","Cache-Control":"no-store","X-Content-Type-Options":"nosniff","Referrer-Policy":"no-referrer"});res.end(JSON.stringify(obj));}
 function rate(res,seconds){res.setHeader("Retry-After",String(seconds));reply(res,429,{error:"Terlalu banyak pengiriman. Coba lagi nanti. Aktivitas berulang dilaporkan kepada admin."});}
 async function handle(req,res,url){
  const p=url.pathname;
  try{
   open();const t=now();
   if(p==="/api/donation"&&req.method==="GET"&&!url.search){
    const link=db.prepare("SELECT value FROM settings WHERE key='donation_url'").get()?.value||"";
    let safe="";try{const u=new URL(link);if(u.protocol==="https:"&&!u.username&&!u.password)safe=u.href;}catch{}
    return reply(res,200,{url:safe});
   }
   if(p==="/api/jobs"&&req.method==="GET"){
    if([...url.searchParams.keys()].some(k=>k!=="page")||url.searchParams.getAll("page").length>1)return reply(res,400,{error:"Halaman tidak valid."});
    const raw=url.searchParams.get("page")||"1";if(!/^(?:[1-9]|10)$/.test(raw))return reply(res,400,{error:"Halaman tidak valid."});
    cookie(req,res,true);const page=Number(raw),total=db.prepare("SELECT count(*) n FROM jobs WHERE status='active' AND expires>?").get(t).n;
    const rows=db.prepare("SELECT id,created,expires,company,address,pic,phone,website,title,description,poster IS NOT NULL AS has_poster FROM jobs WHERE status='active' AND expires>? ORDER BY created DESC,id DESC LIMIT 20 OFFSET ?").all(t,(page-1)*20);
    return reply(res,200,{rows,page,total});
   }
   const image=/^\/api\/jobs\/poster\/([a-f0-9]{32})$/.exec(p);
   if(image&&["GET","HEAD"].includes(req.method)&&!url.search){
    const row=db.prepare("SELECT poster FROM jobs WHERE id=? AND status='active' AND expires>?").get(image[1],t);
    if(!row?.poster)return reply(res,404,{error:"Poster tidak tersedia."});
    res.writeHead(200,{"Content-Type":"image/jpeg","Content-Length":row.poster.length,"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","Content-Security-Policy":"default-src 'none'; sandbox"});return res.end(req.method==="HEAD"?undefined:Buffer.from(row.poster));
   }
   if(p!=="/api/jobs"||req.method!=="POST"||url.search)return reply(res,405,{error:"Metode tidak diizinkan."});
   if(req.headers.origin!==ORIGIN||["cross-site","same-site"].includes(req.headers["sec-fetch-site"])||req.headers["content-type"]!=="application/json"||req.headers["transfer-encoding"]){res.setHeader("Connection","close");return reply(res,403,{error:"Buka formulir dari portal resmi."});}
   const n=req.headers["content-length"];if(!/^\d{1,8}$/.test(n||"")||Number(n)<2||Number(n)>MAX_BODY){res.setHeader("Connection","close");return reply(res,413,{error:"Ukuran poster maksimal 10 MB."});}
   const browser=cookie(req,res);if(!browser){res.setHeader("Connection","close");return reply(res,403,{error:"Muat ulang halaman sebelum mengirim."});}
   if(inflight>=2){res.setHeader("Connection","close");return reply(res,503,{error:"Server sedang menerima unggahan. Coba lagi sebentar."});}
   const retry=gate(mac("ip:"+ipIdentity(req,trust)),browser,t);if(retry){res.setHeader("Connection","close");return rate(res,retry);}
   inflight++;
   try{
    const obj=await readBody(req,Number(n)),x=fields(obj),retry2=identityGate(x,now());
    if(retry2)return rate(res,retry2);
    const bytes=imageBytes(obj.poster),poster=await convert(bytes);
    if(bytes&&(!poster||poster.length>MAX_POSTER||poster[0]!==255||poster[1]!==216))throw Error("Poster gagal diproses.");
    const result=save(x,poster,now());
    if(result.duplicate)return reply(res,409,{error:"Lowongan yang sama sudah dikirim."});
    if(result.capacity)return reply(res,503,{error:"Kapasitas lowongan penuh. Hubungi administrator."});
    return reply(res,201,{id:result.id,message:"Lowongan berhasil diterbitkan."});
   }catch(e){res.setHeader("Connection","close");if(e.code||e instanceof RangeError)return reply(res,503,{error:"Penyimpanan atau unggahan sedang tidak tersedia."});return reply(res,400,{error:e instanceof SyntaxError?"Formulir tidak valid.":String(e.message).slice(0,180)});}finally{inflight--;}
  }catch{if(!res.headersSent)reply(res,503,{error:"Layanan lowongan/donasi belum tersedia."});else res.destroy();}
 }
 return {handle,init(){if(filename)try{open();}catch{console.error("Multitek jobs storage unavailable; check private directory and configuration");}},close(){if(db){db.close();db=null;}},enabled:!!filename};
}
module.exports={createJobs,fields,imageBytes,ipIdentity};
