# Failure drill

| # | What fails | What the system does | Where proven |
|---|---|---|---|
| 1 | **Network drops** during or after a visit | The visit is saved on the phone with an on-device risk result (ANC or PNC) and a "will send" label. Queue replays automatically when back online. Replays are idempotent, so no duplicate, no loss. | `test_replayed_batch_creates_no_duplicates`, `test_late_sync_keeps_original_visit_date`, Playwright E2E |
| 2 | **Input is unclear / misheard / implausible** | Voice/dictation is read back and needs a "Yes". Missing or absurd values drop confidence under 60%; the case is labelled *Not sure* and goes to an officer. Never guessed. | `test_unsure_input_escalates_not_guesses`, `test_implausible_values_escalate_instead_of_guessing` |
| 3 | **Officer does not respond** | After 30 minutes the case escalates once (`FOR UPDATE SKIP LOCKED`): ASHA told to call PHC/108, block coordinator alerted, audit entry written. | `test_silent_officer_triggers_escalation` |
| 4 | Server restarts mid-sync | Each op commits separately; unacknowledged ops stay queued and replay (`syncNow` serialized). | `test_one_bad_op_does_not_block_the_rest` |
| 5 | Wrong or tampered audit history (or concurrent writes) | Advisory/local-locked hash chain prevents concurrent forks; `/api/audit/verify` and `python -m app.preflight` flag any altered entry. | `test_audit_chain_detects_tampering`, `test_qr_encoder_and_concurrent_audit_chain` |
| 6 | Woman withdraws consent | App, public self-service (`POST /api/public/withdraw`), SMS (`WITHDRAW`), and IVR erase everything and purge SMS; repeat is harmless. | `test_withdrawal_erases_everything_but_keeps_proof`, `test_public_self_service_withdraw` |
| 7 | SMS gateway down | Messages stay queued and retry (5 attempts) from the background worker, with `provider_ref`/`last_error` logged and admin `POST /api/admin/outbox/retry`. | `dispatch_outbox`, `test_secret_key_rotation_and_admin_phc_outbox_retry` |
