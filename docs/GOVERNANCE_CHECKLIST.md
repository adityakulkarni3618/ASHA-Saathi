# Clinical, Linguistic & DPDP Act 2023 Governance Checklist

This checklist tracks the non-code sign-offs required before deploying ASHA Saathi for real patients.

## 1. Clinical Safety Sign-Off (`backend/app/risk.py`, `frontend/js/risk.js`, `rules-1.3`)
- [ ] **Medical Officer / OB-GYN validation** of antenatal (ANC) and postnatal (PNC 0–42d) thresholds in [CLINICAL_SAFETY.md](CLINICAL_SAFETY.md) (including Temp, Pulse, SpO₂, urine protein dipstick, and newborn temp/respiration).
- [ ] **Pre-eclampsia & 108 triggers:** Confirm `BP >= 160/110`, `BP < 80`, `Hb < 7.0`, convulsions, bleeding, unconscious, heavy postpartum bleeding, and newborn danger sign escalation rules align with state NHM guidelines.
- [ ] **SLA escalation window (`SLA_MINUTES=30`):** Confirm block coordinator escalation recipients and fallback SOP when PHC Medical Officers are unreachable.
- [ ] **Optional ML Second-Opinion (`ml/model.joblib`):** Validate on consented retrospective records (must never downgrade a deterministic rule).

## 2. Native Language & ASHA Field Usability Sign-Off
- [ ] **Marathi review (`frontend/i18n/mr.json`, `sms_templates.py`, `nlu.py`, `ivr.py`):** Reviewed by a district ASHA trainer / native Marathi speaker for respectful, non-panic, dialect-clear phrasing.
- [ ] **Hindi review (`frontend/i18n/hi.json`, `sms_templates.py`, `nlu.py`, `ivr.py`):** Reviewed by a native Hindi speaker for clarity and correct spoken-number shortcuts.
- [ ] **Read-back audio & offline voice chips:** Tested with practicing ASHAs on low-cost Android phones (`360px` width, low-data / 2G mode).

## 3. Integrations, Security & Data Protection (DPDP Act 2023)
- [ ] **Production environment (`ENVIRONMENT=production`):** Strong `SECRET_KEY` (32+ bytes), `SMS_WEBHOOK_SECRET`, managed PostgreSQL + Redis (`python -m app.preflight` returns `"ok": true`).
- [ ] **Biometric & Shared-Phone Controls:** Staff instructed on Lock PIN (`5 min` idle auto-lock) and server-verified WebAuthn / device passkey enrollment.
- [ ] **DLT & Gateway Registration:** MSG91 / Twilio Entity & DLT Template IDs registered for every template in `sms_templates.py`.
- [ ] **ABDM Onboarding:** Sandbox/production credentials configured (`ABDM_PROVIDER`, `ABDM_CLIENT_ID`, `ABDM_CLIENT_SECRET`).
- [ ] **Encrypted Backups & Restore Drill:** Daily `python -m app.backup create` + weekly `python -m app.backup verify` on staging.
- [ ] **Consent & Erasure Audit:** Verify `WITHDRAW` (ASHA, public portal, SMS, and IVR) erases personal records while preserving pseudonymous `consent_records` and intact `/api/audit/verify` hash chain.
