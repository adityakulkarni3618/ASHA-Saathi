// Static UI strings live in /i18n/{en,mr,hi}.json (preloaded once, zero AI/API calls on language switch).
// Clinical engine symptom & risk reason dictionaries remain here alongside risk rules.
const UI = { en: {}, mr: {}, hi: {} };
let loaded = false;

export async function initI18n() {
  if (loaded) return;
  const entries = await Promise.all(
    ["en", "mr", "hi"].map(async (code) => {
      try {
        const res = await fetch(`/i18n/${code}.json?v=36`, { cache: "force-cache" });
        if (!res.ok) return [code, {}];
        return [code, await res.json()];
      } catch {
        return [code, {}];
      }
    }),
  );
  for (const [code, map] of entries) {
    if (map && typeof map === "object") UI[code] = map;
  }
  loaded = true;
}

const SYMPTOMS = {
  en: { severe_headache: "Severe headache", blurred_vision: "Blurred vision", vaginal_bleeding: "Vaginal bleeding", convulsions: "Convulsions / fits", unconscious: "Unconscious", swelling: "Swelling of face or hands", fever: "Fever", severe_abdominal_pain: "Severe belly pain", reduced_fetal_movement: "Baby moving less", breathlessness: "Breathlessness", leaking_fluid: "Water leaking", labour_pain: "Labour pains", severe_vomiting: "Severe vomiting", heavy_postpartum_bleeding: "Heavy bleeding after delivery", high_fever_chills: "High fever with chills", foul_discharge: "Foul-smelling discharge", newborn_danger: "Newborn not feeding / breathing fast" },
  mr: { severe_headache: "तीव्र डोकेदुखी", blurred_vision: "धूसर दिसणे", vaginal_bleeding: "रक्तस्राव", convulsions: "झटके / आकडी", unconscious: "बेशुद्ध", swelling: "चेहरा/हातांना सूज", fever: "ताप", severe_abdominal_pain: "तीव्र पोटदुखी", reduced_fetal_movement: "बाळ कमी हलते", breathlessness: "धाप लागणे", leaking_fluid: "पाणी जाणे", labour_pain: "प्रसववेदना / कळा", severe_vomiting: "तीव्र उलट्या", heavy_postpartum_bleeding: "प्रसूतीनंतर जास्त रक्तस्राव", high_fever_chills: "थंडी वाजून जास्त ताप", foul_discharge: "दुर्गंधीयुक्त स्त्राव", newborn_danger: "बाळ दूध पीत नाही / धाप" },
  hi: { severe_headache: "तेज़ सिरदर्द", blurred_vision: "धुंधला दिखना", vaginal_bleeding: "रक्तस्राव", convulsions: "झटके / दौरे", unconscious: "बेहोश", swelling: "चेहरे/हाथों में सूजन", fever: "बुखार", severe_abdominal_pain: "तेज़ पेट दर्द", reduced_fetal_movement: "बच्चा कम हिल रहा", breathlessness: "सांस फूलना", leaking_fluid: "पानी निकलना", labour_pain: "प्रसव पीड़ा", severe_vomiting: "तेज़ उल्टी", heavy_postpartum_bleeding: "प्रसव के बाद ज़्यादा रक्तस्राव", high_fever_chills: "ठंड लगकर तेज़ बुखार", foul_discharge: "बदबूदार स्राव", newborn_danger: "नवजात दूध नहीं पी रहा / साँस तेज़" },
};

// reason code -> sentence. {placeholders} come from the engine's params.
const REASONS = {
  en: { bp_severe: "Very high blood pressure ({sys}/{dia})", bp_high: "High blood pressure ({sys}/{dia})", bp_shock: "Dangerously low blood pressure / shock ({sys}/{dia})", bp_borderline: "Blood pressure is borderline ({sys}/{dia})", bp_low: "Low blood pressure ({sys}/{dia})",
    hb_severe: "Severe anaemia (Hb {hb})", hb_moderate: "Moderate anaemia (Hb {hb})", hb_mild: "Mild anaemia (Hb {hb})", age_young: "Under 18 years", age_older: "35 years or older", post_term: "{weeks} weeks: past due date",
    preterm_labour: "Labour pains before 37 weeks", labour_signs: "Labour pains", preeclampsia_pattern: "High BP with headache, blurred vision or swelling (possible pre-eclampsia)",
    bp_incomplete: "Only one BP number was entered", bp_implausible: "BP {sys}/{dia} looks like a mistake", hb_implausible: "Hb {hb} looks like a mistake", age_implausible: "Age looks like a mistake", weeks_implausible: "Weeks pregnant looks like a mistake", pnc_days_implausible: "Post-delivery days look like a mistake",
    bp_missing: "BP was not measured", voice_unconfirmed: "Spoken values were not confirmed", model_flag: "Second-opinion model asked for a doctor's look",
    trend_bp_jump: "BP rose sharply since last visit ({prev_sys}/{prev_dia} → {sys}/{dia})", trend_hb_drop: "Haemoglobin dropped sharply ({prev_hb} → {hb})", high_risk_history: "Previous pregnancy complication noted",
    temp_high_fever: "High maternal fever ({temp}°C)", temp_fever: "Fever ({temp}°C)", temp_hypothermia: "Low body temperature ({temp}°C)",
    pulse_critical: "Critical maternal pulse ({pulse} bpm)", pulse_high: "Rapid pulse ({pulse} bpm)",
    spo2_critical: "Critically low oxygen SpO₂ ({spo2}%)", spo2_low: "Low oxygen SpO₂ ({spo2}%)",
    preeclampsia_proteinuria: "High BP/swelling with urine protein {val} (pre-eclampsia sign)", urine_protein_high: "High urine protein ({val})", urine_protein_watch: "Urine protein {val}",
    baby_temp_danger: "Newborn abnormal temperature ({temp}°C)", baby_fast_breathing: "Newborn fast breathing ({rr}/min)", baby_jaundice: "Newborn jaundice seen",
    temp_implausible: "Temperature {temp}°C looks like a mistake", pulse_implausible: "Pulse {pulse} looks like a mistake", spo2_implausible: "SpO₂ {spo2}% looks like a mistake",
    baby_temp_implausible: "Newborn temperature {temp}°C looks like a mistake", baby_resp_implausible: "Newborn breathing rate {rr} looks like a mistake",
    rh_negative_antid: "Rh-negative ({bg}): check Anti-D prophylaxis at 28w / post-delivery" },
  mr: { bp_severe: "रक्तदाब खूप जास्त ({sys}/{dia})", bp_high: "रक्तदाब जास्त ({sys}/{dia})", bp_shock: "रक्तदाब धोकादायकरीत्या कमी ({sys}/{dia})", bp_borderline: "रक्तदाब सीमारेषेवर ({sys}/{dia})", bp_low: "रक्तदाब कमी ({sys}/{dia})",
    hb_severe: "तीव्र रक्तक्षय (Hb {hb})", hb_moderate: "मध्यम रक्तक्षय (Hb {hb})", hb_mild: "सौम्य रक्तक्षय (Hb {hb})", age_young: "18 वर्षांपेक्षा कमी वय", age_older: "35 वर्षे किंवा जास्त वय", post_term: "{weeks} आठवडे: तारीख उलटून गेली",
    preterm_labour: "37 आठवड्यांपूर्वी प्रसववेदना", labour_signs: "प्रसववेदना", preeclampsia_pattern: "जास्त BP सोबत डोकेदुखी, धूसर दिसणे किंवा सूज (प्रीक्लॅम्पसियाची शक्यता)",
    bp_incomplete: "BP चा एकच आकडा भरला", bp_implausible: "BP {sys}/{dia} चुकीचा वाटतो", hb_implausible: "Hb {hb} चुकीचा वाटतो", age_implausible: "वय चुकीचे वाटते", weeks_implausible: "आठवडे चुकीचे वाटतात", pnc_days_implausible: "प्रसूतीनंतरचे दिवस चुकीचे वाटतात",
    bp_missing: "BP मोजला नाही", voice_unconfirmed: "बोललेले आकडे पक्के केले नाहीत", model_flag: "दुसऱ्या तपासणीने डॉक्टरांना दाखवायला सांगितले",
    trend_bp_jump: "मागील भेटीपेक्षा BP झपाट्याने वाढला ({prev_sys}/{prev_dia} → {sys}/{dia})", trend_hb_drop: "हिमोग्लोबिन झपाट्याने घटले ({prev_hb} → {hb})", high_risk_history: "मागील गर्भधारणेतील गुंतागुंत नोंदवली आहे",
    temp_high_fever: "तीव्र ताप ({temp}°C)", temp_fever: "ताप ({temp}°C)", temp_hypothermia: "शरीराचे तापमान खूप कमी ({temp}°C)",
    pulse_critical: "धोकादायक नाडी दर ({pulse} bpm)", pulse_high: "वेगवान नाडी ({pulse} bpm)",
    spo2_critical: "अति-कमी ऑक्सिजन SpO₂ ({spo2}%)", spo2_low: "कमी ऑक्सिजन SpO₂ ({spo2}%)",
    preeclampsia_proteinuria: "जास्त BP/सूज आणि लघवीत प्रोटीन {val} (प्रीक्लॅम्पसियाची शक्यता)", urine_protein_high: "लघवीत जास्त प्रोटीन ({val})", urine_protein_watch: "लघवीत प्रोटीन {val}",
    baby_temp_danger: "बाळाचे तापमान असुरक्षित ({temp}°C)", baby_fast_breathing: "बाळाचा श्वास खूप जलद ({rr}/मिनिट)", baby_jaundice: "नवजात बाळाला कावीळ",
    temp_implausible: "तापमान {temp}°C चुकीचे वाटते", pulse_implausible: "नाडी {pulse} चुकीची वाटते", spo2_implausible: "SpO₂ {spo2}% चुकीचे वाटते",
    baby_temp_implausible: "बाळाचे तापमान {temp}°C चुकीचे वाटते", baby_resp_implausible: "बाळाचा श्वास दर {rr} चुकीचा वाटतो",
    rh_negative_antid: "Rh-निगेटिव्ह ({bg}): 28 आठवडे / प्रसूतीनंतर Anti-D इंजेक्शनची तपासणी करा" },
  hi: { bp_severe: "रक्तचाप बहुत ज़्यादा ({sys}/{dia})", bp_high: "रक्तचाप ज़्यादा ({sys}/{dia})", bp_shock: "रक्तचाप ख़तरनाक रूप से कम ({sys}/{dia})", bp_borderline: "रक्तचाप सीमा पर ({sys}/{dia})", bp_low: "रक्तचाप कम ({sys}/{dia})",
    hb_severe: "गंभीर खून की कमी (Hb {hb})", hb_moderate: "मध्यम खून की कमी (Hb {hb})", hb_mild: "हल्की खून की कमी (Hb {hb})", age_young: "18 वर्ष से कम उम्र", age_older: "35 वर्ष या ज़्यादा उम्र", post_term: "{weeks} सप्ताह: तारीख़ निकल गई",
    preterm_labour: "37 सप्ताह से पहले प्रसव पीड़ा", labour_signs: "प्रसव पीड़ा", preeclampsia_pattern: "ज़्यादा BP के साथ सिरदर्द, धुंधला दिखना या सूजन (प्रीक्लेम्पसिया की आशंका)",
    bp_incomplete: "BP की सिर्फ़ एक संख्या भरी", bp_implausible: "BP {sys}/{dia} गलत लगता है", hb_implausible: "Hb {hb} गलत लगता है", age_implausible: "उम्र गलत लगती है", weeks_implausible: "सप्ताह गलत लगते हैं", pnc_days_implausible: "प्रसव बाद के दिन गलत लगते हैं",
    bp_missing: "BP नहीं नापा", voice_unconfirmed: "बोली गई संख्याएँ पक्की नहीं की गईं", model_flag: "दूसरी जाँच ने डॉक्टर को दिखाने को कहा",
    trend_bp_jump: "पिछली विज़िट से BP तेज़ी से बढ़ा ({prev_sys}/{prev_dia} → {sys}/{dia})", trend_hb_drop: "हीमोग्लोबिन तेज़ी से गिरा ({prev_hb} → {hb})", high_risk_history: "पिछले गर्भ की जटिलता दर्ज है",
    temp_high_fever: "तेज़ बुखार ({temp}°C)", temp_fever: "बुखार ({temp}°C)", temp_hypothermia: "तापमान बहुत कम ({temp}°C)",
    pulse_critical: "ख़तरनाक नाड़ी दर ({pulse} bpm)", pulse_high: "तेज़ नाड़ी ({pulse} bpm)",
    spo2_critical: "अति-कम ऑक्सीजन SpO₂ ({spo2}%)", spo2_low: "कम ऑक्सीजन SpO₂ ({spo2}%)",
    preeclampsia_proteinuria: "ज़्यादा BP/सूजन व यूरिन प्रोटीन {val} (प्रीक्लेम्पसिया संकेत)", urine_protein_high: "यूरिन प्रोटीन अधिक ({val})", urine_protein_watch: "यूरिन प्रोटीन {val}",
    baby_temp_danger: "शिशु का तापमान असामान्य ({temp}°C)", baby_fast_breathing: "शिशु की साँस बहुत तेज़ ({rr}/मिनट)", baby_jaundice: "शिशु में पीलिया",
    temp_implausible: "तापमान {temp}°C गलत लगता है", pulse_implausible: "नाड़ी {pulse} गलत लगती है", spo2_implausible: "SpO₂ {spo2}% गलत लगता है",
    baby_temp_implausible: "शिशु तापमान {temp}°C गलत लगता है", baby_resp_implausible: "शिशु साँस दर {rr} गलत लगती है",
    rh_negative_antid: "Rh-नेगेटिव ({bg}): 28 सप्ताह / प्रसव के बाद Anti-D इंजेक्शन की जाँच करें" },
};

let lang = (typeof localStorage !== "undefined" && localStorage.getItem("lang")) || "mr";
const fill = (s, p = {}) => String(s).replace(/\{(\w+)\}/g, (_, k) => (p[k] ?? ""));

export const getLang = () => lang;
export function setLang(l) { lang = UI[l] ? l : "mr"; try { localStorage.setItem("lang", lang); } catch {} document.documentElement.lang = lang; }
export const tIn = (l, key, p) => fill((UI[l]?.[key]) ?? (UI.en?.[key]) ?? key, p);
export const t = (key, p) => fill((UI[lang]?.[key]) ?? (UI.en?.[key]) ?? key, p);
export const symptomName = (code, l = lang) => SYMPTOMS[l]?.[code] || code;
export const reasonText = (r, l = lang) => r.code.startsWith("sym_") ? symptomName(r.code.slice(4), l) : fill((REASONS[l]?.[r.code] ?? REASONS.en[r.code] ?? r.code), r.params || {});
export const SPEECH_LANG = { mr: "mr-IN", hi: "hi-IN", en: "en-IN" };
export const LANGS = [["mr", "मराठी"], ["hi", "हिन्दी"], ["en", "English"]];
