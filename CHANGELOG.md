# Changelog

## [6.8.1] — Production hardening / 2026-12-15

- Durable private completed-PDF staging after index contention; SHA-checked restore across worker restart and zero additional transfer bytes.
- Document route priority and explicit quoted PDF literal discovery; bounded same-host robots redirects with malformed policy hold.
- Host QA at b65035b: 71 Node + 147 Python tests and all cross-mount/adapter smoke gates PASS, including zero redownload. Production activation pending.
- See [maintenance and migration runbook](docs/RELEASE-V6.8.1-HARDENING.md). Automatic TLS recovery, multi-URL import and deeper dynamic discovery remain out of scope.

## [6.8.0] — Adaptive Download / 2026-12-15

- Auto/Deep fallback: conservative 16–64 KiB native ranges, durable verified checkpoints and bounded retry.
- Admin displays verified bytes, transfer speed and estimated remaining transfer; existing pause/resume controls retained.
- Existing PDF health gate, authorization policy and explicit Direct/aria2 behavior retained.
- Host QA: 71 Node and 144 Python tests, isolated ingestion/restart and all adapter smokes passed on f39a0d0. Real vendor canary at a79e8af advanced 212,992 verified bytes; full live vendor PDF completion remains unproven.
- Deployment acceptance pending. Multi-URL import, AI classification and external search integration are outside this release.

## [6.7.0] — Multilingual V1 / 2026-12-13
- Seven public UI locales and bounded technical synonym search, preserving exact fault codes and document access controls.
- Browser-dependent on-demand excerpt translation; full-page translation, complete dynamic/SEO/admin localization and adaptive OCR remain out of scope.
- PR #28: owner-provided 71 Node + 139 Python tests, 14 browser cases, 7 staging HTTP routes and 8 production asset checks PASS. Runtime deployed at 5260b92afe8d2af09f3d01922985df704dfdf5b2.
- Version alignment: public footer, admin header, all six target locale footer entries, package metadata and current documentation. No functional code or configuration changes. [Release notes](docs/RELEASE-V6.7.0.md).

## [6.6.2] — V6.6B / 2026-12-13
- V6.6A: public reader memory-only bounded blob cache, viewport priority and request cancellation (PR #25).
- V6.6B: scroll settling, bounded Retry-After retry and session page budget; network and access protections retained (PR #26). Host Node suite 69/69 PASS; production deployment verified by owner. Owner reports improved reading; residual rate limiting is possible.
- Version alignment only: public footer, admin header, package metadata and current documentation use v6.6.2. No runtime logic or configuration changes in the alignment commit.
- [Release notes](docs/RELEASE-V6.6.2.md). Earlier entries are historical, not deployment targets.

## Operational baseline V6.2 — 2026-12-12
- Production runtime c87f94076bf759fd5d011a3d83da79c28299a6fb (PR #19); QA 55 Node + 115 Python and five external adapter smoke PASS, deployment HTTP 200 and all Multitek services/timers active.
- Consolidated current installation, migration (including pipeline vault/control/config), maintenance, troubleshooting, queue semantics and release notes. Start at [docs/START-HERE.md](docs/START-HERE.md).
- Documentation-only revision; runtime and package 1.1.0 unchanged. Older Unreleased/pending entries below record historical stages, not the current installation target. V6.3 remains future work.

## [Unreleased] — Admin review rev.3.1
- Scroll directly to PDF preview and hide empty warning box.
- Optional MuPDF fallback for failed Poppler preview, with bounded rendering; no change to indexing decisions.
- Explicit authenticated original-file attachment for current failure reports, bounded to 32 MiB and verified source fingerprint. No public raw route, source edits, or automatic release. QA and deployment pending.

## [Unreleased] — Auto Index rev.3
- Opt-in automatic approval, OCR, saved-policy classification and atomic publication of new PDFs.
- Persistent three-attempt document retry with 120/240-second backoff, source-specific holds and continuation of other candidates; infrastructure failures remain fail-closed.
- Admin rev.3 shows real automatic mode, failure reports and authorized bounded PNG preview; review decisions never delete original PDFs.
- Revalidate latest saved policy before publish and serialize policy writes with publication. See [Auto Index operations](docs/AUTO-INDEX.md). QA and production deployment pending.

## [1.1.0] — jobs and voluntary developer support (pending QA/deployment)
- Public job list and immediate no-account posting, optional sanitized poster up to 10 MiB input.
- Persistent posting-only anti-spam controls, admin moderation and block reports, configurable HTTPS donation link. Separate bounded SQLite store, included in daily backups. No changes to manual index or existing access rules.
- See docs/JOBS-DONATION.md for activation, limits and acceptance.

## Documentation revision — 2026-12-11
- Consolidate v1.0.0 operational runbook, fresh VPS installation, offline migration/rebind and disaster recovery, troubleshooting and final acceptance. Historical feature notes explicitly subordinate to current runbook. Documentation only; no runtime, database, systemd or release version change.

## [1.0.0] — 2026-12-11
- Stable launch baseline: searchable garment machine manuals, watermarked reader, document access controls, technician accounts, engineering tools and business contact links.
- Admin Center revision 2: separate sidebar screens, reviewed incremental publication, bounded database backups, guarded index restore, historical keyword drafts and root-only configuration snapshot helper.
- Owner acceptance: all eight browser checks passed. Server check: SQLite quick_check OK, six services/timers active, public HTTP 200, 3,984 indexed PDFs / 170,742 pages (879 incomplete pages). Counts describe the launch baseline, not permanent limits or OCR accuracy.
- Release-only metadata changes; no new runtime logic, database migrations, service configuration, or privileges. Keep pre-rendering OFF at launch. Experimental v0.8.5 replacement branch and remaining recovery imports are deferred.

## [0.8.4] — development
- Opt-in, single-task low-priority public cover and first-page cache warming using existing renderer and source/access checks. Pause for resource pressure, OCR or foreground traffic.
- Non-evicting background budget and private, freshness-checked progress monitoring. Control via systemd; no new public routes or database changes. Popularity ordering, UI controls and durable cursor deferred. Tests added; deployment pending review.


## [0.8.3] — 2026-12-11
- Private Admin Center distinguishes production, full OCR and incremental staging; direct navigation to incremental publication. Disable full publication button when production count exceeds full snapshot.
- Read-only bounded recovery and disk-cache inventory, recent JACK model and terminal summary, cached 20 seconds. No public metrics endpoint or automated publication; hit-rate telemetry and pre-rendering remain future work.

## [0.8.2] — 2026-12-11
- Optional private bounded disk cache of watermarked pages, SHA-256 integrity, eviction and source/access revalidation. Cache key includes document SHA, page count, source signature and renderer fingerprint; safe reuse across append-only publication and restart. Default disabled. No public cache endpoint.
- Administrator-only reviewed recovery copy helper; regular importer still performs validation and queueing. No auto-publication.

## [0.8.1] — 2026-12-10
- Reviewable recovery import plan (max 20 PDFs), SHA-256 approval, append-only atomic import, scoped duplicate detection and optional approved OCR queue. Never replace indexed or reserved paths; no automatic publication.
- Add ready incremental staging to sensitive-document review and enforce classification before incremental publication when protection is enabled.

## [0.8.0] — 2026-12-10
- Render Poppler RGB raster directly into the watermark pipeline, avoiding intermediate PNG compression; external watermarked PNG, source checks and access controls unchanged.
- Bounded settings MTK_RENDER_WORKERS (2–8, default 4), MTK_RENDER_CACHE_MIB (64–512, default 128). Loopback load smoke accepts 1–100 sessions with per-stage timings. No OCR change or persistent disk cache.

## [0.7.4] — 2026-12-10
- In-page keyword marking and navigation using protected coordinate endpoint; OCR fallback on selected matching pages only. Simplify admin keyword policy to stop locking unrelated partial OCR documents after explicit save.

## [0.7.3] — 2026-12-10
- Saving empty keywords explicitly suspends all document sensitivity restrictions; retain manual lock records for reactivation. Apply the same mode to catalog, cover, reader and public OCR search. Preserve anti-scraping and raw-file protection.

## [0.7.2] — 2026-12-10
- Make incomplete OCR locking an explicit admin option with safe default; retain keyword, manual and unclassified locks. Show incomplete page counts and saved mode; cover/viewer and public search share the policy.

## [0.7.1] — 2026-12-10
- Fix production/checkpoint classification collision for identical PDF IDs and hashes with differing OCR configurations. Preserve all checked identities and show lock reason counts. Rerun keyword classification after upgrade.

## [0.7.0] — 2026-12-10
- Admin keyword and manual document locks, fail-closed unclassified OCR, safe cover placeholders, invited member accounts, server-side restrictions on pages and technical evidence, access-file backups.

## [0.6.4] — 2026-12-10
- Signed anonymous reading sessions and document grants, rate budgets by session and trusted network, bounded work queues and same-page coalescing, server-rendered Multitek watermark, aggregate denied-request analytics. No OCR changes.

## [0.6.3] — 2026-12-10
- Remove duplicate footer and SEO channel buttons, simplify contact page, improve mobile CTA grid, reviewed-result consultation and temporary sitemap failure handling.

## [0.6.2] — 2026-12-10
- Fluid desktop public/admin layout, wide-screen two-column catalog, metadata revision cache, debounced filtering, retry and more visible direct channels on SEO pages.

## [0.6.1] — 2026-12-10
- Prioritize direct contact and remove manual lead form from dashboard.

## [0.6.0] — 2026-12-10
- Indonesian descriptive labels preserving source titles, discoverable brand/model directory and filtered catalog links, mobile refinements, app manifest, Multitek services profile and share portal. Explicit SQLite closing in CLI and legacy test. No OCR/schema change.
- Private manual lead register, pipeline status, follow-up date, source, optimistic edit/delete checks and scheduled backup inclusion.

## [0.5.1] — 2026-12-10
- Default automatic cover previews; click title/cover to read directly while retaining canonical links, pause cover queue while reading and retry failed preview once.
- Improve Multitek brand/service visibility, catalog empty state, global search reset and SEO landing pages.

## [0.5.0] — 2026-12-10
- Brand positioning, contextual consultation and manual requests, company referral, favorites and recent documents, sharing, aggregate conversion source metrics.
- Source-grounded reference assistant with natural-language rule extraction, exact-code search, reviewed evidence priority, source validation, and explicit no-result fallback. No external LLM or credential required.

## [0.4.11] — 2026-12-10
- Aggregate visitor activity, manual/brand/model counts, technical code/no-result counts and WhatsApp clicks; private admin report. Server-rendered manual detail URLs, canonical metadata and dynamic sitemap. No changes to OCR or raw-PDF access.

## [0.4.10] — 2026-12-10
- Admin approval and queued incremental OCR for new PDF batches, separate staging and explicit publication with backup, deduplication ledger and dashboard progress. Worker waits for full OCR publication and uses shared bulk lock. Changed/missing files remain manual review.

## [0.4.9] — 2026-12-10
- Hourly source discovery and daily scheduled SQLite backup of production and technical reviews, independent of running OCR. Report pending baseline and unapproved candidates; dashboard summary, seven-day scheduled retention and timer units. No automatic approval, indexing or publication.

## [0.4.8] — 2026-12-10
- Human technical review editor, authenticated search/save/revoke routes, separate revision-bound review database, and distinct public reviewed results. Preserve automatic candidates and prevent stale source records from appearing. No indexer changes.

## [0.4.7] — 2026-12-10
- Set administrator password minimum to 8 characters in UI and backend, retain 128-character maximum, existing hashing and Cloudflare Access. Regression test covers 7-character rejection and 8-character acceptance.

## [0.4.6] — 2026-12-10
- Admin account password change protected by existing Access JWT, Basic authentication and POST origin checks; persistent salted PBKDF2-SHA256 hash in private systemd state directory. New password takes effect without service restart. Regression tests.

## [0.4.5] — 2026-12-10
- Fix Access login return URLs containing tracking query parameters on the exact admin landing path; redirect to canonical `/admin/` after JWT validation. Keep administrative API paths strict and add regression assertions.

## [0.4.4] — 2026-12-10
- Optional same-host `/admin/` gateway, fail-closed Cloudflare Access JWT validation and retained backend Basic authentication. Fixed route allowlist, CSRF validation, no-store, local SSH fallback. No indexer changes.

## [0.4.3] — 2026-12-10
- Separate loopback-only authenticated admin dashboard; monitoring of server, checkpoint, OCR and snapshots; guarded backup and full-index publication with explicit confirmation. Private SSH tunnel deployment and regression tests. Public server does not serve admin files. No indexer changes.

## [0.4.2] — 2026-12-10
- Recover wrapped descriptions in fallback table rows by column alignment, preserve continuation lines, stop at the next numbered row, and warn about potentially shared action cells. Regression fixtures for JACK E-013 and parameter 40. No indexer changes.

## [0.4.1] — 2026-12-10
- Recover conservative table candidates on split-header and continuation pages, including repeated E-code rows and numeric parameter/range rows. Mark unlabeled cells explicitly; do not infer default or remedy. Regression tests based on actual JACK extraction snippets.

## [0.4.0] — 2026-12-10
- Technical table candidate extraction on demand from existing indexed pages, separate Error Code and Parameter result cards with explicit unverified status, original header/row, source page and fallback excerpts.
- Exact code matching and bilingual query expansion retained; no inference of missing values. No schema changes or indexer modifications. New read-only `/api/technical` endpoint and fixture tests.

## [0.3.5] — 2026-12-10
- Brand/model directory, 24-item client-side pagination, heuristic classification, filters, sorting and consultation links.
- Optional lazy cover preview (360 px) and bounded 32 MiB RAM render cache with source revalidation.
- Bounded synonym expansion for technical search, exact code matching retained; visual watermark overlay and homepage metadata/robots/sitemap. No indexer changes or schema migration.

## [0.3.4] — 2026-12-10
- Full-viewport responsive reader with compact toolbar, focus mode, fit-page / fit-width, and optional search/excerpt overlay. Search closes after successful match and leaves compact navigation. Preserve relative page anchor when images load or layout changes. No changes to backend/indexing.

## [0.3.3] — 2026-12-10
- Continuous scroll reader with page placeholders, sequential lazy loading, bounded nearby image retention, zoom, page jump and retry.
- Search within the currently opened approved document using existing page text/OCR index, matching page navigation and excerpts; no pixel-level text highlighting.
- No DB schema changes or original PDF endpoint restoration.

## [0.3.2] — 2026-12-10
- Resumable staging index with durable per-document checkpoints, approval/config fingerprint, source signature verification, directory-wide bulk lock and compatible complete-page reuse from previous SQLite snapshot.
- Refuse live DB target, empty approval or unmounted storage; retain checkpoint on document failure, publish staging only after all approved entries are processed and quick_check passes. Inventory resume not implemented.
- Tests for interrupted indexing, reuse, changed manifest, failure and live DB protection.

## [0.3.1] — 2026-12-10
- Online reader renders one approved PDF page on the server using Poppler; no direct PDF/static snapshot routes, page navigation and zoom, maximum two concurrent renders.
- Progress lines on stderr for inventory and indexing; JSON reports on stdout unchanged. No durable checkpoint/resume yet.
- Existing SQLite schema and source paths unchanged; no reindex required for reader. PNG images can still be saved or captured.

## [0.3.0] — 2026-12-09
- Direct read-only recursive manual source with explicit SHA-256-bound approval inventory, private SQLite FTS5 page index and SHA-256 dedup/reuse.
- Poppler text extraction, optional Tesseract fallback, evidence search with brand/model filter and page links for error/parameter tabs.
- Same-origin API, bounded subprocess concurrency and direct approved PDF streaming with range support and changed-file rejection.
- VPS dependencies, security and validation instructions; Python unit tests. No live VPS connection or corpus accuracy benchmark yet.

## [0.2.0] — 2026-12-09
- UI portal mekanik ringkas, enam menu, logo asli Multitek, search-first, mobile layout.
- Manual library memakai snapshot file PDF koleksi sendiri, tanpa link-out produsen; viewer dan unduh.
- Generator export folder publik yang disetujui, hash dedup, filter PDF dan katalog lokal. Nextcloud live belum dihubungkan.
- Software Request: empat nama dari inventaris, kategori terpisah, tombol WhatsApp, dua referensi visual JUKI dengan fallback.
- Kalkulator dipertahankan; belum ada error code/parameter terverifikasi.
- Dokumentasi pengujian, versioning, keamanan dan staging.
- Belum dilakukan QA browser atau test runtime commit ini.

## [0.1.0] — 2026-12-09
- Fondasi portal, katalog tautan awal, kalkulator, konsultasi dan preview Node.

## [Unreleased] — Document Pipeline rev.4
- QPDF health gate, conservative normalization, review-only structural reconstruction, persistent retries and verified quarantine/restore.
- Root-owned registered HTTPS downloader and private Admin Recovery Center; one-time HIKARI audit migration.
- Isolated QA and production acceptance required before activation.

## [Unreleased] — Bulk Download Center rev.5
- Authenticated bulk download jobs: direct PDF, HTML and nested sitemap discovery, persisted status, pause/resume/cancel, bounded retries and verified rev.4.1 ingestion.
- Strict public HTTPS/DNS scope and access-denial handling; isolated HTTrack/Wget/Scrapy/Playwright discovery and aria2 verified remote-range resume cache, all seven methods pending combined host QA.

## [Unreleased] — Intelligent Download Engine v6
- Initial evidence-based tool selection, early discovery adapter, crawl priorities, per-host discovery performance history and root-reviewed vendor profiles.
- Bounded adaptive batches and fast timer; retain a single state writer, publication locks and recovery priority. Resource pressure gates new bulk work.
- Additive job migration, analysis and effective item throughput, bounded authenticated JSON report export. No production deployment before host QA.
