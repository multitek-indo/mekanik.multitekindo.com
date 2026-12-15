#!/usr/bin/python3
"""One authorized vendor slice with actual production range code, no publication.

Run from a root-owned staged copy. The old research prefix may be copied into
the isolated fixture, never into the production vault. No retry loop.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import document_pipeline as p
import bulk_download as bulk
import download_range as ranges

URL="https://www.fengguanjia.cn/upload/2023-09-18/user-manual/1631695030506950.pdf"
OLD=Path("/var/lib/private/mtk-v68-range-qa-20261214/FENGGUANJIA")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live",action="store_true",required=True)
    args=parser.parse_args()
    if os.geteuid()!=0:raise SystemExit("Root required for isolated worker identity")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="mtk-v68-live-canary-",dir="/var/tmp") as d:
        root=Path(d)
        p.VAULT=root/"vault";p.VAULT.mkdir(mode=0o700)
        p.ROOT=root/"manuals";p.DATA=root/"data";p.DB=root/"database";p.CONTROL=root/"control"
        p.STATE={}
        j={"id":"a"*32,"host":"www.fengguanjia.cn","bytes":0}
        p.save=lambda: print("PROGRESS",json.dumps(j.get("transfer_progress",{})),flush=True)
        before=0
        result={"status":"INCOMPLETE","publication":False,"production_changes":False}
        with p.scratch() as (folder,run,import_file):
            try:
                print("CANARY ROBOTS CHECK",flush=True)
                robot=bulk.robots(j,folder,run)
                t=ranges.AdaptiveTransfer(p,j,URL,folder,run,robot)
                if OLD.exists():
                    manifest=OLD/"manifest.json";prefix=OLD/"prefix.pdf.part"
                    for path in (OLD,manifest,prefix):
                        if path.is_symlink():raise ValueError("Unsafe retained research path")
                    st=manifest.lstat()
                    if not stat.S_ISREG(st.st_mode) or st.st_size>4096:raise ValueError("Invalid research manifest")
                    row=json.loads(manifest.read_text())
                    n=row["accepted_bytes"];total=row["total"];tag=row["etag"];sha=row["sha256"]
                    if row["url"]!=URL or type(n) is not int or type(total) is not int or not 5<=n<=total<=8*1024**2 or not ranges.ETAG.fullmatch(tag):
                        raise ValueError("Research identity mismatch")
                    if prefix.stat().st_size!=n:raise ValueError("Research prefix not at committed size")
                    ranges.private_dir(t.root);ranges.private_dir(t.cache)
                    p.copy_checked(prefix,t.prefix,sha);t.prefix.chmod(0o600)
                    p.atomic(t.manifest,{"meta":{"schema":1,"url":URL,"total":total,"etag":tag},"accepted":n,"sha256":sha})
                    before=n
                    print("RESEARCH PREFIX COPIED FOR CANARY ONLY:",n,flush=True)
                try:
                    acquired=t.acquire(import_file)
                    if acquired is None:
                        result["status"]="NO_RANGE_SUPPORT"
                    else:
                        _,pages,kind=p.health.normalize(acquired["path"],folder,run)
                        result.update(status="COMPLETE_PDF_PASS",pages=pages,kind=kind)
                except bulk.AdaptivePending:
                    result["status"]="VERIFIED_PROGRESS"
                except (bulk.TransportRetry,bulk.TransportBlocked,bulk.Refusal,bulk.NotFound) as e:
                    result.update(status="STOPPED",reason=str(e)[:250],error_type=type(e).__name__)
                result.update(start_bytes=before,verified_bytes=t.accepted,total_bytes=t.total,
                              new_verified_bytes=max(0,t.accepted-before))
            except (ValueError,OSError) as e:
                result.update(status="STOPPED",reason=str(e)[:250],error_type=type(e).__name__)
        print("CANARY_RESULT",json.dumps(result),flush=True)
        # A partial advance is evidence of the actual transport only, not a full PDF.
        return 0 if result["status"]=="COMPLETE_PDF_PASS" or result.get("new_verified_bytes",0)>0 and result["status"] in ("VERIFIED_PROGRESS","STOPPED") and result.get("error_type") not in ("Refusal","TransportBlocked","NotFound") else 1

if __name__=="__main__":raise SystemExit(main())
