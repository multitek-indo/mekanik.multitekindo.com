# Recovery import — v1.0.0

Follow [Production Operations §4](PRODUCTION-OPERATIONS.md#4-recovery-jackjuki-dan-import-batch) for exact commands and [VPS installation §7](VPS-INSTALL.md#7-pasang-helper-root-yang-dipin-bukan-python-dari-checkout-writable) for the pinned helper. This supersedes the old v0.8.1 non-root direct-copy and typed-PUBLISH workflow.

- Create private reviewed plan as mekanik (maximum 20); check rights and SHA-256. JACK/JUKI supported. The original PDF tree is read-only for mekanik on production.
- Root uses /usr/local/sbin/multitek-copy-recovery with exact plan hash. Existing parent directories required. No overwrite or ACL/index changes. Never execute the mutable checkout as root.
- Non-root importer apply --plan PLAN --confirm-sha HASH --queue revalidates and queues. Without --queue, approve candidates via Admin Center. A copied file remains a candidate if queue fails.
- The incremental timer processes queued jobs. At ready review documents, manual locks and saved policy. Click Terbitkan dokumen and confirm once; do not reenter keywords or type PUBLISH. Check published, not merely publish_requested.
- Regenerate plan for next batch. Identical same-model PDFs deduplicate. Reserved/existing paths and replacement_required are not overwritten. No production replacement tool in stable v1.0.0. No automatic publication.
- Recovery may run during OCR, but copy/approve must honor locks and terminal job state. Keep original and recovery PDFs; basic PDF checks do not prove rights, revision or all-page integrity.
