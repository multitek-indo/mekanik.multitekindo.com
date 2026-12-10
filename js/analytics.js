"use strict";
const path=require("node:path");
const ID=/^[a-f0-9]{64}$/;
const kinds=new Set(["page","manual","brand","model","technical","no_result","code","no_result_code","whatsapp","lead_source","company","youtube","share","service_panel","assistant","security"]);
function day(now=new Date()){return new Intl.DateTimeFormat("en-CA",{timeZone:"Asia/Jakarta",year:"numeric",month:"2-digit",day:"2-digit"}).format(now);}
function safeCode(q,mode){q=String(q).trim().toUpperCase();return /^(?:E|ERR|P)[ -]?[0-9]{1,4}$/.test(q)||mode==="parameters"&&/^[0-9]{1,4}$/.test(q)?q.replace(/[ -]/g,""):"";}
function createAnalytics(file=process.env.MTK_ANALYTICS_DB){
 let db=null, retry=0, lastDay="",minute=-1,events=0;
 function get(){
  if(!file||Date.now()<retry)return null;
  if(db)return db;
  try{
   const {DatabaseSync}=require("node:sqlite");
   db=new DatabaseSync(file);
   db.exec("PRAGMA busy_timeout=100; PRAGMA journal_mode=DELETE; CREATE TABLE IF NOT EXISTS counts(day TEXT NOT NULL, kind TEXT NOT NULL, label TEXT NOT NULL, n INTEGER NOT NULL, PRIMARY KEY(day,kind,label))");
   return db;
  }catch{if(db){try{db.close()}catch{}db=null;}retry=Date.now()+60000;return null;}
 }
 function record(kind,label=""){
  if(!kinds.has(kind)||typeof label!=="string"||label.length>320)return;
  // Global write budget, not a visitor identity or bot-detection mechanism.
  const tick=Math.floor(Date.now()/60000);if(tick!==minute){minute=tick;events=0;}if(++events>600)return;
  const c=get();if(!c)return;
  try{
   const d=day();
   if(lastDay!==d){c.prepare("DELETE FROM counts WHERE day < date(?, '-89 days')").run(d);lastDay=d;}
   const old=c.prepare("SELECT n FROM counts WHERE day=? AND kind=? AND label=?").get(d,kind,label);
   if(!old&&c.prepare("SELECT count(*) AS n FROM counts WHERE day=?").get(d).n>=3000)return;
   c.prepare("INSERT INTO counts VALUES(?,?,?,1) ON CONFLICT(day,kind,label) DO UPDATE SET n=n+1").run(d,kind,label);
  }catch{ /* Analytics must never interrupt the public service. */ }
 }
 function manual(doc){
  if(!doc||!ID.test(doc.id))return;
  record("manual",doc.id);record("brand",String(doc.brand||"").slice(0,100));
  if(doc.model)record("model",(doc.brand+" / "+doc.model).slice(0,320));
 }
 function search(mode,q,result){
  if(!["errors","parameters","reference"].includes(mode))return;
  record("technical",mode);
  const empty=!result.results?.length&&!result.reviewed_results?.length;
  if(empty)record("no_result",mode);
  const code=safeCode(q,mode);if(code){record("code",mode+" / "+code);if(empty)record("no_result_code",mode+" / "+code);}
 }
 return {record,manual,search,close(){if(db)db.close();db=null;}};
}
module.exports={createAnalytics,safeCode,day};
