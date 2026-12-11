"""Private admin workflow: use saved rules, never edit source PDFs or publish directly."""
from contextlib import closing
import hashlib
import json

import incremental as inc
import restricted_access as access
import manual_index as m

def policy_settings(live):
    path=live.with_name("document-access.json")
    policy=access.load(path,access.EMPTY)
    terms=access.keywords(policy["keywords"])
    initialized=path.is_file()
    enabled=not access.protection_disabled(policy)
    strict=access.lock_incomplete(policy)
    token=hashlib.sha256(json.dumps([initialized,enabled,strict,terms],ensure_ascii=True,separators=(",",":")).encode()).hexdigest()
    return {"initialized":initialized,"enabled":enabled,"keywords":terms,
            "lock_incomplete":strict,"token":token,
            "can_publish":initialized and (not enabled or bool(terms))}

def settings(live):
    with access.LOCK:
        return policy_settings(live)

def pending_candidates():
    """Hide already published paths from a possibly stale scheduled scan."""
    candidates=inc.list_candidates()
    if not candidates:
        return []
    with closing(inc.a.read_db(inc.a.LIVE)) as c:
        done={row[0] for row in c.execute("SELECT rel FROM docs")}
        if c.execute("SELECT 1 FROM sqlite_master WHERE name='incremental_done'").fetchone():
            done.update(row[0] for row in c.execute("SELECT rel FROM incremental_done"))
    return [row for row in candidates if row["path"] not in done]

def publish_saved(payload):
    """Queue one explicitly approved ready batch after classification with saved rules.

    Only the completed staging snapshot is read. Preserve all prior classifications,
    including older OCR identities, and conservatively retain existing hash locks.
    The original worker revalidates the stage, sources and access policy, backs up
    production, and publishes atomically. No worker start/stop or database writes here.
    """
    if not isinstance(payload,dict) or set(payload)!={"batch","confirmed","policy_token","use_saved_policy"} or payload["confirmed"] is not True or payload["use_saved_policy"] is not True:
        raise ValueError("Konfirmasi penerbitan diperlukan.")
    if not isinstance(payload["batch"],str) or not isinstance(payload["policy_token"],str):
        raise ValueError("Permintaan tidak valid.")
    live=inc.a.LIVE
    _,stage,lock_path=inc.paths()
    with inc.lock(lock_path),inc.lock(live.parent/".bulk-index.lock"),access.LOCK:
        s=inc.state()
        if s.get("batch")!=payload["batch"] or s.get("status")!="ready":
            raise ValueError("Pekerjaan berubah atau belum siap. Muat ulang halaman.")
        current=policy_settings(live)
        if not current["can_publish"]:
            raise ValueError("Aturan perlindungan belum tersimpan. Simpan kata kunci terlebih dahulu.")
        if current["token"]!=payload["policy_token"]:
            raise ValueError("Aturan kata kunci berubah. Muat ulang sebelum menerbitkan.")
        if not stage.is_file() or list(m.signature(stage.stat()))!=s.get("stage_signature") or list(m.signature(live.stat()))!=s.get("base_signature"):
            raise ValueError("Data dokumen berubah. Jangan terbitkan; hubungi teknisi.")
        path=live.with_name("document-access.json")
        policy=access.load(path,access.EMPTY)
        if current["enabled"]:
            updated=access.classify(policy,[stage],current["keywords"])
            # Merge, never remove previously checked revisions or known matches.
            checked=dict(policy["checked"])
            for key,revisions in updated["checked"].items():
                prior=checked.get(key,[])
                if prior and not isinstance(prior[0],list):
                    prior=[prior]
                checked[key]=prior+[r for r in revisions if r not in prior]
            updated["checked"]=checked
            updated["matches"]=sorted(set(policy["matches"])|set(updated["matches"]))
            if list(m.signature(stage.stat()))!=s["stage_signature"] or list(m.signature(live.stat()))!=s["base_signature"]:
                raise ValueError("Data dokumen berubah saat pemeriksaan. Coba lagi setelah ditinjau.")
            access.save(path,updated)
        inc.require_classification(stage,s["batch"])
        s["policy_token"]=current["token"]
        s["status"]="publish_requested"
        inc.write(s)
        return s
