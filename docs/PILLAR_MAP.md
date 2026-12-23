# Pillar map

| Pillar | Where in the journey | Why it fails without it |
|---|---|---|
| **Privacy & Consent** *(compulsory)* | Step 1 (consent before record), every officer view (PHC-scoped), self-service/ASHA/SMS/IVR withdrawal at any time | Without consent-first, health data about a pregnant woman is collected without her knowledge; women (and ASHAs) stop trusting it, and the data is unlawful to hold. |
| **Inclusive Access** | Consent & result audio read-aloud (TTS); voice/offline-dictation entry with read-back; assisted mode; shape+word+colour risk; offline QR cards; SMS & DTMF IVR | A low-literacy ASHA or a woman who does not read Marathi cannot complete or verify the journey, so the very people we target are excluded. |
| **Low-bandwidth & Offline** | ANC + PNC visit entry and risk result with no network; IndexedDB queue + idempotent sync + JSON queue backup; SMS & IVR fallback | Villages lose signal; a tool that needs a connection loses visits exactly when care is needed. |
| **Interoperability** | ABDM lookup (14-digit/address) at registration; HL7 FHIR R4 bundle PHC referral on approval; MSG91/Twilio/webhook SMS; IVR TwiML/JSON; 108 tap logging | Re-entering papers is the delay we are removing; without APIs the doctor still sees nothing in advance. |
| **Auditability & Human Oversight** | Advisory-locked hash-chained audit log; officer approval before referral; referral outcome closure; never auto-dispatches 108 | An unaccountable AI referring women is unsafe; without a record nobody can learn from a missed case. |
| **Scale & Operations** | Stateless API, PostgreSQL + Alembic migrations + performance indexes, Redis rate limiter, dedicated `SKIP LOCKED` worker, Caddy HTTPS stack, `preflight` & `rotate_key` CLIs | A pilot that cannot run reliably, securely, or be maintained dies after the demo. |
