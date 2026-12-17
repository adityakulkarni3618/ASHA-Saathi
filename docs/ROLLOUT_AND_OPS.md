# Rollout and operations

All numbers below are **planning assumptions to verify with the health department**, not measurements.

## First-district pilot: one PHC, then a block
- **Weeks 0-2 (prep):** clinical review of rules; translate/verify Marathi & Hindi; agree PHC officer roster and the 30-min response expectation; register the PHC, villages and ASHA phones.
- **Weeks 3-6 (one PHC):** train ~25 ASHAs (1 hour + practice); each registers her own women with consent; officer reviews daily; weekly review of escalations and wrong flags.
- **Weeks 7-12:** adjust rules/wording; add the real SMS gateway and ABDM sandbox; expand to the block.
- **Go / no-go for expansion:** median officer decision time, share of escalations, ASHA drop-offs, any unsafe miss reviewed by the medical officer.

## Load
A PHC area: about 25 ASHAs × ~30 women ≈ 750 women, 1-2 visits each per month ≈ 1,500 visits/month. Even a
heavy village-health-day peak (say 300 visits in a few hours) is a few requests per minute: one small
server and a small PostgreSQL instance are enough. Offline batching means bursts arrive as a few
`/api/sync` calls, not hundreds of small ones.

## Running cost (order of magnitude)
- Hosting: one small VM or free-tier container + managed Postgres. Low thousands of rupees a month at pilot scale.
- SMS: the main variable cost; roughly 2-4 SMS per high-risk case, 0-1 for low-risk. Confirm the per-SMS price with the gateway/DLT provider.
- Speech: browser recognition is free; self-hosted Whisper needs a CPU/GPU box only if used.

## Operations
Health check `/healthz`; structured logs; daily DB backup and restore test; monitor: queue depth, overdue referrals, failed SMS, audit-chain verify (daily job calling `/api/audit/verify`); rotate `SECRET_KEY` with a planned re-encryption step; keep seed data out of production (`SEED_ON_START=false`).
