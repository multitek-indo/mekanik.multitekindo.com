# Release v6.7.0 — Multilingual V1

13 Desember 2026. Runtime baseline `5260b92afe8d2af09f3d01922985df704dfdf5b2` ([PR #28](https://github.com/multitek-indo/mekanik.multitekindo.com/pull/28)); previous release v6.6.2 retained. Canonical product version v6.7.0 after metadata alignment and deployment. Publish tag v6.7.0 at the exact merged alignment commit only after host QA and production verification. Do not move existing release tags.

## Scope
Seven public UI locales (id, en, zh-Hans, ja, th, fil, vi), bounded technical synonym search, original manual content and exact fault codes preserved. Browser-dependent on-demand excerpt translation. Full-page image translation, complete dynamic/SEO/admin localization, external provider and adaptive OCR remain incomplete or unverified. Installed OCR packs do not imply changed OCR config. V6.6B reader/cache and guard retained.

## Evidence
PR #28 records owner-provided 71/71 Node and 139/139 Python regression tests, 14/14 browser cases, 7/7 staging HTTP routes, 8/8 production asset hashes, deployed runtime SHA above, Hub active and zero failed units. The metadata alignment requires its own isolated QA and production label/asset verification. No claim of fresh-host or disaster recovery acceptance.

## Alignment
Only public/admin version labels, package version, the footer key and six translations in data/i18n.js, and Markdown documentation change. Verify exact byte substitutions, allowed scope, npm test, npm run test:index, npm run i18n:check, and clean tracked tree in isolated checkout. Disable auto-translation in QA. No service restart, dependency installation, OCR configuration change, DB rebuild, cache deletion or data migration. Verify served public HTML and dictionary, authenticated admin label, unchanged PIDs, and exact SHA. Rollback only metadata to 5260b92afe8d2af09f3d01922985df704dfdf5b2 if needed; never overwrite runtime data. GitHub main is authoritative for code, not private host state.
