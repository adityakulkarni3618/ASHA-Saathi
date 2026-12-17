# 3-minute demo (one journey + one failure path)

Setup: `python -m app.seed`, `uvicorn app.main:app`. Phone/browser A = `asha1`, browser B = `officer1`. Language Marathi.

**0:00 Problem (15 s).** "ASHAs track pregnancies on paper; danger signs are caught late."

**0:15 Consent (25 s).** Register a woman: read the Marathi script, tick both boxes. Show she cannot be saved without them. Save → show her code.

**0:40 Visit (40 s).** New visit → tap Speak, say "BP 150/100, Hb 8.5, 34 weeks, headache". Show the read-back card, confirm. Save. Show **High risk**, reasons in Marathi, the 108 button, "officer must approve".

**1:20 Officer (35 s).** In browser B: the case is first in the queue with reasons, readings, history and a countdown. Reject needs a reason; **Approve referral**. Back on A: status → *Referred*; open the SMS outbox (admin) to show the message has no readings.

**1:55 Failure path (50 s).** Turn on airplane mode. Record another visit: it still gives a result and says "saved on this phone". Turn the network back on: the Sending tab empties. Replay the same request (or show the test) to prove no duplicate. Then save a visit with BP, Hb and weeks left empty → *Not sure – doctor will decide*; it lands in the officer queue instead of being guessed as "low".

**2:45 Close (15 s).** Audit page: "chain verified"; withdraw a woman's consent and show her data is erased.
