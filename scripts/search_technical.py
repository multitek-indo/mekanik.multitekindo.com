#!/usr/bin/env python3
"""Bounded Indonesian/English synonym expansion, preserving exact code search."""
import argparse
import os
from pathlib import Path
from contextlib import closing
import manual_index as m

GROUPS = [
 ("kecepatan","speed","sewing speed"),
 ("pisau","knife","cutter"),
 ("potong benang","thread trimming","thread trimmer"),
 ("motor macet","motor stalled","motor locked"),
 ("parameter","parameters","setting","function setting"),
 ("posisi jarum","needle position","needle stop position"),
 ("sepatu mesin","presser foot"),
 ("tegangan rendah","under voltage","low voltage","undervoltage"),
 ("komunikasi","communication"),
 ("sensor benang","thread sensor","thread detector"),
 ("pelumasan","lubrication"),
 ("encoder","enkoder"),
]

from multilingual_terms import GROUPS as MULTILINGUAL
GROUPS = [tuple(dict.fromkeys((*group, *next((g for g in MULTILINGUAL if g[0] == group[0]), ())))) for group in GROUPS] + [tuple(g) for g in MULTILINGUAL if not any(g[0] == old[0] for old in GROUPS)]

def variants(q):
    q=m.normalized(q).strip()
    if m.CODE.fullmatch(q):
        return []
    for group in GROUPS:
        if q in group:
            return [s for s in group if s!=q][:9]
    return []

def search(c,q,brand,model=""):
    first=m.search(c,q,brand,model)
    if first["type"]=="exact-code":
        return {**first,"expanded":[]}
    results=first["results"]
    for row in results:
        row["matched_query"]=q
    seen={(r["id"],r["page"]) for r in results}
    used=[]
    for alt in variants(q):
        if len(results)>=30:
            break
        used.append(alt)
        for row in m.search(c,alt,brand,model)["results"]:
            key=(row["id"],row["page"])
            if key not in seen:
                seen.add(key)
                row["matched_query"]=alt
                results.append(row)
                if len(results)>=30:
                    break
    return {**first,"results":results,"expanded":used}

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("action",choices=["search"])
    p.add_argument("--q",required=True)
    p.add_argument("--brand",required=True)
    p.add_argument("--model",default="")
    a=p.parse_args()
    live=Path(os.environ.get("MTK_INDEX_DB",str(m.DEFAULT_DB)))
    from restricted_access import prepare_public_search
    with closing(m.connect_read(live)) as c:
        prepare_public_search(c,live)
        m.emit(search(c,a.q,a.brand,a.model))
