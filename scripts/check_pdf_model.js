"use strict";
// Synthetic canary only. Do not use a production document for a model readiness check.
const {translate}=require("../js/page_translation");
const assert=require("node:assert/strict");
(async()=>{
 const signal=AbortSignal.timeout(145000);
 const response=await fetch("http://127.0.0.1:11435/api/tags",{signal,redirect:"error"});
 const {models}=await response.json();
 const local=models.find(x=>x.name==="qwen3:4b"&&!x.remote_host&&!x.remote_model&&x.size>1000000000);
 assert.ok(local,"qwen3:4b local model required");
 assert.ok(require("../js/pdf_budget").permitted(local.digest),"Pilot gate closed");
 const result=await translate({method:"pdf-text",blocks:[
  {text:"请检查编码器连接。",bbox:[0,0,1,.2]},
  {text:"检查参数 P-23 和连接器 CN4。",bbox:[0,.2,1,.4]}
 ]},"id",signal);
 assert.equal(result.blocks.length,2);
 const text=result.blocks.map(x=>x.translated).join(" ");
 assert.match(text,/periksa|cek|pastikan|periksalah/i);
 assert.match(text,/encoder|enkoder|penyandi/i);
 assert.match(text,/P-23.*CN4/);
 console.log("Ollama local digest:",local.digest);
 console.log("Synthetic ZH -> ID:",text);
})().catch(()=>{console.error("HOLD: local qwen3:4b failed the Mandarin -> Indonesian canary (encoder, P-23, CN4).");process.exitCode=1;});
