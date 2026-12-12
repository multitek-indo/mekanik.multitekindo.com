"use strict";
const test=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const html=fs.readFileSync(path.join(__dirname,"../admin/index.html"),"utf8");
test("Admin dashboard script parses and all literal element references exist",()=>{
 const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
 new vm.Script(script);
 const ids=[...html.matchAll(/\bid="([^"]+)"/g)].map(m=>m[1]);
 assert.equal(new Set(ids).size,ids.length,"duplicate element IDs");
 for(const m of script.matchAll(/(?:\$|set)\("([a-z][a-z0-9-]*)"\s*[,)]/g)){
  assert.ok(ids.includes(m[1]),"missing "+m[1]);
 }
 assert.match(html,/id="access-keywords"[^>]*disabled/);
 assert.match(html,/id="access-save" disabled/);
 assert.match(html,/id="inc-publish" disabled/);
 assert.match(script,/loadSettings\(true\)/);
 assert.match(script,/use_saved_policy:true/);
 assert.match(script,/NONAKTIFKAN/);
});

test("Sidebar has separate screens and closes on navigation, restore requires typed confirmation",()=>{
 const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
 assert.match(html,/id="side-menu"[^>]*hidden/);
 assert.match(html,/id="menu-toggle"[^>]*aria-expanded="false"/);
 assert.match(html,/id="backups-page"/);
 assert.match(html,/id="restore"[^>]*disabled/);
 assert.match(script,/el\.hidden=id!==key/);
 assert.match(script,/hashchange",showScreen/);
 assert.match(script,/PULIHKAN/);
 assert.match(script,/confirm:"RESTORE",backup/);
});

test("Automatic mode hides manual queue and publication; failure review uses exact private route",()=>{
 const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
 assert.match(html,/id="index-failures"/);
 assert.match(script,/inc-form"\)\.hidden=enabled\|\|!allowed/);
 assert.match(script,/publish-panel"\)\.hidden=enabled\|\|job\.status/);
 assert.match(script,/api\/auto-index\/review/);
 assert.match(script,/data:image\/png;base64,/);
});

test("Automatic and manual modes render different actionable controls",()=>{
 const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
 const start=script.indexOf("function drawIncremental(s){"),end=script.indexOf("async function incCall",start);
 assert.ok(start>=0&&end>start);
 const nodes=new Map();
 const $=id=>{if(!nodes.has(id))nodes.set(id,{});return nodes.get(id);};
 const candidates=[{path:"brand/manual.pdf",sha256:"a".repeat(64)}];
 const context=vm.createContext({$,set:(id,value)=>{$(id).textContent=value;},
  fmt:String,pct:(a,b)=>b?100*a/b:0,friendlyState:String,
  countPicked:()=>0,incBusy:false,busy:false,savedPolicy:{can_publish:true},
  rulesDirty:false,rulesBusy:false,settingsLoading:false,
  incSignature:JSON.stringify(candidates.map(x=>[x.path,x.sha256]))});
 vm.runInContext(script.slice(start,end),context);
 const state={stage:{exists:true},report_ready:true,incremental_candidates:candidates,
  incremental_pending_count:1};
 for(const status of ["idle","ready","failed"]){
  context.drawIncremental({...state,incremental:{status},auto_index:{enabled:true,retrying:1,held:2,invalid:3}});
  for(const id of ["inc-form","publish-panel","inc-advanced"])assert.equal($(id).hidden,true,id);
  for(const id of ["inc-approve","inc-select","inc-publish","inc-discard"])assert.equal($(id).disabled,true,id);
  assert.match($("inc-mode").textContent,/Mode otomatis/);
 }
 context.drawIncremental({...state,incremental:{status:"idle"},auto_index:{enabled:false}});
 assert.equal($("inc-form").hidden,false);
 assert.equal($("inc-approve").disabled,false);
 context.drawIncremental({...state,incremental:{status:"ready"},auto_index:{enabled:false}});
 assert.equal($("publish-panel").hidden,false);
 assert.equal($("inc-publish").disabled,false);
 assert.match($("inc-mode").textContent,/Mode manual/);
});

test("Failed-file review offers explicit original download without raw GET route",()=>{
 const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
 assert.match(script,/Unduh file asli/);
 assert.match(script,/action:"original",id:row\.id,confirmed:true/);
 assert.match(script,/application\/octet-stream/);
 assert.match(script,/scrollIntoView/);
 assert.match(script,/auto-report-error"\)\.hidden=!auto\.error/);
});

test("Document Recovery Center uses record IDs and private exact API",()=>{
 const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
 assert.match(html,/id="document-pipeline"/);
 assert.match(script,/api\/document-pipeline/);
 assert.match(script,/action,id:row\.id,confirmed:true/);
 assert.match(script,/Restore asli/);
 assert.match(script,/export_"\+kind/);
});

test("Bulk Download Center uses existing private API and explicit confirmation",()=>{
 const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
 assert.match(html,/id="bulk-download"/);
 assert.match(html,/id="bulk-confirm" type="checkbox" required/);
 assert.match(script,/action:"bulk_create"/);
 assert.match(script,/action:"bulk_list"/);
 assert.match(script,/job\.blocked/);
});

test("V6 bulk analysis and report export use the existing authenticated API",()=>{
 const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
 assert.match(script,/action:"bulk_report",id,offset:0/);
 assert.match(script,/job\.analysis/);
 assert.match(script,/data\.throttle/);
 assert.match(script,/offset\+=50/);
});

test("Recovery Center V6.2 selects only eligible visible rows and submits confirmed IDs",()=>{
 const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
 for(const id of ["pipeline-brand","pipeline-view","pipeline-q","pipeline-select-all","pipeline-audit","pipeline-approve"])assert.ok(html.includes('id="'+id+'"'));
 assert.match(script,/action:"recovery_list"/);
 assert.match(script,/action:"recovery_batch",operation,ids:selected\.map\(r=>r\.id\),confirmed:true/);
 assert.match(script,/row\.group==="audit"\|\|row\.group==="approve"/);
 assert.match(script,/if\(!confirm\(msg\)\)return/);
 assert.match(script,/pipelineSelection\.clear\(\)/);
});
