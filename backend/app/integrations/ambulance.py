"""108 ambulance adapter (MOCK).

Dispatch is an irreversible action, so the system never calls 108 on its own. It only prompts the
ASHA/officer to do so and records that it prompted."""


def prompt_108(critical: bool) -> dict:
    return {"number": "108", "auto_dispatch": False, "critical": critical}
