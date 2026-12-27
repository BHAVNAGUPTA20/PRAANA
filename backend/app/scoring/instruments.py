"""Deterministic scoring for Blueprint instruments (SCR register).

Patients never calculate scores. Item-level answers and the instrument version are always stored.
Protected questionnaire WORDING is not stored in code: only item keys and scoring rules.
Each scorer returns (total, result_dict, complete) and never fills missing items.
"""
from __future__ import annotations

ASA_CLASSES = ["I", "II", "III", "IV", "V", "VI"]
CLAVIEN = ["I", "II", "IIIa", "IIIb", "IVa", "IVb", "V"]


class ScoringError(ValueError):
    pass


def _ints(items: dict, keys: list[str], lo: int, hi: int):
    vals, missing = {}, []
    for k in keys:
        v = items.get(k)
        if v is None or v == "":
            missing.append(k)
            continue
        if not isinstance(v, (int, float)) or int(v) != v or not (lo <= v <= hi):
            raise ScoringError(f"{k} must be an integer {lo}–{hi}")
        vals[k] = int(v)
    return vals, missing


def nrs2002(items, age_years=None):
    """SCR-001 (Kondrup 2003). Components entered by trained staff."""
    vals, missing = _ints(items, ["nutritional_status", "disease_severity"], 0, 3)
    if age_years is None:
        missing.append("age")
    if missing:
        return None, {"missing": missing, "state": "incomplete"}, False
    age_pt = 1 if age_years >= 70 else 0
    total = vals["nutritional_status"] + vals["disease_severity"] + age_pt
    return total, {"components": {**vals, "age_point": age_pt}, "at_risk": total >= 3}, True


def bmi(weight_kg: float, height_cm: float) -> float:
    if not (20 <= weight_kg <= 250) or not (100 <= height_cm <= 220):
        raise ScoringError("weight or height outside plausible range")
    return round(weight_kg / (height_cm / 100) ** 2, 1)


def pct_weight_loss(previous_kg: float, current_kg: float) -> float:
    if previous_kg <= 0:
        raise ScoringError("previous weight must be > 0")
    return round((previous_kg - current_kg) / previous_kg * 100, 1)


def ecog(items):
    v, missing = _ints(items, ["grade"], 0, 5)
    return (v.get("grade"), {"grade": v.get("grade")}, not missing) if not missing else (None, {"missing": missing}, False)


def asa(items):
    c = items.get("class")
    if c not in ASA_CLASSES:
        return None, {"missing": ["class"]}, False
    e = bool(items.get("emergency", False))
    return float(ASA_CLASSES.index(c) + 1), {"class": c, "emergency": e, "label": c + ("E" if e else "")}, True


def cfs(items):
    v, missing = _ints(items, ["level"], 1, 9)
    if missing:
        return None, {"missing": missing}, False
    return v["level"], {"level": v["level"], "living_with_frailty": v["level"] >= 5}, True


KATZ = ["bathing", "dressing", "toileting", "transferring", "continence", "feeding"]


def katz(items):
    v, missing = _ints(items, KATZ, 0, 1)
    if missing:
        return None, {"missing": missing}, False
    return sum(v.values()), {"dependent_in": [k for k in KATZ if v[k] == 0]}, True


def _band(total, bands):
    for lo, hi, label in bands:
        if lo <= total <= hi:
            return label


def gad7(items):
    keys = [f"q{i}" for i in range(1, 8)]
    v, missing = _ints(items, keys, 0, 3)
    if missing:
        return None, {"missing": missing}, False
    t = sum(v.values())
    return t, {"band": _band(t, [(0, 4, "minimal"), (5, 9, "mild"), (10, 14, "moderate"), (15, 21, "severe")])}, True


def phq9(items):
    keys = [f"q{i}" for i in range(1, 10)]
    v, missing = _ints(items, keys, 0, 3)
    item9 = items.get("q9")
    if missing:
        # item 9 is always surfaced even if the rest is incomplete (safety override RUL-057)
        return None, {"missing": missing, "item9": item9}, False
    t = sum(v.values())
    return t, {"band": _band(t, [(0, 4, "minimal"), (5, 9, "mild"), (10, 14, "moderate"), (15, 19, "moderately severe"), (20, 27, "severe")]),
               "item9": v["q9"]}, True


QOR15_REVERSED = [11, 12, 13, 14, 15]  # Part B, negatively worded – VERIFY against licensed version before activation


def qor15(items):
    keys = [f"q{i}" for i in range(1, 16)]
    v, missing = _ints(items, keys, 0, 10)
    if missing:
        return None, {"missing": missing}, False
    t = sum((10 - v[f"q{i}"]) if i in QOR15_REVERSED else v[f"q{i}"] for i in range(1, 16))
    return t, {"note": "Reverse-scoring key must be verified against the authorised QoR-15 version (REG-013)."}, True


# NEWS2 (RCP 2017 Chart 1) – values from Blueprint Part V; verify against official chart before activation.
def _news_rr(x):
    return 3 if x <= 8 else 1 if x <= 11 else 0 if x <= 20 else 2 if x <= 24 else 3


def _news_spo2_s1(x):
    return 3 if x <= 91 else 2 if x <= 93 else 1 if x <= 95 else 0


def _news_spo2_s2(x, on_o2):
    if x <= 83: return 3
    if x <= 85: return 2
    if x <= 87: return 1
    if x <= 92 or (x >= 93 and not on_o2): return 0
    if x <= 94: return 1
    if x <= 96: return 2
    return 3


def _news_sbp(x):
    return 3 if x <= 90 else 2 if x <= 100 else 1 if x <= 110 else 0 if x <= 219 else 3


def _news_hr(x):
    return 3 if x <= 40 else 1 if x <= 50 else 0 if x <= 90 else 1 if x <= 110 else 2 if x <= 130 else 3


def _news_temp(x):
    return 3 if x <= 35.0 else 1 if x <= 36.0 else 0 if x <= 38.0 else 1 if x <= 39.0 else 2


def news2(items):
    req = ["rr", "spo2", "on_oxygen", "sbp", "hr", "consciousness", "temp"]
    missing = [k for k in req if items.get(k) is None]
    if missing:
        return None, {"missing": missing}, False
    scale = int(items.get("spo2_scale", 1))
    if scale == 2 and not items.get("scale2_documented_by_clinician"):
        raise ScoringError("SpO2 Scale 2 requires clinician documentation (TST-076)")
    on_o2 = bool(items["on_oxygen"])
    parts = {
        "rr": _news_rr(float(items["rr"])),
        "spo2": _news_spo2_s1(float(items["spo2"])) if scale == 1 else _news_spo2_s2(float(items["spo2"]), on_o2),
        "air_or_oxygen": 2 if on_o2 else 0,
        "sbp": _news_sbp(float(items["sbp"])),
        "hr": _news_hr(float(items["hr"])),
        "consciousness": 0 if items["consciousness"] == "A" else 3,
        "temp": _news_temp(float(items["temp"])),
    }
    total = sum(parts.values())
    return total, {"parts": parts, "scale": scale, "any_single_3": any(v == 3 for v in parts.values())}, True


def caprini(items):
    """SCR-011: institution-adopted form. Items = {factor_key: points}. Version must be supplied."""
    if not items.get("version"):
        raise ScoringError("Caprini version (institution-adopted form) is required; versions must not be mixed")
    factors = items.get("factors")
    if factors is None or items.get("complete") is not True:
        return None, {"missing": ["factors or completeness attestation"], "state": "incomplete"}, False
    for k, pts in factors.items():
        if pts not in (1, 2, 3, 5):
            raise ScoringError(f"factor {k}: points must be 1, 2, 3 or 5")
    return sum(factors.values()), {"version": items["version"], "factors": factors}, True


def bristol(items):
    v, missing = _ints(items, ["type"], 1, 7)
    return (v["type"], {"type": v["type"]}, True) if not missing else (None, {"missing": missing}, False)


def clavien(items):
    g = items.get("grade")
    if g not in CLAVIEN:
        return None, {"missing": ["grade"]}, False
    return float(CLAVIEN.index(g)), {"grade": g, "major": CLAVIEN.index(g) >= 2}, True


def stopbang(items):
    keys = ["snoring", "tired", "observed", "pressure", "bmi_gt35", "age_gt50", "neck", "male"]
    missing = [k for k in keys if items.get(k) is None]
    if missing:
        return None, {"missing": missing}, False
    return sum(1 for k in keys if items[k]), {}, True


def apfel(items):
    keys = ["female", "non_smoker", "history_ponv_or_motion_sickness", "postop_opioids"]
    missing = [k for k in keys if items.get(k) is None]
    if missing:
        return None, {"missing": missing}, False
    return sum(1 for k in keys if items[k]), {"note": "Risk factor count for anaesthesia checklist only (RUL-069)."}, True


def eortc_qlq_c30(items):
    # Licensed instrument: raw item storage only until the EORTC scoring manual and licence are in place (REG-013).
    return None, {"state": "stored_unscored", "reason": "Licensed scoring not yet configured"}, False


SCORERS = {
    "SCR-001": ("NRS-2002 (Kondrup 2003)", nrs2002), "SCR-003": ("ECOG", ecog), "SCR-004": ("ASA PS 2026 statement", asa),
    "SCR-005": ("CFS v2.0", cfs), "SCR-006": ("Katz ADL modified 0/1", katz), "SCR-007": ("GAD-7", gad7), "SCR-008": ("PHQ-9", phq9),
    "SCR-009": ("QoR-15 (verify licensed key)", qor15), "SCR-010": ("NEWS2 RCP 2017", news2), "SCR-011": ("Caprini – institution form", caprini),
    "SCR-012": ("Bristol Stool Form", bristol), "SCR-013": ("Clavien–Dindo 2004", clavien), "SCR-014": ("EORTC QLQ-C30 (unscored)", eortc_qlq_c30),
    "SCR-015": ("STOP-Bang", stopbang), "SCR-016": ("Apfel simplified", apfel),
}
