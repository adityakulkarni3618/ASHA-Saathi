# Architecture

```
 ASHA phone (PWA)                     Basic phone               PHC officer (browser)
 ├ IndexedDB: women + queue           └ SMS: VISIT/STATUS/WITHDRAW   └ dashboard
 ├ on-device risk engine (JS)                  │                         │
 └ service worker (app shell)                  ▼                         ▼
          │  POST /api/sync (idempotent)   POST /api/sms/inbound     GET/POST /api/referrals
          └────────────────────────────────┬───────────────────────────┘
                                           ▼
                         FastAPI  (auth, RBAC, rate limits, security headers)
                         ├ services.py   consent · visits · referrals · erasure · SLA
                         ├ risk.py       transparent rules (+ ml_assist: may only raise concern)
                         ├ nlu.py        Marathi/Hindi/English dictation → fields (read-back first)
                         ├ audit.py      hash-chained, no personal data
                         └ integrations/ abdm · phc · sms_gateway · ambulance  (mock adapters)
                                           ▼
                                PostgreSQL (SQLite locally)
 Background worker (every 60 s): escalate overdue referrals, retry queued SMS
```

## Key decisions
**Offline-first sync.** Every action gets a client-made UUID and is stored on the phone first. The
phone replays its queue to `/api/sync`; the server treats a repeated UUID as "already done" and
returns the stored result. Each op commits separately, so one bad record never blocks the rest.
Retryable failures (network) stay queued; permanent ones (validation, consent) are shown to the ASHA.

**Two risk engines, one behaviour.** The phone needs an answer with no network, so the rules exist in
`frontend/js/risk.js` and `backend/app/risk.py`. The server result is authoritative and replaces the
phone's provisional one on sync. `tests/test_risk_parity.py` keeps them identical.

**Uncertainty escalates.** Missing, implausible or unconfirmed-voice values lower confidence below
60%, which sends the case to an officer. The system never fills a gap with a guess.

**Human approval before irreversible actions.** A referral reaches the facility only after an
officer approves. 108 is never dispatched automatically; the ASHA is prompted to call.

**Data model.** `Woman` (first name or nickname only, age, optional encrypted phone) → `Visit`
(readings, risk, reasons) → `Referral` (status, SLA clock). `ConsentRecord` has no foreign key to the
woman so proof of consent/withdrawal survives erasure. `AuditLog` stores pseudonymous references.

## Scaling path
Stateless API behind a load balancer; PostgreSQL with Alembic migrations (`alembic upgrade head`); advisory-locked hash-chained audit writes (`pg_advisory_xact_lock`); dedicated SLA/outbox worker (`python -m app.worker` using `FOR UPDATE SKIP LOCKED` with `RUN_BACKGROUND_WORKER=false` on API nodes); Redis sliding-window rate limiting (`REDIS_URL`).
