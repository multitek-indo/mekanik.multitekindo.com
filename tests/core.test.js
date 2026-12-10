const test=require("node:test"),assert=require("node:assert/strict"),m=require("../js/core.js");
test("Ohm: R, V, I and power",()=>{assert.deepEqual(m.ohm({v:"24",i:"0.5",r:""}),{v:24,i:.5,r:48,p:12});assert.equal(m.ohm({v:"",i:2,r:3}).v,6);assert.equal(m.ohm({v:12,i:"",r:6}).i,2);});
test("Ohm invalid and singular",()=>{for(const d of [{v:1,i:0,r:""},{v:1,i:"",r:0},{v:1,i:2,r:3},{v:-1,i:2,r:""}])assert.throws(()=>m.ohm(d));});
test("SMD marking",()=>{assert.equal(m.smd("103"),10000);assert.equal(m.smd("1002"),10000);assert.equal(m.smd("4R7"),4.7);assert.equal(m.smd("R22"),.22);assert.throws(()=>m.smd("01A"));});
test("Capacitor",()=>{assert.deepEqual(m.cap(100,"nf"),{pf:100000,nf:100,uf:.1});assert.throws(()=>m.cap(-1,"nf"));});
test("Catalog filters",()=>{const x=[{brand:"JUKI",kind:"manual",title:"Manual"},{brand:"JACK",model:"A4B",kind:"error",code:"E07"}];assert.equal(m.filter(x,"jack e07","","error").length,1);assert.equal(m.filter(x,"","JUKI","error").length,0);});
test("URL protocol",()=>{assert.equal(m.publicUrl("javascript:alert(1)"),null);assert.equal(m.publicUrl("https://user:pass@example.org"),null);assert.equal(m.publicUrl("https://example.org"),"https://example.org/");});
test("Repair message",()=>assert.match(m.repairMessage({machine:"A4B",symptom:"Test",city:""}),/Mesin: A4B/));

test("Catalog classification and model search",()=>{const x={brand:"JUKI",title:"DDL-9000C engineering manual",model:"",pages:100};assert.equal(m.documentType(x),"Engineering Manual");assert.deepEqual(m.modelLabel(x),{name:"DDL-9000C",source:"judul"});assert.equal(m.modelLabel({title:"unidentified",model:""}).source,"unknown");const rows=[{...x,displayModel:"DDL-9000C",docType:"Engineering Manual"}];assert.equal(m.catalogRows(rows,{q:"ddl9000c",brand:"JUKI"}).length,1);assert.equal(m.catalogRows(rows,{type:"Parts Book"}).length,0);});

test("Manual link ordinary click opens reader while modified clicks retain canonical navigation",()=>{const base={button:0,ctrlKey:false,metaKey:false,shiftKey:false,altKey:false,defaultPrevented:false};assert.equal(m.plainClick(base),true);for(const key of ["ctrlKey","metaKey","shiftKey","altKey","defaultPrevented"])assert.equal(m.plainClick({...base,[key]:true}),false);assert.equal(m.plainClick({...base,button:1}),false);});
