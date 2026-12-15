# Release v6.8.0 — Adaptive Download

Target rollout: 15 December 2026. Previous accepted deployed baseline: v6.7.0 (5e787335).

- Auto/Deep adaptive fallback with conservative range sizing, SHA-checked checkpoints and existing PDF validation.
- Dashboard verified bytes, speed and approximate ETA. Pause/resume takes effect between worker slices.
- No database migration, additional service, AI API dependency or changes to explicit Direct/aria2 mode.
- Host regression f39a0d06860f5d7bdfbc9b8b959bb23d73cfadc2: 71 Node + 144 Python, cross-mount resume/ingestion and all external adapter smokes PASS.
- Final gate a79e8afdbf1b219e0403d616d2f59cd8236852c6: production preflight and seven deployment tests PASS; live Fengguanjia canary added 212992 verified bytes, reaching 2359296/2948573. No complete vendor PDF or publication claimed. Canary fixture was temporary, not a production job.
- Version alignment requires targeted regression before merge. Use scoped deploy-manager with exact tested tree, code backup, idle drain and HTTP health checks. Never restore stale live state after activation. Verify worker cycle and module bytes before declaring production acceptance. Tag/release exact accepted commit only; do not move existing tags.
- Multi-URL import and AI discovery/classification deferred.
