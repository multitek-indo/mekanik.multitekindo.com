# Admin Center saved-rule publishing (v1.0.0 manual mode)

> **Auto Index rev.3:** for automated mode see [AUTO-INDEX.md](AUTO-INDEX.md). The instructions below describe manual mode only (MTK_AUTO_INDEX=0); do not click approval/publish when automatic mode is active.

> Rev.1 workflow remains in rev.2. Sidebar and recovery features: [Admin rev.2](ADMIN-RECOVERY.md). For deployment/operation follow [production guide](PRODUCTION-OPERATIONS.md); historical deployment instructions apply only to the original rev.1 code change.

## Daily document workflow
1. Place an authorized PDF in the configured MANUAL BOOK source folder. Do not overwrite indexed files. A scheduled read-only scan detects additions, usually hourly if the scan timer is enabled.
2. Open the private Admin Center, section Tambah dokumen. Select up to 20 PDFs (first 20 shortcut available), confirm distribution rights and click Proses dokumen terpilih.
3. The existing incremental timer checks the queue every two minutes when idle. Closing the browser does not stop the worker.
4. Once the status reads Dokumen siap diterbitkan, inspect the batch, review rights and manually lock sensitive items where needed. Click Terbitkan dokumen and confirm the displayed active rule. Do not type PUBLISH or re-enter keywords.
5. The server checks the current saved-rule token and stable ready snapshot, classifies it with stored keywords, preserves manual locks, cover allowances, earlier OCR identities, incomplete-text mode and previous hash matches, then requests publication. The existing worker verifies again, creates the existing backup and replaces the index. No source file or database is modified by this admin helper. A completed request is not proof of publication; wait for Dokumen berhasil diterbitkan.
6. Previously processed paths are filtered from stale scan reports; the next candidates become available. New files after the last scan require a fresh scheduled scan. Existing file changes and damaged PDF replacement are separate workflows.

## Saved keywords
Active rules are fetched privately on page load, focus and publication response, separately from the draft editor. Failure disables editing and publication until settings load successfully. Empty draft cannot save; intentional OFF is a separate explicit typed confirmation. Existing OFF policies remain OFF, and publication confirmation warns that all published documents are readable. New or unclassified policies require explicit setup. Keyword/OCR matching is not a perfect confidentiality classifier; review source content and manually lock important files. The helper conservatively unions older hash locks so one-click publishing cannot remove an existing lock; changing actual rules remains a separate operation. If a request is interrupted after saving the updated policy but before queueing publication, it may leave extra conservative restrictions; recheck status and retry the same ready batch.

## Deployment and verification
Admin-only change: do not restart the web, scan, recovery, backup or incremental workers. No gateway allowlist change, new service, ACL, schema migration or public route. Existing authenticated POST routes and CSRF checks are retained. Test in a separate worktree with node --test tests/admin_workflow.test.js, npm test and npm run test:index before merging. Verify browser page load, keyword display after refresh, empty draft rejection, explicit confirmation, and batch publication against existing timers. Restart only multitek-mechanic-admin.service after code rollout; it may briefly interrupt private admin requests. Avoid restarting while an admin action is in flight or a batch is publish_requested. The current worker scripts are unchanged; OCR/download can continue. Verify local and public health with retry and admin /api/status via authorized access. Confirm timers enabled; do not bypass approvals. No automatic publication merely by dropping a PDF into a folder.

## Rollback
Revert the reviewed admin revision and restart only the admin service. Existing pending/published job state and saved rules are preserved; never restore an old index merely to roll back UI. Do not delete recovery files or disable protection.
