"""Turns a dictated sentence (Marathi, Hindi or English) into structured visit fields.

It is deliberately a small, auditable keyword/number parser rather than an LLM: the output is
always shown back to the ASHA as a read-back card and nothing is saved until she confirms it.
Anything it cannot read is left empty (never guessed), which the risk engine treats as less
certain.
"""
import re

_DEVANAGARI = str.maketrans("०१२३४५६७८९", "0123456789")

# symptom code -> keywords (lowercase). Keywords flagged in _SELF_NEGATIVE already contain a
# negative word, so the negation check is skipped for them.
LEXICON: dict[str, list[str]] = {
    "severe_headache": ["डोकेदुखी", "डोके दुखत", "डोकं दुखत", "डोकं खूप दुखत", "चक्कर येते", "चक्कर आ", "सिर भारी", "सिरदर्द", "सिर दर्द", "headache", "head ache"],
    "blurred_vision": ["धूसर", "अंधुक", "डोळ्यांसमोर अंधारी", "आंखों के आगे अंधेरा", "धुंधला", "धुंधली", "blurred", "blurry", "blur"],
    "vaginal_bleeding": ["रक्तस्राव", "रक्तस्त्राव", "रक्त जात", "अंगावरून जात", "ब्लीडिंग", "खून बह", "खून", "bleeding", "spotting"],
    "convulsions": ["झटके", "आकडी", "फिट", "दौरे", "दौरा", "convulsion", "fits", "seizure"],
    "unconscious": ["बेशुद्ध", "बेहोश", "unconscious", "fainted"],
    "swelling": ["पायांवर सूज", "हातापायांना सूज", "पैरों में सूजन", "चेहरे पर सूजन", "सूज", "सूजन", "swelling", "swollen"],
    "fever": ["अंगात ताप", "अंग गरम", "बदन गर्म", "ताप", "बुखार", "fever"],
    "severe_abdominal_pain": ["पोटदुखी", "पोटात दुखत", "पोट दुखत", "पेट दर्द", "पेट में दर्द", "abdominal pain", "stomach pain", "belly pain"],
    "reduced_fetal_movement": ["बाळ हलत नाही", "हालचाल कमी", "हालचाल जाणवत नाही", "बच्चा हिल नहीं", "हरकत कम", "baby not moving", "less movement", "reduced movement"],
    "breathlessness": ["धाप", "श्वास घेण्यास", "सांस फूल", "सांस लेने", "breathless", "short of breath"],
    "leaking_fluid": ["पाणी जात", "पाणी गळत", "पानी निकल", "पानी रिस", "water broke", "leaking fluid", "water leaking"],
    "labour_pain": ["कळा", "प्रसव", "labour pain", "labor pain", "contractions"],
    "severe_vomiting": ["उलट्या", "उल्टी", "vomiting"],
    "heavy_postpartum_bleeding": ["प्रसूतीनंतर रक्तस्राव", "प्रसव के बाद रक्तस्राव", "जास्त रक्तस्राव", "heavy bleeding", "postpartum bleeding"],
    "high_fever_chills": ["थंडी वाजून ताप", "थंडी ताप", "ठंड लगकर बुखार", "high fever", "chills"],
    "foul_discharge": ["दुर्गंधीयुक्त स्त्राव", "बदबूदार स्राव", "foul discharge", "bad smell discharge"],
    "newborn_danger": ["बाळ दूध पीत नाही", "बाळाला धाप", "बच्चा दूध नहीं", "बच्चे को सांस", "newborn not feeding", "baby not breathing"],
}
_SELF_NEGATIVE = {"बाळ हलत नाही", "हालचाल जाणवत नाही", "बच्चा हिल नहीं", "baby not moving"}
_NEG_AFTER = re.compile(r"^\s*(?:नाही|नाहीत|नसून|नहीं|नही|nahi|nahin|not|no)(?=\s|$|[,.;])")
_NEG_BEFORE = re.compile(r"(?:^|\s)(?:no|not|without|none)\s*$")

READBACK = {
    "en": {"intro": "I heard:", "bp": "BP {s}/{d}", "hb": "Hb {v}", "weeks": "{v} weeks", "age": "age {v}",
           "temp": "temp {v} C", "pulse": "pulse {v}", "spo2": "SpO2 {v}%",
           "sym": "symptoms: {v}", "none_sym": "no symptoms", "nothing": "I could not hear any values. Please try again."},
    "mr": {"intro": "मी ऐकले:", "bp": "रक्तदाब {s}/{d}", "hb": "हिमोग्लोबिन {v}", "weeks": "{v} आठवडे", "age": "वय {v}",
           "temp": "तापमान {v} C", "pulse": "नाडी {v}", "spo2": "ऑक्सिजन {v}%",
           "sym": "लक्षणे: {v}", "none_sym": "कोणतीही लक्षणे नाहीत", "nothing": "मला काही ऐकू आले नाही. कृपया पुन्हा सांगा."},
    "hi": {"intro": "मैंने सुना:", "bp": "रक्तचाप {s}/{d}", "hb": "हीमोग्लोबिन {v}", "weeks": "{v} सप्ताह", "age": "उम्र {v}",
           "temp": "तापमान {v} C", "pulse": "नाड़ी {v}", "spo2": "ऑक्सीजन {v}%",
           "sym": "लक्षण: {v}", "none_sym": "कोई लक्षण नहीं", "nothing": "मुझे कुछ सुनाई नहीं दिया। कृपया दोबारा बोलें।"},
}
SYMPTOM_LABELS = {
    "en": {"severe_headache": "severe headache", "blurred_vision": "blurred vision", "vaginal_bleeding": "vaginal bleeding",
           "convulsions": "convulsions", "unconscious": "unconscious", "swelling": "swelling of face/hands", "fever": "fever",
           "severe_abdominal_pain": "severe abdominal pain", "reduced_fetal_movement": "baby moving less",
           "breathlessness": "breathlessness", "leaking_fluid": "leaking fluid", "labour_pain": "labour pain",
           "severe_vomiting": "severe vomiting", "heavy_postpartum_bleeding": "heavy bleeding after delivery",
           "high_fever_chills": "high fever with chills", "foul_discharge": "foul-smelling discharge",
           "newborn_danger": "newborn danger sign"},
    "mr": {"severe_headache": "तीव्र डोकेदुखी", "blurred_vision": "धूसर दिसणे", "vaginal_bleeding": "रक्तस्राव",
           "convulsions": "झटके/आकडी", "unconscious": "बेशुद्ध", "swelling": "चेहरा/हातांना सूज", "fever": "ताप",
           "severe_abdominal_pain": "तीव्र पोटदुखी", "reduced_fetal_movement": "बाळाची हालचाल कमी",
           "breathlessness": "धाप लागणे", "leaking_fluid": "पाणी जाणे", "labour_pain": "प्रसववेदना/कळा",
           "severe_vomiting": "तीव्र उलट्या", "heavy_postpartum_bleeding": "प्रसूतीनंतर जास्त रक्तस्राव",
           "high_fever_chills": "थंडी वाजून जास्त ताप", "foul_discharge": "दुर्गंधीयुक्त स्त्राव",
           "newborn_danger": "नवजात बाळाचे धोक्याचे लक्षण"},
    "hi": {"severe_headache": "तेज़ सिरदर्द", "blurred_vision": "धुंधला दिखना", "vaginal_bleeding": "रक्तस्राव",
           "convulsions": "झटके/दौरे", "unconscious": "बेहोश", "swelling": "चेहरे/हाथों में सूजन", "fever": "बुखार",
           "severe_abdominal_pain": "तेज़ पेट दर्द", "reduced_fetal_movement": "बच्चे की हरकत कम",
           "breathlessness": "सांस फूलना", "leaking_fluid": "पानी निकलना", "labour_pain": "प्रसव पीड़ा",
           "severe_vomiting": "तेज़ उल्टी", "heavy_postpartum_bleeding": "प्रसव के बाद ज़्यादा रक्तस्राव",
           "high_fever_chills": "ठंड लगकर तेज़ बुखार", "foul_discharge": "बदबूदार स्राव",
           "newborn_danger": "नवजात शिशु में ख़तरे का संकेत"},
}


_SPOKEN_NUMS: list[tuple[str, str]] = sorted([
    ("एकशे नव्वद", "190"), ("एकशे साठ", "160"), ("एकशे पन्नास", "150"), ("एकशे चाळीस", "140"),
    ("एकशे तीस", "130"), ("एकशे वीस", "120"),
    ("एक सौ साठ", "160"), ("एक सौ पचास", "150"), ("एक सौ चालीस", "140"), ("एक सौ तीस", "130"), ("एक सौ बीस", "120"),
    ("साडे अकरा", "11.5"), ("साढ़े ग्यारह", "11.5"), ("साडे दहा", "10.5"), ("साढ़े दस", "10.5"),
    ("साडे नऊ", "9.5"), ("साढ़े नौ", "9.5"), ("साडे आठ", "8.5"), ("साढ़े आठ", "8.5"),
    ("साडे सात", "7.5"), ("साढ़े सात", "7.5"), ("साडे सहा", "6.5"), ("साढ़े छह", "6.5"),
    ("दीडशे", "150"), ("शंभर", "100"), ("नव्वद", "90"), ("ऐंशी", "80"), ("सत्तर", "70"), ("साठ", "60"), ("पन्नास", "50"),
    ("सौ", "100"), ("नब्बे", "90"), ("अस्सी", "80"),
], key=lambda kv: -len(kv[0]))
_SPOKEN_RE = re.compile(r"(^|[\s,/])(" + "|".join(re.escape(k) for k, _ in _SPOKEN_NUMS) + r")(?=$|[\s,./])")
_SPOKEN_MAP = dict(_SPOKEN_NUMS)


def _norm(text: str) -> str:
    t = text.translate(_DEVANAGARI).lower()
    t = _SPOKEN_RE.sub(lambda m: m.group(1) + _SPOKEN_MAP[m.group(2)], t)
    # Spoken decimal words in Marathi/Hindi/English: "8 point 5" / "८ पॉईंट ५" / "8 दशमलव 5" -> "8.5"
    t = re.sub(r"(\d)\s*(?:point|पॉईंट|पॉइंट|दशमलव|दशांश)\s*(\d)", r"\1.\2", t)
    t = t.replace("/", " / ").replace(",", " , ")
    return re.sub(r"\s+", " ", t).strip()


def extract_symptoms(text: str) -> list[str]:
    t = _norm(text)
    found: list[str] = []
    for code, words in LEXICON.items():
        for w in words:
            for m in re.finditer(re.escape(w), t):
                if w not in _SELF_NEGATIVE:
                    before = t[max(0, m.start() - 12): m.start()]
                    after = t[m.end(): m.end() + 12]
                    # Marathi/Hindi put the negation right after the symptom ("ताप नाही"),
                    # English right before it ("no fever"). A comma or another symptom in between
                    # ends the negation's reach.
                    if _NEG_AFTER.match(after) or _NEG_BEFORE.search(before):
                        continue
                if code not in found:
                    found.append(code)
    return found


def _num(pattern: str, t: str, cast=float):
    m = re.search(pattern, t)
    return cast(m.group(1)) if m else None


def parse(transcript: str, lang: str = "mr") -> dict:
    lang = lang if lang in READBACK else "mr"
    t = _norm(transcript)

    bp_sys = bp_dia = None
    m = re.search(
        r"(?:bp|रक्तदाब|रक्तचाप|ब्लड प्रेशर|blood pressure|बीपी|बी पी)\D{0,16}(\d{2,3})\s*(?:/|by|बाय|ऊपर|वर|खालचा|नीचे|आणि|और|,|\s)\D{0,12}?(\d{2,3})",
        t,
    )
    if not m:
        m = re.search(r"(?:वरचा|ऊपर)\D{0,6}(\d{2,3})\D{0,12}(?:खालचा|नीचे)\D{0,6}(\d{2,3})", t)
    if not m:
        m = re.search(r"\b(\d{2,3})\s*(?:/|by|बाय)\s*(\d{2,3})\b", t)
    if m:
        bp_sys, bp_dia = int(m.group(1)), int(m.group(2))

    hb = _num(r"(?:hb|h\.b\.|हिमोग्लोबिन|हीमोग्लोबिन|एचबी|haemoglobin|hemoglobin)\D{0,10}(\d{1,2}(?:\.\d)?)", t)
    weeks = _num(r"(\d{1,2})\s*(?:weeks?|wks?|आठवडे|आठवड्यां?|सप्ताह|हफ्ते|हफ़्ते)", t, int)
    if weeks is None:
        weeks = _num(r"(?:weeks?|wks?|आठवडे|सप्ताह|हफ्ते)\D{0,6}(\d{1,2})", t, int)
    age = _num(r"(?:age|वय|उम्र)\D{0,6}(\d{2})", t, int)
    raw_temp = _num(r"(?:temp(?:erature)?|तापमान|ताप|बुखार)\D{0,8}(\d{2,3}(?:\.\d)?)", t)
    temp_c = None
    if raw_temp is not None:
        if 85 <= raw_temp <= 110:
            temp_c = round((raw_temp - 32.0) * 5.0 / 9.0, 1)
        elif 34 <= raw_temp <= 43:
            temp_c = round(raw_temp, 1)
    raw_pulse = _num(r"(?:pulse|heart rate|नाडी|नाड़ी|धड़कन)\D{0,8}(\d{2,3})", t, int)
    pulse = raw_pulse if raw_pulse is not None and 35 <= raw_pulse <= 220 else None
    raw_spo2 = _num(r"(?:spo2|sp02|oxygen|ऑक्सिजन|ऑक्सीजन)\D{0,8}(\d{2,3})", t, int)
    spo2 = raw_spo2 if raw_spo2 is not None and 50 <= raw_spo2 <= 100 else None
    symptoms = extract_symptoms(transcript)

    fields = {"bp_sys": bp_sys, "bp_dia": bp_dia, "hb": hb, "weeks": weeks, "age": age,
              "temp_c": temp_c, "pulse": pulse, "spo2": spo2, "symptoms": symptoms}
    heard = any(v not in (None, []) for v in fields.values())
    rb = READBACK[lang]
    parts = []
    if bp_sys is not None:
        parts.append(rb["bp"].format(s=bp_sys, d=bp_dia))
    if hb is not None:
        parts.append(rb["hb"].format(v=hb))
    if temp_c is not None:
        parts.append(rb["temp"].format(v=temp_c))
    if pulse is not None:
        parts.append(rb["pulse"].format(v=pulse))
    if spo2 is not None:
        parts.append(rb["spo2"].format(v=spo2))
    if weeks is not None:
        parts.append(rb["weeks"].format(v=weeks))
    if age is not None:
        parts.append(rb["age"].format(v=age))
    parts.append(rb["sym"].format(v=", ".join(SYMPTOM_LABELS[lang][s] for s in symptoms)) if symptoms else rb["none_sym"])
    readback = f"{rb['intro']} " + "; ".join(parts) if heard else rb["nothing"]
    return {"fields": fields, "heard_anything": heard, "readback": readback, "lang": lang}
