# Pillar map

| Pillar | Where in the journey | Why it fails without it |
|---|---|---|
| **Privacy & Consent** *(compulsory)* | Step 1 (consent before record), every officer view (PHC-scoped), withdrawal at any time | Without consent-first, health data about a pregnant woman is collected without her knowledge; women (and ASHAs) stop trusting it, and the data is unlawful to hold. |
| **Inclusive Access** | Consent script in her language; voice entry with read-back; assisted mode; shape+word+colour risk; SMS | A low-literacy ASHA or a woman who does not read Marathi cannot complete or verify the journey, so the very people we target are excluded. |
| **Low-bandwidth & Offline** | Visit entry and risk result with no network; queue + idempotent sync; SMS fallback | Villages lose signal; a tool that needs a connection loses visits exactly when care is needed. |
| **Interoperability** | ABDM lookup at registration; PHC referral on approval; SMS gateway; 108 prompt | Re-entering papers is the delay we are removing; without APIs the doctor still sees nothing in advance. |
| **Auditability & Human Oversight** | Audit entry on every decision; status SMS; officer approval before referral; never auto-dispatch 108 | An unaccountable AI referring women is unsafe; without a record nobody can learn from a missed case. |
| **Scale & Operations** | Stateless API, Postgres, one-PHC pilot plan, SLA worker | A pilot that cannot run reliably or be afforded dies after the demo. |
