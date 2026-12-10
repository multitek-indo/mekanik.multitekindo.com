# Pre-rendering pilot v0.8.4 (included but OFF in v1.0.0)

> Stable launch decision: keep MTK_PRERENDER_ENABLED=0; activation and production benchmarking deferred. Existing pilot instructions are not required for installation/launch. See [runbook](MECHANIC-HUB-RUNBOOK.md).

Default OFF. This is an opt-in single-process warmer inside the web service. No new public route, no synthetic visitor sessions, no second cache writer. It reuses the production catalog, source resolver, watermark renderer, shared bounded queue, cache key and checksum validation. Only currently unrestricted documents qualify; access and index revision are rechecked before background cache writes. Foreground requests retain existing authorization and source checks. Warmed PNGs remain private.

## Scope and limits
- One background task at a time, all eligible covers before page 1, no full-library page rendering. Nice 19 / ionice class 3. Foreground traffic within 2 seconds or pending reader work pauses scheduling; an already running render may finish, but rechecks before cache insertion.
- Pause on load >=4, MemAvailable <2 GiB, cache filesystem free <5 GiB, unknown resource state, full OCR checkpoint, or incremental state other than idle/published/discarded. An active render is not forcibly killed when OCR begins. Never activate while running heavy maintenance or download benchmarks.
- Background writes must stay within 7 GiB and 16,000 total entries, and cannot evict visitor entries. Foreground retains existing 10 GiB / 20,000 entry limits. No extra RAM image cache for warming. Actual cache needs vary.
- Restart scans from the beginning and skips verified cached images without touching recency or visitor hit/miss counters. It is not a durable cursor; evicted images can be warmed on a later run. Progress is per index revision; eligibility is checked on each item.
- Private Admin Center samples progress and pause reason if its existing account can read the private cache status file. Stale/unavailable telemetry is not treated as running. Journal also reports state transitions. Do not weaken cache ACLs to expose telemetry.
- Popularity prioritization, authenticated admin start/pause/resume buttons, persistent cursor, continuous warming after completion and production benchmarks are deferred. Control is currently through systemd, requiring a web restart (visitor sessions may reset). Do not call this a launch-qualified performance result.

## Review and test before merging
Use a separate worktree on a development machine or the server, no production service restart:
```sh
node --check server.js
node --check js/prerender.js
node --check js/render_disk_cache.js
npm test
npm run test:index
```
Verify protected/restricted page requests and cache reuse before any production rollout. Check that admin telemetry is private. Use a reviewed separate worktree; the pilot is already included in the stable source, but activation is not launch-qualified.

## Controlled activation after merge and after OCR/recovery workload
Retain existing cache and worker overrides. Add a dedicated drop-in at /etc/systemd/system/multitek-mechanic-hub.service.d/90-prerender.conf with:
```ini
[Service]
Environment=MTK_PRERENDER_ENABLED=1
```
Then daemon-reload and restart ONLY the web service. Ensure MTK_INDEX_DB and MTK_RENDER_DISK_CACHE_DIR point to existing production paths; review current restriction policy first. Monitor journal, Admin Center, foreground latency, CPU, RAM and disk. First measure with 10 then 25/50/100 local sessions separately, in a low-traffic period with no OCR; compare same baseline conditions. Do not interpret loopback as sustained public capacity.

## Pause / rollback
Set MTK_PRERENDER_ENABLED=0 in the same dedicated drop-in (or remove that drop-in), daemon-reload and restart only web service. No database change, reindex, ACL change, or cache deletion is required. To roll back code, revert the reviewed merge on main and redeploy the known-good commit per the existing runbook. Keep the cache private.
