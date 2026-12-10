# VPS installation — v0.3.0 (Ubuntu/Debian)

## Requirements
- Node.js >=22, Python >=3.10 with sqlite3 FTS5, Poppler, Tesseract, sufficient local disk for private index. No GPU/LLM required.
- Use a dedicated unprivileged service user with read-only access to the approved manual source and write access only to private index directory. Do not run as root or grant access to SOFTWARE.
- Do not use chmod 777, recursive chown, or edit Nextcloud data directly. Check existing ACLs with getfacl/namei; ask administrator to grant least-privilege traversal/read on MANUAL BOOK only. The source path in this deployment was provided by the owner, including its spelling.
- Confirm rights and contents before approving PDFs; header validation is not malware scanning. Apply file-security review; keep tools patched.

```bash
sudo apt update
sudo apt install -y python3 poppler-utils tesseract-ocr tesseract-ocr-eng tesseract-ocr-ind tesseract-ocr-chi-sim tesseract-ocr-jpn sqlite3
node --version
python3 -c "import sqlite3; c=sqlite3.connect(':memory:'); c.execute('CREATE VIRTUAL TABLE x USING fts5(body)'); print('FTS5 OK')"
tesseract --list-langs
```

Run the rest as the portal service user (or authorized local trial user). Set the source root and a private persistent index path. Root is never served as a static directory.

```bash
export MTK_MANUAL_ROOT='/home/office.multititekindo.com/port3/MANUAL BOOK'
mkdir -p private
chmod 700 private
export MTK_INDEX_DB="$PWD/private/manuals.sqlite"
python3 scripts/manual_index.py inventory --output private/manual-review.json
```

Review private/manual-review.json. All candidates start approved=false. Set approved=true only on documents actually cleared for publication, with the recorded SHA-256 intact; optionally correct brand/model/title. Root PDF gets Lainnya; brand-level PDF gets no guessed model; deeper directory metadata is only a candidate label. Software, scripts, links and non-PDF files are excluded. Inventory refuses to overwrite prior approvals. For new or changed files generate another inventory and merge newly reviewed entries into the approval manifest; do not auto-approve unknown files. A changed hash or absent hash is rejected on indexing until reviewed again. Duplicate files within the same brand/model are collapsed; identical PDFs under different brand/model labels remain searchable.

```bash
# initial fast pass (digital PDFs)
python3 scripts/manual_index.py index --approval private/manual-review.json
# second pass OCR on sparse/garbled pages; can be CPU-heavy
nice -n 10 python3 scripts/manual_index.py index --approval private/manual-review.json --ocr --lang eng+ind+chi_sim+jpn
npm test
npm run test:index
npm start
```

Index command outputs counts, missing/partial pages and private failure details. SHA-256 dedup, per-page extraction, atomic index swap; unchanged complete documents are reused on matching extraction configuration. Changed source files are rejected on PDF download until re-reviewed and reindexed. Indexing produces a new snapshot of successfully validated approved files, even if some entries fail; inspect the failure report before exposing it. Build reads source files without changing them; PDF is streamed from its original location (no duplicate snapshot needed). Never expose private/ or the source filesystem in reverse proxy or Live Server. The old static library fallback is only for previously approved local trial data.

For local browser on another PC use SSH tunnel (replace host/user with authorized VPS SSH details):
```bash
ssh -N -L 8081:127.0.0.1:8080 USER@VPS_HOST
```

Then open http://localhost:8081. Live Server alone cannot execute the API; do not run it against a VPS repository containing private data. Keep API and frontend same origin. For production use existing Cloudflare Tunnel/reverse proxy to 127.0.0.1:8080, with request limits, monitoring and a dedicated service account. Do not expose SSH or index DB publicly.

## Accuracy
Error and Parameter tabs both search candidate pages, not authoritative structured tables. Brand required; model filter matches title/folder metadata. Code lookup normalizes letter + optional hyphen/space + digits (E-07 = E07, not E007). Other queries use FTS AND tokens. Page is physical PDF page, not printed page number. OCR is a sparse-text heuristic: mixed image tables and low-quality scans may be missed; numeric-only codes and ambiguous rows can return unrelated contexts. No model/firmware inference or automatic setting recommendations. Review exact page.

Validate against real manuals: sample at least 30–50 known error/parameter queries across brands and scanned/digital PDFs, record hit@5, correct model/page, false positive, missing page and OCR issue. No accuracy percentage until benchmark. Docling (https://github.com/docling-project/docling) is optional for table-aware extraction after evaluation, not installed by default. OCRmyPDF (https://github.com/ocrmypdf/OCRmyPDF) is optional for searchable derivative copies, not required by this indexer. Keep originals intact.

## v0.3.1 online reader and bulk index
Existing SQLite schema is unchanged. API catalog now emits api/page/<id>, and reader appends /<page>. Raw PDF routes are disabled. Poppler pdftoppm is required; Linux /proc/self/fd must be accessible. Test actual pages before rollout. Index and inventory progress goes to stderr. For bulk work use a separate staging database, flock, tmux, nice/ionice, and inspect the JSON report before atomic promotion. Durable checkpoint/resume is not implemented. Never auto-approve unreviewed files.

## v0.3.2 resumable staging index
Run as the mechanic user with the configured environment. Example:

```bash
nice -n 10 ionice -c 2 -n 7 python3 scripts/bulk_index.py \
 --mount /home/office.multititekindo.com \
 --approval "$MTK_DATA_ROOT/inventory/pilot-approved.json" \
 --output "$MTK_DATA_ROOT/database/pilot-stage.sqlite" \
 --reuse "$MTK_INDEX_DB"
```
Use the same command to resume a stopped or failed build. A `.work.sqlite` file keeps committed documents. Changed manifest/config/source checkpoint requires a new staging filename and renewed approval where necessary. Reuse is limited to complete pages from a compatible extraction config. The lock applies to bulk_index.py only; do not run the legacy index command in parallel. `ready:true` means a validated staging snapshot exists, not that extraction is perfect or that production is updated. Back up live DB and use same-filesystem atomic rename only after checking counts and sample search results. Never publish a failed checkpoint. No OCR unless `--ocr` is requested; inventory resume is not implemented.
