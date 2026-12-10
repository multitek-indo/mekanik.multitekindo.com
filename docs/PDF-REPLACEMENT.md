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

## v0.8.5-B — restricted unindexed transaction helper

The first transaction implementation is intentionally limited to the four observed classes of unindexed exact-path conflicts whose original PDF is missing a valid header or EOF and whose candidate recovery has passed the non-root audit. This is not an indexed-document replacement engine. A complete historical OCR, approved manifest, production ledger, or staging entry at the target path is a hard stop. Even unapproved rows in the initial manifest are treated as reserved. Any ambiguity needs technician review, not a bypass.

`scripts/admin_replace_unindexed.py` is a standalone standard-library helper, not a web endpoint. Never execute it as root from a service-writable checkout. After QA and code review, install the pinned Git blob as a root-owned 0750 file under /usr/local/sbin. The root helper does not run pdfinfo or any PDF parser; it validates exact audited byte hashes, signatures, header and EOF. The service-user integrity audit is the source of pdfinfo evidence. Review the actual document and distribution rights before a root apply.

Commands planned after installation:
```bash
python3 -I /usr/local/sbin/multitek-replace-unindexed check --brand JACK --path 'JACK/model/category/manual.pdf' --report-sha REPORT_SHA256
python3 -I /usr/local/sbin/multitek-replace-unindexed apply --brand JACK --path 'JACK/model/category/manual.pdf' --report-sha REPORT_SHA256 --confirm REPLACE
python3 -I /usr/local/sbin/multitek-replace-unindexed list
python3 -I /usr/local/sbin/multitek-replace-unindexed rollback --transaction TRANSACTION_ID --confirm ROLLBACK
```

The check is a preflight, not consent. It may initialize the private vault, but does not write a PDF or create a transaction. Both check and apply require the incremental and bulk locks, an idle/published/discarded job and no incomplete stage. Do not run while an administrator is approving or publishing documents. Stop any non-cooperating writers to the selected original path before applying; lock files coordinate only the Mechanic Hub workers. A concurrent external filesystem writer is outside the guarantee. Read-only SQLite queries also check the production database, original full stage, baseline manifest and ledgers; no database or policy writes. Recovery source remains unchanged.

Each transaction stores a byte-for-byte verified original under /var/backups/multitek-mechanic-pdf-replacement/<transaction>/original.bin, with a root-only 0700 directory and durable journal. Original UID/GID/mode are preserved on the replacement and restored on rollback, including original atime/mtime on rollback. Hardlinks, extended ACLs/xattrs, special/executable mode bits, path symlinks, stale hashes, and duplicate same-model recovery are rejected. This conservative implementation may refuse existing NAS ACL configurations; review the filesystem rather than disabling these checks. A temporary file is written and synced on the same filesystem, then renamed over the target after destination revalidation. Journal states: prepared, replaced, rolled_back. If failure occurs after rename but before final journal update, rollback verifies whether the original or replacement is currently present and safely restores the backup if necessary. If a crash occurs before the journal is prepared, do not delete the original backup directory blindly; inspect it. Hidden temporary files from an interrupted process may need technician cleanup.

Vault limits: 20 transaction directories and 2 GiB of original bytes, with free-space reserves. No automatic deletion of replacement originals. Archive older verified transactions to protected storage before allowing further writes. An incomplete prepared transaction blocks subsequent applies. Keep a separate off-site copy if needed.

Rollback is intentionally supported only before the selected path becomes approved/indexed/queued. A failed or ready job blocks it too. Once indexed, rolling back requires the future coordinated PDF/index transaction; the helper refuses. Do not queue the replacement until it has been reviewed and rollback is no longer needed. If source signatures or production index identities changed after audit, rerun audit or revalidate current baselines, never edit the report to force approval. Admin Center remains read-only during this phase; no root access or execution from the web.

### Tests and release gate
Run all existing regression tests plus the new test_admin_replace_unindexed.py suite as the service user in an isolated worktree. Fixture tests exercise atomic replacement, original preservation, rollback, interrupted prepared transaction after rename, active worker/staging rejection, manifest/ledger rejection, stale audit and vault limits. They mock privileged ownership operations and root directory checks; they are not evidence of actual root/NAS compatibility. A real root check is required after installation, while all indexing jobs are idle, before any production change. No live apply or rollback as a test.
