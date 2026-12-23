# Clinical safety

**This is a screening aid. It does not diagnose, and it has not been clinically validated.**

## Rules implemented (`backend/app/risk.py`, mirrored in `frontend/js/risk.js`, `rules-1.2`)
| Finding | Effect |
|---|---|
| BP ≥ 160 or diastolic ≥ 110 | High, critical (call 108) |
| BP ≥ 140 or diastolic ≥ 90 | High |
| BP < 80 systolic (shock) | High, critical (call 108) |
| BP ≥ 130 or diastolic ≥ 85 / systolic 80–89 | Watch contributors |
| Hb < 7 | High · Hb 7–9.9 moderate · 10–10.9 mild |
| Convulsions, vaginal bleeding, unconscious, heavy postpartum bleeding, newborn danger | High, critical (call 108) |
| Severe headache, blurred vision, severe abdominal pain, reduced fetal movement, leaking fluid, breathlessness, high fever with chills, foul discharge | High |
| Swelling, fever, severe vomiting | Watch contributors |
| High BP with headache / blurred vision / swelling | critical (possible pre-eclampsia) |
| Labour pains (before 37 weeks flagged as preterm) | High |
| Age < 18 or ≥ 35 · ≥ 42 weeks (ANC) | Watch contributors |
| Postnatal Care (`visit_type="pnc"`, 0–42 days) | Validates postpartum days instead of gestation weeks; HBNC 3d/7d revisit schedule |
Levels: High if any High rule fires or score ≥ 50; Watch if score ≥ 20; else Low.

These follow the danger-sign and high-risk criteria used in MoHFW programmes (PMSMA, ASHA training
material) **as understood by the team**. A medical officer must review every threshold.

## Safety principles built in
- Missing/implausible data lowers confidence and escalates to a human; it never silently passes as "Low".
- The optional model can only raise concern, never lower a rule result.
- Every flag shows its reasons; the officer decides referrals.
- Messages to the woman contain no clinical detail.

## Required before any real use
Clinical review and sign-off of thresholds; validation on real, consented, anonymised outcomes;
review of Marathi/Hindi wording by ASHA trainers; a defined clinical-governance owner; regulatory
assessment for software used in care decisions.
