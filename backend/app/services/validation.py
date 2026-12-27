"""Machine-readable validation for data-dictionary parameters (Part IV) – RUL-072 data guard.

`v` is the primary value; some parameters carry structured companions (e.g. CLN-086 {ml, empties, increased, dizzy}).
Ranges mirror the 'Allowed values / validation' column of the CLN register.
"""
NUM = lambda lo, hi, unit=None, integer=False: {"type": "int" if integer else "num", "min": lo, "max": hi, "unit": unit}
ENUM = lambda *vals: {"type": "enum", "values": list(vals)}
BOOL = {"type": "bool"}
TEXT = lambda n: {"type": "text", "max": n}

RULES = {
    "CLN-011": NUM(0, 2880, "minutes", True), "CLN-012": ENUM("yes", "no", "unsure"),
    "CLN-013": ENUM("not_discussed", "none", "some", "major"),
    "CLN-030": NUM(100, 220, "cm"), "CLN-031": NUM(20, 250, "kg"), "CLN-032": NUM(5, 80, "kg/m2"),
    "CLN-033": NUM(-50, 80, "%"),
    "CLN-034": ENUM("usual", "three_quarters", "about_half", "about_quarter", "almost_nothing"),
    "CLN-035": NUM(0, 200, "%"), "CLN-036": NUM(0, 60, "days", True), "CLN-037": ENUM("yes", "some", "no"),
    "CLN-038": ENUM("none", "solids", "liquids"), "CLN-039": ENUM("none", "mild", "moderate", "severe"),
    "CLN-040": NUM(0, 50, "episodes/24h", True), "CLN-042": ENUM("no_problem", "sometimes", "often"),
    "CLN-044": BOOL, "CLN-045": NUM(10, 60, "g/L"), "CLN-046": ENUM("yes", "no"),
    "CLN-054": NUM(0, 50, "count", True), "CLN-056": ENUM("yes_easily", "yes_with_rest", "no"),
    "CLN-060": NUM(3, 25, "g/dL"), "CLN-061": NUM(1, 5000, "ng/mL"), "CLN-062": NUM(1, 100, "%"),
    "CLN-063": NUM(3, 20, "%"), "CLN-064": NUM(0.1, 20, "mg/dL"), "CLN-065": {"type": "struct", "fields": {"na": NUM(100, 180), "k": NUM(1.5, 9)}},
    "CLN-066": ENUM("current", "quit_lt4wk", "quit_ge4wk", "never"), "CLN-067": {"type": "struct", "fields": {}},
    "CLN-069": {"type": "struct", "fields": {}}, "CLN-072": {"type": "struct", "fields": {}},
    "CLN-075": ENUM("yes", "no", "not_now"),
    "CLN-081": NUM(0, 10, "0-10", True), "CLN-082": ENUM("better", "same", "worse"),
    "CLN-083": {"type": "datetime"}, "CLN-084": NUM(1, 7, "type", True), "CLN-085": ENUM("none", "some", "worse"),
    "CLN-086": {"type": "struct", "fields": {"ml": NUM(0, 6000, "mL/24h", True), "empties": NUM(0, 30, None, True)}},
    "CLN-087": ENUM("pink", "pale", "dusky", "black"), "CLN-088": ENUM("none", "mild", "severe"),
    "CLN-089": {"type": "datetime"}, "CLN-090": ENUM("passed", "failed", "not_done"), "CLN-091": NUM(0, 2000, "mL", True),
    "CLN-092": ENUM("normally", "difficulty", "not_at_all"), "CLN-093": ENUM("none", "some", "a_lot"),
    "CLN-094": {"type": "struct", "fields": {"minutes": NUM(0, 1440, "min", True), "metres": NUM(0, 5000, "m", True)}},
    "CLN-095": {"type": "struct", "fields": {}}, "CLN-096": {"type": "struct_or_num", "num": NUM(34, 43, "°C")},
    "CLN-097": ENUM("yes", "no"), "CLN-098": ENUM("yes", "no"), "CLN-099": ENUM("yes", "no"), "CLN-100": ENUM("yes", "no"),
    "CLN-026": ENUM("oral", "NG", "NJ", "jejunostomy", "PEG", "parenteral"),
    "CLN-014": TEXT(2000), "CLN-015": TEXT(300),
}

UNIT_ALIASES = {("CLN-060", "g/L"): lambda x: x / 10, ("CLN-045", "g/dL"): lambda x: x * 10, ("CLN-031", "lb"): None}


class ValidationError(ValueError):
    pass


def validate(param_id: str, value: dict, unit: str | None = None) -> dict:
    """Return a normalised value dict or raise ValidationError with a plain message."""
    rule = RULES.get(param_id)
    if rule is None:
        return value
    if unit and "unit" in rule and rule.get("unit") and unit != rule["unit"]:
        conv = UNIT_ALIASES.get((param_id, unit), "missing")
        if conv in (None, "missing"):
            raise ValidationError(f"{param_id}: unit '{unit}' not accepted – use {rule['unit']}")
        value = {**value, "v": conv(float(value["v"]))}
    t = rule["type"]
    v = value.get("v")
    if t in ("num", "int"):
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            raise ValidationError(f"{param_id}: a number is required")
        if t == "int" and int(v) != v:
            raise ValidationError(f"{param_id}: a whole number is required")
        if not (rule["min"] <= v <= rule["max"]):
            raise ValidationError(f"{param_id}: {v} is outside the plausible range {rule['min']}–{rule['max']} {rule.get('unit') or ''}".strip())
    elif t == "enum":
        if v not in rule["values"]:
            raise ValidationError(f"{param_id}: '{v}' is not one of {rule['values']}")
    elif t == "bool":
        if not isinstance(v, bool):
            raise ValidationError(f"{param_id}: true/false required")
    elif t == "text":
        if not isinstance(v, str) or not v.strip() or len(v) > rule["max"]:
            raise ValidationError(f"{param_id}: text required (max {rule['max']} characters)")
    elif t == "struct":
        for k, r in rule["fields"].items():
            if value.get(k) is not None:
                x = value[k]
                if not isinstance(x, (int, float)) or not (r["min"] <= x <= r["max"]):
                    raise ValidationError(f"{param_id}.{k}: {x} outside {r['min']}–{r['max']}")
    elif t == "struct_or_num":
        if v is not None:
            r = rule["num"]
            if not isinstance(v, (int, float)) or not (r["min"] <= v <= r["max"]):
                raise ValidationError(f"{param_id}: {v} outside {r['min']}–{r['max']} °C")
    return value
