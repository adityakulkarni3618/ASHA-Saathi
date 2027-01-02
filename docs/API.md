# API

Interactive docs at `/docs` (OpenAPI). Summary:

| Method & path | Who | Purpose |
|---|---|---|
| `POST /api/auth/login` · `GET /api/auth/me` · `PATCH /api/auth/profile` · `POST /api/auth/password` · `POST /api/auth/logout-all` · `POST /api/auth/activate` | all | sign in; current user; update profile language; change password; revoke other sessions; activate via invite code |
| `GET /api/bootstrap?since=` | ASHA | her women + villages for offline use (supports incremental delta sync) |
| `POST /api/sync` | ASHA | idempotent batch: `create_woman`, `create_visit`, `record_delivery`, `update_birth_plan`, `log_missed_visit`, `withdraw_consent` |
| `GET /api/field/claims` · `/api/field/claims/register` | ASHA | personal 30-day NHM/HBNC incentive tally & printable voucher items |
| `GET /api/women`, `/api/women/{code}` | ASHA | her women |
| `POST /api/voice/parse` | ASHA | dictation → fields + read-back text |
| `POST /api/voice/transcribe` | ASHA | optional server Whisper |
| `GET /api/integrations/abdm/lookup` | ASHA | ABDM lookup (mock or sandbox) |
| `POST /api/events/108` | ASHA | log tap on one-tap Call 108 button in audit trail |
| `GET /api/referrals?status=` · `GET /api/referrals/stream` · `POST /api/referrals/{id}/decision` | officer/admin | review queue; real-time SSE alert stream; approve or reject |
| `POST /api/referrals/{id}/outcome` | ASHA/officer/fru_staff/admin | close the referral loop (`arrived`, `treated_phc`, `referred_fru`, `delivered`, `lost_to_followup`) |
| `POST /api/referrals/{id}/transport` · `/teleconsult` | ASHA/officer/fru_staff/admin | update 108/ambulance stage (`requested` → `assigned` → `en_route` → `arrived`); launch/set teleconsult link |
| `GET /api/referrals/fru` | officer/fru_staff/admin | incoming approved high-risk referrals sorted by ambulance transit stage |
| `GET /api/watchlist` · `/api/stats` · `/api/stats/phcs` · `/api/stats/nhm-claims` | officer/admin | follow-up list; programme numbers; per-PHC breakdown; 30-day NHM claim tally |
| `POST /api/admin/reassign` · `GET /api/admin/sync-diagnostics` | officer/admin | leave/village ASHA cohort transfer; de-identified offline sync batch health |
| `GET /api/audit` · `/api/audit/verify` | officer/admin | audit trail; chain check |
| `GET /api/outbox` · `POST /api/sla/run` · `POST /api/sla/cron` | admin / cron (`X-Webhook-Secret`) | SMS outbox; run escalation + dispatch now |
| `GET/POST /api/admin/users`, `POST .../users/{id}/revoke`, `/villages`, `/phcs`, `/invites` · `GET /api/admin/system` | admin | manage ASHAs, officers, session revocation, villages, invite codes; readiness check |
| `GET /api/admin/adapters` · `POST /api/admin/adapters/probe` · `GET /api/admin/dlt-check` | admin | adapter readiness diagnostics; DLT SMS template validator |
| `GET /api/admin/export/referrals.csv`, `/handover.csv`, `/audit.csv`, `/hmis.csv` | officer/admin | de-identified CSV exports, shift handover list, & monthly HMIS aggregate |
| `GET /api/public/status/{code}` | anyone | one status word |
| `POST /api/public/withdraw` | anyone (code + registered mobile) | self-service data erasure |
| `GET /api/public/fru-pass/{token}` · `POST .../checkin` | scoped arrival token | single-referral CHC/FRU arrival check-in without full PHC queue access |
| `POST /api/sms/inbound` · `POST /api/whatsapp/inbound` | SMS / WA gateway (secret header) | `VISIT` (ANC + `PNC <DAY>`, `TEMP`, `PULSE`, `SPO2`, `PROT`) / `STATUS` / `WITHDRAW` |
| `POST /api/ivr/inbound` | IVR gateway (secret header) | voice DTMF screening (`json` or `twiml` XML) |
| `POST /api/admin/phcs`, `PATCH /api/admin/phcs/{id}` | admin | create/update PHCs and block coordinator alert numbers |
| `POST /api/admin/outbox/retry` | admin | requeue and dispatch failed SMS messages |
| `POST /api/admin/sim/sms`, `/sim/whatsapp`, `/sim/ivr` | admin | interactive SMS, WhatsApp & IVR demo/training simulator |
| `GET /healthz` · `GET /readyz` · `GET /metrics` | ops | liveness; DB readiness; de-identified Prometheus metrics |

`create_woman` example:
```json
{"ops":[{"op":"create_woman","client_uuid":"<uuid>","code":"K7M2Q9XD","display_name":"Sunita","age":24,
"village_id":1,"consent":{"given":true,"method":"spoken","language":"mr","read_back_confirmed":true}}]}
```
