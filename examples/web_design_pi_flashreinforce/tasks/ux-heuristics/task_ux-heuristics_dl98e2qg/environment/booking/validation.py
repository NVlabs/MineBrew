import json
import re
from pathlib import Path

DATA = Path(__file__).parent / "data"
COUNTRIES = {c["code"] for c in json.loads((DATA / "countries.json").read_text())}
STATES = json.loads((DATA / "states.json").read_text())


def require_details(record):
    # Fulfilment needs a certificate name, mailing destination and contact number.
    return {key: "Enter " + key for key in ("name", "street", "city", "phone")
            if not record.get(key, "").strip()}


def validate_name(value):
    return len(value) <= 30 and len(value.split()) == 2


def validate_postal(country, value):
    if country == "US":
        return bool(re.fullmatch(r"[0-9]{5}(?:-[0-9]{4})?", value))
    return bool(re.fullmatch(r"[0-9]{5}", value))


def validate_region(country, value):
    return value in STATES


def validate_phone(value):
    return bool(re.fullmatch(r"[0-9]{10}", value))


def validate(record):
    errors = require_details(record)
    if not validate_name(record.get("name", "")):
        errors["name"] = "Enter two names, using at most 30 characters."
    if record.get("country") not in COUNTRIES:
        errors["country"] = "Choose a country from the list."
    if not validate_postal(record.get("country"), record.get("postal", "")):
        errors["postal"] = "Enter a five-digit ZIP code."
    if not validate_region(record.get("country"), record.get("region", "")):
        errors["region"] = "Choose a state from the list."
    if not validate_phone(record.get("phone", "")):
        errors["phone"] = "Enter ten digits without spaces."
    return errors
