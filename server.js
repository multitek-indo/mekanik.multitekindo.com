"use strict";
const http=require("node:http"),fs=require("node:fs"),path=require("node:path"),{execFile}=require("node:child_process");
const files=new Set(["index.html","css/style.css","data/catalog.js","js/core.js","js/main.js","assets/emblem.webp","library/catalog.json"]);
const mime={".html":"text/html; charset=utf-8",".css":"text/css; charset=utf-8",".js":"text/javascript; charset=utf-8",".json":"application/json; charset=utf-8",".pdf":"application/pdf",".webp":"image/webp"};
function json(res,status,value){res.writeHead(status,{"Content-Type":"application/json; charset=utf-8","Cache-Control":"no-store","X-Content-Type-Options":"nosniff"});res.end(JSON.stringify(value));}
let active=0;
function query(args,cb){if(active>=4)return cb(new Error("busy"));active++;execFile(process.env.MTK_PYTHON||"python3",[path.join(__dirname,"scripts/manual_index.py"),...args],{timeout:10000,maxBuffer:8*1024*1024,windowsHide:true},(err,out)=>{active--;if(err)return cb(err);try{cb(null,JSON.parse(out));}catch(e){cb(e);}});}
function streamPdf(req,res,record){let fd;try{
 fd=fs.openSync(record.path,fs.constants.O_RDONLY|(fs.constants.O_NOFOLLOW||0));
 const s=fs.fstatSync(fd,{bigint:true});
 if(!s.isFile()||String(s.ino)!==record.ino||String(s.dev)!==record.dev||String(s.mtimeNs)!==record.mtime||s.size!==BigInt(record.bytes))throw Error("changed");
 let start=0,end=record.bytes-1,status=200;
 const headers={"Content-Type":"application/pdf","Content-Disposition":"inline","Accept-Ranges":"bytes","X-Content-Type-Options":"nosniff","Cache-Control":"no-store","Referrer-Policy":"no-referrer"};
 if(req.headers.range){const m=/^bytes=(\d*)-(\d*)$/.exec(req.headers.range);
 if(!m||(!m[1]&&!m[2])){fs.closeSync(fd);res.writeHead(416,{"Content-Range":"bytes */"+record.bytes});return res.end();}
 if(!m[1]){start=Math.max(0,record.bytes-Number(m[2]));}else{start=Number(m[1]);if(m[2])end=Math.min(end,Number(m[2]));}
 if(!Number.isSafeInteger(start)||!Number.isSafeInteger(end)||start<0||start>end){fs.closeSync(fd);res.writeHead(416,{"Content-Range":"bytes */"+record.bytes});return res.end();}
 status=206;headers["Content-Range"]="bytes "+start+"-"+end+"/"+record.bytes;}
 headers["Content-Length"]=end-start+1;res.writeHead(status,headers);
 if(req.method==="HEAD"){fs.closeSync(fd);return res.end();}
 const stream=fs.createReadStream(record.path,{fd,start,end,autoClose:true});fd=undefined;stream.on("error",()=>res.destroy());res.on("close",()=>stream.destroy());stream.pipe(res);
 }catch{if(fd!==undefined)fs.closeSync(fd);if(!res.headersSent)res.writeHead(404);res.end();}}
function createServer(){return http.createServer((req,res)=>{
 let url,file;try{url=new URL(req.url,"http://localhost");file=decodeURIComponent(url.pathname).replace(/^\//,"")||"index.html";}catch{res.writeHead(400);return res.end("Bad request");}
 if(!["GET","HEAD"].includes(req.method)){res.writeHead(405);return res.end();}
 if(file==="api/catalog"){return query(["catalog"],(err,data)=>err?json(res,503,{error:"Index unavailable"}):json(res,200,data));}
 if(file==="api/search"){const q=url.searchParams.get("q")||"",brand=url.searchParams.get("brand")||"",model=url.searchParams.get("model")||"";
 if(!q.trim()||!brand.trim()||q.length>100||brand.length>100||model.length>160||!/[\p{L}\p{N}]/u.test(q))return json(res,400,{error:"Enter brand and code/keyword"});
 return query(["search","--q="+q,"--brand="+brand,"--model="+model],(err,data)=>err?json(res,503,{error:"Search unavailable"}):json(res,200,data));}
 if(/^api\/pdf\/[a-f0-9]{64}$/.test(file))return query(["resolve","--id="+file.split("/").pop()],(err,data)=>err?json(res,404,{error:"PDF unavailable or changed"}):streamPdf(req,res,data));
 if(!files.has(file)&&!/^library\/pdfs\/[a-f0-9]{64}\.pdf$/.test(file)){res.writeHead(404);return res.end("Not found");}
 const full=path.join(__dirname,file);try{const real=fs.realpathSync(full),stat=fs.statSync(real);if(real!==full||!stat.isFile())throw Error("invalid file");res.writeHead(200,{"Content-Type":mime[path.extname(file)],"Content-Length":stat.size,"X-Content-Type-Options":"nosniff","Cache-Control":"no-store","Referrer-Policy":"no-referrer"});if(req.method==="HEAD")return res.end();const stream=fs.createReadStream(real);stream.on("error",()=>res.destroy());res.on("close",()=>stream.destroy());stream.pipe(res);}catch{res.writeHead(404);res.end("Not found");}
 });}
if(require.main===module){const port=Number(process.env.PORT||8080);createServer().listen(port,"127.0.0.1",()=>console.log("Mechanic Hub: http://localhost:"+port));}module.exports={createServer};
