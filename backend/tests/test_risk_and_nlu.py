import pytest

from app import nlu
from app.risk import assess


def lvl(**kw):
    base = dict(age=25, weeks=30, bp_sys=116, bp_dia=76, hb=11.5, symptoms=[])
    base.update(kw)
    return assess(**base)


def test_normal_visit_is_low_and_routine():
    a = lvl()
    assert (a.level, a.advice, a.uncertain, a.needs_officer) == ("low", "routine", False, False)


@pytest.mark.parametrize("sys,dia,level,critical", [
    (139, 89, "low", False), (140, 80, "high", False), (120, 90, "high", False),
    (160, 80, "high", True), (120, 110, "high", True), (132, 86, "low", False),
])
def test_bp_thresholds(sys, dia, level, critical):
    a = lvl(bp_sys=sys, bp_dia=dia)
    assert a.critical == critical
    if level == "high":
        assert a.level == "high"
    else:
        assert a.level in ("low", "watch")


def test_hb_bands():
    assert lvl(hb=6.9).level == "high"
    assert lvl(hb=8.0).level == "watch"
    assert lvl(hb=10.5).level == "low"


def test_critical_symptoms_call_108():
    for s in ("convulsions", "vaginal_bleeding", "unconscious"):
        a = lvl(symptoms=[s])
        assert a.level == "high" and a.critical and a.advice == "call_108"


def test_preeclampsia_pattern_is_critical():
    a = lvl(bp_sys=145, bp_dia=95, symptoms=["swelling"])
    assert a.critical and any(r["code"] == "preeclampsia_pattern" for r in a.reasons)


def test_labour_signs_preterm_vs_term():
    assert any(r["code"] == "preterm_labour" for r in lvl(weeks=34, symptoms=["labour_pain"]).reasons)
    assert any(r["code"] == "labour_signs" for r in lvl(weeks=39, symptoms=["labour_pain"]).reasons)


def test_missing_data_lowers_confidence_and_escalates():
    a = assess(25, None, None, None, None, [])
    assert a.uncertain and a.needs_officer and a.advice == "wait_officer"


def test_implausible_values_escalate_instead_of_guessing():
    a = assess(25, 30, 300, 310, 11.0, [])
    assert a.uncertain and any(r["code"] == "bp_implausible" for r in a.reasons)
    assert assess(25, 30, 120, 80, 40.0, []).uncertain


def test_unconfirmed_voice_is_uncertain_confirmed_is_not():
    assert assess(25, 30, 120, 80, 11, [], "voice", False).uncertain
    assert not assess(25, 30, 120, 80, 11, [], "voice", True).uncertain


def test_young_and_older_age_add_watch():
    assert lvl(age=16, hb=9.5).level == "watch"
    assert lvl(age=37, bp_sys=132, bp_dia=86).level == "watch"


def test_nlu_english_marathi_hindi():
    r = nlu.parse("BP 150/100 Hb 8.5 34 weeks headache, no fever", "en")["fields"]
    assert (r["bp_sys"], r["bp_dia"], r["hb"], r["weeks"], r["symptoms"]) == (150, 100, 8.5, 34, ["severe_headache"])
    m = nlu.parse("रक्तदाब १५० बाय १०० हिमोग्लोबिन ८.५ ३४ आठवडे डोकेदुखी ताप नाही", "mr")
    assert m["fields"]["bp_sys"] == 150 and m["fields"]["symptoms"] == ["severe_headache"]
    assert "रक्तदाब 150/100" in m["readback"]
    h = nlu.parse("बच्चा हिल नहीं रहा बीपी 120 80", "hi")["fields"]
    assert h["symptoms"] == ["reduced_fetal_movement"] and h["bp_dia"] == 80


def test_nlu_never_guesses():
    r = nlu.parse("hello how are you", "en")
    assert not r["heard_anything"] and r["fields"]["bp_sys"] is None


def test_bp_shock_triggers_critical_108():
    a = lvl(bp_sys=74, bp_dia=50)
    assert a.level == "high" and a.critical and a.advice == "call_108"
    assert any(r["code"] == "bp_shock" for r in a.reasons)


def test_nlu_spoken_marathi_hindi_variants():
    r1 = nlu.parse("वरचा १५० खालचा १०० हिमोग्लोबिन ८ पॉईंट ५ ३४ आठवडे", "mr")["fields"]
    assert (r1["bp_sys"], r1["bp_dia"], r1["hb"], r1["weeks"]) == (150, 100, 8.5, 34)
    r2 = nlu.parse("बीपी 140 और 90 हीमोग्लोबिन 9 point 2", "hi")["fields"]
    assert (r2["bp_sys"], r2["bp_dia"], r2["hb"]) == (140, 90, 9.2)
    r3 = nlu.parse("रक्तदाब एकशे पन्नास बाय शंभर हिमोग्लोबिन साडे आठ पायांवर सूज", "mr")["fields"]
    assert (r3["bp_sys"], r3["bp_dia"], r3["hb"], r3["symptoms"]) == (150, 100, 8.5, ["swelling"])
    r4 = nlu.parse("बीपी एक सौ साठ और सौ खून बह रहा है", "hi")["fields"]
    assert (r4["bp_sys"], r4["bp_dia"], r4["symptoms"]) == (160, 100, ["vaginal_bleeding"])


def test_nlu_js_parity():
    import json
    import shutil
    import subprocess
    from pathlib import Path

    if not shutil.which("node"):
        pytest.skip("node not installed")
    nlu_js = (Path(__file__).resolve().parents[2] / "frontend" / "js" / "nlu.js").as_uri()
    samples = [
        ("BP 150/100 Hb 8.5 34 weeks headache, no fever", "en"),
        ("रक्तदाब १५० बाय १०० हिमोग्लोबिन ८.५ ३४ आठवडे डोकेदुखी ताप नाही", "mr"),
        ("वरचा १५० खालचा १०० हिमोग्लोबिन ८ पॉईंट ५", "mr"),
        ("बच्चा हिल नहीं रहा बीपी 120 80", "hi"),
        ("रक्तदाब एकशे पन्नास बाय शंभर हिमोग्लोबिन साडे आठ पायांवर सूज", "mr"),
        ("बीपी एक सौ साठ और सौ खून बह रहा है", "hi"),
    ]
    script = (
        f"import {{ parseOffline }} from '{nlu_js}';"
        "let b=''; process.stdin.on('data',d=>b+=d); process.stdin.on('end',()=>{"
        "const s=JSON.parse(b); console.log(JSON.stringify(s.map(([t,l])=>parseOffline(t,l))));});"
    )
    out = subprocess.run(["node", "--input-type=module", "-e", script], input=json.dumps(samples), capture_output=True, text=True, check=True)
    js_res = json.loads(out.stdout)
    for (text, lang), jr in zip(samples, js_res):
        pr = nlu.parse(text, lang)
        assert pr["fields"] == jr["fields"]
        assert pr["heard_anything"] == jr["heard_anything"]

