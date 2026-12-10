# Private Admin Center — historical release notes (v0.4.3 onward)

> Historical instructions below describe behavior at their respective versions. For v1.0.0 use [Production Operations](PRODUCTION-OPERATIONS.md), [Admin rev.2 recovery](ADMIN-RECOVERY.md), and [saved-rule publishing](ADMIN-SIMPLE-WORKFLOW.md). Manual/prepublication backups now retain five; daily sets retain seven. Current publish is one confirmation, not typed PUBLISH or re-entered keywords. Empty keyword draft is not OFF. The current guarded index restore UI supersedes historical manual-only restore guidance.

This service binds only 127.0.0.1:8081. Do not add a public Cloudflare tunnel route, reverse proxy, firewall opening, or port forward to it. Basic auth is transported inside an authorized SSH tunnel. Cloudflare Access is not configured here.

Install as root after updating and testing the repo:
~~~bash
cd /home/mekanik/mekanik.multitekindo.com
if [ ! -e /etc/multitek-mechanic-admin.env ]; then
  (umask 077; printf 'MTK_ADMIN_PASSWORD=%s\n' "$(openssl rand -hex 32)" > /etc/multitek-mechanic-admin.env)
fi
chown root:root /etc/multitek-mechanic-admin.env
chmod 600 /etc/multitek-mechanic-admin.env
install -m 0644 deploy/multitek-mechanic-admin.service /etc/systemd/system/multitek-mechanic-admin.service
systemctl daemon-reload
systemctl enable --now multitek-mechanic-admin
systemctl status multitek-mechanic-admin --no-pager
ss -ltnp 'sport = :8081'
~~~
Read the password privately with sudo cat /etc/multitek-mechanic-admin.env; never paste it in chat or logs. Use your existing authorized SSH account from your laptop:
~~~bash
ssh -N -L 127.0.0.1:8081:127.0.0.1:8081 USER@SSH_HOST
~~~
Open http://127.0.0.1:8081 with username admin and generated password. Keep the SSH tunnel open. Use the same local port (Host allowlist). Close the tunnel to end remote access. Do not use public HTTP.

The dashboard polls every five seconds. A checkpoint is not proof that a worker is still running. Backup and publish are disabled while the full checkpoint exists; backend also takes the bulk index lock. Publishing requires the completed full-ocr-stage.sqlite and successful full-index.json from the existing indexing command. It verifies manifest fingerprint, complete approved paths, signatures, totals, SQLite integrity, preservation of live doc ID/SHA, and backs up the live DB before atomic replacement. Do not run legacy index or manual promotion concurrently. Source files must remain unchanged. Review search samples and OCR quality before confirming PUBLISH. Backup is local on the same disk. Manual rollback is a separate maintenance operation; no rollback button or arbitrary path endpoint. Approval changes, visitor analytics, auto-indexing and Cloudflare Access are future work.

Stop/disable only the admin service if needed; the website and current indexing remain independent.

## v0.4.4: optional HTTPS web admin
The earlier SSH-only instructions remain the default. To enable web access, first create ONE Cloudflare Access self-hosted application covering both `mekanik.multitekindo.com/admin` and `mekanik.multitekindo.com/admin/*`, with an Allow policy restricted to your exact admin email(s) and no Bypass. Keep the existing tunnel pointing to 127.0.0.1:8080. Never expose 8081. Enable HTTPS redirects and disable caching for admin paths. Copy the application AUD and team domain from Cloudflare. Append the following to /etc/multitek-mechanic-hub.env (replace placeholders):
~~~bash
MTK_ADMIN_WEB=1
MTK_CF_TEAM_DOMAIN=https://YOURTEAM.cloudflareaccess.com
MTK_CF_ADMIN_AUD=YOUR_64_HEX_APPLICATION_AUD
~~~
Restart public and admin services. Open https://mekanik.multitekindo.com/admin; Access login then existing Basic login. Origin rejects missing/invalid JWT even if the edge policy is wrong. Confirm unauthorized requests cannot reach status/actions and public homepage remains open. SSH fallback remains available at http://127.0.0.1:8081/ through SSH forwarding. No password or JWT should be pasted in chat. Disable MTK_ADMIN_WEB and restart public service to close web admin. Long publication may exceed proxy/edge timeouts; inspect DB status and backups before retrying. Cloudflare configuration is manual, not performed by this code.

## v0.4.6 password change
Install the updated systemd unit and daemon-reload before restarting admin. Existing MTK_ADMIN_PASSWORD initializes /var/lib/multitek-mechanic-admin/password.json only on first start. The hash takes precedence on all later starts. After confirming a new password works and the credential file exists, remove the old MTK_ADMIN_PASSWORD line from /etc/multitek-mechanic-admin.env (keep the file) and restart admin to clear the bootstrap environment. Do not display or share passwords. If locked out, root can stop admin, set a fresh strong bootstrap password in the protected env file, move the credential file to a root-only backup directory, restart and change the password through the dashboard. Never delete the hash before configuring recovery. Protect backups of credentials. Cloudflare Access login remains independent.

## v0.4.8 technical verification
Open Verifikasi teknis, search using exact brand and optional model, inspect source image, edit only supported fields and check the confirmation box before saving. Revoke or edit from reviewed results. Records bind to exact document ID, SHA and page. Review database is technical-reviews.sqlite beside manuals.sqlite; keep separate SQLite backups. Existing backup/publication buttons operate only on the manual index. Do not use review as certification or safe operating advice. Only production docs are reviewable; full staging is not exposed.

## v0.4.9 scheduled maintenance
Install deploy/multitek-mechanic-{scan,backup}.{service,timer} in /etc/systemd/system, daemon-reload and enable both timers. Scan hourly; backup at 02:30 server local time (plus up to 5 minutes). Start services manually for first run if desired. Scan report: inventory/maintenance-scan.json. It detects unapproved paths, missing approved paths and changed signatures where a baseline exists; pending baseline is not a change verdict. The scan does not rehash unchanged approved files. No manifest edits, automatic OCR or publish. Backup uses SQLite online snapshot for manuals.sqlite and technical-reviews.sqlite if present, in backup/scheduled/YYYY-MM-DD (UTC); copies are individually consistent, not a cross-database transaction. Keeps seven successful daily sets, never prunes manual backups; 2 GiB free-space reserve plus estimated copy sizes. Backup is local and does not include PDFs or passwords. New files must be approved and a subsequent staging build prepared separately after the current OCR run.

## v0.4.10 incremental OCR
Install deploy/multitek-mechanic-incremental.{service,timer} into /etc/systemd/system, daemon-reload and enable --now the timer. It checks the queue every two minutes when idle. The full initial stage must have completed and been published into manuals.sqlite, retaining bulk_meta and bulk_done. Scan for new files, select up to 20 exact paths in the dashboard, confirm rights and approval; worker checks hashes and source signatures, appends only to a staging copy, and records duplicates without public duplicates. Inspect ready batch statistics before a separate PUBLISH confirmation. Worker validates base/stage signatures and new source hashes, backs up live and replaces it atomically. A stopped build restarts from the base copy, not per-document resume. Failed/discarded batches can be approved again after rescan. Existing source changes/removals require a separate maintenance workflow. Initial full manifest is immutable. Scheduled backup remains same-disk; retain independent off-site copies. Do not run legacy index/publish commands concurrently.

## v0.4.11 analytics activation
Create /var/lib/multitek-mechanic-analytics owned by mekanik:mekanik, mode 0700. Add a public-service systemd drop-in with Environment=MTK_ANALYTICS_DB=/var/lib/multitek-mechanic-analytics/events.sqlite and ReadWritePaths=/var/lib/multitek-mechanic-analytics. Reload and restart public and admin services. Requires Node 22 with node:sqlite support; if unavailable analytics degrades silently, public routes still work. No personal identifiers or raw free-text are stored by this feature; only aggregate labels from catalog, bounded technical code patterns and fixed events. It does not alter existing infrastructure logs. Counts are not unique visitors; client events can be blocked or spoofed, and global write caps may drop events. Retention is 90 calendar days on subsequent writes. Analytics database not included in existing scheduled backup. SEO sitemap lists indexed metadata, detail route checks source before returning HTML, no raw PDF routes. Sitemap falls back to homepage if index unavailable. Google indexing/ranking is not guaranteed.

## v0.5.0 conversion and reference assistant
No new service or credential is required after analytics activation. Portal favorites and recent document IDs are stored only in the local browser (up to 100 each). WhatsApp messages are prepared in-browser, not automatically sent; the optional company/workshop field is not saved in the portal. Attribution counts clicks and shares, not unique visitors, received messages, customer records or revenue. Reference assistant accepts POST JSON under the same public origin, uses the existing bounded Python query worker and only the production index, returns up to six source-validated references. It is rule-based retrieval, not generative LLM; no model provider, AI credentials, or automatic diagnosis. Keep existing indexing running. Full OCR publication remains a separate explicit action.

## v0.6.0 lead register and discovery
No new systemd service is required. Admin Center > Calon customer: add actual received consultations manually, set source, status and follow-up date; use Muat daftar customer to load records. Keep personal contact information in the existing communication channel, do not store sensitive data. Records are private behind existing Access/Basic/CSRF checks. business-leads.sqlite is stored beside the manual index and included in subsequent successful scheduled daily backups. A completed same-date backup is not overwritten; deleted records may survive in older backups. No automatic reminders, CRM synchronization, or inference of conversions from analytics clicks. The web manifest provides online shortcut metadata; browser installation support varies and offline PDF caching is not enabled. Directory pages are based on published metadata and do not certify model identity or rights. Portfolio and generative AI are not supplied without verified business assets and configured provider.

## v0.6.1 direct channels
Manual lead UI and endpoints retired. Existing business-leads.sqlite and backups are preserved. Outbound clicks are best-effort aggregate events, not received messages or conversions. No automatic messaging.

## v0.6.4 content protection deployment
Install python3-pil and fonts-dejavu-core using apt and verify /usr/bin/python3 can import PIL before restarting. MTK_TRUST_CF_IP=1 is only appropriate when public service remains bound to loopback and only trusted Cloudflare Tunnel/local admin can reach it; the header is otherwise ignored. Do not expose port 8080 directly. Session cookie is anonymous, HttpOnly, Secure in production, SameSite=Lax, 24h; document grants 30m, renewed by viewer. Rate counters are bounded in memory, reset at restart; no raw IP persisted by this feature. Full-size PNGs and cover thumbnails are watermarked, no raw PDF route. Public catalog metadata remains available for search and SEO. Shared IP allowances are deliberately higher; distributed bots and screenshots cannot be completely prevented. Initial settings are not an SLA. Run scripts/load_smoke.js against loopback during a controlled test, not public internet. Avoid blanket Cloudflare challenge/rate limits on all routes; preserve SEO. Browser must support cookies; no account required.

Run the 100-user smoke test once in a low-traffic period; its synthetic sessions consume the local network's issuance budget for the current 10-minute window. Repeat after the full collection is published to include more distinct documents. Use actual elapsed times and error counts to tune capacity; a test with seven PDFs is not a full-collection benchmark.

## v0.7.0 restricted access
Before sharing the new release, visit Admin Center > Dokumen terbatas & akun teknisi, load documents, set keywords and classify. Until classification, all indexed files remain locked to the public; no default member account. Classifier scans production, completed staging and committed checkpoint rows (read-only); rerun after full or incremental indexing. New/changed/unclassified and incomplete OCR documents fail closed. OCR is not a perfect classifier; check sensitive documents manually, add English/other language keywords and explicitly lock by SHA. Public shows title and safe generated cover; approve real cover only after inspection. Manual unlock does not override a keyword match. All member accounts can read all restricted docs, separate from admin. Password reset/disable/delete invalidates sessions; restart logs members out. JSON files document-access.json and member-accounts.json are mode 0600, read-only to public service and included in future scheduled backups; keep these backups private. No new service. Initial smoke test should be repeated after classifying and publishing. No guarantee against screenshots or authorized copying.

Public technical searches build a temporary allowlist before FTS ranking/limits; outgoing evidence and image delivery are checked again against current policy. Catalog annotations cached by policy and index revision. Classification identity includes OCR configuration. Load smoke exercises only public documents; run after classification.

Invited-account login is limited per anonymous session/network and per existing username (12 attempts per ten-minute window, cleared on successful login); this and active sessions are memory-resident. A blocked username may temporarily be unable to log in. Administrator review still requires inspecting the original source via trusted storage or an invited account, not assuming that an original cover is safe. Existing browser copies cannot be revoked.

## v0.7.1 classification repair
After upgrade, load the saved keywords and select Simpan keyword & klasifikasi ulang. Previously classified identities could be overwritten by the same PDF in the full OCR checkpoint with a different extraction configuration. Both identities are now retained and checked consistently by admin, viewer and public technical searches. Reason totals can overlap. A keyword match from any scanned revision still locks the same SHA. Manual and incomplete OCR locks remain intact. No index rebuild is needed.

## v0.7.2 optional incomplete OCR lock
Load the saved policy, uncheck Kunci juga dokumen dengan OCR kosong/parsial only if accepting that OCR may miss sensitive text, then save keyword & classify. Classified nonmatching and non-manually-locked documents become public even if partial. New/unclassified PDFs and all keyword/manual locks remain restricted. Re-enable at any time by checking the option and saving classification. No OCR rebuild. Prefer manual review of incomplete documents containing schematics; the safe default is checked.

## v0.7.3 explicit OFF mode
Clear all keywords and save, then confirm the warning to disable all sensitive-document access restrictions. This opens every published document, including manual locks, incomplete OCR and newly published documents, while OFF. Manual lock records and member accounts are not deleted. Adding and saving any keyword reactivates classification and saved manual locks. The optional incomplete OCR mode is retained. Missing or legacy policy files do not automatically disable security. All other content guard protections stay active. Do not use OFF if any published document must remain confidential.

## v0.7.4 keyword mode and in-page search
After upgrading, load existing keywords and save again to switch legacy strict policy to keyword/manual mode. The explicit confirmation warns that unreadable OCR may miss sensitive text. Empty keywords still disable all sensitivity restrictions; active mode still locks unclassified revisions and manual locks. No OCR rebuild. Highlight endpoint requires the same authorized reader grant and search quota as in-document search. It returns only normalized matched rectangles for a selected matching page, never raw PDF or full coordinate text. Poppler bbox is preferred; OCR fallback uses existing installed Tesseract packs, one worker and limited queue. Very noisy/rotated/inaccurate OCR may show no marking; page and excerpt remain available. Test zoom and word navigation on actual scans before launch.
