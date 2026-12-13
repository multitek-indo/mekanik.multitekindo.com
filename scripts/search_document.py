#!/usr/bin/env python3
"""Search one approved document using the existing immutable page index."""
import os
import sys
from pathlib import Path
from contextlib import closing
import manual_index as m
from search_technical import variants

def search_document(c, doc_id, q):
    if not m.ID.fullmatch(doc_id) or not q.strip() or len(q)>100:
        raise ValueError("Invalid search")
    doc = c.execute("SELECT pages,missing FROM docs WHERE id=?", (doc_id,)).fetchone()
    if doc is None:
        raise ValueError("Unknown document")
    match, is_code = m.match_query(q)
    found = {}
    for term in [q, *([] if is_code else variants(q))]:
        match, code = m.match_query(term)
        rows = c.execute("""SELECT page, body, method FROM page_fts
            WHERE page_fts MATCH ? AND doc_id=?
            ORDER BY CAST(page AS INTEGER) LIMIT 5000""", (match,doc_id))
        for r in rows:
            page = int(r["page"])
            if 1 <= page <= doc["pages"] and page not in found:
                found[page] = {"page":page,"excerpt":m.excerpt(r["body"],term,code),
                               "method":r["method"],"matched_query":term}
    results = [found[p] for p in sorted(found)]
    return {"results":results,"matched_pages":len(results),"pages":doc["pages"],
            "missing_or_partial_pages":doc["missing"],"type":"exact-code" if is_code else "keyword"}

if __name__=="__main__":
    try:
        if len(sys.argv)!=3:
            raise ValueError("Expected document id and query")
        with closing(m.connect_read(Path(os.environ.get("MTK_INDEX_DB",str(m.DEFAULT_DB))))) as c:
            m.resolve(c,m.root_path(os.environ.get("MTK_MANUAL_ROOT")),sys.argv[1])
            m.emit(search_document(c,sys.argv[1],sys.argv[2]))
    except (ValueError, FileNotFoundError):
        sys.exit(2)
    except Exception:
        sys.exit(1)
