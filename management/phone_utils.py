import re


def normalize_phone(value):
    if not value:
        return ""
    raw = str(value).strip()
    digits = re.sub(r"\D", "", raw)
    if not digits:
        return ""
    if raw.startswith("+"):
        return "+" + digits
    if digits.startswith("00"):
        return "+" + digits[2:]
    if digits.startswith("0"):
        return "+967" + digits[1:]
    if digits.startswith("967"):
        return "+" + digits
    return "+" + digits

