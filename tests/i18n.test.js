"use strict";
const test=require("node:test"),assert=require("node:assert/strict");
const {normalize,translate,names}=require("../js/i18n");
require("../data/i18n");
test("seven locales and language aliases",()=>{
 assert.equal(Object.keys(names).length,7);assert.equal(normalize("zh-CN"),"zh-Hans");
 assert.equal(normalize("tl-PH"),"fil");assert.equal(normalize("ja-JP"),"ja");
 assert.equal(normalize("de-DE"),null);
});
test("catalog translations, source fallback and protected arbitrary strings",()=>{
 for(const lang of Object.keys(names)){
  const result=translate("Cari manual",lang,globalThis.MTK_TRANSLATIONS);
  assert.ok(result);if(lang!=="id")assert.notEqual(result,"Cari manual");
  assert.equal(translate("E-013 / JUKI",lang,globalThis.MTK_TRANSLATIONS),"E-013 / JUKI");
 }
 assert.equal(translate("new UI label","ja",{}),"new UI label");
 assert.equal(translate("__proto__","ja",{}),"__proto__");
});
