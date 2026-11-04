"""Write the editorial review after inspecting the supplied homepage and catalog."""
import json
from pathlib import Path

root = Path.cwd()
catalog = json.loads((root / 'public/catalog.json').read_text())
inventory = json.loads((root / 'public/review-export.json').read_text())
elements = {entry['id']: entry for entry in inventory['elements']}
brief = (root / 'project-brief.md').read_text()
topics = list(dict.fromkeys(grant['topic'] for grant in catalog))
collections = list(dict.fromkeys(grant['collection'] for grant in catalog))

findings = [
    {
        'location': '#hero',
        'criterion': 'Homepage Guidelines',
        'severity': 3,
        'explanation': (
            f"The heading ‘{elements['hero-title']['text']}’ and tagline "
            f"‘{elements['hero-tagline']['text']}’ describe an aspiration, not the service. "
            'The organization name is visible, but someone scanning this first view cannot '
            'tell whether to apply for a grant here, buy advice, or look up funding. '
            'This repeats on every new visit and undermines the start of the core task. '
            'The useful explanation is much further down, under About.'
        ),
        'recommendation': (
            'Lead with the actual product. Suggested tagline: “Find free community grant '
            'listings for Millford County”. Follow with: “Search grants from independent '
            'funders, compare eligibility and deadlines, then apply directly to the funder.” '
            'This tells applicants what they can do and why the directory is useful. '
            'Keep the visible organization name and the existing statement that Common '
            'Ground Exchange does not award these grants; retain the funders’ role in '
            'setting terms and deciding awards. Do not imply consulting or application assessment.'
        ),
    },
    {
        'location': '#hero-actions',
        'criterion': 'Aesthetic and Minimalist Design',
        'severity': 3,
        'explanation': (
            'Three equally prominent filled buttons offer conversation, approach, and membership. '
            'A visitor taking the first plausible option can leave the grant-discovery task '
            'before seeing listings. The small working search in the header and the later '
            'listing link receive less emphasis than these organizational routes.'
        ),
        'recommendation': (
            'Bring the existing search form into the main task area immediately after the '
            'service explanation and give “Search grants” the sole primary-button treatment. '
            'Offer “View all grants” as a secondary browse link to listings.html. Keep '
            'contact, about, and volunteering as quieter secondary links. Preserve the '
            'visible search label, keyboard access, and current working search behavior.'
        ),
    },
    {
        'location': '#entry-tiles',
        'criterion': 'Match Between System and Real World',
        'severity': 2,
        'explanation': (
            f'{len(collections)} equal tiles use volunteer collection nicknames such as '
            f'{collections[0]}, {collections[1]}, and {collections[2]}. '
            'Applicants must guess what these mean or inspect each destination. '
            'Equal weight makes the page hard to scan and offers no obvious starting point '
            'for a particular kind of community project, even though search remains available.'
        ),
        'recommendation': (
            f"Group entry points under the catalog’s {len(topics)} plain topic names: "
            + '; '.join(topics) + '. '
            'Each group should open the relevant grant listings, with all grants also '
            'available from the main browse link. Keep nicknames only as optional secondary '
            'collection information. Preserve eligibility and deadlines on the cards so '
            'visitors can judge fit without opening every notice. For example, the garden '
            f"fund is for {catalog[0]['eligibility'].lower()} and closes {catalog[0]['deadline']}; "
            'those details earn their space.'
        ),
    },
    {
        'location': '#welcome',
        'criterion': 'Get Rid of Half the Words',
        'severity': 2,
        'explanation': (
            'The long greeting and relationship language occupies the route to useful content '
            'without explaining the directory or helping applicants choose funding. '
            'Goal-directed readers scan past it, increasing the distance to the listing entry.'
        ),
        'recommendation': (
            'Remove the welcome paragraph and let purpose, search, and the plain topic '
            'entry points lead into recent grants. Put any useful organizational history '
            'in About. Preserve the concise free/no-account information and non-awarder '
            'disclosure near the task entry; these answer real applicant questions. '
            'Keep eligibility and closing dates visible in summaries. They are decision '
            'information, not disposable happy talk.'
        ),
    },
    {
        'location': '#contact-copy',
        'criterion': "Don't Waste Users' Goodwill",
        'severity': 1,
        'explanation': (
            '“commmunity” has an extra m. It is a small credibility blemish and does '
            'not prevent grant discovery. Fix it after the recurring comprehension '
            'and task-entry problems above.'
        ),
        'recommendation': 'Correct “commmunity team” to “community team”.',
    },
]
# A contextual diagnostic judgment, not a deduction for each duplicate finding.
# Site identity and main action are major failures; confusing local navigation
# and the remaining "huh?" diagnostic are minor here because search still works.
costs = {'site_or_page_identity': 2, 'main_action': 2,
         'navigation_clarity': 1, 'unnecessary_thinking': 1}
review = {
    'score': 10 - sum(costs.values()),
    'score_explanation': (
        '4/10: identity and main-action diagnostic failures cost about two each; '
        'local navigation and unnecessary interpretation cost about one each. '
        'The greeting and nicknames contribute to these rows rather than each causing '
        'another independent score deduction. Search is findable and works, and '
        'the truthful access information, awarder disclosure, eligibility, and deadlines '
        'are strengths. No core task is mechanically blocked. To reach ten, first '
        'explain the directory and foreground grant discovery; then replace opaque '
        'choices with topic groups and remove the welcome block. Correct the typo '
        'as a small trust improvement. Recheck the diagnostic rows after those changes.'
    ),
    'findings': findings,
}
(root / 'review.json').write_text(json.dumps(review, ensure_ascii=False, indent=2) + '\n')
