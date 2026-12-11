const test=require("node:test"),assert=require("node:assert/strict"),crypto=require("node:crypto");
const {verifyToken}=require("../js/admin_gateway"),{createServer}=require("../server");
test("Cloudflare Access JWT requires valid RSA signature, issuer, audience and expiry",()=>{
 const {publicKey,privateKey}=crypto.generateKeyPairSync("rsa",{modulusLength:2048});
 const keys=[{...publicKey.export({format:"jwk"}),kid:"key1",alg:"RS256"}];
 const cfg={issuer:"https://example.cloudflareaccess.com",aud:"a".repeat(64)},now=1000;
 const claims={iss:cfg.issuer,aud:[cfg.aud],exp:2000,nbf:900,sub:"test",email:"admin@example.com"};
 const encode=x=>Buffer.from(JSON.stringify(x)).toString("base64url");
 function sign(p,h={alg:"RS256",kid:"key1"}){
  const input=encode(h)+"."+encode(p);return input+"."+crypto.sign("RSA-SHA256",Buffer.from(input),privateKey).toString("base64url");
 }
 const valid=sign(claims);assert.equal(verifyToken(valid,cfg,keys,now).email,claims.email);
 for(const p of [{...claims,exp:now},{...claims,nbf:now+1},{...claims,aud:["wrong"]},{...claims,iss:"https://wrong.cloudflareaccess.com"},{...claims,email:""}])assert.throws(()=>verifyToken(sign(p),cfg,keys,now));
 assert.throws(()=>verifyToken(sign(claims,{alg:"none",kid:"key1"}),cfg,keys,now));
 assert.throws(()=>verifyToken(valid.slice(0,valid.lastIndexOf(".")+1)+Buffer.from("fake").toString("base64url"),cfg,keys,now));
});
test("Admin gateway disabled by default and denies forged identity header",async()=>{
 const old=Object.fromEntries(["MTK_ADMIN_WEB","MTK_CF_TEAM_DOMAIN","MTK_CF_ADMIN_AUD"].map(k=>[k,process.env[k]]));
 const server=createServer();await new Promise(r=>server.listen(0,"127.0.0.1",r));
 const base="http://127.0.0.1:"+server.address().port;
 try{
  delete process.env.MTK_ADMIN_WEB;
  for(const p of ["/admin","/admin/","/admin/api/status","/admin/index.html","/js/admin_gateway.js"])assert.equal((await fetch(base+p)).status,404);
  process.env.MTK_ADMIN_WEB="1";process.env.MTK_CF_TEAM_DOMAIN="https://example.cloudflareaccess.com";process.env.MTK_CF_ADMIN_AUD="a".repeat(64);
  const result=await fetch(base+"/admin/api/status",{headers:{"host":"mekanik.multitekindo.com","cf-access-authenticated-user-email":"admin@example.com"}});
  assert.equal(result.status,403);
  for(const p of ["list","save","delete"])assert.equal((await fetch(base+"/admin/api/leads/"+p,{method:"POST",headers:{"host":"mekanik.multitekindo.com","content-type":"application/json"},body:"{}"})).status,404);
  assert.equal((await fetch(base+"/admin/api/auto-index/review",{method:"POST",headers:{"host":"mekanik.multitekindo.com","content-type":"application/json"},body:'{"action":"list"}'})).status,403);
  assert.equal((await fetch(base+"/admin/api/auto-index/review",{method:"POST",headers:{"host":"mekanik.multitekindo.com","content-type":"application/json"},body:'{"action":"original","id":"'+ "a".repeat(64)+'","confirmed":true}'})).status,403);
  assert.equal((await fetch(base+"/admin/api/auto-index/review",{headers:{"host":"mekanik.multitekindo.com"}})).status,405);
  assert.equal((await fetch(base+"/admin/api/auto-index/review?path=x",{method:"POST",headers:{"host":"mekanik.multitekindo.com","content-type":"application/json"},body:"{}"})).status,404);
  assert.equal((await fetch(base+"/admin/api/document-pipeline?path=x",{method:"POST",headers:{"host":"mekanik.multitekindo.com","content-type":"application/json"},body:"{}"})).status,404);
  assert.equal((await fetch(base+"/admin/api/document-pipeline",{method:"POST",headers:{"host":"mekanik.multitekindo.com","content-type":"application/json"},body:'{"action":"list"}'})).status,403);
  assert.equal((await fetch(base+"/admin/api/document-pipeline",{headers:{"host":"mekanik.multitekindo.com"}})).status,405);
  for(const p of ["approve","publish","discard"])assert.equal((await fetch(base+"/admin/api/incremental/"+p,{method:"POST",headers:{"host":"mekanik.multitekindo.com","content-type":"application/json"},body:"{}"})).status,403);
  for(const p of ["search","save","revoke"])assert.equal((await fetch(base+"/admin/api/review/"+p,{method:"POST",headers:{"host":"mekanik.multitekindo.com","content-type":"application/json"},body:"{}"})).status,403);
  assert.equal((await fetch(base+"/admin/api/password",{method:"POST",headers:{"host":"mekanik.multitekindo.com","content-type":"application/json"},body:"{}"})).status,403);
  for(const p of ["/admin?utm_source=chatgpt.com","/admin/?utm_source=chatgpt.com","/admin?next=https://example.org"])assert.equal((await fetch(base+p,{headers:{"host":"mekanik.multitekindo.com"},redirect:"manual"})).status,403,p);
  for(const p of ["/admin/api/status?utm_source=chatgpt.com","/admin/api/publish?x=1","/admin/%2f"])assert.equal((await fetch(base+p,{headers:{"host":"mekanik.multitekindo.com"},redirect:"manual"})).status,404,p);
  assert.equal((await fetch(base+"/admin/api/unknown")).status,404);
  assert.equal((await fetch(base+"/")).status,200);
 }finally{
  for(const [k,v] of Object.entries(old))if(v===undefined)delete process.env[k];else process.env[k]=v;
  await new Promise(r=>server.close(r));
 }
});
