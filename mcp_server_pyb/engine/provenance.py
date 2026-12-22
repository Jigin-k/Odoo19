
TRUSTED = "trusted"
INTERNAL = "internal"
UNTRUSTED = "untrusted"

LEVELS = (TRUSTED, INTERNAL, UNTRUSTED)
_ORDER = {level: index for index, level in enumerate(LEVELS)}

RISK_LOW, RISK_MEDIUM, RISK_HIGH, RISK_CRITICAL = "low", "medium", "high", "critical"
RISK_ORDER = {RISK_LOW: 0, RISK_MEDIUM: 1, RISK_HIGH: 2, RISK_CRITICAL: 3}
TAINTED_RISK_CEILING = RISK_LOW

DEFAULT_MODEL_RISK = {
    "account.move": RISK_HIGH, "account.move.line": RISK_HIGH,
    "account.payment": RISK_HIGH, "stock.picking": RISK_HIGH,
    "stock.move": RISK_HIGH, "stock.quant": RISK_HIGH,
    "res.users": RISK_CRITICAL, "res.groups": RISK_CRITICAL,
    "ir.model": RISK_CRITICAL, "ir.model.fields": RISK_CRITICAL,
    "ir.rule": RISK_CRITICAL, "ir.model.access": RISK_CRITICAL,
    "crm.lead": RISK_LOW, "mail.message": RISK_LOW,
}

UNTRUSTED_FIELD_HINTS = ("email_from", "description_from_website", "website_message")
PII_FIELD_HINTS = ("vat", "iban", "acc_number", "bank", "ssn", "password", "totp_secret",
                   "identification_id", "passport_id", "private_")


def worst(*levels):
    present = [level for level in levels if level in _ORDER]
    if not present:
        return TRUSTED
    return max(present, key=lambda level: _ORDER[level])


def classify_field(model, field, base_level=INTERNAL, rules=None, from_incoming_mail=False):
    if from_incoming_mail:
        return UNTRUSTED
    if rules:
        for key in ((model, field), (model, None), (None, field)):
            if key in rules:
                return rules[key]
    if any(hint in (field or "") for hint in UNTRUSTED_FIELD_HINTS):
        return UNTRUSTED
    return base_level


def is_pii_field(field):
    return any(hint in (field or "") for hint in PII_FIELD_HINTS)


_SECRET_LAST_SEGMENT = ("password", "passwd", "secret", "apikey", "token")
_SECRET_SEGMENT_SEQUENCES = (
    ("api", "key"), ("private", "key"), ("secret", "key"), ("access", "key"),
)
_NON_SECRET_FIRST_SEGMENT = ("is", "has", "can")


def looks_like_secret_field(field):
    segments = (field or "").lower().split("_")
    if not segments[0] or segments[-1] == "id" or segments[0] in _NON_SECRET_FIRST_SEGMENT:
        return False
    for sequence in _SECRET_SEGMENT_SEQUENCES:
        width = len(sequence)
        if any(tuple(segments[i:i + width]) == sequence
               for i in range(len(segments) - width + 1)):
            return True
    return segments[-1] in _SECRET_LAST_SEGMENT


def default_model_risk(model):
    return DEFAULT_MODEL_RISK.get(model, RISK_LOW)


def effective_risk(tool_risk, model_risk, field_risk, tainted=False):
    ranked = max(
        RISK_ORDER.get(tool_risk, 0),
        RISK_ORDER.get(model_risk, 0),
        RISK_ORDER.get(field_risk, 0),
    )
    for name, value in RISK_ORDER.items():
        if value == ranked:
            resolved = name
            break
    else:
        resolved = RISK_LOW
    return resolved


class ThreadTaint:

    def __init__(self):
        self.level = TRUSTED
        self.sources = []

    @property
    def tainted(self):
        return self.level == UNTRUSTED

    def observe(self, level, source=None):
        self.level = worst(self.level, level)
        if level == UNTRUSTED and source:
            self.sources.append(source)
        return self.level

    def gate(self, requested_risk, allow_irreversible=True, reversible=True):
        if not self.tainted:
            if not reversible and not allow_irreversible:
                return "approval_required", "irreversible operation"
            return "allow", ""
        if not reversible:
            return "refused", ("this thread has read untrusted content, so "
                               "irreversible operations are refused, not approved")
        if RISK_ORDER.get(requested_risk, 0) > RISK_ORDER[TAINTED_RISK_CEILING]:
            reason = "this thread has read untrusted content"
            if self.sources:
                last = self.sources[-1]
                reason += (f"; introduced by {last.get('res_model')}"
                           f"#{last.get('res_id')} field '{last.get('field')}'")
            return "approval_required", reason
        return "allow", ""
