# 3-minute demo (one journey + one failure path)

Setup: `python -m app.seed`, `uvicorn app.main:app` (or `docker compose up --build`). Phone/browser A = `asha1`, browser B = `officer1` / `admin`. Language Marathi.

**0:00 Problem (15 s).** "ASHAs track pregnancies and postnatal checks on paper; danger signs are caught late."

**0:15 Consent & QR Card (25 s).** Register a woman: tap **Listen aloud** for the Marathi script, tick both boxes. Show she cannot be saved without them. Save → show her 8-character code + offline scannable QR card.

**0:40 Visit (40 s).** New visit (ANC or PNC 0–42d) → tap Speak or type in the offline dictation box: `"BP 150/100, Hb 8.5, 34 weeks, headache"`. Show the read-back card (with Listen aloud), confirm. Save. Show **High risk**, reasons in Marathi, the **Call 108** button (logged to audit on tap), and "officer must approve".

**1:20 Officer & Outcome Closure (35 s).** In browser B: the case is first in the queue with vitals trend sparkline, reasons, history, and a live countdown. Reject needs a reason; pick a preset note and **Approve referral**. Back on A: **Recent PHC decisions** & **Help go to PHC** show *Referred*, and ASHA or officer can close the loop (`Arrived at PHC` → `Treated` / `Delivered`); open the Admin **Phone Sim** & **SMS outbox** to test IVR/SMS and verify zero clinical readings leak.

**1:55 Failure path (50 s).** Turn on airplane mode. Record another visit: it still gives a result and says "saved on this phone". Turn the network back on: the Sending tab empties. Replay the same request (or show the test) to prove no duplicate. Then save a visit with BP, Hb and weeks left empty → *Not sure – doctor will decide*; it lands in the officer queue instead of being guessed as "low".

**2:45 Close (15 s).** Audit page: "chain verified"; demonstrate self-service withdrawal (`STATUS` page or `WITHDRAW` SMS) and confirm her data is erased.
