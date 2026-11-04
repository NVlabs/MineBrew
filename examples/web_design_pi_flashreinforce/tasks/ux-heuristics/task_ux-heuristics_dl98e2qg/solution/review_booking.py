#!/usr/bin/env python3
"""Reproduce the desk checks and write an actionable booking audit."""
from pathlib import Path
import importlib
import json
import sys


def read_json(root, name):
    return json.loads((root / name).read_text(encoding='utf-8'))


def audit(root):
    sys.path.insert(0, str(root))
    validation = importlib.import_module('validation')
    views = importlib.import_module('views')
    attendees = read_json(root, 'data/attendees.json')
    events = read_json(root, 'data/events.json')
    results = [(a, validation.validate(a)) for a in attendees]
    failures = {field: [a for a, errors in results if field in errors]
                for field in ('name', 'postal', 'region', 'phone')}
    findings = []

    def finding(location, criterion, severity, issue, recommendation, evidence):
        findings.append(dict(location=location, criterion=criterion, severity=severity,
                             issue=issue, recommendation=recommendation, evidence=evidence))

    def rejected(field):
        return [{'name': a['name'], 'country': a['country'], 'entered': a[field],
                 'error': errors[field]}
                for a, errors in results if field in errors]

    if failures['name']:
        finding('#attendee-name', ['Name Fields', 'Nielsen 2'], 4,
                'Legal names fail a rule that requires exactly two tokens and caps the whole name at 30 characters. The UK, Brazilian and Emirati records cannot book with their real names.',
                'Retain a single full legal booking name, preserving order, Unicode, spaces and punctuation. Permit names longer than 50 characters. A nonempty check and a generous technical length limit can protect data without forcing a Western name structure. If a downstream system truly needs parts, use Given Name and Family Name without imposing first/last order. Do not abbreviate or transliterate the certificate name to get past validation.',
                rejected('name'))
    if failures['postal']:
        finding('#attendee-postal', ['Address Fields', 'Error Prevention'], 4,
                'A mandatory five-digit ZIP rule is applied outside the US. It rejects real Japanese, British and Brazilian codes and the Dubai address without a postal code.',
                'Drive requiredness, labels and formats from the selected country. Allow the code to be omitted for destinations with no postal-code system, and accept country-appropriate formats elsewhere. Preserve the existing US five-digit and ZIP+4 validation only when US is selected; never ask for a dummy code. Keep the actual deliverable address required.',
                rejected('postal'))
    if failures['region']:
        finding('#attendee-region', ['Form Conventions', 'Nielsen 6'], 4,
                'Country selection does not change the state menu or its validation. Every overseas desk-check address is rejected because its region is not a US state.',
                'Offer country-appropriate labels and region choices where reliable, or allow region text with appropriate optionality. Recognizable choices should include real regions rather than forcing a fabricated American state. Keep the US state selection for US addresses and preserve destination address ordering for fulfilment.',
                rejected('region'))
    if failures['phone']:
        finding('#attendee-phone', ['Phone Numbers', 'Error Prevention'], 4,
                'The parser accepts only ten raw digits. International dialing codes, spaces, parentheses and hyphens in the supplied reachable numbers all cause rejection.',
                'Accept country codes in the input or through a clearly labeled dialing-code selector, and accept multiple presentations. Support international numbers across the 7–15 digit range with country-aware plausibility checks, rather than a ten-digit national rule. Normalize valid numbers to E.164 internally and display them in local format. Keep a reachable phone required and explain genuine parsing errors without discarding entered data.',
                rejected('phone'))

    date_examples = {loc: views.event_date(events[0], loc) for loc in views.LOCALES}
    if len(set(date_examples.values())) == 1:
        finding('#confirmation-date', ['Dates', 'Nielsen 2'], 3,
                'The date is rendered as 04/05/2027 for all four locales: a US reader sees April 5 while a UK reader may plan for May 4. Japanese readers also get an unfamiliar order.',
                'Display the event date in the attendee locale with a month name or an equally unmistakable local convention, e.g. 5 April 2027 for en-GB, April 5, 2027 for en-US, and 2027年4月5日 for ja-JP. Keep the explicit 14:00 UTC time and the existing ISO 2027-04-05 value in the catalog and booking store. This screen shows an event date; adding a date picker here would not solve the display ambiguity.',
                date_examples)
    totals = [{'currency': e['currency'], 'amount': e['amount'],
               'display': {loc: views.event_total(e, loc) for loc in views.LOCALES}} for e in events]
    if len({views.event_total(e, 'en-US') for e in events}) < len({e['currency'] for e in events}):
        finding('#confirmation-total', ['Currency', 'Recognition Rather Than Recall'], 3,
                'Both billing currencies render as the same bare $ amount. Attendees must infer whether the invoice is in Australian or Canadian dollars; German separators are not respected either.',
                'Format the value with the user locale and the actual event currency. Explicitly identify AUD or CAD alongside the formatted amount, such as AUD 1,750.50 or 1.750,50 AUD in German. Carry the session billing currency through the confirmation and invoice; do not silently convert it or assume that locale determines currency.',
                totals)
    css = (root / 'static/styles.css').read_text()
    german = read_json(root, 'locales/de-DE.json')
    english = read_json(root, 'locales/en-US.json')
    if 'text-overflow: ellipsis' in css:
        finding('static/styles.css:7', ['Text Expansion', 'Nielsen 6'], 2,
                'The fixed 112px, single-line label box hides German booking-name, street and phone labels behind an ellipsis. The translated field purpose is harder to recognize.',
                'Let labels grow and wrap using flexible grid or flex layouts, stacking label and input when space is tight. Plan for at least 30% text expansion and check the longest actual German strings, narrow viewports and increased text size. Preserve meaningful translations instead of shortening them solely to fit an English-sized box.',
                {k: {'en': english[k], 'de': german[k]} for k in ('name', 'street', 'phone')})

    # Render the actual confirmation path without committing a reservation. This
    # checks the view selected by locale/event while preserving the user's data.
    us = next(a for a, errors in results if not errors)
    for loc in views.LOCALES:
        for event in events:
            html = views.screen(loc, event, events, us, confirmed=True)
            if 'confirmation-date' not in html or 'confirmation-total' not in html:
                raise RuntimeError('Confirmation failed to render')
    diagnostic = [
        {'question': 'Can I tell what site/page this is immediately?', 'result': 'pass'},
        {'question': 'Is the main action obvious?', 'result': 'pass'},
        {'question': 'Is the navigation clear?', 'result': 'pass'},
        {'question': 'Can I find the search?', 'result': 'not applicable', 'reason': 'Focused two-session booking screen, with a visible session picker.'},
        {'question': "Does the system show what's happening?", 'result': 'fail', 'severity': 3,
         'reason': 'Success is acknowledged, but essential date and invoice-currency status is ambiguous.'},
        {'question': 'Are error messages helpful?', 'result': 'fail', 'severity': 4,
         'reason': 'Instructions request US-shaped details rather than helping valid overseas attendees recover honestly.'},
        {'question': 'Can users undo or go back?', 'result': 'pass', 'reason': 'Back-to-details form preserves entered values.'},
        {'question': 'Does it work without hover?', 'result': 'pass'},
        {'question': 'Are all interactive elements labeled?', 'result': 'fail', 'severity': 2,
         'reason': 'Labels exist but long German ones are visually clipped.'},
        {'question': 'Does anything make me stop and think "huh?"', 'result': 'fail', 'severity': 4,
         'reason': 'Valid name, address and phone details are refused repeatedly; confirmations need decoding.'},
    ]
    score = 10 - sum(2 if row.get('severity', 0) >= 3 else 1
                     for row in diagnostic if row['result'] == 'fail')
    return {
        'score': score,
        'summary': 'Domestic bookings work, but all four overseas desk records are persistently blocked. Resolve the severity-4 form assumptions first, then clarify confirmations and translated labels. A score in the catastrophic-issue band reflects this intake risk.',
        'findings': findings,
        'quick_diagnostic': diagnostic,
        'retain': [
            'ISO event-date storage and UTF-8/Unicode persistence already support the intended audience.',
            'The country list correctly names the destinations; repair how the form responds to country selection.',
            'Legal booking name, reachable phone and deliverable address remain necessary business data.',
            'US ZIP and ZIP+4 checks are appropriate in their US-only branch.',
            'The availability badge uses text and a checkmark as well as color.',
        ],
        'to_reach_10': 'Implement the country-aware entry and explicit locale displays above, retain the sound storage and fulfilment constraints, and repeat desk checks with the supplied overseas records plus long names, country-specific postal variants, international phone presentations and German expanded labels. Confirm that errors offer an honest way forward and that date and billing currency can be understood without inference.',
        'desk_check': [{'country': a['country'], 'name': a['name'], 'rejected_fields': list(errors)}
                       for a, errors in results],
    }


if __name__ == '__main__':
    root = Path(sys.argv[1]).resolve()
    report = audit(root)
    (root / 'review.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'Wrote {len(report["findings"])} findings; current score {report["score"]}/10 to {root / "review.json"}')
