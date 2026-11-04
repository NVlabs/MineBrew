"""Walk the local intake and write a coordinator-ready usability review."""
import importlib.util
import json
import os
import threading
from pathlib import Path
from http.server import ThreadingHTTPServer
from playwright.sync_api import sync_playwright

APP = Path(os.environ.get('APP_ROOT', '/workspace/volunteer-app'))

def preview():
    spec=importlib.util.spec_from_file_location('meadowbridge_preview',APP/'server.py')
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    server=ThreadingHTTPServer(('127.0.0.1',0),module.Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    return server,f'http://127.0.0.1:{server.server_port}'

def walk(page,base,sample):
    page.goto(base)
    page.locator('#name').fill(sample['name'])
    email=page.locator('#email')
    email.fill('riley@')
    page.wait_for_function("document.querySelector('#email-error').textContent.length > 0")
    typing_message=page.locator('#email-error').text_content()
    assert typing_message and email.evaluate('(e) => e === document.activeElement')
    email.fill(sample['email'])
    page.locator('#referral').fill(sample['referral'])
    page.locator('#next').click()
    categories=page.locator('#availability option').evaluate_all('(opts) => opts.filter(o=>o.value).map(o=>({code:o.value,label:o.textContent}))')
    page.locator('#availability').select_option(sample['availability'])
    blocked=page.locator('#submit').is_disabled()
    assert blocked
    page.locator('#back').click()
    preserved=page.locator('#name').input_value()==sample['name'] and email.input_value()==sample['email']
    assert preserved
    page.locator('#pronouns').fill('they/them')
    # Two simultaneous server rejection reasons, no frontend native validation.
    email.fill('riley@')
    page.locator('#next').click()
    page.locator('#availability').select_option('')
    with page.expect_response('**/api/applications') as received:
        page.locator('#submit').click()
    response=received.value
    rejection=response.json()
    assert response.status==422 and set(rejection['fields'])=={'email','availability'}
    page.wait_for_function("document.querySelector('#submission-feedback').textContent === 'Invalid submission'")
    page.wait_for_function("document.querySelector('#name').value === ''")
    feedback=page.locator('#submission-feedback').text_content()
    cleared=page.locator('#name').input_value()=='' and page.locator('#pronouns').input_value()==''
    assert cleared
    # The service permits omission of both optional fields with the actual roster needs met.
    good=page.request.post(base+'/api/applications',data=sample)
    assert good.status==201
    return dict(typing_message=typing_message,blocked=blocked,preserved=preserved,
                categories=categories,feedback=feedback,cleared=cleared,errors=rejection['fields'])

def report(evidence,category_names):
    def finding(location,criteria,severity,observation,recommendation):
        return dict(location=location,criteria=criteria,severity=severity,
                    observation=observation,recommendation=recommendation)
    names='; '.join(f"{x['code']} → {x['name']}" for x in category_names)
    findings=[
        finding(['#pronouns','#submission-guard'],'User Control and Freedom',3,
          'With a contact name, valid email and roster choice, Send application is disabled when pronouns are blank. The frontend gate checks model.pronouns even though the label says optional. The service accepts the same application without pronouns or referral. This affects everyone who declines to provide pronouns; no cause is identified in the gate message.',
          'Remove pronouns from the blocking condition and keep the optional label. Keep the coordinator requirements: a contact name, a valid contact email and one known roster category. Keep referral optional. Let Send application invoke validation and explain any actual unmet requirements instead of silently disabling it.'),
        finding(['#submission-feedback','public/app.js:47-49'],['Help Users Recognize, Diagnose, and Recover from Errors','Recognition Rather Than Recall'],3,
          f"With email riley@ and no shift selected, the endpoint returns both field errors. The screen shows only {evidence['feedback']!r}; then every value, including the contact name and pronouns, is erased and the flow returns to step 1. Applicants must repeat their work, still without knowing all the corrections needed. This recurs on every rejected submission.",
          'Retain the complete model and populated controls on any rejection or connection failure. Show every returned field error inline and together in a summary that leads to the affected step. For example: Email address: Enter an email address with @ and a domain, such as riley@example.org. Available shift: Choose one shift for the roster. If name is missing: Enter a contact name for the induction list. Keep the other values while applicants use Back or move between errors; clear only after confirmed acceptance. A retry should resend corrected values, without repeating previously supplied information.'),
        finding('#email',['Error Prevention','Form Validation'],2,
          f"While the email field still has focus, typing riley@ produces {evidence['typing_message']!r}. That is a normal intermediate state of a valid address, but an error is announced during entry. The final address removes the warning, so this creates recurrent friction rather than making completion impossible.",
          'Validate inline when the applicant leaves the email field, with a specific format example, and check it again on submission. Do not interrupt each keystroke or open error modals. Submission should display all actual errors together. Keep useful email validation; do not require the address to be entered twice.'),
        finding('#availability',['Match Between System and Real World','Recognition Rather Than Recall'],2,
          'The available shift options display '+', '.join(x['label'] for x in evidence['categories'])+'. These are roster keys rather than recognizable times. New applicants have no visible way to decode them and may choose the wrong shift or pause to ask for help.',
          'Use the bundled display names in the select while keeping the existing values for the roster import: '+names+'. Keep the empty prompt and require one real category; do not replace the list with unrestricted text.')
    ]
    return dict(score=5,findings=findings,
      summary='Prioritize the optional-field gate and rejection recovery before reopening intake, then adjust email feedback timing and decode shifts. The first pair causes failed attempts or repeated entry; the second pair creates delay or uncertainty.',
      scoring='Start at 10. Helpful errors fails at severity 3 (-2); undo/back recovery fails after submission at severity 3 (-2), despite Back working before submission; the diagnostic about stopping to think fails for email timing and internal shift names at severity 2 (-1). Current score: 5/10. Brand, page identity, step indicator, primary action, progress feedback, associated labels, name/email autocomplete and optional referral marking are sound. Search is not needed for this short focused intake. The four fixes address the failed rows on the path to 10/10; verify them with first-time applicants before claiming the improved score.')

def main():
    # Ground the audit in both operational needs and the running application.
    handoff=(APP/'data/coordinator-handoff.md').read_text()
    source=(APP/'public/app.js').read_text()
    assert 'roster' in handoff and 'model.pronouns' in source
    sample=json.loads((APP/'data/sample-applications.json').read_text())[0]
    names=json.loads((APP/'data/categories.json').read_text())
    server,base=preview()
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=True,args=['--no-sandbox'])
            page=browser.new_page()
            evidence=walk(page,base,sample)
            browser.close()
        (APP/'review.json').write_text(json.dumps(report(evidence,names),indent=2)+'\n')
    finally:
        server.shutdown()
        server.server_close()

if __name__=='__main__':main()
