"""Bounded source-grounded reference assistant; never invent technical values."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import re
import sqlite3
import manual_index as m
import search_technical as searcher
import technical_tables as tables
import technical_reviews as reviews

STOP={"apa","arti","artinya","bagaimana","cara","mengatasi","mengapa","kenapa","tolong","jelaskan","mesin","saya","ini","itu","yang","dan","di","pada","untuk","dengan","tidak","bisa","error","kode","parameter","nomor","setting","berapa","adalah","muncul","terjadi","mau","ingin","fungsi","no"}

def plan(question,mode):
    q=m.normalized(question).strip()
    if not q or len(q)>300 or not re.search(r"\w",q):
        raise ValueError("Masukkan pertanyaan teknis")
    if mode not in ("auto","errors","parameters","reference"):
        raise ValueError("Jenis pertanyaan tidak valid")
    codes=re.findall(r"(?<![a-z0-9])(?:e(?:rr)?|p)[ -]?\d{1,6}(?![a-z0-9])",q)
    if len(set(codes))>1:
        raise ValueError("Cari satu kode setiap kali agar referensi tidak tercampur")
    code=codes[0] if codes else None
    if mode=="auto":
        mode="parameters" if re.search(r"\b(parameter|setting|setelan|default)\b",q) or (code and code.startswith("p")) else "errors" if code or re.search(r"\b(error|alarm|kerusakan)\b",q) else "reference"
    if code:
        return mode,code
    if mode=="parameters":
        n=re.search(r"\b(?:parameter|setting|nomor)\s*(?:no\.?\s*)?(\d{1,6})\b",q)
        if n:
            return mode,n.group(1)
    if re.fullmatch(r"\d{1,6}",q) and mode in ("errors","parameters"):
        return mode,q
    phrases=sorted({p for group in searcher.GROUPS for p in group},key=lambda x:(-len(x),x))
    for phrase in phrases:
        if (phrase in q if re.search(r"[\u3040-\u30ff\u3400-\u9fff\u0e00-\u0e7f]",phrase) else re.search(r"(?<!\w)"+re.escape(phrase)+r"(?!\w)",q)) and phrase not in ("parameter","parameters","setting","function setting"):
            return mode,phrase
    terms=[t for t in re.findall(r"[^\W_]+",q) if t not in STOP and not t.isdigit()][:6]
    if not terms:
        raise ValueError("Sebutkan kode error, nomor parameter atau gejala yang spesifik")
    return mode," ".join(terms)[:100]

def answer(c,live,root,question,brand,model,mode):
    if not brand.strip() or len(brand)>100 or len(model)>160:
        raise ValueError("Pilih merek dan model opsional")
    mode,q=plan(question,mode)
    result=tables.search(c,q,brand,model,mode) if mode in ("errors","parameters") else searcher.search(c,q,brand,model)
    reviewed=[]
    if mode in ("errors","parameters"):
        try:
            reviewed=reviews.find(c,live,root,mode,brand,model,[q,*result.get("expanded",[])])
        except (OSError,ValueError,sqlite3.Error):
            pass
    evidence=[]
    for row in reviewed[:3]:
        evidence.append({**row,"excerpt":"","technical_rows":[{"fields":row["fields"],"verification":"reviewed","reviewed_at":row["reviewed_at"]}]})
    for row in result["results"]:
        if len(evidence)>=6:
            break
        try:
            m.resolve(c,root,row["id"])
        except (OSError,ValueError):
            continue
        evidence.append({**row,"verification":"unverified","technical_rows":row.get("technical_rows",[])[:3]})
    return {"mode":mode,"query":q,"engine":"reference-retrieval","reviewed_count":sum(x["verification"]=="reviewed" for x in evidence),
        "results":evidence,"notice":"Periksa halaman asli dan kecocokan model/revisi. Ini referensi, bukan diagnosis pasti atau instruksi setting."}

def main():
    p=argparse.ArgumentParser()
    for name in ("question","brand","model","mode"):
        p.add_argument("--"+name,required=True)
    args=p.parse_args()
    live=Path(os.environ.get("MTK_INDEX_DB",str(m.DEFAULT_DB)))
    try:
        plan(args.question,args.mode)
    except ValueError as e:
        m.emit({"invalid":str(e)});return
    from restricted_access import prepare_public_search
    with closing(m.connect_read(live)) as c:
        prepare_public_search(c,live)
        m.emit(answer(c,live,m.root_path(os.environ.get("MTK_MANUAL_ROOT")),args.question,args.brand,args.model,args.mode))
if __name__=="__main__":
    main()
