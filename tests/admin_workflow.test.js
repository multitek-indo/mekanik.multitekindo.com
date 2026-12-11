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
