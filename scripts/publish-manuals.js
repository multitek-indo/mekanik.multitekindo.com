"use strict";
// Only an explicitly approved, isolated PDF staging folder may be imported.
const fs=require("node:fs"),path=require("node:path"),crypto=require("node:crypto");
function publish(source,root=path.resolve(__dirname,"..")){
 const src=fs.realpathSync(source),project=fs.realpathSync(root);
 const inside=(a,b)=>a===b||a.startsWith(b+path.sep);
 if(inside(src,project)||inside(project,src))throw Error("Folder sumber harus terpisah dari repository.");
 if(path.basename(src).toLowerCase()!=="manual-public-approved")throw Error("Gunakan folder khusus bernama manual-public-approved, bukan folder server utama.");
 const out=path.join(project,"library"),staging=fs.mkdtempSync(path.join(project,".library-build-"));
 const documents=[];let skipped=0;const seen=new Set();
 try{
 fs.mkdirSync(path.join(staging,"pdfs"));
 function walk(dir,parts){for(const e of fs.readdirSync(dir,{withFileTypes:true})){const f=path.join(dir,e.name);if(e.isSymbolicLink()||/^(software|private|restricted|firmware|eeprom)$/i.test(e.name)){skipped++;continue;}if(e.isDirectory()){if(parts.length<2)walk(f,[...parts,e.name]);else skipped++;continue;}if(!e.isFile()||parts.length!==2||!e.name.toLowerCase().endsWith(".pdf")){skipped++;continue;}
 const data=fs.readFileSync(f);if(data.length<8||data.subarray(0,5).toString()!=="%PDF-"){skipped++;continue;}
 const hash=crypto.createHash("sha256").update(data).digest("hex");if(seen.has(hash)){skipped++;continue;}seen.add(hash);fs.writeFileSync(path.join(staging,"pdfs",hash+".pdf"),data);
 documents.push({id:hash,brand:parts[0],model:parts[1],title:path.basename(e.name,path.extname(e.name)),kind:"manual",bytes:data.length,url:"library/pdfs/"+hash+".pdf"});
 }}
 walk(src,[]);documents.sort((a,b)=>(a.brand+" "+a.model+" "+a.title).localeCompare(b.brand+" "+b.model+" "+b.title));
 if(!documents.length)throw Error("Tidak ada PDF valid. Katalog sebelumnya tidak diubah.");
 fs.writeFileSync(path.join(staging,"catalog.json"),JSON.stringify({schema:1,documents},null,2));
 fs.writeFileSync(path.join(staging,".generated-by-mechanic-hub"),"generated public export\n");
 const backup=out+".previous";if(fs.existsSync(backup))throw Error("Folder library.previous masih ada; periksa dan pindahkan sebelum export.");
 if(fs.existsSync(out)){if(fs.lstatSync(out).isSymbolicLink()||!fs.existsSync(path.join(out,".generated-by-mechanic-hub")))throw Error("library bukan output generator; tidak akan ditimpa.");fs.renameSync(out,backup);}
 try{fs.renameSync(staging,out);}catch(e){if(fs.existsSync(backup))fs.renameSync(backup,out);throw e;}
 if(fs.existsSync(backup))fs.rmSync(backup,{recursive:true,force:true});
 return {documents:documents.length,skipped};
 }finally{if(fs.existsSync(staging))fs.rmSync(staging,{recursive:true,force:true});}
}
if(require.main===module){try{const [flag,source]=process.argv.slice(2);if(flag!=="--approved"||!source)throw Error("Usage: npm run library:publish -- --approved <manual-public-approved folder>");console.log(publish(source));}catch(e){console.error(e.message);process.exitCode=1;}}
module.exports={publish};