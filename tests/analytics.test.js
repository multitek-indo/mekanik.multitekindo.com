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

test("SEO manual landing retains reading link and Multitek consultation",()=>{const id="a".repeat(64),html=seo.detail({id,title:"Test",brand:"JACK",model:"A4B",pages:3});assert.ok(html.includes("/api/cover/"+id));assert.ok(html.includes("/?manual="+id+"#library"));assert.ok(html.includes("https://wa.me/62818292047?"));assert.ok(html.includes("https://multitekindo.com/"));assert.ok(html.includes("https://www.youtube.com/@MultitekIndonesia"));assert.ok(html.includes("/js/outbound.js"));});

test("Brand and model directories use stable scoped keys, escaped labels and canonical source links",()=>{const a={id:"a".repeat(64),brand:"JACK",model:"1790G",title:"Manual <script>",pages:3},b={...a,id:"b".repeat(64),brand:"BROTHER"};const g=seo.groups([a,b]);assert.equal(g.brands.size,2);assert.equal(g.models.size,2);const key=[...g.models.keys()][0],html=seo.directory([a,b],"model/"+key);assert.ok(html.includes("/manual/"+a.id));assert.ok(!html.includes("/manual/"+b.id));assert.ok(html.includes("&lt;script&gt;"));assert.ok(seo.sitemap([a,b]).includes("/model/"+key));assert.equal(seo.directory([a,b],"brand/"+"0".repeat(64)),null);});

test("Outbound channel recognition is restricted to official links",()=>{const {classify}=require("../js/outbound");assert.equal(classify("https://wa.me/62818292047?text=hello","landing"),"whatsapp/landing");assert.equal(classify("https://multitekindo.com/"),"company");assert.equal(classify("https://www.youtube.com/@MultitekIndonesia"),"youtube");assert.equal(classify("https://multitekindo.com.example.org/"),null);assert.equal(classify("https://www.youtube.com/@other"),null);});

test("SEO landing has one direct contact group and original source title",()=>{
 const id="a".repeat(64),d={id,title:"杰克1790G 使用说明-中英文 (2020-01)",brand:"JACK",model:"1790G",pages:3};
 const html=seo.detail(d);assert.equal((html.match(/https:\/\/wa\.me\/62818292047/g)||[]).length,1);assert.equal((html.match(/https:\/\/www\.youtube\.com\/@MultitekIndonesia/g)||[]).length,1);assert.ok(html.includes(d.title));assert.ok(html.includes("Panduan penggunaan"));
 const directory=seo.directory([d],"directory");assert.equal((directory.match(/https:\/\/wa\.me\/62818292047/g)||[]).length,1);
});
