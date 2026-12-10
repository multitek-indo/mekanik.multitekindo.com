# Admin Center rev. 2 — navigation, backups and recovery

> Stable v1.0.0: production logs confirm backup retention reduced 7 manual files to 5 after Batch 3 publication; the first root configuration snapshot contains 16 files (76 KiB). Exact pinned install: [VPS installation](VPS-INSTALL.md); permission errors 775/664 and non-root PermissionError: [troubleshooting](TROUBLESHOOTING.md). Actual destructive restore on production was not performed. See [migration](VPS-MIGRATION.md) for independent disaster recovery.

## Everyday use
The left menu opens with the menu icon and closes after selecting a page, clicking outside or Escape. Each menu displays only its corresponding view. Existing deep links such as #incremental and #restricted continue to work. The list of manuals scrolls within its own panel. Technical monitoring and sensitive recovery controls are separate from everyday document tasks.

## Backup retention
- The existing scheduled backup keeps seven recognized completed daily sets (database, reviews, access/accounts and other supported data). Unknown or unsafe directories are not deleted.
- The combined manual and automatic pre-publication index backup pool keeps five recognized files named manuals-YYYYMMDD-HHMMSS-microseconds.sqlite. Pruning happens only after a new SQLite snapshot passes quick_check and is synced. The new backup and a selected restore source receive priority retention slots. Unrelated names, symlinks and original PDFs are never pruned. Older backups are not removed merely by visiting the UI or deploying the code. If there is a valuable older backup, copy it to separate protected storage before the next backup/publication.
- Retention is count-based, not a fixed GiB quota. Disk reserve check is 2 GiB plus estimated snapshot sizes; actual size may differ. Pruning failure can temporarily leave excess files and is logged.
- Local backups do not protect against loss of the storage device. Keep independent off-site copies. Daily bundles are not whole-machine snapshots.

## Restore a portal index
Use Cadangan & pemulihan > Pulihkan daftar manual dari cadangan. Choose a listed manual or daily index snapshot, read the warning and type PULIHKAN. The private authenticated existing backup endpoint handles the operation, with the existing origin/CSRF and body-size restrictions. It does not accept paths, uploads, shell commands, or database names.

Restore refuses queued, building, ready, publish_requested, a present full checkpoint or incremental stage, active bulk/incremental locks, SQLite sidecars, insufficient free space, incompatible initial manifest, incomplete ledger, invalid SQLite, changed/missing indexed source file signatures or unavailable protection policy. Original PDF content is not copied or rehashed by this operation; source identity is checked by the existing size/mtime/device/inode mechanism. It makes and verifies a safety snapshot of the current index, then atomically replaces only manuals.sqlite and resets completed incremental job history. Current keywords, manual locks, member accounts and source PDFs remain unchanged. An older index may hide newer PDFs from the portal; the next scheduled scan detects them again, subject to approval. A restored document not classified under the current active rules remains locked. Explicit existing OFF mode remains OFF. Restore will not proceed if the current index cannot be backed up safely; a corrupt/missing live database needs offline technician recovery. No arbitrary shell or root privileges are granted to the admin server. If a request times out or disconnects, check live totals, job state and the safety backup before retrying.

## Restore historical web keywords
In Perlindungan dokumen > Ubah kata kunci > Ambil kata kunci lama, select a daily snapshot and load its keywords into a draft. Active settings and access locks do not change until the administrator reviews and explicitly saves the draft. A blank draft does not turn off protection. This does not restore old accounts/passwords or old access decisions. The previous incomplete-text mode remains the current setting.

## Root-only VPS configuration snapshots
The separate scripts/config_recovery.py is a standard-library helper for root, not a web endpoint. It covers the two Multitek environment files, installed Multitek hub/admin/scan/incremental/backup unit and timer files, and existing .conf drop-ins for those units. It retains five private configuration sets under /var/backups/multitek-mechanic-config (0700), with individual checksums and original modes/groups. Secrets in env files stay private; do not paste contents into chat. It does not include Cloudflare tunnel config, credentials outside those two env files, operating system, network, packages, Nextcloud, original PDFs or VM disks. Back up those independently.

Install only after testing and reviewing the exact merged revision. Never run Python as root directly from the service-writable Git checkout. Extract the approved helper to a root-owned temporary file using git as the service account, compare the blob hash with the reviewed commit, inspect the file, then install root:root mode 0750 to /usr/local/sbin/multitek-config-recovery. Run with python3 -I:
```bash
python3 -I /usr/local/sbin/multitek-config-recovery backup
python3 -I /usr/local/sbin/multitek-config-recovery list
# Use exact snapshot identifier and file key listed by the command:
python3 -I /usr/local/sbin/multitek-config-recovery restore --snapshot SNAPSHOT_ID --file hub-env --confirm RESTORE
```
The restore command restores one allowlisted regular file at a time, verifies checksum, refuses unsafe permissions/symlinks, creates a new configuration safety snapshot and uses atomic replacement. It does not delete newly created files, create missing drop-in directories, daemon-reload or restart services. Verify configuration and coordinate any needed reload/restart with active jobs. A whole-VM rollback is a separate Proxmox backup/restore operation; it can revert all newer work and may not include externally mounted storage. Create an independent VM backup before major VPS changes.

## Deployment / QA
Test in a separate worktree; run node --test tests/admin_workflow.test.js, npm test, npm run test:index and Python syntax checks. Browser test sidebar, saved keyword display, normal publishing, backup counts, disabled restore while busy and historical keyword draft. Use synthetic isolated fixtures for destructive restore tests, not the real production library. Because the incremental worker imports admin_server.py, coordinate the final source update during a naturally idle worker window. Do not kill active indexing, imports or recovery downloads. Restart only admin service; no new gateway routes, schema changes, systemd units or web restart. Retention becomes effective for subsequent backups by updated workers. Review older backups before first new backup triggers pruning.
