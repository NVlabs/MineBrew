import json
from datetime import date
from pathlib import Path

PATH = Path(__file__).parent / "data" / "reservations.json"


def save_booking(attendee, event):
    event_date = date.fromisoformat(event["date"]).isoformat()
    rows = json.loads(PATH.read_text(encoding="utf-8"))
    record = {"id": len(rows) + 1, "attendee": dict(attendee),
              "event_id": event["id"], "event_date": event_date,
              "currency": event["currency"], "amount": event["amount"]}
    rows.append(record)
    PATH.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return record
