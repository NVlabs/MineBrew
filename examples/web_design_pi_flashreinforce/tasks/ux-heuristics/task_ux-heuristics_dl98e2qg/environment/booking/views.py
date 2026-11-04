from datetime import date
from html import escape
import json
from pathlib import Path
from string import Template

ROOT = Path(__file__).parent
COUNTRIES = json.loads((ROOT / "data/countries.json").read_text())
STATES = json.loads((ROOT / "data/states.json").read_text())
LOCALES = ("en-US", "en-GB", "de-DE", "ja-JP")


def event_date(event, locale):
    return date.fromisoformat(event["date"]).strftime("%m/%d/%Y")


def event_total(event, locale):
    return "$" + format(event["amount"], ",.2f")


def options(rows, selected):
    return "".join('<option value="' + escape(str(k), quote=True) + '"' +
                   (' selected' if k == selected else '') + '>' + escape(str(v)) + '</option>' for k, v in rows)


def render(template, data):
    return Template((ROOT / "templates" / template).read_text()).substitute(data)


def page(locale, event, events, body):
    switch = '<form method="get"><label for="locale-picker">Language</label> <select id="locale-picker" name="locale">' + options([(l,l) for l in LOCALES], locale) + '</select> <label for="event-picker">Session</label> <select id="event-picker" name="event">' + options([(e["id"],e["title"]) for e in events], event["id"]) + '</select> <button>Open</button></form>'
    return '<!doctype html><html lang="' + locale + '"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Cedar Training — Booking</title><link rel="stylesheet" href="/static/styles.css"></head><body><a class="skip" href="#main">Skip to content</a><header><a href="/">Cedar Training</a><nav aria-label="Main"><a href="/" aria-current="page">Bookings</a> · <a href="/help">Help</a></nav></header><main id="main">' + switch + body + '</main></body></html>'


def screen(locale, event, events, attendee=None, errors=None, confirmed=False):
    attendee = attendee or {}
    errors = errors or {}
    strings = json.loads((ROOT / "locales" / (locale + ".json")).read_text())
    data = {k: escape(v) for k,v in strings.items()}
    data.update(locale=locale, event_id=event["id"], event_title=escape(event["title"]))
    for field in ("name", "country", "street", "city", "region", "postal", "phone"):
        data[field + "_label"] = escape(strings[field])
        data[field] = escape(attendee.get(field, ""), quote=True)
        data[field + "_error"] = '<p class="error">' + escape(errors[field]) + '</p>' if field in errors else ''
    if confirmed:
        data.update(date=event_date(event, locale), total=event_total(event, locale), date_label=escape(strings["date"]), total_label=escape(strings["total"]))
        data["draft"] = ''.join('<input type="hidden" name="'+escape(k)+'" value="'+escape(v,quote=True)+'">' for k,v in attendee.items())
        body = render("confirmation.html", data)
    else:
        data.update(status="Please check the fields below." if errors else "",
                    availability=escape(strings["available"]),
                    countries=options([(c["code"], c["name"]) for c in COUNTRIES],attendee.get("country","US")),
                    states=options([("", "—")] + list(STATES.items()),attendee.get("region","")))
        body = render("booking.html", data)
    return page(locale, event, events, body)
