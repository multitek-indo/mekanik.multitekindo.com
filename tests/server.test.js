const test=require("node:test"),assert=require("node:assert/strict"),{createServer}=require("../server");
test("Only public preview assets are served",async()=>{const server=createServer();await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));try{const base="http://127.0.0.1:"+server.address().port;for(const p of ["/","/css/style.css","/js/core.js","/js/main.js","/js/outbound.js","/data/catalog.js","/robots.txt","/sitemap.xml","/manifest.webmanifest"])assert.equal((await fetch(base+p)).status,200,p);for(const p of ["/.git/config","/README.md","/server.js","/admin/index.html","/scripts/admin_server.py","/api/status","/package.json","/api/pdf/"+"a".repeat(64),"/library/catalog.json","/library/pdfs/"+"a".repeat(64)+".pdf","/api/page/"+"a".repeat(64)+"/0","/scripts/render_page.py","/js/catalog_cache.js"])assert.equal((await fetch(base+p)).status,404,p);assert.equal((await fetch(base+"/",{method:"POST"})).status,405);assert.equal((await fetch(base+"/api/event/whatsapp",{method:"POST"})).status,403);assert.equal((await fetch(base+"/api/event/whatsapp",{method:"POST",headers:{origin:"https://mekanik.multitekindo.com"}})).status,204);assert.equal((await fetch(base+"/manual/invalid")).status,404);assert.equal((await fetch(base+"/api/event/whatsapp/reader",{method:"POST",headers:{origin:"https://mekanik.multitekindo.com"}})).status,204);assert.equal((await fetch(base+"/api/event/whatsapp/arbitrary",{method:"POST",headers:{origin:"https://mekanik.multitekindo.com"}})).status,405);assert.equal((await fetch(base+"/api/assistant",{method:"POST",headers:{"content-type":"application/json"},body:"{}"})).status,403);assert.equal((await fetch(base+"/api/assistant",{method:"POST",headers:{"content-type":"application/json",origin:"https://mekanik.multitekindo.com"},body:"{}"})).status,400);assert.equal((await fetch(base+"/api/document/"+"a".repeat(64)+"/search?q=")).status,400);assert.equal((await fetch(base+"/api/document/invalid/search?q=encoder")).status,404);assert.equal((await fetch(base+"/api/technical?mode=invalid&q=E013&brand=JACK")).status,400);assert.equal((await fetch(base+"/api/technical?mode=errors&q=&brand=JACK")).status,400);}finally{await new Promise(resolve=>server.close(resolve));}});

test("Portal footer has no duplicated external channels",async()=>{
 const html=require("node:fs").readFileSync(require("node:path").join(__dirname,"../index.html"),"utf8");
 const footer=html.match(/<footer\b[^>]*>[\s\S]*?<\/footer>/)[0];assert.doesNotMatch(footer,/wa\.me|youtube\.com|channel-wa|channel-site|channel-yt/);
 assert.match(html,/id="top-promo"/);assert.match(html,/id="business-promo"/);
});

test("Full-resolution manual pages require a session and a document grant",async()=>{
 const server=createServer();await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
 try{
  const base="http://127.0.0.1:"+server.address().port,id="a".repeat(64);
  assert.equal((await fetch(base+"/api/page/"+id+"/1")).status,401);
  assert.equal((await fetch(base+"/api/catalog")).status,401);
  const s=await fetch(base+"/api/session");assert.equal(s.status,204);const cookie=s.headers.get("set-cookie").split(";")[0];
  assert.equal((await fetch(base+"/api/page/"+id+"/1",{headers:{cookie}})).status,403);
  assert.equal((await fetch(base+"/api/view/"+id,{headers:{cookie}})).status,404);
  assert.equal((await fetch(base+"/api/page/"+id+"/1",{headers:{cookie,"sec-fetch-site":"cross-site"}})).status,403);
  assert.equal((await fetch(base+"/api/document/"+"b".repeat(64)+"/search?q=encoder",{headers:{cookie}})).status,403);
 }finally{await new Promise(resolve=>server.close(resolve));}
});
