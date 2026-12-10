# v0.8.5-A — PDF integrity audit and replacement planning (development preview)

## Scope
This phase is deliberately read-only with respect to original PDFs, recovery PDFs, production and staging indexes, approval manifests, access policies, caches and job state. It audits exact-path conflicts marked replacement_required in a previously generated JACK or JUKI import plan. It is not yet a full-library scan, automatic replacement, or selective OCR engine. The portal release version remains 0.8.4 until the replacement workflow is completed and tested.

Run as the existing service account, never root, from a tested checkout/worktree. Use the SHA-256 of the exact generated plan (a plan hash here establishes input identity, not publication or replacement consent). Example:

```bash
export MTK_MANUAL_ROOT="/home/office.multititekindo.com/port3/MANUAL BOOK"
export MTK_DATA_ROOT="/home/office.multititekindo.com/mechanic-hub-data"
export MTK_INDEX_DB="$MTK_DATA_ROOT/database/manuals.sqlite"
nice -n 19 ionice -c 3 python3 scripts/replacement_audit.py --plan "$PLAN" --plan-sha "$SHA"
```

The audit validates mount and exact path correspondence, rejects unsafe paths, compares SHA-256, checks PDF header/EOF and pdfinfo, records pages if available, checks source stability and index identity, and flags indexed/duplicate paths. No network activity, OCR, file copies or indexing locks. It uses a separate audit lock, bounded plan input (16 MiB), maximum 100 conflicts per run, maximum 512 MiB per file, and 45-second pdfinfo timeout per file. Low scheduling priority is requested by the operator, not a guarantee of zero resource impact.

## Interpretation
- identical: no content difference on basic-valid files.
- different_valid_pdf: both pass basic checks, but are different versions/content; do not replace automatically.
- indexed_replacement_review: original has structural evidence of a problem and recovery passes basic checks; indexed path requires coordinated replacement.
- unindexed_replacement_review: similar structural evidence, but no index/ledger entry was found.
- duplicate_or_shared_index_review: duplicate ledger or matching same-model hash elsewhere; investigate shared identities.
- original_needs_review: unreadable, changed, encrypted, parser warning or inconclusive original; do not assume corruption.
- recovery_not_ready: candidate recovery does not pass the conservative basic checks.

Header/EOF checks and pdfinfo are not a full page-render or content-equivalence validation. Page counts and identical paths do not prove correct machine model, revision, rights or suitability. Inspect actual documents and rights before approving future replacement. A changed signature or database revision requires a new audit. Reports are historical observations, not authority to write files. Audit can run alongside OCR/import/download, but if data changes while it runs the result may be stale.

Only writes latest per-brand private JSON report to the existing inventory folder and an independent lock file. The admin status reader is bounded and displays operational fields only; no PDF parsing from web requests. Menu Periksa PDF rusak shows the latest report and warns if the index revision changed; it cannot verify all source files are still unchanged without another audit.

## QA and deployment
Run Python syntax, npm test, npm run test:index, and the four real conflict audit in a separate worktree. No production restore or replacement test. Verify the current production revision, then merge/deploy admin-only changes in a naturally idle worker window. Do not interrupt recovery or indexing. No new routes, privileged helpers, schema changes or root permissions. No package version bump in phase A.

## Future transaction phases (not implemented)
A replacement needs a durable journal, preserved original file and index snapshots, explicit human approval, coordinated lock order, resource checks, and rollback that verifies file/DB identity. Initial manifest hashes and bulk_done/ incremental_done ledgers must remain consistent with the new source; a simple overwrite would break the existing scanner, renderer and restore checks. Build selective OCR in an isolated stage; preserve access restrictions for old and new revisions and fail closed on unknown classification. Do not restore historical access/account policy or reuse stale cache entries. Validate crash recovery at each step and backup/restore compatibility before allowing any production replacement. Defer production replacement until active import/indexing/publication has finished.
