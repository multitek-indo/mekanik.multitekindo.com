#!/usr/bin/python3
"""Build one reproducible, self-contained operator from the reviewed Git objects as mekanik."""
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import zipfile

BASE="e3cf2873e63331262ca8688becf2070ce816aa5e"


def build(git,tested,base=BASE):
    if not re.fullmatch("[a-f0-9]{40}",tested) or git("rev-parse","--verify",tested+"^{commit}").decode().strip()!=tested:
        raise ValueError("Need complete reviewed SHA")
    git("merge-base","--is-ancestor",base,tested)
    tree=git("rev-parse",tested+"^{tree}").decode().strip()
    paths=git("diff","--name-only","--no-renames","-z",base,tested).decode().strip("\0").split("\0")
    blobs={p:git("cat-file","blob",tested+":"+p) for p in paths}
    manifest=dict(base=base,pilot=tested,tree=tree,
                  sha256={p:hashlib.sha256(value).hexdigest() for p,value in blobs.items()})
    buf=io.BytesIO()
    buf.write(b"#!/usr/bin/python3 -I\n")
    entries={"__main__.py":blobs["deploy/pdf_release.py"],"pdf_paths.py":blobs["deploy/pdf_paths.py"],
             "pdf_pilot.py":blobs["deploy/pdf_pilot.py"],
             "pdf_pull.py":blobs["deploy/pdf_pull.py"],
             "reader-release.json":json.dumps(manifest,sort_keys=True,separators=(",",":")).encode()}
    with zipfile.ZipFile(buf,"w") as z:
        for name,data in entries.items():
            entry=zipfile.ZipInfo(name,(2026,1,1,0,0,0))
            entry.create_system=3
            entry.external_attr=0o100600<<16
            z.writestr(entry,data)
    return buf.getvalue()


if __name__=="__main__":
    if os.geteuid()==0:sys.exit("Build as mekanik. Verify the artifact before installing as root.")
    app,revision=sys.argv[1:]
    def git(*args):
        return subprocess.check_output(["git","--no-replace-objects","-C",app,*args])
    sys.stdout.buffer.write(build(git,revision))
