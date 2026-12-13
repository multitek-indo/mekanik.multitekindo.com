# Operasi, maintenance & troubleshooting — v6.6.2

> **Acuan rilis: v6.6.2 (V6.6B), 13 Desember 2026.** Runtime V6.6B telah diterapkan pada commit `71bb3357069b7c3aa09e8233e774694e499868a3` (PR #26). Sinkronisasi v6.6.2 hanya label UI, metadata package dan dokumentasi; tidak ada perubahan logika, konfigurasi, schema atau worker. Verifikasi commit deploy dan tag rilis sebelum instalasi. GitHub `main` adalah acuan kode; konfigurasi dan data privat tetap di host. Bagian prosedur lama bersifat kumulatif/historis dan wajib direview terhadap target sebelum digunakan; jangan jalankan ulang pada produksi yang sudah berjalan.


Baca [START-HERE](START-HERE.md). Tidak perlu menjalankan ulang instalasi untuk monitoring. Semua diagnosis awal read-only.

## 1. Health check (root)
~~~bash
APP=/home/mekanik/mekanik.multitekindo.com
MOUNT=/home/office.multititekindo.com
DATA="$MOUNT/mechanic-hub-data"
runuser -u mekanik -- git -C "$APP" log -1 --oneline
mountpoint -q "$MOUNT" || exit 1
systemctl is-active multitek-mechanic-{hub,admin}.service multitek-mechanic-{scan,incremental,backup,document-pipeline}.timer
systemctl list-timers --all | grep multitek
curl -fsS -o /dev/null -w 'Portal HTTP: %{http_code}\n' http://127.0.0.1:8080/
free -h
df -h "$MOUNT" /var/tmp
sqlite3 -readonly "$DATA/database/manuals.sqlite" 'SELECT count(*),sum(pages),sum(missing) FROM docs;'
~~~
Check quick_check during maintenance if DB large. Idle oneshot inactive is normal. Do not confuse timer active with job success. Status snapshot may be stale during a long transfer or idle tick. Use journalctl -u multitek-mechanic-document-pipeline.service -n 80 --no-pager and systemctl show ... -p ActiveState -p MainPID -p Result.

## 2. Download queue: multiple vendor links
Admin URL, brand and method + rights confirmation -> API writes bulk-ID.json in CONTROL/requests -> worker consumes at most one control per cycle and between batch items -> validates URL/brand, deduplicates identical nonterminal URL+brand and checks capacity -> persists independent job in VAULT/state.json. Admin "queued" means request file created, not accepted job. Rejected request is removed after processing and bulk_error is set (latest global error, may be overwritten by next successful submission). Request filenames are sorted by random UUID, so admission is not strict FIFO.
- 20 outstanding bulk control requests; max 5 nonterminal jobs (paused included), max 100 retained jobs. Completed jobs do not occupy active capacity but count against history; no automatic history purge. Do not manually delete state. Review archival with admin if limit reached.
- Eligible statuses queued/running/retry/waiting and due <= now. Select least-recently-updated eligible job. Jobs alternate at item boundaries, not strict round-robin, not parallel. New job may wait one long item (adapter, transfer, normalization), recovery due, resource hold or queued controls. Paused/blocked not eligible. Waiting due index lock retries after 120 s; transient retry 120/240 s; item max three transient attempts. Other eligible jobs can proceed. No guarantee instant start.
- 15 s after worker completion, recovery due every 120 s after completed recovery cycle. Batch normal max 8 items / soft 45 s; indexing active/load >=70% CPU count max 2 / soft 20 s; RAM available <1 GiB, staging <1 GiB, vault <2 GiB, load >= CPU count or telemetry unavailable -> hold starting new items. One connection, 250 KiB/s cap, 3 s request spacing subject to robots. Existing systemd quotas. Batch time is soft; long item can exceed it. 
- Per job: 100 HTML pages, 300 PDFs, 500 queue entries, depth 3 for pages, 2 GiB transfer budget, per-PDF 200,000,000 bytes. Discovery not exhaustive, Auto may defer mirrors; Deep bounded too. Robots/access denial not bypassed. HTTPS exact host + explicitly reviewed asset profile. URL query allowlist. Login or unsupported redirects skipped/blocked.
- Pause stops after item boundary, Resume only if allowed, Cancel clears remaining queue not published PDFs. Complete_with_errors / limit / no_pdf are terminal; new authorized job can be created after terminal, dedup protects existing files. Same URL different brand may be admitted but avoid duplicate work. Do not create multiple copies simply to speed up.
- Use report JSON from Admin to inspect elapsed item times, decisions, new links and review reasons. "Imported" = file ingested, not guaranteed indexed yet. Verify docs table + search. Old bulk job review counters not retroactively decreased by recovery publication.

## 3. Recovery Center
Default Perlu audit; filter by brand/status/search. Select up to 20 visible eligible records; Audit terpilih -> request spool, worker sequentially audits archived original. Siap disetujui = candidate-equivalent, archived original, candidate and target available. Review actual candidate before explicit mass approval. Permission/protection and quarantine cannot batch approve. Original retained; no overwrite indexed paths. Queue cap 100 for batch endpoint best-effort, partial accepted/rejected reported. Candidate audit failure stays REVIEW; do not loop retries blindly. 32 MiB private export cap, 1 hour expiry. All counts based on latest up-to-2000-record snapshot; older records not shown. Catatan historis V6.2; V6.5 telah menambahkan autonomous archive audit, dengan activation dan publication mengikuti konfigurasi dan persetujuan operator. Jangan mengaktifkan fitur hanya karena nomor release.

## 4. Compact monitoring command (read-only; no shell quote issue)
~~~bash
python3 - <<'PY'
import json
from pathlib import Path
from datetime import datetime
from collections import Counter,defaultdict
p=Path("/var/lib/multitek-document-pipeline/status.json")
d=json.loads(p.read_text())
print("Updated:",datetime.fromtimestamp(d["updated"]).isoformat())
print("Pipeline:",d.get("error") or "OK","Bulk:",d.get("bulk_error") or "OK")
print("Throttle:",d.get("bulk_throttle",{}))
print("Rows:",len(d.get("rows",[])),"of",sum(d.get("counts",{}).values()))
brands=defaultdict(Counter)
for r in d.get("rows",[]):
    c=brands[r["path"].split("/")[0]]
    c[r["status"]]+=1
    if r["status"]=="REVIEW" and r.get("origin")=="bulk" and all(r.get(k) for k in ("candidate_equivalent","backup","candidate","publish_path")):c["READY"]+=1
print("%-15s %6s %6s %6s %6s" % ("BRAND","AUDIT","REVIEW","READY","IMPORT"))
for brand,c in sorted(brands.items()):
    print("%-15s %6d %6d %6d %6d" % (brand,c["RETRY_BULK"],c["REVIEW"],c["READY"],c["IMPORTED"]))
for j in d.get("bulk_jobs",[]):
    if j["status"]!="cancelled":
        print(j["id"],j["brand"],j["status"],"pages",j.get("pages",0),"import",j.get("imported",0),"review",j.get("review",0),"remaining",j.get("remaining",0),"error",j.get("error") or "-")
PY
~~~
For repeated display save this block as an operator-owned script and use watch -n 10 bash /path/to/script, not nested shell quotes. Do not run as root from writable Git unless extracted/reviewed; read-only snapshot is readable by mekanik.

## 5. Diagnosis matrix
| Symptom | Check / action |
|---|---|
| Job ID received, not listed | Inspect CONTROL/requests/bulk-ID.json existence, status bulk_error, service journal; allow running item to finish. Do not re-submit repeatedly. |
| Waiting / Index busy | Indexing owns guard; auto retry after 120 s. Leave indexing active. |
| Batch 2 / 0 | Check RAM/load/disk and incremental-job; no forced bypass. |
| Stale status or no timer | Mount, unit active state, journal, locks; do not delete lock files. |
| No PDF / limit | Inspect report and public catalogue; use narrower URL, authorized Deep; not evidence of missing documents. |
| Redirect/auth/403/429/robots | Correct public authorized URL or stop; no bypass. |
| QPDF warnings / REVIEW | Audit archived original, then explicit approval if equivalent. |
| PERMISSION | Preserve original, seek authorized replacement/permission; never decrypt/bypass. |
| Index missing after import | Scanner next tick, candidate/held report, incremental state, ACL/policy. |
| Portal 502/401 | Check local 8080, private 8081 (401 unauthenticated expected), tunnel/Access, env and journal; don't expose origin. |
| Playwright fails userns | Exact executable, kernel journal, reviewed AppArmor profile; do not disable Chromium sandbox. |
| Storage/SQLite error | Freeze writers, protect backups, verify mount/space/DB copy; don't recreate live DB. |

## 6. Maintenance, backup and update
Daily verify service/timer + errors + queue/held counts; weekly verify backup retention and off-site checksum, disk/vault growth and policy. Scheduled DB/config backup is not entire PDF+vault+CONTROL backup. See MIGRATION-CURRENT for consistent offline snapshot. Do not permanently delete originals or empty history without reviewed retention policy. Keep local ACL/owner audit; never chmod 777 or chown whole mount.
For updates use PR + isolated QA exact SHA, compare merged tree, backup affected files/state, update Git as mekanik fast-forward only. Admin-only change: short admin restart, leave pipeline/hub/other timers if code compatible. Root worker change: stop pipeline timer, wait idle, install root copies from exact reviewed git objects, verify SHA and restart needed services; if changing hub/index/DB, freeze affected writers. No stale state restore after activation. For rollback use reviewed previous code and verify schema compatibility, preserve newly published files and access policy. Docs-only update: no runtime deploy or restart. Historical [PRODUCTION-OPERATIONS](PRODUCTION-OPERATIONS.md) and [TROUBLESHOOTING](TROUBLESHOOTING.md) contain detailed backup/diagnostic procedures; current queue and migration instructions above override earlier defaults.
