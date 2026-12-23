// Mirror of backend/app/risk.py. Gives the ASHA the same provisional answer with no network.
// The server recomputes and is authoritative; tests/test_risk_parity.py keeps both in step.
export const ENGINE_VERSION = "rules-1.2";
export const CRITICAL = ["convulsions", "heavy_postpartum_bleeding", "newborn_danger", "unconscious", "vaginal_bleeding"];
export const DANGER = ["blurred_vision", "breathlessness", "foul_discharge", "high_fever_chills", "leaking_fluid", "reduced_fetal_movement", "severe_abdominal_pain", "severe_headache"];
export const MILD = { fever: 20, severe_vomiting: 15, swelling: 15 };
export const ALL_SYMPTOMS = [...CRITICAL, ...DANGER, ...Object.keys(MILD), "labour_pain"].sort();

const nn = (x) => x !== null && x !== undefined;

export function assess({ age, weeks, bp_sys, bp_dia, hb, symptoms, entered_via = "app", readback_confirmed = true, visit_type = "anc", postpartum_days = null }) {
  const sy = new Set((symptoms || []).filter((s) => ALL_SYMPTOMS.includes(s)));
  const vtype = visit_type === "pnc" ? "pnc" : "anc";
  const a = { level: "low", score: 0, confidence: 95, uncertain: false, critical: false, advice: "routine", reasons: [], needs_officer: false, version: ENGINE_VERSION };
  let score = 0, forceHigh = false, suspect = false, conf = 95;
  const add = (code, points, severity, params = {}) => { score += points; a.reasons.push({ code, points, severity, params }); };
  const info = (code, params = {}) => a.reasons.push({ code, points: 0, severity: "info", params });

  let bpPresent = nn(bp_sys) && nn(bp_dia);
  if (nn(bp_sys) !== nn(bp_dia)) { suspect = true; info("bp_incomplete"); }
  if (bpPresent && !(bp_sys >= 50 && bp_sys <= 300 && bp_dia >= 30 && bp_dia <= 200 && bp_dia < bp_sys)) {
    suspect = true; bpPresent = false; info("bp_implausible", { sys: bp_sys, dia: bp_dia });
  }
  if (nn(hb) && !(hb >= 3 && hb <= 18)) { suspect = true; info("hb_implausible", { hb }); hb = null; }
  if (!nn(age) || !(age >= 10 && age <= 60)) { suspect = true; info("age_implausible", { age: nn(age) ? age : null }); }
  if (vtype === "anc") {
    if (nn(weeks) && !(weeks >= 1 && weeks <= 45)) { suspect = true; info("weeks_implausible", { weeks }); weeks = null; }
  } else {
    if (nn(postpartum_days) && !(postpartum_days >= 0 && postpartum_days <= 42)) { suspect = true; info("pnc_days_implausible", { days: postpartum_days }); postpartum_days = null; }
  }

  let bpHigh = false;
  if (bpPresent) {
    if (bp_sys >= 160 || bp_dia >= 110) { add("bp_severe", 60, "critical", { sys: bp_sys, dia: bp_dia }); a.critical = true; forceHigh = true; bpHigh = true; }
    else if (bp_sys >= 140 || bp_dia >= 90) { add("bp_high", 45, "high", { sys: bp_sys, dia: bp_dia }); forceHigh = true; bpHigh = true; }
    else if (bp_sys < 80) { add("bp_shock", 60, "critical", { sys: bp_sys, dia: bp_dia }); a.critical = true; forceHigh = true; }
    else if (bp_sys >= 130 || bp_dia >= 85) add("bp_borderline", 15, "watch", { sys: bp_sys, dia: bp_dia });
    else if (bp_sys < 90) add("bp_low", 20, "watch", { sys: bp_sys, dia: bp_dia });
  }
  if (nn(hb)) {
    if (hb < 7) { add("hb_severe", 50, "high", { hb }); forceHigh = true; }
    else if (hb < 10) add("hb_moderate", 25, "watch", { hb });
    else if (hb < 11) add("hb_mild", 10, "info", { hb });
  }
  if (nn(age) && age >= 10 && age <= 60) {
    if (age < 18) add("age_young", 20, "watch", { age });
    else if (age >= 35) add("age_older", 15, "watch", { age });
  }
  if (vtype === "anc" && nn(weeks) && weeks >= 42) add("post_term", 20, "watch", { weeks });

  for (const s of [...CRITICAL].sort()) if (sy.has(s)) { add("sym_" + s, 70, "critical"); a.critical = true; forceHigh = true; }
  for (const s of [...DANGER].sort()) if (sy.has(s)) { add("sym_" + s, 45, "high"); forceHigh = true; }
  for (const s of Object.keys(MILD).sort()) if (sy.has(s)) add("sym_" + s, MILD[s], "watch");
  if (sy.has("labour_pain")) {
    if (nn(weeks) && weeks < 37) add("preterm_labour", 60, "high", { weeks }); else add("labour_signs", 50, "high");
    forceHigh = true;
  }
  if (bpHigh && (sy.has("severe_headache") || sy.has("blurred_vision") || sy.has("swelling"))) {
    add("preeclampsia_pattern", 10, "critical"); a.critical = true; forceHigh = true;
  }

  if (!nn(bp_sys) && !nn(bp_dia)) { conf -= 25; info("bp_missing"); }
  if (!nn(bp_sys) && !nn(bp_dia) && !nn(hb)) conf -= 15;
  if (vtype === "anc" && !nn(weeks)) conf -= 10;
  if (vtype === "pnc" && !nn(postpartum_days)) conf -= 10;
  if (entered_via === "voice" && !readback_confirmed) { conf -= 40; info("voice_unconfirmed"); }
  if (suspect) conf = Math.min(conf, 30);
  conf = Math.max(5, Math.min(99, conf));

  a.score = Math.min(100, score);
  a.level = forceHigh || a.score >= 50 ? "high" : a.score >= 20 ? "watch" : "low";
  a.confidence = conf;
  a.uncertain = conf < 60;
  a.needs_officer = a.level === "high" || a.uncertain;
  a.advice = a.critical ? "call_108" : a.level === "high" ? "refer_phc" : a.uncertain ? "wait_officer" : a.level === "watch" ? "revisit_7d" : "routine";
  return a;
}
