// Offline mirror of backend/app/nlu.py so dictation / keyboard voice typing works without internet.
const DEVANAGARI = { "०": "0", "१": "1", "२": "2", "३": "3", "४": "4", "५": "5", "६": "6", "७": "7", "८": "8", "९": "9" };

const LEXICON = {
  severe_headache: ["डोकेदुखी", "डोके दुखत", "डोकं दुखत", "डोकं खूप दुखत", "चक्कर येते", "चक्कर आ", "सिर भारी", "सिरदर्द", "सिर दर्द", "headache", "head ache"],
  blurred_vision: ["धूसर", "अंधुक", "डोळ्यांसमोर अंधारी", "आंखों के आगे अंधेरा", "धुंधला", "धुंधली", "blurred", "blurry", "blur"],
  vaginal_bleeding: ["रक्तस्राव", "रक्तस्त्राव", "रक्त जात", "अंगावरून जात", "ब्लीडिंग", "खून बह", "खून", "bleeding", "spotting"],
  convulsions: ["झटके", "आकडी", "फिट", "दौरे", "दौरा", "convulsion", "fits", "seizure"],
  unconscious: ["बेशुद्ध", "बेहोश", "unconscious", "fainted"],
  swelling: ["पायांवर सूज", "हातापायांना सूज", "पैरों में सूजन", "चेहरे पर सूजन", "सूज", "सूजन", "swelling", "swollen"],
  fever: ["अंगात ताप", "अंग गरम", "बदन गर्म", "ताप", "बुखार", "fever"],
  severe_abdominal_pain: ["पोटदुखी", "पोटात दुखत", "पोट दुखत", "पेट दर्द", "पेट में दर्द", "abdominal pain", "stomach pain", "belly pain"],
  reduced_fetal_movement: ["बाळ हलत नाही", "हालचाल कमी", "हालचाल जाणवत नाही", "बच्चा हिल नहीं", "हरकत कम", "baby not moving", "less movement", "reduced movement"],
  breathlessness: ["धाप", "श्वास घेण्यास", "सांस फूल", "सांस लेने", "breathless", "short of breath"],
  leaking_fluid: ["पाणी जात", "पाणी गळत", "पानी निकल", "पानी रिस", "water broke", "leaking fluid", "water leaking"],
  labour_pain: ["कळा", "प्रसव", "labour pain", "labor pain", "contractions"],
  severe_vomiting: ["उलट्या", "उल्टी", "vomiting"],
  heavy_postpartum_bleeding: ["प्रसूतीनंतर रक्तस्राव", "प्रसव के बाद रक्तस्राव", "जास्त रक्तस्राव", "heavy bleeding", "postpartum bleeding"],
  high_fever_chills: ["थंडी वाजून ताप", "थंडी ताप", "ठंड लगकर बुखार", "high fever", "chills"],
  foul_discharge: ["दुर्गंधीयुक्त स्त्राव", "बदबूदार स्राव", "foul discharge", "bad smell discharge"],
  newborn_danger: ["बाळ दूध पीत नाही", "बाळाला धाप", "बच्चा दूध नहीं", "बच्चे को सांस", "newborn not feeding", "baby not breathing"],
};
const SELF_NEGATIVE = new Set(["बाळ हलत नाही", "हालचाल जाणवत नाही", "बच्चा हिल नहीं", "baby not moving"]);
const NEG_AFTER = /^\s*(?:नाही|नाहीत|नसून|नहीं|नही|nahi|nahin|not|no)(?=\s|$|[,.;])/;
const NEG_BEFORE = /(?:^|\s)(?:no|not|without|none)\s*$/;

const READBACK = {
  en: { intro: "I heard:", bp: "BP {s}/{d}", hb: "Hb {v}", weeks: "{v} weeks", age: "age {v}", temp: "temp {v} C", pulse: "pulse {v}", spo2: "SpO2 {v}%", sym: "symptoms: {v}", none_sym: "no symptoms", nothing: "I could not hear any values. Please try again." },
  mr: { intro: "मी ऐकले:", bp: "रक्तदाब {s}/{d}", hb: "हिमोग्लोबिन {v}", weeks: "{v} आठवडे", age: "वय {v}", temp: "तापमान {v} C", pulse: "नाडी {v}", spo2: "ऑक्सिजन {v}%", sym: "लक्षणे: {v}", none_sym: "कोणतीही लक्षणे नाहीत", nothing: "मला काही ऐकू आले नाही. कृपया पुन्हा सांगा." },
  hi: { intro: "मैंने सुना:", bp: "रक्तचाप {s}/{d}", hb: "हीमोग्लोबिन {v}", weeks: "{v} सप्ताह", age: "उम्र {v}", temp: "तापमान {v} C", pulse: "नाड़ी {v}", spo2: "ऑक्सीजन {v}%", sym: "लक्षण: {v}", none_sym: "कोई लक्षण नहीं", nothing: "मुझे कुछ सुनाई नहीं दिया। कृपया दोबारा बोलें।" },
};

const SYMPTOM_LABELS = {
  en: { severe_headache: "severe headache", blurred_vision: "blurred vision", vaginal_bleeding: "vaginal bleeding", convulsions: "convulsions", unconscious: "unconscious", swelling: "swelling of face/hands", fever: "fever", severe_abdominal_pain: "severe abdominal pain", reduced_fetal_movement: "baby moving less", breathlessness: "breathlessness", leaking_fluid: "leaking fluid", labour_pain: "labour pain", severe_vomiting: "severe vomiting", heavy_postpartum_bleeding: "heavy bleeding after delivery", high_fever_chills: "high fever with chills", foul_discharge: "foul-smelling discharge", newborn_danger: "newborn danger sign" },
  mr: { severe_headache: "तीव्र डोकेदुखी", blurred_vision: "धूसर दिसणे", vaginal_bleeding: "रक्तस्राव", convulsions: "झटके/आकडी", unconscious: "बेशुद्ध", swelling: "चेहरा/हातांना सूज", fever: "ताप", severe_abdominal_pain: "तीव्र पोटदुखी", reduced_fetal_movement: "बाळाची हालचाल कमी", breathlessness: "धाप लागणे", leaking_fluid: "पाणी जाणे", labour_pain: "प्रसववेदना/कळा", severe_vomiting: "तीव्र उलट्या", heavy_postpartum_bleeding: "प्रसूतीनंतर जास्त रक्तस्राव", high_fever_chills: "थंडी वाजून जास्त ताप", foul_discharge: "दुर्गंधीयुक्त स्त्राव", newborn_danger: "नवजात बाळाचे धोक्याचे लक्षण" },
  hi: { severe_headache: "तेज़ सिरदर्द", blurred_vision: "धुंधला दिखना", vaginal_bleeding: "रक्तस्राव", convulsions: "झटके/दौरे", unconscious: "बेहोश", swelling: "चेहरे/हाथों में सूजन", fever: "बुखार", severe_abdominal_pain: "तेज़ पेट दर्द", reduced_fetal_movement: "बच्चे की हरकत कम", breathlessness: "सांस फूलना", leaking_fluid: "पानी निकलना", labour_pain: "प्रसव पीड़ा", severe_vomiting: "तेज़ उल्टी", heavy_postpartum_bleeding: "प्रसव के बाद ज़्यादा रक्तस्राव", high_fever_chills: "ठंड लगकर तेज़ बुखार", foul_discharge: "बदबूदार स्राव", newborn_danger: "नवजात शिशु में ख़तरे का संकेत" },
};

const SPOKEN_NUMS = [
  ["एकशे नव्वद", "190"], ["एकशे साठ", "160"], ["एकशे पन्नास", "150"], ["एकशे चाळीस", "140"],
  ["एकशे तीस", "130"], ["एकशे वीस", "120"],
  ["एक सौ साठ", "160"], ["एक सौ पचास", "150"], ["एक सौ चालीस", "140"], ["एक सौ तीस", "130"], ["एक सौ बीस", "120"],
  ["साडे अकरा", "11.5"], ["साढ़े ग्यारह", "11.5"], ["साडे दहा", "10.5"], ["साढ़े दस", "10.5"],
  ["साडे नऊ", "9.5"], ["साढ़े नौ", "9.5"], ["साडे आठ", "8.5"], ["साढ़े आठ", "8.5"],
  ["साडे सात", "7.5"], ["साढ़े सात", "7.5"], ["साडे सहा", "6.5"], ["साढ़े छह", "6.5"],
  ["दीडशे", "150"], ["शंभर", "100"], ["नव्वद", "90"], ["ऐंशी", "80"], ["सत्तर", "70"], ["साठ", "60"], ["पन्नास", "50"],
  ["सौ", "100"], ["नब्बे", "90"], ["अस्सी", "80"],
].sort((a, b) => b[0].length - a[0].length);
const SPOKEN_MAP = Object.fromEntries(SPOKEN_NUMS);
const SPOKEN_RE = new RegExp(`(^|[\\s,/])(${SPOKEN_NUMS.map(([k]) => k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})(?=$|[\\s,./])`, "g");

function norm(text) {
  let t = String(text || "").replace(/[०-९]/g, (d) => DEVANAGARI[d] || d).toLowerCase();
  t = t.replace(SPOKEN_RE, (_, p, w) => p + (SPOKEN_MAP[w] || w));
  t = t.replace(/(\d)\s*(?:point|पॉईंट|पॉइंट|दशमलव|दशांश)\s*(\d)/g, "$1.$2");
  t = t.replace(/\//g, " / ").replace(/,/g, " , ");
  return t.replace(/\s+/g, " ").trim();
}

function escRegex(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); }

export function extractSymptoms(text) {
  const t = norm(text);
  const found = [];
  for (const [code, words] of Object.entries(LEXICON)) {
    for (const w of words) {
      const re = new RegExp(escRegex(w), "g");
      let m;
      while ((m = re.exec(t)) !== null) {
        if (!SELF_NEGATIVE.has(w)) {
          const before = t.slice(Math.max(0, m.index - 12), m.index);
          const after = t.slice(m.index + w.length, m.index + w.length + 12);
          if (NEG_AFTER.test(after) || NEG_BEFORE.test(before)) continue;
        }
        if (!found.includes(code)) found.push(code);
      }
    }
  }
  return found;
}

export function parseOffline(transcript, lang = "mr") {
  const l = READBACK[lang] ? lang : "mr";
  const t = norm(transcript);
  let bp_sys = null, bp_dia = null;
  let m = t.match(/(?:bp|रक्तदाब|रक्तचाप|ब्लड प्रेशर|blood pressure|बीपी|बी पी)\D{0,16}(\d{2,3})\s*(?:\/|by|बाय|ऊपर|वर|खालचा|नीचे|आणि|और|,|\s)\D{0,12}?(\d{2,3})/);
  if (!m) m = t.match(/(?:वरचा|ऊपर)\D{0,6}(\d{2,3})\D{0,12}(?:खालचा|नीचे)\D{0,6}(\d{2,3})/);
  if (!m) m = t.match(/\b(\d{2,3})\s*(?:\/|by|बाय)\s*(\d{2,3})\b/);
  if (m) { bp_sys = Number(m[1]); bp_dia = Number(m[2]); }

  const hbM = t.match(/(?:hb|h\.b\.|हिमोग्लोबिन|हीमोग्लोबिन|एचबी|haemoglobin|hemoglobin)\D{0,10}(\d{1,2}(?:\.\d)?)/);
  const hb = hbM ? Number(hbM[1]) : null;
  let wkM = t.match(/(\d{1,2})\s*(?:weeks?|wks?|आठवडे|आठवड्यां?|सप्ताह|हफ्ते|हफ़्ते)/);
  if (!wkM) wkM = t.match(/(?:weeks?|wks?|आठवडे|सप्ताह|हफ्ते)\D{0,6}(\d{1,2})/);
  const weeks = wkM ? Number(wkM[1]) : null;
  const ageM = t.match(/(?:age|वय|उम्र)\D{0,6}(\d{2})/);
  const age = ageM ? Number(ageM[1]) : null;
  const tempM = t.match(/(?:temp(?:erature)?|तापमान|ताप|बुखार)\D{0,8}(\d{2,3}(?:\.\d)?)/);
  let temp_c = null;
  if (tempM) {
    const rt = Number(tempM[1]);
    if (rt >= 85 && rt <= 110) temp_c = Math.round(((rt - 32) * 5 / 9) * 10) / 10;
    else if (rt >= 34 && rt <= 43) temp_c = Math.round(rt * 10) / 10;
  }
  const pulseM = t.match(/(?:pulse|heart rate|नाडी|नाड़ी|धड़कन)\D{0,8}(\d{2,3})/);
  const pulseVal = pulseM ? Number(pulseM[1]) : null;
  const pulse = pulseVal !== null && pulseVal >= 35 && pulseVal <= 220 ? pulseVal : null;
  const spo2M = t.match(/(?:spo2|sp02|oxygen|ऑक्सिजन|ऑक्सीजन)\D{0,8}(\d{2,3})/);
  const spo2Val = spo2M ? Number(spo2M[1]) : null;
  const spo2 = spo2Val !== null && spo2Val >= 50 && spo2Val <= 100 ? spo2Val : null;
  const symptoms = extractSymptoms(transcript);

  const fields = { bp_sys, bp_dia, hb, weeks, age, temp_c, pulse, spo2, symptoms };
  const heard = bp_sys !== null || hb !== null || weeks !== null || age !== null || temp_c !== null || pulse !== null || spo2 !== null || symptoms.length > 0;
  const rb = READBACK[l];
  const parts = [];
  if (bp_sys !== null) parts.push(rb.bp.replace("{s}", bp_sys).replace("{d}", bp_dia));
  if (hb !== null) parts.push(rb.hb.replace("{v}", hb));
  if (temp_c !== null) parts.push(rb.temp.replace("{v}", temp_c));
  if (pulse !== null) parts.push(rb.pulse.replace("{v}", pulse));
  if (spo2 !== null) parts.push(rb.spo2.replace("{v}", spo2));
  if (weeks !== null) parts.push(rb.weeks.replace("{v}", weeks));
  if (age !== null) parts.push(rb.age.replace("{v}", age));
  parts.push(symptoms.length ? rb.sym.replace("{v}", symptoms.map((s) => SYMPTOM_LABELS[l][s]).join(", ")) : rb.none_sym);
  const readback = heard ? `${rb.intro} ${parts.join("; ")}` : rb.nothing;
  return { fields, heard_anything: heard, readback, lang: l };
}
