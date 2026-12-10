#!/usr/bin/env python3
"""Read-only source PDFs; private SQLite snapshot and evidence search."""
import argparse
from contextlib import closing
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parents[1] / "private/manuals.sqlite"
BLOCKED = {"software", "private", "restricted", "firmware", "eeprom", ".git"}
CODE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{1,5})[ \t\-–_]*([0-9]{1,6})(?![A-Za-z0-9])")
ID = re.compile(r"[a-f0-9]{64}\Z")
SCHEMA = """
CREATE TABLE docs(id TEXT PRIMARY KEY, rel TEXT UNIQUE NOT NULL, brand TEXT NOT NULL,
 model TEXT NOT NULL,title TEXT NOT NULL,bytes INTEGER,mtime TEXT,dev TEXT,ino TEXT,
 sha TEXT NOT NULL, pages INTEGER, missing INTEGER, config TEXT);
CREATE VIRTUAL TABLE page_fts USING fts5(doc_id UNINDEXED, page UNINDEXED, body, codes, method UNINDEXED);
CREATE INDEX docs_brand ON docs(brand);
"""

def emit(obj):
    print(json.dumps(obj, ensure_ascii=True))

def root_path(value):
    if not value:
        raise ValueError("Set MTK_MANUAL_ROOT or --root")
    root = Path(value).resolve(strict=True)
    if not root.is_dir() or root.name.casefold() in BLOCKED:
        raise ValueError("Invalid manual root")
    return root

def candidates(root):
    def fail(err):
        raise err
    for directory, dirs, names in os.walk(root, followlinks=False, onerror=fail):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d.casefold() not in BLOCKED
                         and not (Path(directory) / d).is_symlink())
        for name in sorted(names):
            p = Path(directory) / name
            if not name.startswith(".") and p.suffix.lower() == ".pdf" and not p.is_symlink() and p.is_file():
                yield p.relative_to(root).as_posix()

def safe_path(root, rel):
    if not isinstance(rel, str) or "\\" in rel:
        raise ValueError("Invalid relative path")
    p = Path(rel)
    if p.is_absolute() or not p.parts or p.suffix.lower() != ".pdf" or any(
            x in {"..", "."} or x.startswith(".") or x.casefold() in BLOCKED for x in p.parts):
        raise ValueError("Not an approved PDF path")
    f = root
    for part in p.parts:
        f = f / part
        if f.is_symlink():
            raise ValueError("Symlink rejected")
    if not f.is_file() or not f.resolve(strict=True).is_relative_to(root):
        raise ValueError("File outside root or missing")
    return f

def digest(f):
    h = hashlib.sha256()
    with f.open("rb") as stream:
        if stream.read(5) != b"%PDF-":
            raise ValueError("Invalid PDF header")
        stream.seek(0)
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def signature(s):
    return (s.st_size, str(s.st_mtime_ns), str(s.st_dev), str(s.st_ino))

def inventory(root, output):
    # Review is explicit. Never overwrite an existing approval file.
    rows = []
    paths = sorted(candidates(root))
    for i, rel in enumerate(paths, 1):
        if i == 1 or i % 25 == 0 or i == len(paths):
            print(f"[inventory] {i}/{len(paths)} {rel}", file=sys.stderr, flush=True)
        p = Path(rel)
        try:
            sha = digest(safe_path(root, rel))
        except (OSError, ValueError):
            sha = None
        rows.append({"path": rel, "sha256": sha, "brand": p.parts[0] if len(p.parts)>1 else "Lainnya",
                     "model": p.parts[1] if len(p.parts)>2 else "",
                     "approved": False})
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as f:
        json.dump({"schema": 1, "documents": rows}, f, ensure_ascii=False, indent=2)
    return {"candidates": len(rows), "approved": 0}

def command(args, timeout=180):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=timeout, env={**os.environ, "LC_ALL": "C"}).stdout.decode("utf-8", errors="replace")

def normalized(s):
    return unicodedata.normalize("NFKC", s).casefold()

def codes(body):
    return " ".join(sorted({normalized(m.group(1)+m.group(2)) for m in CODE.finditer(body)}))

def extract(f, ocr, lang):
    info = command(["pdfinfo", str(f)])
    m = re.search(r"^Pages:\s+(\d+)", info, re.M)
    if not m:
        raise ValueError("Cannot determine page count")
    count = int(m.group(1))
    if not 0 < count <= 5000:
        raise ValueError("Page count outside limit")
    # Form-feed preserves PDF page boundaries. Use per-page extraction if count differs.
    try:
        chunks = command(["pdftotext", "-layout", "-enc", "UTF-8", str(f), "-"], 180).split("\f")
        if chunks and not chunks[-1].strip():
            chunks.pop()
    except (subprocess.SubprocessError, OSError):
        chunks = []
    for n in range(1, count+1):
        body, method = "", "missing"
        try:
            body = chunks[n-1] if len(chunks)==count else command(
                ["pdftotext", "-f", str(n), "-l", str(n), "-layout", "-enc", "UTF-8", str(f), "-"], 60)
            body = body.replace("\x00", "").strip()
            method = "text" if body else "missing"
        except (subprocess.SubprocessError, OSError):
            pass
        # Sparse-text heuristic: partial/image tables can still be missed.
        if ocr and (len(re.findall(r"\w", body)) < 60 or body.count("\ufffd") > 5):
            try:
                with tempfile.TemporaryDirectory(prefix="mtk-ocr-") as tmp:
                    base = str(Path(tmp)/"page")
                    command(["pdftoppm", "-f", str(n), "-l", str(n), "-r", "200",
                             "-png", "-singlefile", str(f), base], 90)
                    scanned = command(["tesseract", base+".png", "stdout", "-l", lang], 120).strip()
                    if scanned:
                        # Preserve existing digital text when OCR adds information.
                        body = (body+"\n"+scanned).strip() if body else scanned
                        method = "ocr"
            except (subprocess.SubprocessError, OSError):
                method = "partial" if body else "missing"
        yield n, body[:300000], method

def connect_read(db):
    c = sqlite3.connect(db.resolve().as_uri()+"?mode=ro", uri=True, timeout=5)
    c.row_factory = sqlite3.Row
    return c

def build(root, approval, db, ocr=False, lang="eng"):
    for tool in ("pdfinfo", "pdftotext", *(("pdftoppm","tesseract") if ocr else ())):
        if not shutil.which(tool):
            raise ValueError("Required command missing: "+tool)
    if ocr:
        installed = set(command(["tesseract","--list-langs"]).splitlines())
        if not set(lang.split("+")).issubset(installed):
            raise ValueError("Missing OCR language pack")
    manifest = json.loads(approval.read_text(encoding="utf-8"))
    if manifest.get("schema") != 1 or not isinstance(manifest.get("documents"), list):
        raise ValueError("Invalid approval manifest")
    approved = [x for x in manifest["documents"] if x.get("approved") is True]
    config = "extract-v1:"+str(ocr)+":"+lang
    db.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".index-",suffix=".sqlite",dir=db.parent)
    os.close(fd)
    tmp = Path(name)
    previous = connect_read(db) if db.exists() else None
    c = sqlite3.connect(tmp)
    failures, duplicate, reused = [], 0, 0
    seen = set()
    try:
        c.executescript(SCHEMA)
        for i, x in enumerate(approved, 1):
            rel = x.get("path")
            print(f"[index] {i}/{len(approved)} {rel}", file=sys.stderr, flush=True)
            try:
                f = safe_path(root, rel)
                before = signature(f.stat())
                sha = digest(f)
                if sha != x.get("sha256"):
                    raise ValueError("PDF differs from reviewed SHA-256; refresh approval")
                key = (sha, str(x.get("brand") or "Lainnya"), str(x.get("model") or ""))
                if key in seen:
                    duplicate += 1
                    continue
                doc_id = hashlib.sha256(rel.encode("utf-8")).hexdigest()
                brand = str(x.get("brand") or "Lainnya")[:100]
                model = str(x.get("model") or "")[:160]
                title = str(x.get("title") or f.stem)[:300]
                c.execute("SAVEPOINT document")
                try:
                    old = previous.execute("SELECT * FROM docs WHERE sha=? AND config=? AND missing=0",(sha,config)).fetchone() if previous else None
                    if old:
                        rows = previous.execute("SELECT page,body,method FROM page_fts WHERE doc_id=? ORDER BY CAST(page AS INTEGER)",(old["id"],))
                        reused += 1
                    else:
                        rows = extract(f,ocr,lang)
                    total = missing = 0
                    for page, body, method in rows:
                        total += 1
                        missing += int(method in ("missing","partial") or not body.strip())
                        c.execute("INSERT INTO page_fts VALUES(?,?,?,?,?)",(doc_id,page,body,codes(body),method))
                    if signature(f.stat()) != before or digest(f) != sha:
                        raise ValueError("File changed during indexing")
                    c.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                              (doc_id,rel,brand,model,title,*before,sha,total,missing,config))
                    c.execute("RELEASE document")
                    seen.add(key)
                except Exception:
                    c.execute("ROLLBACK TO document")
                    c.execute("RELEASE document")
                    raise
            except (OSError, ValueError, subprocess.SubprocessError, sqlite3.Error) as e:
                failures.append({"path": rel,"reason": str(e)[:240]})
        summary = c.execute("SELECT count(*),coalesce(sum(pages),0),coalesce(sum(missing),0) FROM docs").fetchone()
        c.commit()
        c.close()
        if previous:
            previous.close()
            previous = None
        os.replace(tmp,db)
        return {"approved":len(approved),"documents":summary[0],"pages":summary[1],
                "missing_or_partial_pages":summary[2],"duplicates":duplicate,"reused":reused,"failures":failures}
    finally:
        c.close()
        if previous:
            previous.close()
        tmp.unlink(missing_ok=True)

def public_doc(r):
    return {"id":r["id"],"brand":r["brand"],"model":r["model"],"title":r["title"],
            "bytes":r["bytes"],"pages":r["pages"],"kind":"manual","url":"api/page/"+r["id"]}

def catalog(c):
    return {"documents":[public_doc(r) for r in c.execute("SELECT * FROM docs ORDER BY brand,model,title")]}

def match_query(q):
    q = unicodedata.normalize("NFKC", q).strip()
    m = CODE.fullmatch(q)
    if m:
        # No fuzzy matching: E07 and E007 are different.
        return 'codes:"'+normalized(m.group(1)+m.group(2))+'"', True
    terms = re.findall(r"[^\W_]+",q,flags=re.UNICODE)[:12]
    if not terms:
        raise ValueError("Enter a code or keyword")
    return " AND ".join('body:"'+t.replace('"','""')+'"' for t in terms), False

def excerpt(body, q, is_code):
    target = normalized(q).strip()
    if is_code:
        match = CODE.fullmatch(unicodedata.normalize("NFKC", q).strip())
        key = normalized(match.group(1)+match.group(2))
        found = next((m for m in CODE.finditer(body) if normalized(m.group(1)+m.group(2))==key),None)
        pos = found.start() if found else 0
    else:
        term = re.findall(r"[^\W_]+",target)[0]
        pos = max(0,normalized(body).find(term))
    start = max(0,pos-180)
    end = min(len(body),pos+420)
    return ("…\n" if start else "")+body[start:end]+("\n…" if end<len(body) else "")

def search(c, q, brand, model=""):
    if not brand.strip() or not q.strip() or len(q)>100 or len(brand)>100 or len(model)>160:
        raise ValueError("Brand and code/keyword are required")
    match, is_code = match_query(q)
    from restricted_access import public_filter
    acl=" AND d.id IN (SELECT id FROM mtk_public_docs)" if public_filter(c) else ""
    rows = c.execute("""SELECT d.*,p.page,p.body,p.method FROM page_fts p
        JOIN docs d ON d.id=p.doc_id WHERE page_fts MATCH ? AND d.brand=?
        AND (? = '' OR instr(lower(d.model || ' ' || d.title),lower(?)) > 0)
        """+acl+""" ORDER BY bm25(page_fts),d.title,CAST(p.page AS INTEGER) LIMIT 30""",(match,brand,model.strip(),model.strip()))
    results=[]
    model = normalized(model).strip()
    for r in rows:
        # Folder/model metadata may not be a verified model; require exact user review.
        if model and model not in normalized(r["model"]+" "+r["title"]):
            continue
        results.append({**public_doc(r),"page":int(r["page"]),"method":r["method"],
                        "excerpt":excerpt(r["body"],q,is_code)})
        if len(results)>=30:
            break
    return {"results":results,"limit":30,"type":"exact-code" if is_code else "keyword",
            "notice":"Candidate pages, not verified diagnosis or settings."}

def resolve(c, root, doc_id):
    if not ID.fullmatch(doc_id):
        raise ValueError("Invalid ID")
    r = c.execute("SELECT * FROM docs WHERE id=?",(doc_id,)).fetchone()
    if not r:
        raise ValueError("Unknown PDF")
    f = safe_path(root,r["rel"])
    if signature(f.stat()) != (r["bytes"],r["mtime"],r["dev"],r["ino"]):
        raise ValueError("PDF changed; re-index required")
    return {"path":str(f),"bytes":r["bytes"],"mtime":r["mtime"],"dev":r["dev"],"ino":r["ino"],"sha":r["sha"],"pages":r["pages"]}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root",default=os.environ.get("MTK_MANUAL_ROOT"))
    parser.add_argument("--db",type=Path,default=Path(os.environ.get("MTK_INDEX_DB",str(DEFAULT_DB))))
    sub = parser.add_subparsers(dest="action",required=True)
    inv = sub.add_parser("inventory")
    inv.add_argument("--output",type=Path,required=True)
    idx = sub.add_parser("index")
    idx.add_argument("--approval",type=Path,required=True)
    idx.add_argument("--ocr",action="store_true")
    idx.add_argument("--lang",default="eng")
    sub.add_parser("catalog")
    s = sub.add_parser("search")
    s.add_argument("--q",required=True)
    s.add_argument("--brand",required=True)
    s.add_argument("--model",default="")
    p = sub.add_parser("resolve")
    p.add_argument("--id",required=True)
    a = parser.parse_args()
    if a.action=="inventory":
        emit(inventory(root_path(a.root),a.output))
    elif a.action=="index":
        emit(build(root_path(a.root),a.approval,a.db,a.ocr,a.lang))
    else:
        with closing(connect_read(a.db)) as c:
            if a.action=="catalog": emit(catalog(c))
            elif a.action=="search": emit(search(c,a.q,a.brand,a.model))
            else: emit(resolve(c,root_path(a.root),a.id))

if __name__=="__main__":
    try:
        main()
    except Exception as e:
        print(str(e),file=sys.stderr)
        sys.exit(1)
