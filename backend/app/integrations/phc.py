"""PHC / district referral-system adapter.

Supports:
- `mock` (default): returns deterministic reference `PHC-REF-XXXXXX`.
- `fhir_webhook`: posts an HL7 FHIR R4 Bundle (ServiceRequest + pseudonymous Patient ref +
  vital-sign Observations) to `PHC_FHIR_URL`. Never called before officer approval.
"""
import logging

import httpx

from ..config import get_settings

log = logging.getLogger("asha.phc")


def to_fhir_bundle(payload: dict) -> dict:
    """Build a minimal HL7 FHIR R4 Bundle for facility referral interoperability."""
    ref_id = payload["referral_id"]
    entries: list[dict] = [
        {
            "resource": {
                "resourceType": "ServiceRequest",
                "id": f"ref-{ref_id}",
                "status": "active",
                "intent": "order",
                "priority": "stat" if payload.get("critical") else "urgent",
                "code": {"text": "Antenatal high-risk obstetric referral"},
                "subject": {"display": f"Woman code {payload.get('woman_code', '')}"},
                "note": [{"text": payload.get("note", "")}] if payload.get("note") else [],
            }
        }
    ]
    if payload.get("bp_sys") and payload.get("bp_dia"):
        entries.append({
            "resource": {
                "resourceType": "Observation",
                "status": "final",
                "code": {"coding": [{"system": "http://loinc.org", "code": "85354-9", "display": "Blood pressure panel"}]},
                "component": [
                    {"code": {"coding": [{"system": "http://loinc.org", "code": "8480-6", "display": "Systolic BP"}]},
                     "valueQuantity": {"value": payload["bp_sys"], "unit": "mmHg"}},
                    {"code": {"coding": [{"system": "http://loinc.org", "code": "8462-4", "display": "Diastolic BP"}]},
                     "valueQuantity": {"value": payload["bp_dia"], "unit": "mmHg"}},
                ],
            }
        })
    if payload.get("hb") is not None:
        entries.append({
            "resource": {
                "resourceType": "Observation",
                "status": "final",
                "code": {"coding": [{"system": "http://loinc.org", "code": "718-7", "display": "Hemoglobin"}]},
                "valueQuantity": {"value": payload["hb"], "unit": "g/dL"},
            }
        })
    if payload.get("temp_c") is not None:
        entries.append({
            "resource": {
                "resourceType": "Observation",
                "status": "final",
                "code": {"coding": [{"system": "http://loinc.org", "code": "8310-5", "display": "Body temperature"}]},
                "valueQuantity": {"value": payload["temp_c"], "unit": "Cel"},
            }
        })
    if payload.get("pulse") is not None:
        entries.append({
            "resource": {
                "resourceType": "Observation",
                "status": "final",
                "code": {"coding": [{"system": "http://loinc.org", "code": "8867-4", "display": "Heart rate"}]},
                "valueQuantity": {"value": payload["pulse"], "unit": "/min"},
            }
        })
    if payload.get("spo2") is not None:
        entries.append({
            "resource": {
                "resourceType": "Observation",
                "status": "final",
                "code": {"coding": [{"system": "http://loinc.org", "code": "2708-6", "display": "Oxygen saturation"}]},
                "valueQuantity": {"value": payload["spo2"], "unit": "%"},
            }
        })
    if payload.get("urine_protein"):
        entries.append({
            "resource": {
                "resourceType": "Observation",
                "status": "final",
                "code": {"coding": [{"system": "http://loinc.org", "code": "2888-6", "display": "Protein [Presence] in Urine"}]},
                "valueString": str(payload["urine_protein"]),
            }
        })
    if payload.get("baby_temp_c") is not None:
        entries.append({
            "resource": {
                "resourceType": "Observation",
                "status": "final",
                "code": {"coding": [{"system": "http://loinc.org", "code": "8310-5", "display": "Newborn Body temperature"}]},
                "valueQuantity": {"value": payload["baby_temp_c"], "unit": "Cel"},
            }
        })
    if payload.get("baby_resp_rate") is not None:
        entries.append({
            "resource": {
                "resourceType": "Observation",
                "status": "final",
                "code": {"coding": [{"system": "http://loinc.org", "code": "9279-1", "display": "Newborn Respiratory rate"}]},
                "valueQuantity": {"value": payload["baby_resp_rate"], "unit": "/min"},
            }
        })
    return {"resourceType": "Bundle", "type": "collection", "entry": entries}


def submit_referral(payload: dict) -> str:
    s = get_settings()
    fallback_ref = f"PHC-REF-{payload['referral_id']:06d}"
    if s.phc_provider.lower().strip() != "fhir_webhook" or not s.phc_fhir_url:
        return fallback_ref

    headers = {"Content-Type": "application/fhir+json"}
    if s.phc_fhir_token:
        headers["Authorization"] = f"Bearer {s.phc_fhir_token}"
    try:
        r = httpx.post(s.phc_fhir_url, json=to_fhir_bundle(payload), headers=headers, timeout=8.0)
        if 200 <= r.status_code < 300:
            data = r.json() if r.headers.get("content-type", "").startswith("application/") else {}
            return str(data.get("reference") or data.get("id") or fallback_ref)[:60]
        log.warning("PHC FHIR webhook returned HTTP %s; using fallback ref", r.status_code)
    except Exception as exc:
        log.warning("PHC FHIR webhook error (%s); using fallback ref", type(exc).__name__)
    return fallback_ref
