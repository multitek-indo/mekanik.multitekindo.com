#!/usr/bin/env python3
"""Extract conservative, unverified technical table rows from indexed page text.

This is a read-only, on-demand parser, not a source of verified machine settings.
Never infer missing cells or translate values. Preserve the original source row.
"""
import argparse
from contextlib import closing
import os
from pathlib import Path
import re
import manual_index as m
import search_technical as technical

MAX_ROWS = 20
SPLIT = re.compile(r"\t+| {2,}")
NUMBER = re.compile(r"(?:[A-Za-z]{1,5}[ \t_-]*)?[0-9]{1,6}(?:[.][0-9]{1,4})?")
ALIASES = {
    "error": {"error code","error no","alarm code","fault code","error number","错误代码","故障代码","报警代码","エラーコード"},
    "parameter": {"parameter","parameter no","parameter number","parameter code","function no","function number","setting no","setting number","参数","参数号","参数编号","パラメータ"},
    "number": {"no","number","code","id","序号","编号","番号"},
    "description": {"description","error description","error content","error message","fault description","alarm description","content","function","function description","name","parameter name","setting item","item","说明","功能","名称","故障内容","内容","機能"},
    "cause": {"cause","possible cause","reason","原因","故障原因"},
    "action": {"remedy","countermeasure","countermeasures","solution","corrective action","troubleshooting","check","inspection","action","处理方法","解决方法","对策","対策"},
    "range": {"range","setting range","adjustment range","value range","setting value range","范围","设定范围","設定範囲"},
    "minimum": {"min","minimum","lower limit","最小值","最小"},
    "maximum": {"max","maximum","upper limit","最大值","最大"},
    "default": {"default","default value","factory default","factory setting","factory value","initial value","initial setting","初始值","默认值","出厂值","初期値"},
    "unit": {"unit","units","单位","単位"},
}
LOOKUP = {a:k for k,values in ALIASES.items() for a in values}

def header_key(cell):
    text=m.normalized(cell).strip().replace("_"," ")
    text=re.sub(r"[.:：]+$","",text)
    text=re.sub(r"\s+"," ",text)
    return LOOKUP.get(text)

def cells(line):
    return [x.strip() for x in SPLIT.split(line.strip()) if x.strip()]

def header(c, mode):
    keys=[header_key(x) for x in c]
    if not all(keys) or len(set(keys))!=len(keys) or "description" not in keys:
        return None
    if mode=="errors":
        if "error" not in keys:
            return None
        if any(x in keys for x in ("parameter","range","default","minimum","maximum")):
            return None
    else:
        if "parameter" not in keys:
            if "number" not in keys or not any(x in keys for x in ("range","default","minimum","maximum")):
                return None
            keys=["parameter" if x=="number" else x for x in keys]
        if "error" in keys or not any(x in keys for x in ("range","default","minimum","maximum","unit")):
            return None
    return keys

def code_key(text):
    return re.sub(r"[\s_–-]+","",m.normalized(text).strip())

def query_matches(row, queries, code_field):
    for query in queries:
        q=m.normalized(query).strip()
        if NUMBER.fullmatch(q):
            if code_key(row[code_field])==code_key(q):
                return True
            continue
        terms=re.findall(r"[^\W_]+",q,flags=re.UNICODE)
        hay=m.normalized(" ".join(row.values()))
        if terms and all(t in hay for t in terms):
            return True
    return False

def extract_rows(body, mode, queries):
    if mode not in ("errors","parameters"):
        raise ValueError("Invalid mode")
    field="error" if mode=="errors" else "parameter"
    found=[]
    keys=None
    source_header=""
    for line in body.splitlines():
        if not line.strip():
            continue
        if len(line)>2000:
            keys=None
            continue
        c=cells(line)
        detected=header(c,mode)
        if detected:
            keys=detected
            source_header=line.strip()
            continue
        # An incompatible header terminates the active table.
        if any(header_key(x) in ("error","parameter") for x in c):
            keys=None
            continue
        if keys is None:
            continue
        if len(c)!=len(keys):
            # Missing/merged columns cannot be reconstructed safely.
            # Keep header across wrapped prose, but not a new numbered row.
            if c and NUMBER.fullmatch(c[0]):
                keys=None
            continue
        row=dict(zip(keys,c))
        if not NUMBER.fullmatch(row[field]) or not re.search(r"[^\W\d_]",row["description"],re.UNICODE):
            continue
        if not query_matches(row,queries,field):
            continue
        found.append({"fields":row,"source_header":source_header,"source_row":line.strip(),
                      "verification":"unverified","method":"layout-table-candidate"})
        if len(found)>=MAX_ROWS:
            break
    return found

def search(c,q,brand,model="",mode="errors"):
    if mode not in ("errors","parameters"):
        raise ValueError("Invalid mode")
    base=technical.search(c,q,brand,model)
    # Retrieve only the candidate pages, grouped by their actual FTS query.
    groups={}
    for result in base["results"]:
        alt=result.get("matched_query",q)
        groups.setdefault(alt,[]).append((result["id"],result["page"]))
        result["technical_rows"]=[]
    lookup={(r["id"],r["page"]):r for r in base["results"]}
    for alt,wanted in groups.items():
        match,_=m.match_query(alt)
        pairs=",".join("(?,?)" for _ in wanted)
        args=[match,*[v for pair in wanted for v in pair]]
        rows=c.execute("""SELECT doc_id,page,body FROM page_fts
            WHERE page_fts MATCH ? AND (doc_id,CAST(page AS INTEGER)) IN (VALUES """+pairs+")",args)
        for row in rows:
            key=(row["doc_id"],int(row["page"]))
            if key in lookup:
                lookup[key]["technical_rows"]=extract_rows(row["body"],mode,[q,alt])
    base["structured_rows"]=sum(len(r["technical_rows"]) for r in base["results"])
    base["mode"]=mode
    base["verification"]="unverified"
    return base

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--mode",required=True,choices=["errors","parameters"])
    p.add_argument("--q",required=True)
    p.add_argument("--brand",required=True)
    p.add_argument("--model",default="")
    a=p.parse_args()
    with closing(m.connect_read(Path(os.environ.get("MTK_INDEX_DB",str(m.DEFAULT_DB))))) as c:
        m.emit(search(c,a.q,a.brand,a.model,a.mode))
