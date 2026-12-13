# Multitek Deployment Manager — operational tool (draft)

> **Acuan rilis: v6.6.2 (V6.6B), 13 Desember 2026.** Runtime V6.6B telah diterapkan pada commit `71bb3357069b7c3aa09e8233e774694e499868a3` (PR #26). Sinkronisasi v6.6.2 hanya label UI, metadata package dan dokumentasi; tidak ada perubahan logika, konfigurasi, schema atau worker. Verifikasi commit deploy dan tag rilis sebelum instalasi. GitHub `main` adalah acuan kode; konfigurasi dan data privat tetap di host. Manager memiliki cakupan terbatas; gunakan prosedur alignment di release notes untuk update label, bukan manager worker. Parameter V6.4/V6.5 di bawah adalah riwayat, bukan target baru.

## Scope
This first manager is a targeted **bulk-downloader and Admin UI updater**, not a fresh installer, full-host deployment or disaster-recovery tool. It accepts reviewed SHA values, verifies the exact QA tree, detects changed modules from Git and refuses unsupported changes (database/index code, dependency or unit changes, worker orchestration changes). It does not deploy arbitrary latest main. Keep using INSTALL-CURRENT and MIGRATION-CURRENT for those other operations.

Historical pre-V6.4 snapshot: b9ee3f38912a61fd5626bd3931b446a6f722bccd. V6.4 PR #22 merged 2723ed1e35c6cd8c0c9d6ab3a438dc262b1fbe72, exact QA f8e5e62c71d4961655fac7909e992856729130ac, 178/178 tests and 5 adapter smoke PASS. Runtime audit subsequently confirmed V6.3 still installed. Do not claim V6.4 deployed before host verification.

## Workflow
1. Review exact target SHA and host QA evidence. Manager checks tree identity, not the authenticity of a supplied QA claim; operator must supply the actual tested SHA. Use only a reviewed root-owned copy of deploy/deploy-manager.py, extracted from Git by mekanik. Never run a checkout writable by mekanik directly as root.
2. Run the manager as root with --old <installed SHA> --tested <QA SHA> --target <merge SHA>. Default is plan-only: fetches remote Git objects and compares installed modules but does not change runtime services or data. No push/password needed if read credentials already work. 
3. Repeat with --apply only after QA and plan pass. The manager serializes deployments, stops the document-pipeline timer, drains the current oneshot without terminating it (default limit 2700 seconds), and aborts if the previous worker failed. It keeps scan, incremental, backup timers and hub running. Admin restart is brief.
4. Private local backup: /var/lib/multitek-deployments/release-* includes changed root modules, admin HTML, pre-activation state snapshot, SHA/module manifest and activation outcome. This is not an independent disaster recovery backup. Copy it securely if needed. Never restore state.json over progress made after deployment.
5. Fast-forward main to the exact target and replace only changed root-owned modules, verify all seven modules against target, restart Admin and check local portal HTTP 200 / unauthenticated Admin HTTP 401. Restore timer and request a production cycle. A successful activation request is not proof of completed worker or browser acceptance.
6. Pre-activation failure rolls back code and verifies local health before restoring timer. If rollback fails, hold scheduler; do not force further writes. After activation, hold scheduler if activation/check fails and inspect actual state; do not auto-rollback live progress. SIGKILL/power loss cannot be handled by the process. Inspect manifest, current Git/modules, service/timer status if interrupted.

## V6.4 target parameters
- old: b9ee3f38912a61fd5626bd3931b446a6f722bccd
- tested: f8e5e62c71d4961655fac7909e992856729130ac
- target: 2723ed1e35c6cd8c0c9d6ab3a438dc262b1fbe72

After deployment verify historical TLS_VERIFY, ROBOTS_POLICY, NETWORK_HISTORY and PDF_REVIEW, and HOHSING DISCOVERY_LIMIT after a normal snapshot save. Existing jobs are not re-submitted. Candidates may legitimately be zero, and live ZOJE connectivity is not proven.

## QA
Six additional Python unit tests exercise scoped changes, plan-only, drain failure, pre-activation rollback, post-activation hold and rollback failure with mocks. This paragraph describes the original draft QA; see production acceptance below for later evidence. Run existing isolated deploy/qa-bulk-download.sh on the exact reviewed manager commit. Production apply requires host QA and operator approval.

## Production acceptance and scoped V6.5 extension
PR #23 merged 26b107a1d4343d940c7dceeaa1af4d3c0c2de884, installed manager and V6.4 successfully; local health checks and historical diagnostics 4/4 PASS. V6.5 draft adds explicit --allow-recovery-worker for document_pipeline.py only. Default scope unchanged; do not enable the flag for unrelated releases. After QA and merge, refresh root-owned manager from exact reviewed commit before applying V6.5. This flag authorizes code installation, not automatic archive audit policy or publication.
