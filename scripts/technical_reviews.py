"""Human-reviewed technical records; separate from the immutable FTS index."""
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import manual_index as m

FIELDS={"errors":("error","description","cause","action","remark"),
        "parameters":("parameter","description","range","minimum","maximum","default","unit","remark")}
CODE=re.compile(r"(?:[A-Za-z]{1,8}[ _-]*)?[0-9]{1,8}(?:\.[0-9]{1,4})?")
SCHEMA="""CREATE TABLE IF NOT EXISTS reviews(
 doc_id TEXT NOT NULL, sha TEXT NOT NULL, page INTEGER NOT NULL, mode TEXT NOT NULL,
 code TEXT NOT NULL, brand TEXT NOT NULL, model TEXT NOT NULL, title TEXT NOT NULL,
 fields TEXT NOT NULL, reviewed_at TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1,
 PRIMARY KEY(doc_id,sha,page,mode,code)
); CREATE INDEX IF NOT EXISTS review_lookup ON reviews(mode,brand,active,code);"""

def path_for(live):
    return Path(live).parent/"technical-reviews.sqlite"

def key(code):
    return re.sub(r"[\s_-]+","",m.normalized(code))

def clean(mode,fields):
    if mode not in FIELDS or not isinstance(fields,dict) or set(fields)-set(FIELDS[mode]):
        raise ValueError("Invalid technical fields")
    out={}
    for k,v in fields.items():
        if not isinstance(v,str) or len(v)>1500 or "\x00" in v:
            raise ValueError("Invalid field")
        if v.strip():
            out[k]=v.strip()
    primary=FIELDS[mode][0]
    if not CODE.fullmatch(out.get(primary,"")) or not out.get("description"):
        raise ValueError("Code and description required")
    return out

def save(live,root,data):
    required={"id","sha","page","mode","fields","confirmed"}
    if not isinstance(data,dict) or set(data)!=required or data["confirmed"] is not True:
        raise ValueError("Manual verification confirmation required")
    doc_id,sha,page,mode=data["id"],data["sha"],data["page"],data["mode"]
    if not isinstance(doc_id,str) or not isinstance(sha,str) or not m.ID.fullmatch(doc_id) or not m.ID.fullmatch(sha) or type(page)!=int or page<1:
        raise ValueError("Invalid source")
    fields=clean(mode,data["fields"])
    with closing(m.connect_read(live)) as c:
        doc=c.execute("SELECT * FROM docs WHERE id=? AND sha=?",(doc_id,sha)).fetchone()
        if not doc or page>doc["pages"]:
            raise ValueError("Source revision or page no longer available")
        m.resolve(c,root,doc_id)
        brand,model,title=doc["brand"],doc["model"],doc["title"]
    code=key(fields[FIELDS[mode][0]])
    stamp=datetime.now(timezone.utc).isoformat()
    with closing(sqlite3.connect(path_for(live),timeout=3)) as db:
        db.executescript(SCHEMA)
        with db:
            db.execute("""INSERT INTO reviews VALUES(?,?,?,?,?,?,?,?,?,?,1)
              ON CONFLICT(doc_id,sha,page,mode,code) DO UPDATE SET
              fields=excluded.fields,reviewed_at=excluded.reviewed_at,
              brand=excluded.brand,model=excluded.model,title=excluded.title,active=1""",
              (doc_id,sha,page,mode,code,brand,model,title,json.dumps(fields,ensure_ascii=False),stamp))
    return {"saved":True,"reviewed_at":stamp}

def revoke(live,data):
    if not isinstance(data,dict) or set(data)!={"id","sha","page","mode","code","confirmed"} or data["confirmed"] is not True:
        raise ValueError("Confirmation required")
    if not isinstance(data["id"],str) or not m.ID.fullmatch(data["id"]) or not isinstance(data["sha"],str) or not m.ID.fullmatch(data["sha"]) or type(data["page"])!=int or data["mode"] not in FIELDS or not isinstance(data["code"],str) or not CODE.fullmatch(data["code"]):
        raise ValueError("Invalid review")
    if not path_for(live).is_file():
        raise ValueError("Review database not available")
    with closing(sqlite3.connect(path_for(live),timeout=3)) as db,db:
        cur=db.execute("UPDATE reviews SET active=0 WHERE doc_id=? AND sha=? AND page=? AND mode=? AND code=? AND active=1",
            (data["id"],data["sha"],data["page"],data["mode"],key(data["code"])))
        return {"revoked":cur.rowcount==1}

def find(c,live,root,mode,brand,model,queries):
    """Return only reviews whose exact source revision still exists and resolves."""
    if mode not in FIELDS or not path_for(live).is_file():
        return []
    from restricted_access import public_filter
    limited=public_filter(c)
    results=[]
    exact=CODE.fullmatch(queries[0].strip())
    with closing(sqlite3.connect(path_for(live).resolve().as_uri()+"?mode=ro",uri=True,timeout=.5)) as db:
        db.row_factory=sqlite3.Row
        rows=db.execute("""SELECT * FROM reviews WHERE mode=? AND brand=? AND active=1
            AND (?='' OR code=?) ORDER BY reviewed_at DESC LIMIT 2000""",
            (mode,brand,key(queries[0]) if exact else "",key(queries[0]) if exact else ""))
        for r in rows:
            if limited and not c.execute("SELECT 1 FROM mtk_public_docs WHERE id=?",(r["doc_id"],)).fetchone():continue
            doc=c.execute("SELECT * FROM docs WHERE id=? AND sha=?",(r["doc_id"],r["sha"])).fetchone()
            if not doc or r["page"]>doc["pages"] or (model and m.normalized(model) not in m.normalized(doc["model"]+" "+doc["title"])):
                continue
            fields=json.loads(r["fields"])
            if not exact:
                hay=m.normalized(" ".join(fields.values()))
                if not any(all(term in hay for term in m.normalized(q).split()) for q in queries):
                    continue
            try:
                m.resolve(c,root,r["doc_id"])
            except (OSError,ValueError):
                continue
            results.append({**m.public_doc(doc),"sha":r["sha"],"page":r["page"],"reviewed_at":r["reviewed_at"],"fields":fields,"verification":"reviewed"})
            if len(results)>=30:
                break
    return results
