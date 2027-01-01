"""All outbound SMS text. Short, plain, no clinical detail (a message can be read by anyone who
has the phone), in the language the woman consented in."""

T = {
    "under_review": {
        "mr": "आशा साथी: तुमची भेट नोंदली. डॉक्टर तपासत आहेत. कोड {code}. स्थिती: Under review.",
        "hi": "आशा साथी: आपकी विज़िट दर्ज हुई। डॉक्टर जाँच रहे हैं। कोड {code}। स्थिति: Under review.",
        "en": "ASHA Saathi: your visit is recorded and a doctor is reviewing it. Code {code}. Status: Under review.",
    },
    "referred": {
        "mr": "आशा साथी: तुम्हाला {facility} येथे पाठवले आहे. कृपया आजच जा. आशा ताई मदत करतील. कोड {code}. स्थिती: Referred.",
        "hi": "आशा साथी: आपको {facility} भेजा गया है। कृपया आज ही जाएँ। आशा दीदी मदद करेंगी। कोड {code}। स्थिति: Referred.",
        "en": "ASHA Saathi: you are referred to {facility}. Please go today; your ASHA will help. Code {code}. Status: Referred.",
    },
    "reviewed": {
        "mr": "आशा साथी: डॉक्टरांनी तपासले. आता पाठवण्याची गरज नाही; आशा ताई पुन्हा भेटतील. कोड {code}.",
        "hi": "आशा साथी: डॉक्टर ने जाँच की। अभी रेफर करने की ज़रूरत नहीं; आशा दीदी फिर मिलेंगी। कोड {code}।",
        "en": "ASHA Saathi: a doctor reviewed your visit. No referral needed now; your ASHA will visit again. Code {code}.",
    },
    "asha_referred": {
        "mr": "कोड {code}: अधिकाऱ्याने रेफरल मंजूर केले ({facility}). कृपया महिलेला पाठवा.",
        "hi": "कोड {code}: अधिकारी ने रेफरल मंज़ूर किया ({facility})। कृपया महिला को भेजें।",
        "en": "Code {code}: officer approved the referral to {facility}. Please help her go.",
    },
    "asha_reviewed": {
        "mr": "कोड {code}: अधिकाऱ्याने तपासले, रेफरलची गरज नाही. {note}",
        "hi": "कोड {code}: अधिकारी ने जाँचा, रेफरल की ज़रूरत नहीं। {note}",
        "en": "Code {code}: officer reviewed, no referral now. {note}",
    },
    "asha_escalated": {
        "mr": "तातडी! कोड {code}: अधिकाऱ्याचे उत्तर नाही. कृपया त्वरित PHC ला फोन करा किंवा 108 ला कॉल करा.",
        "hi": "तत्काल! कोड {code}: अधिकारी का उत्तर नहीं। कृपया तुरंत PHC को फ़ोन करें या 108 पर कॉल करें।",
        "en": "URGENT! Code {code}: no officer response. Call the PHC now or dial 108.",
    },
    "coordinator_escalated": {
        "en": "ASHA Saathi ALERT: referral {code} at {phc} has had no officer response for {minutes} min. Please act.",
    },
    "call_108": {
        "mr": "तातडी! कोड {code}: धोक्याची चिन्हे. त्वरित 108 ला कॉल करा आणि जवळच्या रुग्णालयात न्या.",
        "hi": "तत्काल! कोड {code}: ख़तरे के संकेत। तुरंत 108 पर कॉल करें और नज़दीकी अस्पताल ले जाएँ।",
        "en": "URGENT! Code {code}: danger signs. Call 108 now and go to the nearest hospital.",
    },
    "family_referred": {
        "mr": "आशा साथी सूचना (कोड {code}): डॉक्टरांनी {facility} येथे पाठवले आहे. कृपया आजच सोबत न्या.",
        "hi": "आशा साथी सूचना (कोड {code}): डॉक्टर ने {facility} भेजा है। कृपया आज ही साथ ले जाएँ।",
        "en": "ASHA Saathi family alert (Code {code}): doctor advised urgent visit to {facility} today.",
    },
    "family_108": {
        "mr": "तातडीची सूचना (कोड {code}): कृपया लगेच 108 ला कॉल करा आणि रुग्णालयात न्या.",
        "hi": "आपात सूचना (कोड {code}): कृपया तुरंत 108 पर कॉल करें और अस्पताल ले जाएँ।",
        "en": "URGENT family alert (Code {code}): call 108 now and reach the nearest hospital.",
    },
}


def render(key: str, lang: str, **kw) -> str:
    variants = T[key]
    return variants.get(lang, variants.get("en")).format(**kw)
