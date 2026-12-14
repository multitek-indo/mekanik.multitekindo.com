# V6.8 Phase 0 — Universal Source Discovery feasibility

Status: research only. No deployment, version bump, runtime modules, service units, database migrations, vendor downloads, or changes to access policy. Base: main 5e78733597962988218f872bd77441ab7ca1d71f. No release until real benchmark and host QA pass.

## Observed evidence (2026-12-14)

- SUPUMOTOR: external public search returned https://www1.supumotor.com/ and the catalog exposes 781/500 F10S manual entries. Search also surfaced https://app.supumotor.com/ (landing page) and https://supumotor.com/htm2025/zh-cn/wb/200.html (product page). These are discovery candidates, not verified PDF imports. The catalog was found by ChatGPT web search, NOT a measured Brave/Groq/Gemini API result.
- FENGGUANJIA: operator screenshot shows https://fengguanjia.cn/iotWeb/login.html and WeChat QR login when opening the homepage. Do not crawl authenticated areas or relax redirect/robots policy.
- Operator's known seeds (not discoveries):
  - https://www.fengguanjia.cn/upload/2023-09-18/user-manual/1631695030506950.pdf
  - https://www.fengguanjia.cn/upload/2023-09-18/user-manual/436361695030509930.pdf
  - https://www.fengguanjia.cn/upload/2023-09-18/user-manual/667511695030511720.pdf
- All three began transferring but ended with curl 56; first reached 51%, second 10%, third 7%. First URL range probe returned HTTP 206, Content-Range bytes 0-0/2948573, ETag "65081ce9-2cfddd", Content-Type application/pdf. Range and ETag for other two and complete PDF health remain unverified.
- External search for exact first filename and site:fengguanjia.cn/upload/ filetype:pdf did not surface an additional relevant catalog/PDF in returned results. This is a negative observation, not proof that no public catalog exists.
- Existing source intelligence covers HTML, JSON, sitemap, adaptive adapter selection and history. Range cache currently saves full verified 4 MiB chunks; remote request timeout 100s. Document naming uses URL/download hints, not cover identity.
- Public URL access is not proof of redistribution rights.

## Hypothesis and experiment arms

Run all arms on identical seeds and evaluation time windows, fresh isolated state, equal vendor transfer budget. No importing into MANUAL BOOK. Record provider model/version, queries, elapsed time, request counts, usage, price/billed cost and actual outcomes. Distinguish source discovery from PDF transfer. No provider key or private manual content in Git or chat.

A: existing V6.7 discovery (record actual job report or isolated baseline, do not invent empty results).
B: Brave Search, two fixed multilingual queries, ten results per query.
C: Groq generates two search queries; same Brave search budget as B. This isolates query planning from search engine choice.
D: Gemini Google Search grounding, independently of B/C. Record actual grounding search queries, usage and evidence. One API request can trigger multiple billable search queries; D is NOT cost-matched by default. Compare cost/yield separately. No claim D is incremental over C. A later cumulative hybrid arm is optional only if B/C/D demonstrate value.

No LLM candidate is automatically authorized. Provider result URLs and grounding redirect URLs are advisory, never fetched by this pilot. Resolve via approved public source verification and existing broker in a subsequent isolated acquisition test, never pass redirect tokens or credentials to another provider. Gemini Google Search source display/storage/use must comply with provider terms; keep only permitted evidence. Search API keys are read from environment and never logged. Use dedicated low-quota keys and do not source production service environment.

## Runbook

From a fresh clone of this branch, as an ordinary user:

```bash
python3 research/discovery_feasibility.py --self-test
python3 research/discovery_probe.py --self-test
```

No external call in either self-test. Provider mocks do not prove live provider compatibility.

Live probes require explicit --live, provider keys and supported model IDs selected by the operator. BRAVE_SEARCH_API_KEY for B; BRAVE_SEARCH_API_KEY, GROQ_API_KEY and GROQ_MODEL for C; GEMINI_API_KEY and GEMINI_MODEL (without models/ prefix) for D. Use a private directory (umask 077), no shell xtrace. Example:

```bash
umask 077
mkdir -p "$HOME/mtk-discovery-pilot"
python3 research/discovery_probe.py --live --arm B \
  --subject FENGGUANJIA \
  --query 'site:fengguanjia.cn filetype:pdf 缝纫机 说明书' \
  --query '缝管家 缝纫机 使用说明书 下载' \
  > "$HOME/mtk-discovery-pilot/fengguanjia-B.json"
```

Repeat with --arm C and D, distinct output files, only after configuring appropriate keys. Do not overwrite previous observed run files. Use 2 identical fixed queries per case across arms. If provider missing/failed, mark arm absent, never count as successful empty result. No automatic retry, no dependency installation, no production network/data access.

Initial cases: SUPUMOTOR static catalog, FENGGUANJIA portal, TYPICAL dynamic/cross-host links, ZOJE TLS diagnosis, NGAISHING robots denial, DAHAOBJ transport history, HOHSING recovery. Those cases are heterogeneous; for statistical discovery comparison build >=30 independent source/task cases, including accessible catalogs, indexed PDF-only sources and correctly blocked sources. Do not let known seed URLs inflate new discovery. Keep known-PDF transfer (FENGGUANJIA 3/3) as a separate gate. Do not assume total collection size when unknown.

## Evidence scoring

Copy candidate records into a private schema-1 JSON file:
```json
{"schema":1,"kind":"observed","cases":[{"id":"vendor-case-1","arms":{"B":{"candidates":[{"url":"https://example.org/manual.pdf","outcome":"pending"}]}}}]}
```
Example URL is fictitious; not an observed candidate. Use A/B/C/D objects only for actually completed runs, including empty candidate lists for genuine zero yield. Preserve each arm's provider queries, usage and elapsed metadata separately or alongside candidates. Remove known seed URLs from discovery scoring and record them in the separate transfer test.

Review statuses: pending, irrelevant, relevant (catalog/document candidate but not validated PDF), blocked, verified_pdf. All reviewed outcomes require evidence. verified_pdf also requires authorized=true, pdf_health_pass=true, lowercase sha256 of the actual complete PDF. The scorer trusts supplied evidence, does not perform network/health checks or confer authorization. Duplicate PDF content is counted once per arm using SHA-256. Pending or missing arms suppress uplift. Zero baseline makes relative uplift undefined. Do not compare absolute scores from unmatched cases. Run:
```bash
python3 research/discovery_feasibility.py "$HOME/mtk-discovery-pilot/reviewed.json"
```

Track additional metrics outside scorer: unique *new* verified documents, per-vendor results, cost per new valid PDF, latency, query count, CPU/RAM, false positives, review load, and rights/robots denials. Record negative outcomes. No claimed full recall without known denominator.

## Go/no-go gates

- At least 30 independent matched cases; all candidate outcomes reviewed.
- Proposed targets: >=95% reviewed relevance, >=20% unique verified PDF uplift on discoverable sources (if baseline nonzero); otherwise report absolute gain and cost, no fabricated uplift. Zero unauthorized actions and unsafe publication.
- FENGGUANJIA: validate all three known PDF seeds separately if authorized and still available; no guessed numeric paths; no QR login bypass. New discovery may legitimately be zero.
- Document identity: independent labeled sample, >=98% brand accuracy, >=95% model accuracy, report abstention/coverage and manual review load, zero wrong automatic publication. Not tested by Phase 0 discovery scripts.
- Compare API costs to actual incremental verified yield; no mandatory new subscription before this evidence.
- Before production P0/P1/P2 work: exact-tree regression + existing host QA, security scope checks, backup/rollback, separate release decision. No changes to main until relevant QA and review pass.

## Provider references (reviewed 2026-12-14)

- https://api-dashboard.search.brave.com/documentation/services/web-search
- https://console.groq.com/docs/structured-outputs
- https://console.groq.com/docs/api-reference
- https://ai.google.dev/gemini-api/docs/google-search
- https://ai.google.dev/gemini-api/docs/generate-content/url-context

No live provider API run has been performed in this branch by the assistant. Provider availability, models, quotas, terms and billing must be confirmed on the actual authorized test account. The scripts are research-only and intentionally not integrated with the production scheduler or deployment manager.
