const test=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs"),os=require("node:os"),path=require("node:path");
const {createAnalytics,safeCode}=require("../js/analytics"),seo=require("../js/seo");
test("Analytics aggregates actions without free text or personal identifiers",()=>{
 const folder=fs.mkdtempSync(path.join(os.tmpdir(),"mtk-analytics-")),file=path.join(folder,"events.sqlite"),a=createAnalytics(file);
 try{
  a.record("page","portal");a.record("page","portal");a.manual({id:"a".repeat(64),brand:"JACK",model:"1790G"});
  a.search("errors","private free text",{results:[]});a.search("errors","E-013",{results:[]});
  const {DatabaseSync}=require("node:sqlite"),db=new DatabaseSync(file,{readOnly:true});
  try{assert.equal(db.prepare("SELECT n FROM counts WHERE kind='page'").get().n,2);assert.equal(db.prepare("SELECT label FROM counts WHERE kind='no_result_code'").get().label,"errors / E013");assert.equal(db.prepare("SELECT count(*) AS n FROM counts WHERE label LIKE '%private%'").get().n,0);}finally{db.close();}
  assert.equal(safeCode("my phone 12345","errors"),"");
 }finally{a.close();fs.rmSync(folder,{recursive:true,force:true});}
});
test("SEO emits canonical document links and escapes source metadata",()=>{
 const id="a".repeat(64),doc={id,title:'<script>alert(1)</script>',brand:"JACK",model:"A&B",pages:5};
 const html=seo.detail(doc);assert.ok(html.includes("/manual/"+id));assert.ok(html.includes("/?manual="+id));assert.ok(html.includes("&lt;script&gt;"));assert.ok(!html.includes("<script>"));assert.ok(seo.sitemap([doc,{id:"invalid"}]).includes("/manual/"+id));assert.ok(!seo.sitemap([{id:"invalid"}]).includes("invalid"));
});

test("Consultation message includes optional company and selected service",()=>{
 const m=require("../js/core");const msg=m.repairMessage({kind:"manual",machine:"JACK 1790G",symptom:"Instruction manual",city:"",company:"Workshop A"});
 assert.match(msg,/request manual book/);assert.match(msg,/Perusahaan \/ workshop: Workshop A/);assert.match(msg,/Sumber: Mechanic Hub/);
});

test("SEO manual landing retains reading link and Multitek consultation",()=>{const id="a".repeat(64),html=seo.detail({id,title:"Test",brand:"JACK",model:"A4B",pages:3});assert.ok(html.includes("/api/cover/"+id));assert.ok(html.includes("/?manual="+id+"#library"));assert.ok(html.includes("/#repair"));assert.ok(html.includes("https://www.multitekindo.com/"));});
