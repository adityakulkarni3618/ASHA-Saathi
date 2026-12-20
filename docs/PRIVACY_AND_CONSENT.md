# Privacy & consent

Designed around the principles of India's Digital Personal Data Protection Act, 2023 (notice,
consent, purpose limitation, minimisation, erasure). This is engineering documentation, not legal advice.

## What is collected, and why
| Data | Why it is needed | Notes |
|---|---|---|
| First name or nickname | so the ASHA recognises her | no surname, no address |
| Age | age is a risk factor | |
| BP, Hb, weeks pregnant, danger signs | each one feeds the risk rules | |
| Mobile number (optional) | SMS status only | encrypted at rest; deleted on withdrawal |
| ABHA reference (optional) | to fetch history instead of asking for papers | |
| Visit date | trend and follow-up | |
Not collected: Aadhaar, address, photos, location, caste, religion, income.

## Consent
1. **Before any record exists** the ASHA reads a short script (Marathi / Hindi / English) aloud.
2. She ticks that the woman agreed **and** that she read the summary back. The server refuses to
   create a record otherwise (`consent_required`); there is a test for this.
3. **Assisted mode:** the ASHA may act on the woman's behalf with her spoken consent; this is recorded as method `assisted` and shown to the officer.
4. A `ConsentRecord` (pseudonymous) keeps proof of *given* and *withdrawn*, language, method and who recorded it.

## Withdrawal
By the ASHA in the app, by self-service on the public status page (code + registered mobile number), by SMS (`WITHDRAW <CODE>`), or by IVR.
Effect: the woman, all visits, referrals and her queued SMS are **erased**. Only the pseudonymous
consent record and a no-PII audit entry remain. Withdrawing twice is harmless.

## Who can see what
| Role | Sees |
|---|---|
| ASHA | only women she registered |
| PHC officer | only cases of their own PHC |
| Admin | audit, outbox, statistics (no clinical readings in those views) |
| The woman / family | one status word via her code (`Under review`, `Referred`, ...) |
SMS never contains readings or the reason for a referral.

## Technical safeguards
Phone numbers encrypted (Fernet); passwords PBKDF2-SHA256; short-lived signed tokens; login and
status-lookup rate limits; `Cache-Control: no-store` on all API responses; CSP, `X-Frame-Options`,
`nosniff`; audit entries hold pseudonymous references only (tested); local phone data wiped on sign-out
when nothing is waiting to send.

## Before real use
Data-protection impact assessment; hosting in India with encryption at rest at the disk/DB level;
key management (not an env var); retention policy; DPA with the health department; penetration test.
