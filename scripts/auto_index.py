"""Opt-in automatic append-only indexing, running inside the private admin process."""
import json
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

def fingerprint(row):
    return [row["sha256"], row["signature"]]

def preflight(root, row):
    """Return a reason for a rejected source; never change the source PDF."""
    f = m.safe_path(root, row["path"])
    if list(m.signature(f.stat())) != row["signature"]:
        return "Source changed; rescan required"
    info = subprocess.run(["pdfinfo", str(f)], capture_output=True, text=True,
                          timeout=90, env={**os.environ, "LC_ALL":"C"})
    if info.returncode:
        return "pdfinfo failed: " + info.stderr.strip()[:240]
    pages = re.search(r"^Pages:\s+(\d+)", info.stdout, re.M)
    if not pages or not 1 <= int(pages.group(1)) <= 5000:
        return "Invalid page count"
    encryption = re.search(r"^Encrypted:\s*(.*)$", info.stdout, re.M)
    if not encryption:
        return "PDF encryption status unknown"
    value = encryption.group(1).strip().lower()
    if value != "no" and not (value.startswith("yes") and re.search(r"\bcopy:yes\b", value)):
        return "HOLD: PDF extraction permission not confirmed"
    if m.digest(f) != row["sha256"] or list(m.signature(f.stat())) != row["signature"]:
        return "Source changed; rescan required"
    return None

def tick():
    inc.a.storage_guard()
    state_path = inc.a.LIVE.with_name("auto-index-state.json")
    saved = json.loads(state_path.read_text()) if state_path.is_file() else {}
    observed = saved.get("observed", {})
    rejected = saved.get("rejected", {})
    now = time.time()
    job = inc.state()
    status = job["status"]
    root = m.root_path(os.environ.get("MTK_MANUAL_ROOT"))
    if status in ("queued", "building", "publish_requested"):
        return
    if status == "ready":
        for row in job["documents"]:
            try:
                reason = preflight(root, row)
            except (ValueError, subprocess.TimeoutExpired) as exc:
                reason = str(exc)
            if reason:
                # A ready snapshot has not been published. Discard only that
                # staging batch, never the live database or original source.
                rel = row["path"]
                observed.pop(rel, None)
                if not reason.startswith("Source changed"):
                    rejected[rel] = {"fingerprint":fingerprint(row),"reason":reason[:300]}
                atomic_json(state_path, {"schema":1,"observed":observed,
                                        "rejected":rejected,"updated_at":now})
                inc.request("discard", {"batch":job["batch"],"confirmed":True})
                print("AUTO INDEX HOLD:",rel,reason[:300],flush=True)
                return
        settings = workflow.settings(inc.a.LIVE)
        if not settings["can_publish"]:
            raise ValueError("Auto index paused: saved access policy required")
        workflow.publish_saved({"batch":job["batch"], "confirmed":True,
                                "policy_token":settings["token"], "use_saved_policy":True})
        print("AUTO INDEX: publication requested", job["batch"], flush=True)
        return
    if status not in ("idle", "published", "failed", "discarded"):
        return

    if not workflow.settings(inc.a.LIVE)["can_publish"]:
        raise ValueError("Auto index paused: saved access policy required")
    rows = workflow.pending_candidates()
    by_path = {r["path"]:r for r in rows}
    observed = {k:v for k,v in observed.items() if k in by_path}
    rejected = {k:v for k,v in rejected.items()
                if k in by_path and v["fingerprint"] == fingerprint(by_path[k])}

    def reject(row, reason):
        rejected[row["path"]] = {"fingerprint":fingerprint(row), "reason":reason[:300]}
        print("AUTO INDEX HOLD:", row["path"], reason[:300], flush=True)

    def save():
        atomic_json(state_path, {"schema":1, "observed":observed, "rejected":rejected,
                                 "updated_at":now})

    # Recover a source-specific failed batch. Never silently ignore an
    # infrastructure/SQLite/publication failure.
    if status == "failed":
        failed = job.get("failed_document")
        handled = False
        for row in job.get("documents", []):
            current = by_path.get(row["path"])
            if not current or fingerprint(row) != fingerprint(current):
                if row["path"] == failed:
                    handled = True
                continue
            if row["path"] == failed:
                reject(current, job.get("error", "Document extraction failed"))
                handled = True
            elif row["path"] in rejected:
                # A legacy batch has no failed_document field.
                if row["path"] in str(job.get("error", "")):
                    handled = True
            elif row["path"] in str(job.get("error", "")):
                try:
                    reason = preflight(root, current)
                except (ValueError, subprocess.TimeoutExpired) as exc:
                    reason = str(exc)
                if reason:
                    reject(current, reason)
                    handled = True
        if not handled:
            save()
            raise ValueError("Auto index paused: unresolved failed batch; review or discard in admin")

    selected = []
    for row in rows:
        rel = row["path"]
        fp = fingerprint(row)
        previous = observed.get(rel)
        if not previous or previous["fingerprint"] != fp:
            observed[rel] = {"fingerprint":fp, "since":now}
            continue
        if now - previous["since"] < STABLE_SECONDS or rel in rejected:
            continue
        if len(selected) >= BATCH_SIZE:
            continue
        try:
            f = m.safe_path(root, rel)
            if now - f.stat().st_mtime < STABLE_SECONDS:
                continue
            reason = preflight(root, row)
        except (ValueError, subprocess.TimeoutExpired) as exc:
            reason = str(exc)
        if reason:
            if reason.startswith("Source changed"):
                observed.pop(rel, None)
            else:
                reject(row, reason)
            continue
        selected.append({"path":rel,"sha256":row["sha256"]})

    save()
    if selected:
        job = inc.approve({"documents":selected, "confirmed":True})
        print("AUTO INDEX QUEUED:", job["batch"], len(selected), flush=True)

def loop():
    while True:
        try:
            tick()
        except Exception as exc:
            print("AUTO INDEX PAUSED:", str(exc)[:300], flush=True)
        time.sleep(POLL_SECONDS)
