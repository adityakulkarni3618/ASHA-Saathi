"""The phone's offline engine (JS) and the server's engine (Python) must give identical answers."""
import itertools
import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from app.risk import ALL_SYMPTOMS, assess

RUNNER = Path(__file__).parent / "parity_runner.mjs"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_js_and_python_engines_agree():
    rng = random.Random(11)
    cases = []
    for sys_, dia, hb, age, weeks in itertools.product(
        [None, 85, 100, 118, 131, 140, 150, 165, 320], [None, 60, 78, 86, 95, 112], [None, 5.5, 8.0, 10.5, 12.0, 25.0],
        [9, 16, 25, 36, 70], [None, 0, 20, 36, 38, 43, 60]):
        cases.append({"age": age, "weeks": weeks, "bp_sys": sys_, "bp_dia": dia, "hb": hb, "symptoms": []})
    for _ in range(1500):
        vtype = rng.choice(["anc", "anc", "pnc"])
        cases.append({
            "age": rng.randint(12, 45),
            "weeks": rng.choice([None, rng.randint(5, 44)]) if vtype == "anc" else None,
            "visit_type": vtype,
            "postpartum_days": rng.choice([None, rng.randint(0, 45)]) if vtype == "pnc" else None,
            "bp_sys": rng.choice([None, rng.randint(70, 190)]), "bp_dia": rng.choice([None, rng.randint(40, 120)]),
            "hb": rng.choice([None, round(rng.uniform(4, 15), 1)]),
            "temp_c": rng.choice([None, None, round(rng.uniform(33.5, 41.0), 1)]),
            "pulse": rng.choice([None, None, rng.randint(32, 145)]),
            "spo2": rng.choice([None, None, rng.randint(85, 100)]),
            "urine_protein": rng.choice([None, "nil", "trace", "+1", "+2"]),
            "baby_temp_c": rng.choice([None, round(rng.uniform(34.5, 39.5), 1)]) if vtype == "pnc" else None,
            "baby_resp_rate": rng.choice([None, rng.randint(25, 75)]) if vtype == "pnc" else None,
            "jaundice_seen": rng.choice([False, True]) if vtype == "pnc" else False,
            "symptoms": rng.sample(ALL_SYMPTOMS, rng.randint(0, 3)),
            "entered_via": rng.choice(["app", "voice"]), "readback_confirmed": rng.choice([True, False]),
        })
    out = subprocess.run(["node", str(RUNNER)], input=json.dumps(cases), capture_output=True, text=True, check=True)
    js = json.loads(out.stdout)
    assert len(js) == len(cases)
    for c, j in zip(cases, js):
        p = assess(
            c["age"], c["weeks"], c["bp_sys"], c["bp_dia"], c["hb"], c["symptoms"],
            c.get("entered_via", "app"), c.get("readback_confirmed", True),
            c.get("visit_type", "anc"), c.get("postpartum_days"),
            temp_c=c.get("temp_c"), pulse=c.get("pulse"), spo2=c.get("spo2"),
            urine_protein=c.get("urine_protein"), baby_temp_c=c.get("baby_temp_c"),
            baby_resp_rate=c.get("baby_resp_rate"), jaundice_seen=c.get("jaundice_seen", False),
        ).as_dict()
        assert p == j, f"mismatch for {c}\npython={p}\njs={j}"
