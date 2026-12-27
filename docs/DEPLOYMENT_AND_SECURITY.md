# Deployment, Security & Operations Runbook

## 1. Production Stack (Render Blueprint or Docker Compose)
Service Workers (offline PWA), camera Face ID/QR scanning, and microphone capture require **HTTPS** on mobile browsers.

### Option A: One-Click Managed Render Blueprint ([render.yaml](../render.yaml))
1. In Render Dashboard, choose **New → Blueprint** and point to the repository (`render.yaml` provisions managed PostgreSQL `asha-saathi-db` + Docker web service `asha-saathi` with `ENVIRONMENT=production`, `SEED_ON_START=false`, `AUTO_MIGRATE=true`, generated `SECRET_KEY` / `SMS_WEBHOOK_SECRET`, and `/readyz` healthchecks).
2. Avoid running production on ephemeral container SQLite (flagged automatically in `python -m app.preflight` and Admin → System Readiness).

### Option B: Linux VM with Docker Compose (HTTPS + PostgreSQL + Redis + Worker)
Use [docker-compose.prod.yml](../docker-compose.prod.yml) and [deploy/Caddyfile](../deploy/Caddyfile):
1. Host in an India region (e.g., Mumbai/Hyderabad) with encrypted block storage.
2. Create `.env` from [.env.example](../.env.example) with:
   - `ENVIRONMENT=production`
   - `SECRET_KEY` (at least 32 random bytes, e.g. `openssl rand -hex 32`)
   - `SMS_WEBHOOK_SECRET` (strong random shared token for SMS/IVR gateway webhooks)
   - `SEED_ON_START=false`
3. Start the stack:
   ```bash
   docker compose -f docker-compose.prod.yml up -d --build
   ```
4. Run the automated pre-flight check inside the API container:
   ```bash
   docker compose -f docker-compose.prod.yml exec app python -m app.preflight
   ```
5. Create the initial admin/PHC/ASHA accounts via `/api/admin/phcs`, `/api/admin/villages`, and `/api/admin/users` (or change default seeded passwords immediately via `POST /api/auth/password`).

## 2. Automated Encrypted Backups & Restore Drill
Use the built-in backup utility (`HKDF` + `Fernet` using `SECRET_KEY`, with SHA-256 manifest + audit-chain restore test):
```bash
cd backend
python -m app.backup create --out ./backups
python -m app.backup verify ./backups/asha-backup-<TIMESTAMP>.manifest.json
```
For raw PostgreSQL dumps in Docker Compose:
```bash
docker compose -f docker-compose.prod.yml exec -T db pg_dump -U asha asha | gzip > backup_$(date +%F).sql.gz
```
See also [GOVERNANCE_CHECKLIST.md](GOVERNANCE_CHECKLIST.md) for clinical, linguistic, and DPDP Act 2023 sign-off gates.

## 3. Rotating `SECRET_KEY` Safely
`SECRET_KEY` protects JWT signing, Fernet phone encryption, and HMAC pseudonyms in `consent_records` and `audit_log`.
To rotate without breaking `/api/audit/verify` or decrypting existing phone numbers:
```bash
cd backend
python -m app.rotate_key --old-key "<OLD_KEY>" --new-key "<NEW_KEY>"
```
Then update `SECRET_KEY=<NEW_KEY>` in `.env` and restart `app` and `worker`.

## 4. Basic-Phone SMS & IVR Gateway Setup
- **Outbound SMS:** Register DLT Entity + Template IDs for templates in `backend/app/sms_templates.py`, then set `SMS_PROVIDER=msg91` (or `twilio` / `webhook`).
- **Inbound SMS:** Point gateway webhook to `POST /api/sms/inbound` with header `X-Webhook-Secret: <SMS_WEBHOOK_SECRET>` (supports ANC and `PNC <DAY>` visits + bilingual `STATUS`).
- **Inbound IVR:** Point Exotel/Twilio voice webhook to `POST /api/ivr/inbound?format=twiml` with header `X-Webhook-Secret: <SMS_WEBHOOK_SECRET>`.
- **Optional Server Whisper:** Build with `docker build -f Dockerfile.whisper -t asha-saathi:whisper .` if field phones require server-side speech-to-text via `/api/voice/transcribe`.
- **Monitoring:** Scrape Prometheus metrics at `GET /metrics` (aggregates only, zero PII).
- **Shared-Phone Privacy:** Offline IndexedDB records are AES-GCM sealed and support an ASHA-configured 4–6 digit Lock PIN (`5 min` idle auto-lock).

## 5. DPDP Act 2023 & Clinical Governance Checklist (Before Live Patients)
- [ ] Medical Officer sign-off on all rules and thresholds in [CLINICAL_SAFETY.md](CLINICAL_SAFETY.md) (`rules-1.2`).
- [ ] Native Marathi & Hindi review of [i18n.js](../frontend/js/i18n.js), [sms_templates.py](../backend/app/sms_templates.py), and [ivr.py](../backend/app/routers/ivr.py).
- [ ] Data Protection Impact Assessment (DPIA) and Data Processing Agreement (DPA) with the district/state health department.
- [ ] Periodic audit integrity job verifying `GET /api/audit/verify` returns `{"ok": true}`.
