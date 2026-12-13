# Release v6.6.2 (V6.6B) — version alignment

13 Desember 2026. Single source of truth: GitHub `main` setelah review/merge.
Canonical product version: `6.6.2` (V6.6B). Public footer and Admin Center display `v6.6.2`, package metadata `6.6.2`. Proposed GitHub Release tag: `v6.6.2`, pointing to exact merged alignment commit, not the old V6.5 tag. Publish only after host QA and alignment deployment verification; do not move an existing tag.

## Verified runtime baseline
- Deployed V6.6B: `71bb3357069b7c3aa09e8233e774694e499868a3` ([PR #26](https://github.com/multitek-indo/mekanik.multitekindo.com/pull/26)).
- Tested candidate: `8b8b042046ae636a197e2afe2aad768f5b7a0416`, same tree.
- Host QA: Node v22.22.1, reader 11/11, guard 7/7, full Node suite 69/69. Owner-provided deployment: local/public JS hash matches, guard file hash matches, Hub-only restart, local smoke 1/1 (617ms total, 308ms page), no failed units. Owner reports improved browser reading; not proof that all rate limits disappeared.
- Previous runtime rollback: `7bb61a2ed85f8c14118b875cf59a195ef6fa86c1`.

## Alignment scope and QA
Only public and admin HTML version text, package.json version field, and Markdown reference documentation change. No functional code, scripts, dependency ranges, environment, database/schema, systemd, Cloudflare, PDF, worker or cache changes. Keep historical feature/module/schema version numbers intact. Compare both HTML files byte-for-byte after reversing exact version label substitutions; compare parsed package.json after reverting version. Verify complete allowed diff. Run npm test in an isolated checkout. Public Node static file and Python admin HTML are read from disk per request; no service restart is required for this alignment. Existing tabs reload to show label. Verify local/public HTML, authenticated admin header in browser, unchanged Hub/Admin PID and active services. Do not print or change secrets. Roll back only code to previous commit on a clean tree if required.

## Release record
The alignment commit and tag must be resolved from the reviewed PR and verified after deployment; do not claim a published release before GitHub shows it. Production configuration and private data are not part of the Git release. No fresh install or disaster recovery acceptance is implied.
