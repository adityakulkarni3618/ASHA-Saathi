# Failure drill

| # | What fails | What the system does | Where proven |
|---|---|---|---|
| 1 | **Network drops** during or after a visit | The visit is saved on the phone with an on-device risk result and a "will send" label. Queue replays automatically when back online. Replays are idempotent, so no duplicate, no loss. | `test_replayed_batch_creates_no_duplicates`, `test_late_sync_keeps_original_visit_date` |
| 2 | **Input is unclear / misheard / implausible** | Voice is read back and needs a "Yes". Missing or absurd values drop confidence under 60%; the case is labelled *Not sure* and goes to an officer. Never guessed. | `test_unsure_input_escalates_not_guesses`, `test_implausible_values_escalate_instead_of_guessing` |
| 3 | **Officer does not respond** | After 30 minutes the case escalates once: ASHA told to call PHC/108, block coordinator alerted, audit entry written. | `test_silent_officer_triggers_escalation` |
| 4 | Server restarts mid-sync | Each op commits separately; unacknowledged ops stay queued and replay. | sync design |
| 5 | Wrong or tampered audit history | Hash chain breaks; the Audit page and `/api/audit/verify` flag the first altered entry. | `test_audit_chain_detects_tampering` |
| 6 | Woman withdraws consent | Everything erased, SMS purged; repeat is harmless. | `test_withdrawal_erases_everything_but_keeps_proof` |
| 7 | SMS gateway down | Messages stay queued and retry (5 attempts) from the background worker. | `dispatch_outbox` |
