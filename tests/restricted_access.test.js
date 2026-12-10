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
