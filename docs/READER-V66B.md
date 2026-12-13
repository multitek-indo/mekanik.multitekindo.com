# V6.6B — reader flow control

Baseline: 7bb61a2ed85f8c14118b875cf59a195ef6fa86c1 (V6.6A).
Production owner reported 210 rate_page events on 2026-12-13 versus 26 on
2026-12-12. Aggregates cannot attribute individual requests or distinguish
minute/day/network limits. Website remained HTTP 200.

## Changes
- Session page budget: 120 per fixed minute, 3000 per fixed UTC day.
  Network page budget remains 1800/minute and 25000/day; session/grant
  authorization, cross-site denial, restricted access, watermark, and four
  in-flight page/cover/search requests remain unchanged.
- Reader waits 180 ms for scrolling to settle before new network requests.
  Cached pages remain eligible; speculative requests limited to one forward
  page beyond viewport, and obsolete jobs cancelled. Existing two-request
  limit for public anonymous readers remains.
- HTTP 429 honors Retry-After (seconds or HTTP date; bounded to 24h, 3s
  fallback) with a small scheduling margin. New page network loads pause
  within the active reader, cache hits still render. A single wake timer
  resumes pending visible pages, at most three automatic retries per slot.
  Fourth denial presents manual retry. Timer is cancelled on close/switch.
  No rate-limit bypass; a new tab/reader still encounters server limits.
- V6.6A cache limits, TTL, classification behavior and no-store HTTP policy
  remain unchanged.

## Acceptance and deployment
Isolated worktree at pinned candidate SHA, as mekanik, env -i, no production
variables. Run node --check js/main.js and js/content_guard.js, targeted
reader and content_guard unit suites, then npm test. Expected full suite
69 tests (62 previous + 4 reader + 3 guard). Validate result, no production
PID/HEAD change during QA. Real browser trial and before/after aggregate
rate_page deltas remain necessary. Test page navigation through a 107-page
public manual, fast jump, revisiting cache, cooldown without user action,
mobile scrolling, authorization and restricted documents. Do not generate
large bursts against production; test rate boundaries in isolated fixtures.

After QA merge reviewed PR; confirm exact tree equals tested tree and diff
is limited to these four code/test files and this document. Apply fast-forward,
then restart only multitek-mechanic-hub.service once in a low-traffic window.
Unlike V6.6A this backend change requires process reload: brief interruption
and in-memory anonymous grants/session counters reset are possible. Existing
browser tabs need reload for new reader JS. Do not restart admin, cloudflared,
pipeline, timers or OCR. Check active service, local/public HTTP, served JS
hash, logs, and authenticated-by-session public page smoke. Preserve baseline
commit for guarded code rollback (reset --keep on clean tree, restart hub,
recheck); do not revert DB, cache or PDFs. Never claim zero downtime or
actual user acceptance before host and browser evidence.
