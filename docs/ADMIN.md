# Private Admin Center v0.4.3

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
