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
    "description": {"description","error description","error content","error message","fault meaning","error meaning","fault description","alarm description","content","function","function description","name","parameter name","parameter description","setting item","item","说明","功能","名称","故障内容","内容","機能"},
    "cause": {"cause","possible cause","reason","原因","故障原因"},
    "action": {"remedy","countermeasure","countermeasures","solution","corrective action","troubleshooting","check","inspection","action","处理方法","解决方法","对策","対策"},
    "range": {"range","setting range","adjustment range","value range","setting value range","范围","设定范围","設定範囲"},
    "minimum": {"min","minimum","lower limit","最小值","最小"},
    "maximum": {"max","maximum","upper limit","最大值","最大"},
    "default": {"default","default value","factory default","factory setting","factory value","factory default value","initial value","initial setting","初始值","默认值","出厂值","初期値"},
    "unit": {"unit","units","单位","単位"},
    "remark": {"remark","remarks","note","notes","explanation","备注","備考"},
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
            if "number" not in keys or "action" not in keys:
                return None
            # Generic Code / Meaning / Solution header is only safe for explicit E codes.
            keys=["error" if x=="number" else x for x in keys]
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
        hay=m.normalized(" ".join(v for k,v in row.items() if k!="context_note"))
        if terms and all(t in hay for t in terms):
            return True
    return False

# Fallback for recurring row shapes on continuation pages or split headers.
# Only show explicit cells; do not infer the meaning of an unlabeled trailing column.
ERROR_START = re.compile(r"^\s*(E[ \t_-]*[0-9]{1,6})[ \t]{2,}(.+)$",re.I)
RANGE_ROW = re.compile(r"^\s*(\d{1,5})\s+(.+?)\s+([+-]?\d+(?:[.,]\d+)?\s*[-−–－~～]\s*[+-]?\d+(?:[.,]\d+)?)\s+([+-]?\d+(?:[.,]\d+)?)(?=\s|$)(.*)$")
ERROR_SECTION = re.compile(r"(?:fault|error|alarm)\s+(?:code\s+)?(?:table|list)|故障代码表|报警代码表|错误代码表",re.I)
PARAM_CONTEXT = re.compile(r"parameter|参数|パラメータ|setting\s+table",re.I)

def candidate(row,source_header,source_row,method):
    return {"fields":row,"source_header":source_header,"source_row":source_row,
            "verification":"unverified","method":method}

def positioned_cells(line):
    """Return text cells and their original start columns."""
    return [(match.start(),match.group().strip()) for match in re.finditer(r"\S(?:.*?\S)?(?=\t| {2,}|$)",line.expandtabs(8))]

ROW_BOUNDARY = re.compile(r"^\s*(?:[A-Za-z]{1,5}[\s_-]*)?\d{1,6}(?=\s|$)")
def wrap_description(lines,i,desc_start,next_start,code_start):
    # Only attach immediately following, indented description text.
    # Do not attach merged troubleshooting/remark cells to a single code.
    fragments=[]
    raw=[]
    for line in lines[i+1:i+4]:
        if not line.strip() or ROW_BOUNDARY.match(line) or ERROR_SECTION.search(line):
            break
        cols=positioned_cells(line)
        if not cols:
            break
        pos,text=cols[0]
        if pos<=code_start or abs(pos-desc_start)>4 or (next_start is not None and pos>=next_start-2):
            break
        if not re.search(r"[^\W\d_]",text,re.UNICODE) or header_key(text):
            break
        if re.match(r"^\d+[、.)：:]",text):
            break
        fragments.append(text)
        raw.append(line.rstrip())
    return fragments,raw

def layout_fallback(body,mode,queries,title=""):
    lines=body.splitlines()
    found=[]
    if mode=="errors":
        # Repeated explicit E-code rows are evidence of a table-like layout,
        # but unlabeled cells are deliberately not called cause or remedy.
        matches=[(line,ERROR_START.match(line)) for line in lines]
        if sum(bool(match) for _,match in matches)<2:
            return []
        for i,(line,match) in enumerate(matches):
            if not match:
                continue
            parts=cells(match.group(2))
            if not parts or not re.search(r"[^\W\d_]",parts[0],re.UNICODE):
                continue
            row={"error":match.group(1),"description":parts[0]}
            cols=positioned_cells(line)
            fragments,raw=([],[])
            if len(cols)>=3:
                fragments,raw=wrap_description(lines,i,cols[1][0],cols[2][0],cols[0][0])
            if fragments:
                row["description"]=" ".join([row["description"],*fragments])
            if len(parts)>1:
                row["unlabeled"]=" | ".join(parts[1:])
            if raw:
                row["context_note"]="Teks lanjutan diselaraskan menurut posisi kolom; kolom tindakan dapat tergabung dengan kode lain."
            if query_matches(row,queries,"error"):
                found.append(candidate(row,"","\n".join([line.strip(),*raw]),"wrapped-code-row" if raw else "repeated-code-row"))
    else:
        # Require explicit parameter context and repeated numeric/range rows.
        # Stop at the next fault-code table. Range is copied literally; the
        # numeric cell after it is NOT a default without a recognizable header.
        section=[]
        for line in lines:
            if ERROR_SECTION.search(line):
                break
            section.append(line)
        if not PARAM_CONTEXT.search(title+" "+ "\n".join(section)):
            return []
        matches=[(line,RANGE_ROW.match(line.replace("\u200b",""))) for line in section]
        if sum(bool(match) for _,match in matches)<2:
            return []
        for i,(line,match) in enumerate(matches):
            if not match:
                continue
            number,desc,span,value,tail=match.groups()
            if not re.search(r"[^\W\d_]",desc,re.UNICODE):
                continue
            row={"parameter":number,"description":desc.strip(),"range":span.strip(),"unlabeled_value":value}
            fragments,raw=wrap_description(section,i,match.start(2),match.start(3),match.start(1))
            if fragments:
                row["description"]=" ".join([row["description"],*fragments])
                row["context_note"]="Teks lanjutan diselaraskan menurut posisi kolom."
            if tail.strip():
                row["unlabeled"]=tail.strip()
            if query_matches(row,queries,"parameter"):
                found.append(candidate(row,"","\n".join([line.strip(),*raw]),"wrapped-parameter-row" if raw else "parameter-range-row"))
    return found[:MAX_ROWS]

def extract_rows(body, mode, queries, title=""):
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
        if mode=="errors" and "number" in [header_key(x) for x in cells(source_header)] and not re.fullmatch(r"E[ \t_-]*[0-9]{1,6}",row[field],re.I):
            continue
        if not NUMBER.fullmatch(row[field]) or not re.search(r"[^\W\d_]",row["description"],re.UNICODE):
            continue
        if not query_matches(row,queries,field):
            continue
        found.append({"fields":row,"source_header":source_header,"source_row":line.strip(),
                      "verification":"unverified","method":"layout-table-candidate"})
        if len(found)>=MAX_ROWS:
            break
    # Supplement strict results with conservative single-line candidates.
    seen={r["source_row"].splitlines()[0] for r in found}
    found.extend(r for r in layout_fallback(body,mode,queries,title) if r["source_row"].splitlines()[0] not in seen)
    return found[:MAX_ROWS]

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
                lookup[key]["technical_rows"]=extract_rows(row["body"],mode,[q,alt],lookup[key]["title"])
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
    import technical_reviews as reviews
    import sqlite3
    live=Path(os.environ.get("MTK_INDEX_DB",str(m.DEFAULT_DB)))
    from restricted_access import prepare_public_search
    with closing(m.connect_read(live)) as c:
        prepare_public_search(c,live)
        result=search(c,a.q,a.brand,a.model,a.mode)
        result["reviewed_results"]=[]
        if reviews.path_for(live).is_file():
            try:
                root=m.root_path(os.environ.get("MTK_MANUAL_ROOT"))
                result["reviewed_results"]=reviews.find(c,live,root,a.mode,a.brand,a.model,[a.q,*result.get("expanded",[])])
            except (ValueError,OSError,sqlite3.Error):
                result["review_notice"]="Reviewed records temporarily unavailable; automatic candidates remain unverified."
        m.emit(result)
