#!/usr/bin/env python3
"""Unprivileged PDF validation/recovery helper; usable with isolated test fixtures."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import stat
import time

MAX_BYTES=200_000_000
MAX_PAGES=200
LINEAR=("hint table","shared identifier","shared object","nshared_total","linearization")

class Hold(ValueError):
    """A document-specific refusal, not an infrastructure failure."""

def digest(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_size>MAX_BYTES:
            raise Hold("SIZE_OR_FILE_TYPE")
        return hashlib.file_digest(f,"sha256").hexdigest()

def sig(path):
    s=Path(path).stat()
    return [s.st_size,str(s.st_mtime_ns),str(s.st_dev),str(s.st_ino)]

def details(result):
    return (result.stdout+result.stderr).decode("utf-8","replace")[:3000]

def inspect(path,run):
    if path.stat().st_size>MAX_BYTES:raise Hold("SIZE_LIMIT")
    with path.open("rb") as f:
        if f.read(5)!=b"%PDF-":raise Hold("INVALID_HEADER")
    r=run(["pdfinfo",str(path)],90)
    if r.returncode:
        message=details(r)
        if any(x in message.lower() for x in ("password","encrypted","encryption","not authorized")):
            raise Hold("PERMISSION: "+message)
        if "permission denied" in message.lower():raise RuntimeError("PDFINFO infrastructure: "+message)
        raise Hold("PDFINFO_FAILED: "+message)
    text=r.stdout.decode("utf-8","replace")
    if not re.search(r"^Encrypted:\s+no\s*$",text,re.M):
        raise Hold("PERMISSION: encrypted or extraction permission not confirmed")
    p=re.search(r"^Pages:\s+(\d+)",text,re.M)
    if not p or not 1<=int(p[1])<=5000:raise Hold("INVALID_PAGE_COUNT")
    return int(p[1])

def check(path,run):
    return run(["qpdf","--check",str(path)],120)

def render(path,page,target,run):
    target.unlink(missing_ok=True)
    r=run(["pdftoppm","-f",str(page),"-l",str(page),"-scale-to","1200","-png","-singlefile",str(path),str(target.with_suffix(""))],60)
    if r.returncode or b"Syntax Error" in r.stderr or not target.is_file() or target.stat().st_size>16*1024*1024:
        raise Hold("RENDER_FAILED_PAGE_"+str(page))
    with target.open("rb") as f:
        if f.read(8)!=b"\x89PNG\r\n\x1a\n":raise Hold("INVALID_RENDER")
    value=digest(target);target.unlink();return value

def normalize(original,folder,run,*,review_other=False):
    """Default auto policy unchanged. Explicit archive review may audit other warnings."""
    pages=inspect(original,run)
    r=check(original,run)
    if r.returncode==0:return original,pages,"VALID"
    if r.returncode!=3:
        message=details(r)
        if "permission denied" in message.lower():raise RuntimeError("QPDF infrastructure: "+message)
        if any(x in message.lower() for x in ("password","encrypted","encryption","not authorized")):raise Hold("PERMISSION: "+message)
        raise Hold("QPDF_FATAL: "+message)
    # Read the complete diagnostics, not a truncated warning list.
    warnings=[x.lower() for x in (r.stdout+r.stderr).decode("utf-8","replace").splitlines() if x.startswith("WARNING:")]
    if not warnings or (not review_other and not all(any(t in x for t in LINEAR) for x in warnings)):
        raise Hold("OTHER_QPDF_WARNING: "+details(r))
    if pages>MAX_PAGES:raise Hold("PAGE_LIMIT_REVIEW")
    output=folder/"normalized.pdf"
    result=run(["qpdf",str(original),str(output)],120)
    if result.returncode not in (0,3) or not output.is_file():
        raise Hold("NORMALIZATION_FAILED: "+details(result))
    if inspect(output,run)!=pages or check(output,run).returncode:
        raise Hold("NORMALIZED_STRUCTURE_FAILED")
    a=run(["pdftotext","-layout",str(original),"-"],120)
    b=run(["pdftotext","-layout",str(output),"-"],120)
    if a.returncode or b.returncode or a.stdout!=b.stdout or b"Syntax Error" in a.stderr+b.stderr:
        raise Hold("TEXT_COMPARISON_FAILED")
    deadline=time.monotonic()+600
    for page in range(1,pages+1):
        if time.monotonic()>deadline:raise Hold("AUDIT_TIME_LIMIT")
        if render(original,page,folder/"before.png",run)!=render(output,page,folder/"after.png",run):
            raise Hold("RENDER_CHANGED_PAGE_"+str(page))
    return output,pages,"NORMALIZED"

def reconstruct(original,folder,run):
    """Attempt structural recovery on a copy. Never auto-approve missing content."""
    if not original.is_file():return None
    # Do not try to reconstruct encrypted PDFs. If encryption is uncertain,
    # qpdf --is-encrypted must explicitly report unencrypted (exit 2).
    enc=run(["qpdf","--is-encrypted",str(original)],30)
    if enc.returncode!=2 or enc.stderr:return None
    for name,cmd in (
        ("qpdf",["qpdf",str(original),str(folder/"qpdf-repair.pdf")]),
        ("mupdf",["mutool","clean",str(original),str(folder/"mupdf-repair.pdf")])
    ):
        target=folder/(name+"-repair.pdf")
        result=run(cmd,120)
        if result.returncode not in (0,3) or not target.is_file():continue
        try:
            pages=inspect(target,run)
            if check(target,run).returncode:continue
            render(target,1,folder/"repair-preview.png",run)
            return target,pages
        except Hold:continue
    return None
