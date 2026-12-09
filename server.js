"use strict";
const http=require("node:http"),fs=require("node:fs"),path=require("node:path");
const files=new Set(["index.html","css/style.css","data/catalog.js","js/core.js","js/main.js"]);
const mime={".html":"text/html; charset=utf-8",".css":"text/css; charset=utf-8",".js":"text/javascript; charset=utf-8"};
function createServer(){return http.createServer((req,res)=>{let file;try{file=decodeURIComponent(new URL(req.url,"http://localhost").pathname).replace(/^\//,"")||"index.html";}catch{res.writeHead(400);return res.end("Bad request");}if(!["GET","HEAD"].includes(req.method)){res.writeHead(405);return res.end();}if(!files.has(file)){res.writeHead(404);return res.end("Not found");}fs.readFile(path.join(__dirname,file),(err,data)=>{if(err){res.writeHead(500);return res.end("Read error");}res.writeHead(200,{"Content-Type":mime[path.extname(file)],"X-Content-Type-Options":"nosniff","Cache-Control":"no-store","Referrer-Policy":"no-referrer"});res.end(req.method==="HEAD"?undefined:data);});});}
if(require.main===module){const port=Number(process.env.PORT||8080);createServer().listen(port,"127.0.0.1",()=>console.log("Mechanic Hub: http://localhost:"+port));}
module.exports={createServer};
