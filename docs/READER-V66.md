# V6.6A — public reader session cache

Scope: browser reader only. No Node server, API, DB schema, worker, systemd,
Cloudflare, watermark, raw PDF delivery or persistent HTTP-cache changes.
The static JS asset is read from disk on each request; no service restart is
required. Existing browser tabs keep the old JS until they reload.

- Public anonymous readers retain compressed page blobs, not decoded DOM
  images, in a per-reader LRU. Limits: mobile/low-memory 64 MiB / 96 entries;
  desktop 192 MiB / 160 entries. Each entry expires five minutes after network
  fetch; reading it does not extend expiry. Eviction or expiry means a
  normal network request. Existing visible-image virtualization is retained.
- Two concurrent public page loads, foreground pages first; obsolete requests
  are aborted on distant jumps. Restricted/unknown documents and signed-in
  readers retain the existing single-request path and no extra blob cache.
- Cache is cleared at close/document switch/pagehide/grant renewal; 401/403
  disables or clears it. New requests retain existing server access controls.
  A previously received public page can be locally reused during its short
  cache lifetime; policy/content changes are not instantly detectable in an
  already-open browser. Do not enable this client cache for member documents.
- No IndexedDB, localStorage, service worker, raw PDF, or shared CDN cache.
  A page that is no longer retained can still need network/decoding time.

## QA gates
Run node --check js/main.js and npm test from an isolated worktree at the
exact candidate SHA with production environment variables absent. The added
tests execute actual reader functions with a deterministic simulated DOM and
HTTP layer; they are not browser performance measurements. Browser trial:
open an authorized public manual of 100+ pages; wait for pages 1 and 10,
jump to 100 and back to 10 within five minutes; DevTools Network must show
no second GET for page 10 if retained. Check scroll/zoom/highlights,
rapid jumps, close/reopen, denied/member access, and a mobile device.
Record browser elapsed time and memory. Do not disable rate limits.

## Production update
Only after isolated QA passes and reviewed PR is merged: verify deployed
baseline b878797ec87717bd21b0a22cdc2c544d6223cfb5, clean Git working tree,
candidate and merged trees identical, diff restricted to js/main.js,
tests/reader_session_cache.test.js and this document. Fetch as mekanik.
Fast-forward only to reviewed merge SHA. Verify served static JS SHA256
against the Git object and HTTP 200; do not restart any service. Retain
previous commit as rollback reference. If needed restore reviewed baseline
using git reset --keep on a verified clean worktree; never reset --hard or
restore runtime data. Recheck HTTP and PID. Existing sessions continue
with their originally loaded JS until reload.

Do not claim production acceptance until host QA and browser trial pass.
