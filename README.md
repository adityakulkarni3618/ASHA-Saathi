# ASHA Saathi

Pregnancy risk screening and referral for ASHA workers, built for the last user in the line:
Marathi/Hindi, basic phones, weak networks, and a PHC officer who approves every referral.

> Code Relay 5.0, IIT Bhubaneswar · AI for Bharat · Healthcare, Education & Rural Livelihoods · Team ASTRA

**Status:** working pilot-grade prototype. Runs end to end with synthetic data. External systems
(ABDM, the PHC referral system, the SMS gateway, 108) are **mocked behind adapters**. It is a
screening aid and has **not** been clinically validated: read [docs/CLINICAL_SAFETY.md](docs/CLINICAL_SAFETY.md)
before any real-world use.

## The problem
An ASHA visits about 30 pregnant women a month with a paper register. Danger signs (high BP,
severe anaemia, bleeding, reduced movement) are noticed late, the referral goes through a
phone-call chain, and the doctor sees nothing in advance.

## What it does
| Who | What happens |
|---|---|
| **ASHA** (phone, offline-capable PWA) | Reads a consent script aloud, registers the woman, records a visit by form or voice, gets an instant Low / Watch / High / *Not sure* result with plain-language reasons and a one-tap **108** button for critical signs. Everything works with no network and syncs later without losing or duplicating a visit. |
| **Basic phone** | `VISIT <CODE> BP 150/100 HB 8.5 WK 34 SYM headache` by SMS; `STATUS <CODE>`; `WITHDRAW <CODE>`. |
| **PHC officer** (web dashboard) | Review queue sorted by danger, with reasons, readings, history and a countdown. **Approve** or **do not refer** (with a reason). Nothing is sent to the facility until a human approves. |
| **The woman** | SMS status: *Under review → Referred / Reviewed*. Can check by code, and can withdraw consent at any time: her data is then erased. |
| **Admin / auditor** | Hash-chained audit trail with tamper check, SMS outbox, programme stats. |

If an officer does not respond within 30 minutes (configurable), the case **escalates**: the ASHA is told to call the PHC / 108 and the block coordinator is alerted.

## Run it (Windows, macOS, Linux)
Needs Python 3.11+ (Node 18+ only for the optional parity test).

```bash
cd backend
python -m venv .venv
# Windows:  .venv\Scripts\activate        macOS/Linux:  source .venv/bin/activate
pip install -r requirements-dev.txt
python -m app.seed                      # synthetic demo data (safe to re-run)
uvicorn app.main:app --reload           # http://localhost:8000   (API docs: /docs)
```
Open `http://localhost:8000` on a phone on the same Wi-Fi to try it as an installable app.

Demo logins (password `demo1234`): `asha1`, `asha2` (Marathi/Hindi), `officer1`, `admin`.

**Docker (app + PostgreSQL):** `docker compose up --build` → http://localhost:8000

**Tests:** `cd backend && python -m pytest -q` (backend, Alembic migration, NLU parity, and JS/Python risk-engine parity tests across 1,500+ generated cases).

## 3-minute demo
See [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md): one full journey (consent → visit → officer approval → SMS) and one failure path (network drops mid-visit, then syncs with no duplicate).

## Design pillars → where they live
Full map with "fails without it" reasoning: [docs/PILLAR_MAP.md](docs/PILLAR_MAP.md).

| Pillar | Implementation |
|---|---|
| Privacy & Consent (compulsory) | consent-before-record, read-back, withdrawal = erasure, field encryption, PHC-scoped access, pseudonymous audit |
| Inclusive Access | Marathi/Hindi/English, voice entry with read-back, large targets, shape+word+colour risk, assisted mode, SMS |
| Low-bandwidth & Offline | service worker + IndexedDB queue, idempotent `/api/sync`, on-device risk engine, tiny payloads, SMS path |
| Interoperability | adapters: ABDM lookup, PHC referral, SMS gateway, 108 prompt (mocked, swappable) |
| Auditability & Human Oversight | hash-chained audit log, status views, officer approval before any referral, never auto-dispatches 108 |
| Scale & Operations | stateless API, PostgreSQL, one-PHC pilot plan, load and cost notes in [docs/ROLLOUT_AND_OPS.md](docs/ROLLOUT_AND_OPS.md) |

## Layout
```
backend/   FastAPI, SQLAlchemy, risk engine, NLU, SMS, SLA worker, tests
frontend/  installable offline PWA (no build step): ASHA app + officer dashboard
docs/      architecture, privacy, pillar map, failure drill, clinical safety, rollout, demo script
```

## Tech choices (and why)
- **FastAPI + SQLAlchemy** (PostgreSQL in production, SQLite for local): boring, fast, easy to host free.
- **Rules + explainable model, not an LLM, for the risk decision:** every flag has a coded reason an officer can check; the optional gradient-boosted model can only *raise* concern.
- **Plain JavaScript PWA, no framework or build step:** smallest download on weak networks, runs from one command, works offline.
- **Open-source speech:** browser speech recognition when online; optional server-side Whisper (`pip install faster-whisper`). Offline, the form is the fallback.

## Known limits (honest list)
- Clinical thresholds need sign-off from the programme's medical officer; Marathi/Hindi text needs review by an ASHA trainer.
- External systems (ABDM, PHC referral, SMS gateway, 108) default to `mock` adapters; real HTTP adapters (`msg91`, `twilio`, `webhook`, `fhir_webhook`, `abdm` sandbox) are implemented behind env config and require credentials + DLT/sandbox registration. **IVR is not implemented** (SMS is the basic-phone channel in this build).
- Browser live speech recognition needs a network; offline voice typing works via Android keyboard dictation in the offline NLU box, and server-side Whisper (`faster-whisper`) requires installing the optional package.
- Database migrations are managed with Alembic (`alembic upgrade head`); ensure `ENVIRONMENT=production`, a strong `SECRET_KEY`, `SMS_WEBHOOK_SECRET`, a DPDP Act 2023 / health-data compliance review, and a security review before live clinical use.
