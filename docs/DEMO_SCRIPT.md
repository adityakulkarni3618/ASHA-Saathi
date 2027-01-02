# 3-minute demo (one journey + one failure path)

Setup: `python -m app.seed`, `uvicorn app.main:app` (or `docker compose up --build`). Phone/browser A = `asha1`, browser B = `officer1` / `fru1` / `admin` (`demo1234`). Language Marathi.

**0:00 Problem (15 s).** "ASHAs track pregnancies and postnatal checks on paper; danger signs are caught late."

**0:15 Consent, Rh & QR Card (25 s).** Register a woman (optionally note Rh− blood group & emergency family mobile): tap **Listen aloud** for the Marathi script, tick both boxes. Show she cannot be saved without them. Save → show her 8-character code + offline scannable QR card.

**0:40 Visit & Pocket Guide (40 s).** New visit (ANC or PNC/HBNC 0–42d) → tap pictorial symptom chips or type in the offline dictation box: `"BP 150/100, Hb 8.5, 34 weeks, headache"`. Show the read-back card (with Listen aloud), confirm. Save. Show **High risk**, reasons in Marathi, the **Call 108** button (logged to audit on tap), and "officer must approve".

**1:20 Officer, FRU Desk & Teleconsult (35 s).** In browser B (`officer1` / `fru1`): the case is first in the queue with vitals trend sparkline, reasons, **Teleconsult Video** link, and a live countdown. Reject needs a reason; pick a preset note and **Approve referral** → shares a **Scoped FRU Arrival Pass**. Track ambulance (`En Route → Arrived`) on **FRU Desk** (`#/fru`) and verify SMS/WhatsApp/IVR in **Phone Sim**.

**1:55 Offline Queue & Beat (50 s).** Turn on airplane mode. Record another visit + check **Today's Village Beat (`#/beat`)**: it still gives a result and says "saved on this phone". Turn the network back on: the Sync tab empties (and supports JSON backup/restore + conflict diff inspection). Then save a visit with BP, Hb and weeks left empty → *Not sure – doctor will decide*; it lands in the officer queue instead of being guessed as "low".

**2:45 Close (15 s).** Audit page: "chain verified"; demonstrate self-service withdrawal (`STATUS` page or `WITHDRAW` SMS) and confirm her data is erased.
