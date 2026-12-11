# Multitek Mechanic Hub — v1.1.0

**Auto Index rev.3 (development; QA and deployment required):** [Panduan automatic indexing dan laporan kegagalan](docs/AUTO-INDEX.md). Saat diaktifkan, PDF baru dari MANUAL BOOK diproses tanpa approval/publish manual. Riwayat rilis di bawah menjelaskan workflow versi lama.

[Lowongan kerja dan Traktir Kopi — konfigurasi, QA dan operasi](docs/JOBS-DONATION.md). v1.0.0 runbooks remain the stable manual library baseline; apply the v1.1.0 addendum for the separate jobs database.

Stable launch baseline: existing tested portal and Admin Center revision 2. Pre-rendering remains opt-in and disabled in the launch deployment; experimental PDF replacement work is not included. Content imports continue separately with explicit approval.

Portal kerja mekanik garment. Mobile-first, logo asli Multitek, menu ringkas dan pencarian manual lokal. Tidak memerlukan dependency npm.

## Dokumentasi administrator — v1.0.0

Mulai dari [Runbook produksi v1.0.0](docs/MECHANIC-HUB-RUNBOOK.md). Panduan operasional bahasa Indonesia:

- [Instalasi VPS baru](docs/VPS-INSTALL.md)
- [Migrasi VPS dan disaster recovery](docs/VPS-MIGRATION.md)
- [Operasional, backup dan maintenance](docs/PRODUCTION-OPERATIONS.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Audit dokumentasi dan bukti baseline](docs/DOCUMENTATION-AUDIT.md)
- [Acceptance dan regression test](TESTING.md)

Bagian rilis lama di bawah merupakan riwayat perkembangan, bukan perintah setup produksi terkini. Ikuti runbook v1.0.0 jika berbeda. Jangan commit kredensial, konfigurasi privat, database atau PDF asli.

## Preview
Node.js 22+. `git pull`, lalu `npm start` (localhost:8080). Atau VS Code Live Server seperti sebelumnya (port 2222). Gunakan HTTP lokal, bukan file://. `npm test` untuk pengujian.

## VPS / pencarian isi PDF (v0.3.0)

Lihat [VPS installation](docs/VPS-INSTALL.md). Mode utama membaca folder MANUAL BOOK secara rekursif melalui approval manifest, mengindeks isi per halaman dengan Poppler/Tesseract dan SQLite FTS5, serta menyediakan API katalog, pencarian dan PDF. Gunakan npm start, bukan Live Server, untuk API. Viewer membutuhkan backend Node.js di Linux; snapshot tidak dilayani.

## Online reader (v0.3.1)
Production uses Node.js + Python + Poppler on Linux. Direct PDF and static snapshot routes are disabled; the reader requests approved PNG pages only. Existing index works without migration. Live Server can preview layout only, not manual content. PNG saving/screenshots remain possible. Never serve library/pdfs via another proxy. Two concurrent renders, timeout 30s; add edge rate limits as needed. Existing export tool is legacy/offline only.

## Software Request
Nama awal dari screenshot: PM-1, JUKI Smart App, SM-300BD, YANO2017-7-11. Nama folder lain ditampilkan sebagai kategori, bukan diklaim sebagai nama aplikasi. Visual referensi resmi JUKI bersumber dari halaman produk/solusi dan masih perlu uji browser serta izin penggunaan sebelum peluncuran. Preview eksternal memiliki fallback. Screenshot SM-300BD dan YANO2017 belum terverifikasi; gunakan screenshot asli yang boleh dibagikan nanti. Katalog metadata saja; tidak ada URL file software. JUKI Smart App adalah aplikasi gratis produsen; dukungan teknis merupakan layanan terpisah. Jangan menawarkan distribusi tanpa hak atau menyiratkan afiliasi resmi.

## Versioning
SemVer. Update package.json, label versi, CHANGELOG dan tests pada perubahan. Tag setelah QA: `git tag -a v0.3.0 -m "Indexed manual search"` lalu `git push origin v0.3.0`. Rollback via git revert; snapshot library berada di luar Git.

## Berikutnya
- Impor koleksi manual aktual dan QA di VS Code, mobile dan desktop.
- v0.2.x: review metadata dan gambar, sinkronisasi folder publik Nextcloud.
- v0.3.0: error code terverifikasi; v0.4.0 parameter; v0.7.0 TosBot.

## Resumable indexing (v0.3.2)
Use `scripts/bulk_index.py` to build a separate staging index from an explicit approval manifest. Completed documents are committed individually; repeat the identical command after interruption. See VPS installation for commands. The production DB is never overwritten by this command.

## Continuous reader (v0.3.3)
Scroll through pages with on-demand PNG rendering, bounded image retention, zoom, page jump, and document-specific indexed keyword/code search. Search identifies matching pages and excerpts; image pixel-level text highlighting is not available. No schema migration or reindex is required. Original PDF routes remain closed.

## Full-viewport reader (v0.3.4)
Compact responsive toolbar, optional overlay keyword search and excerpts, fit-page/fit-width and focus mode. Defaults to fit page on desktop and fit width on mobile. No PDF streaming, database migration or reindex.

## v0.3.5 catalogue and search
24 items per catalogue page (client-side), brand/model directory, heuristic category/model labels, sorting, contextual consultation link. Technical search expands a small Indonesian/English synonym dictionary (exact codes remain exact). Visual watermark overlay, not embedded in images; homepage metadata, robots and sitemap. No migration or reindex.

Optional covers render at 360 px only when visible, one request at a time per browser; off by default. Viewer caches rendered PNGs in a 32 MiB / 100-entry RAM LRU. Every cache hit revalidates the approved source; raw PDFs remain unavailable. HTTP images remain no-store. No writable service directory needed.

## Technical Intelligence v0.4.0
The Error Code and Parameter Finder use `/api/technical` to retrieve existing FTS candidate pages and extract original table rows on demand using explicit header aliases and column count checks. Structured results are always unverified, preserve source header/row and PDF page, and leave absent fields absent; fallback shows indexed excerpts. This is not a validated error/parameter database, does not translate technical descriptions, and cannot reconstruct arbitrary scanned or multiline tables. No schema changes, new dependencies, or reindex. Previous `/api/search` remains compatible.

## v0.4.1 real-layout fallback
Recognize additional fault/parameter header aliases and repeated E-code rows or parameter range rows with explicit parameter context. Preserve unlabeled trailing cells as unlabeled evidence, never assume they are actions or factory defaults. Regression fixtures reflect JACK 1790G/1000Q6 extracted log snippets; actual full PDF pages still require visual review. No indexer changes.

## v0.4.2 multiline candidates
Recover immediately following description fragments by conservative column alignment for fallback error and parameter rows; preserve source context, do not assign shared troubleshooting cells or infer default values. Tests use the layout from JACK log excerpts. No database changes.

## v0.4.3 private admin center
Separate Python standard-library service on 127.0.0.1:8081, Basic authentication, SSH forwarding only, no public route. Monitoring of CPU load, RAM, mounted storage, web service, checkpoint, OCR missing pages, databases and backup list. Confirmed backup/publication of the full OCR snapshot, with mount, manifest fingerprint, source signatures, successful report, integrity and live-document preservation checks. See `docs/ADMIN.md`. No indexer changes. No remote Cloudflare Access configuration, approval editor, automatic indexing, rollback UI or visitor analytics in this release.

## v0.4.4 authenticated web admin
Optional `/admin/` gateway on existing public hostname; disabled by default. Cloudflare Access JWT signature, issuer, audience and expiry are verified at origin; admin Basic authentication remains required. Only fixed admin routes are proxied to loopback port 8081, with strict POST origin and size checks. See docs/ADMIN.md.

## v0.4.5 admin landing URL fix
After successful Access JWT validation, canonicalize exact `/admin` and `/admin/` landing URLs with query strings to `/admin/`. Never forward query strings or allow them on administrative API routes. Authentication and CSRF checks remain unchanged.

## v0.4.6 admin account settings
Change the administrator password in the authenticated dashboard, using the current password and a confirmed new password (8–128 characters as of v0.4.7). A private systemd StateDirectory stores a salted PBKDF2-SHA256 credential, initialized from the existing bootstrap password only when no credential file exists. No source or index changes. See docs/ADMIN.md for migration and recovery.

## v0.4.8 human technical verification
Admin can search production candidates, open the exact source page, edit fields, explicitly confirm and save or revoke a review. A separate technical-reviews.sqlite stores review records keyed by document ID, source SHA, page, type and normalized code. Public technical search distinguishes reviewed records from automated candidates; missing/changed sources suppress reviewed records. Review data is not a manufacturer certification and is not included in manual index backup. Back it up separately. No full index migration or reindex.

## v0.4.9 scheduled maintenance
Hourly read-only discovery compares approved paths with available live and bulk checkpoint signatures; new/changed PDF hashes are proposed without approval. Missing, invalid and unprocessed-baseline counts are explicit. Daily SQLite snapshots of the production and review DBs are retained for seven completed UTC dates in backup/scheduled; manual backups are untouched. Separate systemd timers, low priority, mount guard and dashboard summary. No automatic OCR of new files, approval or publication yet. See docs/ADMIN.md.

## v0.4.10 append-only incremental OCR
Approve up to 20 scanned new PDFs, build a separate staging copy of the full published index with OCR only for new unique documents, then explicitly request atomic publication with backup. Shared bulk lock, source SHA/stat validation, duplicate ledger, restart recovery and low-priority systemd worker. Original approval manifest and full OCR snapshot remain unchanged. Changed/missing files are not automatically replaced or removed. Install the incremental service/timer after updating; it waits for a confirmed batch. See docs/ADMIN.md.

## v0.4.11 privacy-conscious analytics and SEO
Optional local SQLite aggregates, no stored IP/session/cookie or raw free-text search. Counts requests/actions, not unique people; bots and repeated actions may count. Manual detail pages with server-rendered metadata and canonical URLs, catalog permalinks and dynamic sitemap based on published index. Source revision validated when opening a detail page. Activate via systemd drop-in documented in docs/ADMIN.md.

## v0.5.0 business conversion
Contextual WhatsApp consultation, company website referral, request categories, optional company/workshop in locally generated messages, browser-only favorites and recent documents, share links and aggregate conversion source analytics. Free access remains unchanged; click counts are not confirmed leads or sales.

The source-grounded reference assistant accepts a natural-language question, derives a bounded exact code or symptom query, prioritizes administrator-reviewed results, and returns up to six validated source pages. It uses the production index, no generative model or external API, and does not store free-text questions in analytics. No results means no technical conclusion. Generative LLM and CRM/TosBot synchronization require separate integration.

## v0.5.1 usability and conversion audit
Default lazy sequential cover previews with one retry, cover/title open the existing reader immediately on ordinary click while preserving canonical links. Covers pause while reader is open. Global search clears local favorites/recent filter; empty state links to prefilled manual request. More visible Multitek service identity and company links; direct SEO detail page includes cover and service links. No changes to OCR, authorization, or raw PDF access.

## v0.6.0 technician experience and business discoverability
Indonesian descriptive metadata labels for recognized CJK titles with original titles preserved; localized search aliases; company/service profile and share portal action; mobile catalog refinements; online app manifest (browser support varies, no offline PDF or service worker). Server-rendered directory/brand/model landing pages, stable hashed keys, canonical metadata, filtered catalog links and sitemap entries. Read-only index unchanged; explicit SQLite connection closing in manual CLI and legacy test. No fabricated portfolio, AI model, or CRM integration.

Private manual lead register in Admin Center: record received consultations, company/workshop, machine, need, source, status, follow-up date and minimal notes. No public lead endpoint, no automatic WhatsApp collection, no required visitor registration. Version-checked edits and deletion; separate database included in subsequent scheduled backup sets. No TosBot synchronization.

## v0.6.1 direct channel conversion
Direct WhatsApp, company website and YouTube links. Remove manual lead form from dashboard, retain existing data and backups. Optional message preparation.

## v0.6.2 desktop and catalog readiness
Fluid public/admin layouts above 900px, two-column manual catalog from 1600px, unchanged phone layout rules. Public catalog metadata requests are coalesced and cached against the current production SQLite revision; WAL/journal presence disables caching; page/source validation stays unchanged. Debounced search, directory redraw only on selection changes, retry for unavailable catalog, direct contact channels above SEO detail/directory content. No new service or OCR changes.

## v0.6.3 usability and customer acquisition review
Remove repeated footer CTAs and duplicated SEO contact sections, retain three direct channels in purposeful placements; mobile equal-width promotion buttons, one contextual contact group in help page, reviewed technical result consultation, localized SEO headings with original title preserved, and temporary production sitemap errors return 503. No registration, CRM or OCR changes.

## v0.6.4 content protection
Anonymous signed session cookie, per-document reading grants, per-session and network budgets, bounded query/render queues, shared rendering of identical pages and 128 MiB image cache. Server-side watermark MULTITEK | multitekindo.com on PNG pages and covers; requires python3-pil and fonts-dejavu-core, fail closed if missing. Screenshots remain allowed. Only enable MTK_TRUST_CF_IP=1 if loopback origin is exclusively reached through trusted Cloudflare Tunnel/local administration. No raw IP persisted by limiter; counters reset on process restart. Public SEO metadata/catalog remain discoverable, no claim of DRM or protection from distributed bots. Verify load before launch.

The controlled 100-user smoke test includes session creation, catalog retrieval, document grant and a PNG page for each visitor. Cold catalog coalescing supports up to 192 waiters. Reader branding remains visible in focus mode; original document attribution is unchanged.

## v0.7.0 restricted documents
Admin-only keyword classification over indexed text and metadata, manual hash locks, safe cover placeholder unless original cover explicitly approved, and invited member accounts with scrypt password hashes. Unclassified or incomplete OCR documents are restricted by default; run classification after full OCR and incremental batches. Public catalog metadata remains discoverable. Restricted images and evidence are enforced server-side, including cached renders and reviewed search results. No self-registration; members cannot access admin. Separate atomic policy/account files are included in future scheduled backups. No source OCR or PDF modification.

## v0.7.1 classification revision fix
Retain every classified OCR identity for each document ID/hash, including pilot production and full OCR checkpoint identities. Matches remain conservative across the same SHA. Admin shows public/locked counts and overlapping reason counts. Re-run classification once after upgrading to repair legacy overwritten identities. Unclassified and incomplete OCR remain restricted by default.

## v0.7.2 optional incomplete OCR lock
Admin can explicitly disable the extra incomplete OCR lock while saving keyword classification. Default remains strict for existing and new installations; unclassified, keyword-matched and manually locked documents remain restricted in both modes. Public search, viewer, cover and catalog use the same rule. Missing/partial page counts stay visible. Disabling the extra lock may expose sensitive content missed by OCR; review and manually lock such PDFs.

## v0.7.3 explicit sensitivity OFF mode
Saving an empty keyword list with administrator confirmation explicitly suspends all document sensitivity restrictions for the current and future published index. Keyword matches and checked revisions are reset; manual locks and account records are retained for reactivation. Missing/legacy policies remain fail-closed until explicit save. Nonempty keywords re-enable classification, manual locks and the saved optional incomplete OCR policy. Anti-scraping, watermark, raw-file denial, and admin authorization are unchanged. This mode intentionally makes sensitive documents publicly readable; use only when intended.

## v0.7.4 in-page search highlights
Word positions from Poppler bounding boxes, with on-demand bounded Tesseract fallback for a matched page. Normal PNG rendering and original file protection unchanged. Search arrows navigate word positions and then pages; coordinates may be unavailable on scans. One isolated highlight worker, bounded queue, existing session/document/search limits and access rechecks. Admin keyword saves use keyword/manual restrictions only; incomplete OCR is advisory, not an automatic lock. Legacy strict policy remains until administrator saves again. Unclassified documents stay locked in active mode.

## Performance tuning (v0.8.0)

Run `node scripts/load_smoke.js 10` (then 25, 50, 100) sequentially after tests and restart. Compare page, catalog, grant and session timings. Defaults 4 render workers and 128 MiB cache; optional systemd overrides MTK_RENDER_WORKERS=6 and MTK_RENDER_CACHE_MIB=256 after baseline. Keep access controls and no-store unchanged. No OCR reindex. Roll back overrides if failures or resource pressure occur. Loopback smoke is not a sustained internet capacity test.

See [Performance & Recovery](docs/PERFORMANCE-RECOVERY.md) for JUKI audit disposition and JACK API recovery.

Recovery import: see [Recovery import workflow](docs/RECOVERY-IMPORT.md). Review the plan and confirm its SHA-256 before import. No automatic public release.

## Private render disk cache (v0.8.2)

Enable with a systemd CacheDirectory=multitek-mechanic-render, CacheDirectoryMode=0700 and MTK_RENDER_DISK_CACHE_DIR=/var/cache/multitek-mechanic-render. Default disk cap 10 GiB (range 1–20); no cache if unset. Cache only watermarked images, check sources and access before serving. Increment MTK_RENDER_CACHE_EPOCH after renderer dependency/font changes. See docs/CACHE-IMPORT.md for operations and benchmark. Pre-rendering and admin cache telemetry are not implemented yet.

## Admin monitoring (v0.8.3)
Private status now separates full and incremental staging; recovery log and file counts, cache occupancy sampled every 20 seconds. No raw files exposed. Counts are not validation or hit rate. See `docs/CACHE-IMPORT.md` for administrator-only copy and reviewed batch workflow. Pre-rendering remains deferred.

## v0.8.4 opt-in pre-rendering pilot
A single low-priority in-process warmer for public covers and page 1, guarded by resource and OCR checks, with a non-evicting background cache budget and private monitoring. Disabled by default. See [Pre-rendering pilot](docs/PRERENDER.md) for current scope, review and rollback. Popularity ordering, admin control buttons and durable cursor remain deferred.

## Document Pipeline rev.4
See [deployment, recovery, registered downloads and quarantine/restore](docs/DOCUMENT-PIPELINE.md).

## Bulk Download Center rev.5 (draft)
See [bulk jobs, supported methods, security boundaries and QA](docs/BULK-DOWNLOAD.md).
