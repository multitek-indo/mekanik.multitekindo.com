"""Opt-in automatic append-only indexing, running inside the private admin process."""
import json
import threading
import tempfile
import shutil
import os
import re
import subprocess
import time
from pathlib import Path

import incremental as inc
import manual_index as m
import admin_workflow as workflow
from maintenance import atomic_json

STABLE_SECONDS = 120
POLL_SECONDS = 120
BATCH_SIZE = 20
MAX_ATTEMPTS = 3
RETRY_SECONDS = 120
STATE_LOCK = threading.Lock()

def fingerprint(row):
    return [row["sha256"], row["signature"]]

def preflight(root, row):
    """Return a reason for a rejected source; never change the source PDF."""
    f = m.safe_path(root, row["path"])
    if list(m.signature(f.stat())) != row["signature"]:
        return "Source changed; rescan required"
    info = subprocess.run(["pdfinfo", str(f)], capture_output=True, text=True,
                          timeout=90, encoding="utf-8", errors="replace", env={**os.environ, "LC_ALL":"C"})
    if info.returncode:
        return "pdfinfo failed (exit "+str(info.returncode)+"): " + info.stderr.strip()[:1800]
    pages = re.search(r"^Pages:\s+(\d+)", info.stdout, re.M)
    if not pages or not 1 <= int(pages.group(1)) <= 5000:
        return "Invalid page count"
    encryption = re.search(r"^Encrypted:\s*(.*)$", info.stdout, re.M)
    if not encryption:
        return "PDF encryption status unknown"
    value = encryption.group(1).strip().lower()
    if value != "no" and not (value.startswith("yes") and re.search(r"\bcopy:yes\b", value)):
        return "HOLD: PDF extraction permission not confirmed"
    if os.environ.get("MTK_DOCUMENT_PIPELINE")=="1":
        # qpdf may be unable to open paths on the storage mount. Inspect a
        # private local copy; source and keyword workflow remain read-only.
        if f.stat().st_size>200_000_000:
            return "HOLD: PDF exceeds automatic health-check size limit"
        with tempfile.TemporaryDirectory(prefix="mtk-pdf-health-") as temp:
            local=Path(temp)/"source.pdf"
            shutil.copyfile(f,local)
            if m.digest(local)!=row["sha256"]:
                return "Source changed; rescan required"
            check=subprocess.run(["qpdf","--check",str(local)],capture_output=True,text=True,
                                 timeout=120,encoding="utf-8",errors="replace",env={**os.environ,"LC_ALL":"C"})
            if check.returncode:
                reason=(check.stderr+"\n"+check.stdout).strip()[:1800]
                if "permission denied" in reason.lower():
                    raise OSError("QPDF health-check infrastructure failure: "+reason)
                return "QPDF health check (exit "+str(check.returncode)+"): "+reason
    if m.digest(f) != row["sha256"] or list(m.signature(f.stat())) != row["signature"]:
        return "Source changed; rescan required"
    return None

def state_path():
    return inc.a.LIVE.with_name("auto-index-state.json")

def read_state():
    p = state_path()
    return json.loads(p.read_text()) if p.is_file() else {}

def record_failure(saved, row, reason, phase, now, batch=None):
    """Count each actual failed attempt only once; retain bounded diagnostics."""
    rel = row["path"]
    retries = saved.setdefault("retrying", {})
    held = saved.setdefault("rejected", {})
    fp = fingerprint(row)
    old = retries.get(rel) or held.get(rel) or {}
    if old.get("fingerprint") != fp:
        old = {}
    if batch and old.get("last_batch") == batch:
        return
    attempts = old.get("attempts", 0) + 1
    immediate = reason.startswith("HOLD:")
    entry = {"fingerprint":fp,"reason":reason[:2000],"phase":phase,
             "attempts":attempts,"last_attempt":now,"last_batch":batch,
             "history":(old.get("history",[])+[{"at":now,"phase":phase,
                       "reason":reason[:2000]}])[-MAX_ATTEMPTS:]}
    if immediate or attempts >= MAX_ATTEMPTS:
        retries.pop(rel,None)
        held[rel] = entry
        print("AUTO INDEX HOLD:",rel,reason[:300],flush=True)
    else:
        held.pop(rel,None)
        entry["retry_at"] = now + RETRY_SECONDS * 2**(attempts-1)
        retries[rel] = entry
        print("AUTO INDEX RETRY:",rel,attempts,reason[:300],flush=True)

def tick():
    with STATE_LOCK:
        _tick()

def _tick():
    inc.a.storage_guard()
    saved = read_state()
    now = time.time()
    saved.update(schema=1,updated_at=now,controller_error=None)
    observed = saved.setdefault("observed", {})
    rejected = saved.setdefault("rejected", {})
    retrying = saved.setdefault("retrying", {})

    def save():
        atomic_json(state_path(),saved)

    def check(row):
        try:
            return preflight(root,row)
        except subprocess.TimeoutExpired as exc:
            return "pdfinfo timeout: "+str(exc)[:1600]
        except (ValueError,FileNotFoundError) as exc:
            return str(exc)

    job = inc.state()
    status = job["status"]
    root = m.root_path(os.environ.get("MTK_MANUAL_ROOT"))
    if status in ("queued","building","publish_requested"):
        save()
        return
    if status not in ("idle","published","failed","discarded","ready"):
        raise ValueError("Unknown incremental status: "+str(status))
    if not workflow.settings(inc.a.LIVE)["can_publish"]:
        raise ValueError("Auto index paused: saved access policy required")

    if status == "ready":
        for row in job["documents"]:
            reason = check(row)
            if reason:
                if reason.startswith("Source changed"):
                    observed.pop(row["path"],None)
                else:
                    record_failure(saved,row,reason,"pre-publication",now,job["batch"])
                save()
                inc.request("discard",{"batch":job["batch"],"confirmed":True})
                return
        settings = workflow.settings(inc.a.LIVE)
        workflow.publish_saved({"batch":job["batch"],"confirmed":True,
                                "policy_token":settings["token"],"use_saved_policy":True})
        save()
        print("AUTO INDEX: publication requested",job["batch"],flush=True)
        return

    rows = workflow.pending_candidates()
    by_path = {r["path"]:r for r in rows}
    for table in (observed,rejected,retrying):
        for rel in list(table):
            if rel not in by_path or table[rel].get("fingerprint") != fingerprint(by_path[rel]):
                del table[rel]
    # Old controller entries had no attempt count. Re-evaluate once under
    # the new retry policy, except explicit permission holds.
    for rel,entry in list(rejected.items()):
        if "attempts" not in entry and not entry.get("reason","").startswith("HOLD:"):
            entry.update(attempts=1,retry_at=now)
            retrying[rel]=rejected.pop(rel)

    if status == "failed":
        failed = job.get("failed_document")
        handled = False
        for row in job.get("documents",[]):
            rel = row["path"]
            current = by_path.get(rel)
            if rel != failed and rel not in str(job.get("error","")):
                continue
            if current is None or fingerprint(row)!=fingerprint(current):
                if rel == failed:
                    handled = True
                continue
            if rel == failed:
                reason = job.get("error_detail") or job.get("error","Document extraction failed")
            else:
                reason = check(current)
                if not reason:
                    continue
            record_failure(saved,current,reason,"indexing",now,job["batch"])
            handled = True
            break
        if not handled:
            raise ValueError("Unresolved batch/infrastructure failure: "+str(job.get("error","unknown")))
        save()
        # The failed snapshot is not live. Retire this batch once; other
        # candidates can proceed while the failed source cools down.
        inc.request("discard",{"batch":job["batch"],"confirmed":True})

    selected=[]
    for row in rows:
        rel=row["path"];fp=fingerprint(row)
        previous=observed.get(rel)
        if not previous or previous["fingerprint"]!=fp:
            observed[rel]={"fingerprint":fp,"since":now}
            continue
        if (now-previous["since"]<STABLE_SECONDS or rel in rejected
            or retrying.get(rel,{}).get("retry_at",0)>now or len(selected)>=BATCH_SIZE):
            continue
        try:
            f=m.safe_path(root,rel)
            if now-f.stat().st_mtime<STABLE_SECONDS:
                continue
        except (ValueError,FileNotFoundError):
            observed.pop(rel,None)
            continue
        reason=check(row)
        if reason:
            if reason.startswith("Source changed"):
                observed.pop(rel,None)
            else:
                record_failure(saved,row,reason,"preflight",now)
            continue
        selected.append({"path":rel,"sha256":row["sha256"]})
    save()
    if selected:
        job=inc.approve({"documents":selected,"confirmed":True})
        print("AUTO INDEX QUEUED:",job["batch"],len(selected),flush=True)

def loop():
    while True:
        try:
            for tool in ("pdfinfo","pdftotext","pdftoppm","tesseract",*(("qpdf",) if os.environ.get("MTK_DOCUMENT_PIPELINE")=="1" else ())):
                if not shutil.which(tool):
                    raise RuntimeError("Required tool missing: "+tool)
            langs=set(m.command(["tesseract","--list-langs"],30).splitlines())
            if not set(inc.LANG.split("+")).issubset(langs):
                raise RuntimeError("Missing OCR language pack")
            tick()
        except Exception as exc:
            print("AUTO INDEX PAUSED:",str(exc)[:300],flush=True)
            try:
                with STATE_LOCK:
                    inc.a.storage_guard()
                    saved=read_state()
                    saved.update(controller_error=str(exc)[:2000],updated_at=time.time())
                    atomic_json(state_path(),saved)
            except Exception:
                pass
        time.sleep(POLL_SECONDS)
