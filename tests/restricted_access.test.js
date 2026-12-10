const test=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs"),os=require("node:os"),path=require("node:path"),crypto=require("node:crypto");
const {DatabaseSync}=require("node:sqlite"),{createAccess}=require("../js/restricted_access");
test("Restricted access checks content revision, filters evidence and revokes member sessions",async()=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),"mtk-access-")),index=path.join(dir,"manuals.sqlite"),id="a".repeat(64),other="b".repeat(64);
 const put=(file,data)=>{const tmp=path.join(dir,"tmp");fs.writeFileSync(tmp,JSON.stringify(data));fs.renameSync(tmp,path.join(dir,file));};
 try{
  const db=new DatabaseSync(index);db.exec("CREATE TABLE docs(id,sha,brand,model,title,pages,missing,config)");for(const x of [id,other])db.prepare("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?)").run(x,x,"JACK","A4","Manual",3,0,"ocr-v1");db.close();
  const access=createAccess(index),guest={headers:{}};
  assert.equal(access.canRead(guest,id),false);
  put("document-access.json",{schema:1,checked:{[id+":"+id]:["JACK","A4","Manual",3,0,"ocr-v1"],[other+":"+other]:["JACK","A4","Manual",3,0,"ocr-v1"]},matches:[id],manual:[],covers:[],verified_incomplete:[]});
  assert.equal(access.canRead(guest,other),true);assert.equal(access.canRead(guest,id),false);assert.equal(access.canCover(id),false);
  const result=access.filter(guest,{results:[{id,excerpt:"secret"},{id:other,excerpt:"public"}],reviewed_results:[{id,fields:{secret:"value"}}],structured_rows:4});
  assert.equal(result.results.length,1);assert.equal(result.reviewed_results.length,0);assert.equal(result.structured_rows,0);
  const salt=crypto.randomBytes(16),hash=crypto.scryptSync("long-password-123",salt,32).toString("hex");
  const users={tech01:{active:true,version:"1",salt:salt.toString("hex"),hash}};put("member-accounts.json",{schema:1,users});
  let cookie="";const res={setHeader(k,v){cookie=v.split(";")[0];}};
  assert.equal(await access.login(guest,res,{username:"tech01",password:"wrong"}),false);
  assert.equal(await access.login(guest,res,{username:"tech01",password:"long-password-123"}),true);
  const member={headers:{cookie}};assert.equal(access.canRead(member,id),true);
  users.tech01.active=false;put("member-accounts.json",{schema:1,users});assert.equal(access.canRead(member,id),false);
 }finally{fs.rmSync(dir,{recursive:true,force:true});}
});

test("HTTP restrictions enforce login, safe cover, direct page and search denial, and account revocation",async()=>{
 const {createServer}=require("../server"),dir=fs.mkdtempSync(path.join(os.tmpdir(),"mtk-http-access-")),index=path.join(dir,"manuals.sqlite"),id="c".repeat(64);
 const save=(name,obj)=>{const tmp=path.join(dir,"tmp");fs.writeFileSync(tmp,JSON.stringify(obj));fs.renameSync(tmp,path.join(dir,name));};
 const db=new DatabaseSync(index);db.exec("CREATE TABLE docs(id,sha,brand,model,title,pages,missing,config)");db.prepare("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?)").run(id,id,"JACK","A4","PCB repair",3,0,"ocr-v1");db.close();
 save("document-access.json",{schema:1,checked:{[id+":"+id]:["JACK","A4","PCB repair",3,0,"ocr-v1"]},matches:[id],manual:[],covers:[],verified_incomplete:[]});
 const salt=crypto.randomBytes(16),users={tech01:{active:true,version:"1",salt:salt.toString("hex"),hash:crypto.scryptSync("long-password-123",salt,32).toString("hex")}};
 save("member-accounts.json",{schema:1,users});
 const server=createServer({access:createAccess(index)});await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
 const base="http://127.0.0.1:"+server.address().port;
 try{
  const session=await fetch(base+"/api/session"),read=session.headers.get("set-cookie").split(";")[0];
  const call=(p,cookie=read)=>fetch(base+p,{headers:{cookie}});
  const cover=await call("/api/cover/"+id);assert.equal(cover.status,200);assert.match(cover.headers.get("content-type"),/svg/);assert.match(await cover.text(),/DOKUMEN TERBATAS/);
  const grant=await call("/api/view/"+id);assert.equal(grant.status,403);assert.equal((await grant.json()).error,"member_required");
  assert.equal((await call("/api/page/"+id+"/1")).status,403);
  assert.equal((await call("/api/document/"+id+"/search?q=resistor")).status,403);
  assert.equal((await call("/api/document/"+id+"/highlight?page=1&q=resistor")).status,403);
  const body=JSON.stringify({username:"tech01",password:"long-password-123"}),headers={cookie:read,"content-type":"application/json"};
  assert.equal((await fetch(base+"/api/member/login",{method:"POST",headers,body})).status,403);
  const login=await fetch(base+"/api/member/login",{method:"POST",headers:{...headers,origin:"https://mekanik.multitekindo.com"},body});assert.equal(login.status,200);
  const member=read+"; "+login.headers.get("set-cookie").split(";")[0];
  assert.equal((await call("/api/view/"+id,member)).status,204);
  assert.equal((await (await call("/api/member/status",member)).json()).username,"tech01");
  users.tech01.active=false;save("member-accounts.json",{schema:1,users});
  assert.equal((await call("/api/page/"+id+"/1",member)).status,403);
  assert.equal((await call("/api/document/"+id+"/search?q=resistor",member)).status,403);
  assert.equal((await call("/api/document/"+id+"/highlight?page=1&q=resistor",member)).status,403);
  assert.equal((await (await call("/api/member/status",member)).json()).username,null);
 }finally{await new Promise(resolve=>server.close(resolve));fs.rmSync(dir,{recursive:true,force:true});}
});


test("Multiple classified OCR revisions retain access for production and staging without weakening keyword locks",()=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),"mtk-acl-revisions-")),index=path.join(dir,"manuals.sqlite"),id="a".repeat(64),secret="b".repeat(64);
 try{
  const db=new DatabaseSync(index);db.exec("CREATE TABLE docs(id,sha,brand,model,title,pages,missing,config)");
  for(const x of [id,secret])db.prepare("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?)").run(x,x,"JACK","A4","Manual",3,0,"pilot");
  db.close();
  const identities=[["JACK","A4","Manual",3,0,"pilot"],["JACK","A4","Manual",3,0,"full"]];
  fs.writeFileSync(path.join(dir,"document-access.json"),JSON.stringify({schema:1,checked:{[id+":"+id]:identities,[secret+":"+secret]:identities},matches:[secret],manual:[],covers:[],verified_incomplete:[]}));
  const a=createAccess(index),guest={headers:{}};
  assert.equal(a.canRead(guest,id),true);assert.equal(a.canRead(guest,secret),false);
  assert.deepEqual(JSON.parse(a.catalog({documents:[{id},{id:secret}]})).documents.map(d=>d.restricted),[false,true]);
  const replacement=path.join(dir,"next");const next=new DatabaseSync(replacement);
  next.exec("CREATE TABLE docs(id,sha,brand,model,title,pages,missing,config)");
  for(const x of [id,secret])next.prepare("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?)").run(x,x,"JACK","A4","Manual",3,0,"full");
  next.close();fs.renameSync(replacement,index);
  assert.equal(a.canRead(guest,id),true);assert.equal(a.canRead(guest,secret),false);
 }finally{fs.rmSync(dir,{recursive:true,force:true});}
});


test("Optional incomplete OCR mode changes only classified nonmatching documents",()=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),"mtk-ocr-policy-")),index=path.join(dir,"manuals.sqlite"),ids=["a","b","c","d"].map(x=>x.repeat(64)),file=path.join(dir,"document-access.json");
 try{
  const db=new DatabaseSync(index);db.exec("CREATE TABLE docs(id,sha,brand,model,title,pages,missing,config)");
  for(const id of ids)db.prepare("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?)").run(id,id,"JACK","A4","Manual",10,1,"ocr");db.close();
  const p={schema:1,checked:Object.fromEntries(ids.slice(0,3).map(id=>[id+":"+id,[["JACK","A4","Manual",10,1,"ocr"]]])),matches:[ids[1]],manual:[ids[2]],covers:[],verified_incomplete:[]};
  const a=createAccess(index),guest={headers:{}},catalog={documents:ids.map(id=>({id}))};
  const write=()=>{fs.writeFileSync(file+".tmp",JSON.stringify(p));fs.renameSync(file+".tmp",file);};
  write();assert.deepEqual(ids.map(id=>a.canRead(guest,id)),[false,false,false,false]);
  p.lock_incomplete=false;write();assert.deepEqual(ids.map(id=>a.canRead(guest,id)),[true,false,false,false]);
  assert.deepEqual(JSON.parse(a.catalog(catalog)).documents.map(d=>d.restricted),[false,true,true,true]);
  assert.equal(a.canCover(ids[0]),true);assert.equal(a.canCover(ids[1]),false);
  assert.deepEqual(a.filter(guest,{results:ids.map(id=>({id}))}).results.map(d=>d.id),[ids[0]]);
  p.lock_incomplete="false";write();assert.equal(a.canRead(guest,ids[0]),false);
  p.lock_incomplete=true;write();assert.equal(a.canRead(guest,ids[0]),false);
 }finally{fs.rmSync(dir,{recursive:true,force:true});}
});


test("Explicitly disabled sensitivity policy opens all indexed docs but not unknown IDs",()=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),"mtk-disable-policy-")),index=path.join(dir,"manuals.sqlite"),ids=["a","b","c"].map(x=>x.repeat(64)),file=path.join(dir,"document-access.json");
 try{
  const db=new DatabaseSync(index);db.exec("CREATE TABLE docs(id,sha,brand,model,title,pages,missing,config)");
  for(const id of ids)db.prepare("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?)").run(id,id,"JACK","A4","Manual",10,1,"ocr");db.close();
  const p={schema:1,keywords:[],checked:{},matches:[],manual:[ids[1]],covers:[],verified_incomplete:[]};
  const a=createAccess(index),guest={headers:{}},catalog={documents:ids.map(id=>({id}))};
  const write=()=>{fs.writeFileSync(file+".tmp",JSON.stringify(p));fs.renameSync(file+".tmp",file);};
  write();assert.deepEqual(ids.map(id=>a.canRead(guest,id)),[false,false,false]);
  p.enabled=false;write();assert.deepEqual(ids.map(id=>a.canRead(guest,id)),[true,true,true]);
  assert.deepEqual(JSON.parse(a.catalog(catalog)).documents.map(d=>d.restricted),[false,false,false]);
  assert.equal(a.canCover(ids[1]),true);assert.equal(a.canRead(guest,"d".repeat(64)),false);
  assert.equal(a.filter(guest,{results:ids.map(id=>({id}))}).results.length,3);
  p.keywords=["igbt"];write();assert.equal(a.canRead(guest,ids[0]),false);
  p.enabled=true;p.matches=[ids[0]];write();assert.equal(a.canRead(guest,ids[1]),false);
 }finally{fs.rmSync(dir,{recursive:true,force:true});}
});
