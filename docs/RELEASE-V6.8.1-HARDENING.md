# V6.8.1 — production hardening candidate

Baseline: accepted tag v6.8.0, commit 8263f2e1fbd89d724b0dda0304e1bab288f888bf. This document describes candidate behavior, not evidence of production activation.

## Observed production reports (15 Dec 2026)

- SUPUMOTOR job 99f1be820fbb4e62b0351ecb37ab0037: 60 events; 22 imported, 1 PDF review, 0 pending, 27 curl-28 events, 2 SHA mismatch events, 6 Index busy events. Report byte deltas total 46,608,042; 14,325,808 on Index busy events (not necessarily all redundant wire bytes). One PDF of 6,289,331 bytes was recorded on two waiting events and one imported event. The second uploaded report is an identical snapshot, not a second job.
- QIXING-GROUP job 1f90b85a96a54f5b89f6ef0e70b1f11a: 108 events, 100 page outcomes, 5 retries, 1 failed, 1 blocked browser attempt, 1 sitemap 404, 177 pending pages, 0 imported. Browser probe had curl-28 timeout; HTTP 500 also observed. Existing MAX_PAGES=100 reached; no claim that pending pages are PDFs.
- ZOJE job 77291cf1408344b3a2706968ff014b9c: blocked at robots TLS curl 60, zero bytes, one pending seed. Host diagnostic: leaf only, missing Xcc Trust OV SSL CA intermediate. Owner verified issuer from Certum repository against existing Ubuntu root and verified HTTPS response using a strict Python SSL context. Separate robots probe: /robots.txt 301 to /, then HTML 200. Hold crawling: this is not a valid robots document. No authorization to bypass.
- FENGGUANJIA: v6.8.0 canary added 212,992 verified bytes, no complete live vendor PDF claimed. Keep adaptive cache and retry safety unchanged.

## Candidate changes

- On publication contention after successful normalization, store original completed PDF with exact job ID, requested URL, final URL, method, byte size and SHA-256 in an atomic, root-private directory within existing bulk-transfer-cache. Restore into unprivileged scratch via checked copy before any network access, normalize again, and publish with existing index guard. STAGED_PDF event records zero additional download bytes. No new indexing daemon or database migration. A crash before durable staging may still require a new transfer.
- Commit queue advancement before removing durable cache; existing cancel/terminal cleanup and root-only interrupted staging cleanup. Never bypass review or overwrite a protected file.
- Rank actual document routes before generic product navigation; parse only quoted, explicitly present PDF URLs in inline scripts/onclick. No execution of scripts by this parser; existing scope, DNS, authorization and robots gates still apply. This is not proof that QIXING links will be found.
- Follow bounded same-host HTTPS robots redirects, refuse HTML, unexpected content type, invalid encoding and obvious non-policy responses. Explicit 404/410 retains existing handling. No TLS bypass and no automatic CA installation. ZOJE remains blocked until vendor fixes TLS and robots or authorizes another source; direct HTTPS TLS recovery in production is not implemented here.
- Keep engine state schema 6 for compatibility. No reset of jobs, records or range manifests. Multi-URL UI, automatic TLS intermediate recovery and browser detail discovery remain separate work; do not represent as shipped.

## QA, deployment and recovery

1. Isolated exact-commit QA using deploy/qa-bulk-download.sh; no vendor access or dependency installs. Require all legacy Node/Python and real-tool smoke gates plus V681 COMPLETE STAGING / INDEX BUSY / RESTART / ZERO REDOWNLOAD: PASS. Synthetic network data with actual PDF tools; not a live vendor completion.
2. After test, align version metadata, verify exact tested tree after merge. Deploy only via reviewed root-owned deploy/deploy-manager.py using --old, --tested, --target and --apply. Keep hub active; drain worker rather than force-stop, verify backup and module bytes, health and first completed worker cycle.
3. Fresh installation: use existing repository install scripts and module inventory, no new package or service unit required by this candidate. Upgrade existing deployments with deploy-manager. Never copy private credentials to Git.
4. Migration: stop scheduling; allow active worker to finish; backup manual root, catalog database and inventory, private vault including state.json, originals, candidates, bulk-transfer-cache and control data; preserve ownership and permissions, verify mount and SHA before activating timers. Keep root-owned existing settings and systemd configuration according to existing repository deployment docs. A backup of source alone does not include document state.
5. Rollback: before activation use deployment-manager code rollback; after activation do not overwrite live state with a stale snapshot. Verify worker/queue first; preserve valid downloads. Do not restore old runtime over new staged jobs without explicit compatibility review. Keep existing tag immutable.
6. After release, SUPUMOTOR: do not repeat finished job; inspect existing Q2 review. QIXING: preserve old report; if page budget exhausted, one new authorized narrowed catalog job can test revised discovery. ZOJE: retain blocked job pending vendor policy. FENGGUANJIA: existing adaptive path unchanged. Record new event outcomes and separate old report history from post-deploy metrics.
