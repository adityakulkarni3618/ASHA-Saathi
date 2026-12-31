from types import SimpleNamespace

import httpx

from app.config import get_settings
from app.integrations import abdm, phc, sms_gateway
from app.routers import field as field_router


def test_voice_transcribe_whisper_paths_and_nlu_integration(client, asha, monkeypatch):
    # Without faster-whisper installed locally, missing dependency returns clean 501
    field_router._whisper_model.cache_clear()
    monkeypatch.setattr(field_router, "_whisper_model", lambda: (_ for _ in ()).throw(ImportError("no faster_whisper")))
    r_501 = client.post(
        "/api/voice/transcribe?lang=mr",
        files={"audio": ("visit.webm", b"dummy", "audio/webm")},
        headers=asha,
    )
    assert r_501.status_code == 501

    # Mock installed Whisper model returning spoken Marathi audio transcript
    class FakeWhisper:
        def transcribe(self, path, language=None):
            assert path.endswith(".ogg")
            assert language == "mr"
            return [SimpleNamespace(text="रक्तदाब १५० बाय १००"), SimpleNamespace(text="हिमोग्लोबिन ८.५ डोकेदुखी")], None

    monkeypatch.setattr(field_router, "_whisper_model", lambda: FakeWhisper())

    # Empty upload -> 400
    r_empty = client.post(
        "/api/voice/transcribe?lang=mr",
        files={"audio": ("visit.ogg", b"", "audio/ogg")},
        headers=asha,
    )
    assert r_empty.status_code == 400

    # Oversized upload (>5 MB) -> 413
    r_big = client.post(
        "/api/voice/transcribe?lang=mr",
        files={"audio": ("visit.ogg", b"x" * (5 * 1024 * 1024 + 1), "audio/ogg")},
        headers=asha,
    )
    assert r_big.status_code == 413

    # Valid transcription -> transcript + structured fields + Marathi readback
    r_ok = client.post(
        "/api/voice/transcribe?lang=mr",
        files={"audio": ("visit.ogg", b"OggS-audio-bytes", "audio/ogg")},
        headers=asha,
    )
    assert r_ok.status_code == 200
    j = r_ok.json()
    assert j["fields"]["bp_sys"] == 150 and j["fields"]["bp_dia"] == 100 and j["fields"]["hb"] == 8.5
    assert j["fields"]["symptoms"] == ["severe_headache"]
    assert "रक्तदाब 150/100" in j["readback"]

    # Corrupt audio / runtime failure -> 422
    class BrokenWhisper:
        def transcribe(self, path, language=None):
            raise RuntimeError("Invalid data found when processing input")

    monkeypatch.setattr(field_router, "_whisper_model", lambda: BrokenWhisper())
    r_bad = client.post(
        "/api/voice/transcribe?lang=en",
        files={"audio": ("corrupt.wav", b"not-wav", "audio/wav")},
        headers=asha,
    )
    assert r_bad.status_code == 422


def test_risk_rules_endpoint_matches_clinical_summary(client, asha):
    r = client.get("/api/risk/rules", headers=asha)
    assert r.status_code == 200
    d = r.json()
    assert d["engine_version"] == "rules-1.3"
    assert "convulsions" in d["critical_symptoms"]
    assert "severe_headache" in d["danger_symptoms"]


def test_adapter_diagnostics_probe_and_secret_safety(client, asha, admin, monkeypatch):
    # ASHA cannot access admin adapter probes
    assert client.get("/api/admin/adapters", headers=asha).status_code == 403

    r0 = client.get("/api/admin/adapters", headers=admin)
    assert r0.status_code == 200
    assert r0.json()["sms"]["provider"] == "mock" and r0.json()["sms"]["configured"] is True

    # Configure non-mock providers with missing credentials -> flagged cleanly without exposing secrets
    monkeypatch.setenv("SMS_PROVIDER", "msg91")
    monkeypatch.setenv("MSG91_AUTH_KEY", "")
    monkeypatch.setenv("PHC_PROVIDER", "fhir_webhook")
    monkeypatch.setenv("PHC_FHIR_URL", "https://phc.example.test/fhir")
    monkeypatch.setenv("ABDM_PROVIDER", "sandbox")
    monkeypatch.setenv("ABDM_CLIENT_ID", "cid-test")
    monkeypatch.setenv("ABDM_CLIENT_SECRET", "super-secret-value-never-leak")
    get_settings.cache_clear()
    try:
        r_diag = client.get("/api/admin/adapters", headers=admin)
        assert r_diag.status_code == 200
        d = r_diag.json()
        assert d["sms"]["configured"] is False and "MSG91_AUTH_KEY" in d["sms"]["missing"]
        assert d["phc"]["configured"] is True and d["abdm"]["configured"] is True
        assert "super-secret-value-never-leak" not in r_diag.text

        monkeypatch.setattr(httpx, "post", lambda *a, **kw: httpx.Response(200, json={"accessToken": "tok-1"}))
        monkeypatch.setattr(httpx, "options", lambda *a, **kw: httpx.Response(204))
        r_probe = client.post("/api/admin/adapters/probe?live=true", headers=admin)
        assert r_probe.status_code == 200
        p = r_probe.json()
        assert p["abdm"]["reachable"] is True and p["phc"]["reachable"] is True
        assert "super-secret-value-never-leak" not in r_probe.text
    finally:
        get_settings.cache_clear()


def test_sms_gateway_phc_and_abdm_adapter_branches(monkeypatch):
    # Test MSG91 + Webhook + Twilio + Unknown error branches cleanly
    monkeypatch.setenv("SMS_PROVIDER", "msg91")
    monkeypatch.setenv("MSG91_AUTH_KEY", "k1")
    monkeypatch.setenv("MSG91_TEMPLATE_ID", "t1")
    get_settings.cache_clear()
    try:
        monkeypatch.setattr(httpx, "post", lambda *a, **kw: httpx.Response(200, json={"request_id": "req-91"}))
        ok, ref, err = sms_gateway.send_with_receipt("9876543210", "ASHA Saathi status")
        assert ok is True and ref == "req-91" and err is None

        monkeypatch.setenv("SMS_PROVIDER", "twilio")
        monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC1")
        monkeypatch.setenv("TWILIO_AUTH_TOKEN", "AT1")
        monkeypatch.setenv("TWILIO_FROM_NUMBER", "+919000000000")
        get_settings.cache_clear()
        monkeypatch.setattr(httpx, "post", lambda *a, **kw: httpx.Response(201, json={"sid": "SM123"}))
        ok_tw, ref_tw, _ = sms_gateway.send_with_receipt("9876543210", "ASHA Saathi status")
        assert ok_tw is True and ref_tw == "SM123"

        monkeypatch.setenv("ABDM_PROVIDER", "sandbox")
        monkeypatch.setenv("ABDM_CLIENT_ID", "cid")
        monkeypatch.setenv("ABDM_CLIENT_SECRET", "csec")
        get_settings.cache_clear()
        monkeypatch.setattr(httpx, "post", lambda *a, **kw: httpx.Response(200, json={"accessToken": "abdm-tok"}))
        res_abdm = abdm.lookup("12-3456-7890-1234")
        assert res_abdm["found"] is True and res_abdm["source"] == "abdm-sandbox"

        monkeypatch.setenv("PHC_PROVIDER", "fhir_webhook")
        monkeypatch.setenv("PHC_FHIR_URL", "https://phc.example.test/Bundle")
        get_settings.cache_clear()
        monkeypatch.setattr(httpx, "post", lambda *a, **kw: httpx.Response(201, json={"id": "FHIR-42"}))
        assert phc.submit_referral({"referral_id": 9, "woman_code": "ABCD2345", "critical": False}) == "FHIR-42"
    finally:
        get_settings.cache_clear()
