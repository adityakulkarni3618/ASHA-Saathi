## Summary
<!-- Briefly describe what this PR changes and why. -->

## Clinical Safety, Privacy & Engineering Checklist
- [ ] **Consent & Erasure:** No records stored without consent + read-back; withdrawal still erases woman, visits, referrals, and queued SMS.
- [ ] **Zero-PII Audit & SMS:** Audit entries and SMS bodies contain zero names, phone numbers, or clinical readings.
- [ ] **Risk Engine Parity:** Any changes to `backend/app/risk.py` are mirrored in `frontend/js/risk.js` and `test_risk_parity.py` passes.
- [ ] **Database Migrations:** Any schema changes include an Alembic revision under `backend/alembic/versions/`.
- [ ] **Tests & Syntax:** `cd backend && python -m pytest -q` and `node --check` pass locally.
