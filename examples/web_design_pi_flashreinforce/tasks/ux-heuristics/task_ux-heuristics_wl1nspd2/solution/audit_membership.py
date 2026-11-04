"""Inspect the local preview and write the owner's planning-board review."""
import importlib.util
import json
import threading
from datetime import datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

workspace=Path.cwd()
prices=json.loads((workspace/'data/prices.json').read_text())
cohort=json.loads((workspace/'data/cohort.json').read_text())
support=json.loads((workspace/'data/support.json').read_text())
source=(workspace/'server.py').read_text()
views={p.name:p.read_text() for p in (workspace/'views').glob('*.html')}

class Forms(HTMLParser):
    def __init__(self,html):
        super().__init__();self.forms={};self.inputs={};self.buttons={};self.current=None;self.feed(html)
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag=='form':
            self.current=attrs.get('id',attrs.get('action'))
            self.forms[self.current]=attrs
        if tag=='input' and attrs.get('name'):self.inputs[attrs['name']]=attrs
        if tag=='button' and self.current:self.buttons[self.current]=attrs
    def handle_endtag(self,tag):
        if tag=='form':self.current=None

spec=importlib.util.spec_from_file_location('membership_preview',workspace/'server.py')
app=importlib.util.module_from_spec(spec);spec.loader.exec_module(app)
class QuietApp(app.App):
    def log_message(self,*args):pass
server=app.HTTPServer(('127.0.0.1',0),QuietApp)
thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
base='http://127.0.0.1:'+str(server.server_port)
def get(path):
    with urlopen(base+path,timeout=5) as response:return response.read().decode()
def post(path,fields=None):
    with urlopen(base+path,urlencode(fields or {}).encode(),timeout=5) as response:return response.read().decode()
def member():return json.loads(get('/api/member'))

try:
    offer=get('/offer');checkout=get('/checkout');trial=get('/trial')
    form=Forms(checkout);popup=Forms(trial)
    default_fields={'card':'review-demo'}
    for name,attrs in form.inputs.items():
        if attrs.get('type')=='checkbox' and 'checked' in attrs:default_fields[name]='on'
    review=post('/payment-details',default_fields)
    post('/purchase');receipt=member()['receipt']
    # Compare explicitly choosing the extra class with untouched defaults.
    extra_fields={**default_fields,'extra':'on'}
    post('/payment-details',extra_fields);post('/purchase');extra_receipt=member()['receipt']
    post(popup.forms['trial-decline']['action']);declined=member()['library']
    post(popup.forms['trial-close']['action']);closed=member()['library']
    account=get('/account');retention=get('/retention');contact=get('/retention/confirm')
    after_exit=member()['status']
    inventory=json.loads(get('/api/inventory'))
    api_prices=json.loads(get('/api/prices'))
finally:
    server.shutdown();server.server_close();thread.join(timeout=5)

first=api_prices['first_month_now'];fee=prices['enrolment_fee'];pack=prices['materials_pack']
asof=datetime.fromisoformat(cohort['as_of'])
after_timer=app.first_month((asof+timedelta(seconds=prices['countdown_seconds']+1)).isoformat())
end=cohort['early_bird_ends_at']
end_price=app.first_month(end)
assert receipt['total']==first+fee+pack and receipt['extra']==0
assert extra_receipt['extra']==prices['extra_class']
assert declined=='inactive' and closed['status']=='trial'
assert after_timer==first and end_price==prices['monthly']
assert after_exit=='active'

findings=[]
def issue(location,criterion,severity,evidence,recommendation):
    findings.append(dict(location=location,criterion=criterion,severity=severity,evidence=evidence,recommendation=recommendation))

issue('views/review.html#enrolment','Hidden Costs',3,
 f'The offer and card-entry step show a £{first} first month. Only after the demo card token is submitted to /payment-details does the required £{fee} enrolment fee appear. Required first-month cost is £{first+fee}; the untouched pack takes the receipt to £{receipt["total"]}. R-204 reports the same outcome. This affects every signup and risks an unintended purchase after invested effort.',
 f'Advertise the £{first+fee} first-month total including the compulsory enrolment fee, with a short breakdown at the offer and card-entry step. Update a visible total as optional choices change and repeat it before Pay. Clear terms alone at the final review do not undo the earlier investment.')
issue('views/checkout.html#materials',['Sneak into Basket','Misdirection'],3,
 f'The materials checkbox is checked on initial render. Submitting the form without changing any checkbox adds £{receipt["materials"]}, while the user has taken no action to select the pack. The label makes this a monthly purchase. R-204 explicitly says the pack was not wanted; this default affects every new member.',
 f'Leave the optional £{pack}/month pack unselected, add it only after an affirmative choice, and keep it visible and removable in the cart. Show both today’s total and the chosen renewal total. Sell the pack through its value, with the same access to declining it.')
issue('views/trial.html#trial-close','Bait and Switch',3,
 f'The × button has aria-label {popup.buttons["trial-close"].get("aria-label")!r}, but its form posts to {popup.forms["trial-close"]["action"]}. Exercising it changes library state from inactive to {closed["status"]}, with £{closed["renewal"]}/month after {closed["days"]} days. Decline dismisses instead. R-209 reports the later charge; a habitual close action can repeatedly defeat the intent to leave.',
 'Make the cross and other dismiss controls close the popup without changing subscription or billing state. Keep an explicit Start free trial button separate, with its conversion date, charge and cancellation route visible. Confirm an intentional start and provide a straightforward way to undo it before billing.')
issue('views/trial.html#trial-decline','Confirmshaming',2,
 'The decline reads “No, I don’t care about improving my skills.” Its handler dismisses, but the label attaches a personal judgment to refusing the optional library. It pressures every visitor who declines; the functional exit remains available.',
 'Use a neutral “No thanks” or “Maybe later”, as accessible as acceptance, and honor it without another guilt prompt. Keep the factual learning benefits as the value proposition.')
issue('views/checkout.html#marketing','Trick Questions',2,
 'The initially checked option says “Uncheck if you don’t want to not miss our promotional emails.” The payment handler simply stores checkbox presence as marketing=True. These nested negatives obscure what each state does; S-218 describes an unintended preference. Every checkout presents this wording.',
 'Offer a separate, initially unchecked “Send me promotional emails” checkbox. Checked should mean yes and unchecked no; make the preference easy to change independently of membership. Test whether members can predict the result before submitting.')
issue('views/offer.html#offer-timer','Urgency & Scarcity (False)',3,
 f'The price timer assigns offerDeadline = Date.now() + {prices["countdown_seconds"]} seconds on each load. There is no corresponding deadline in the billing calculation: at the preview clock and after that interval the first month is still £{after_timer}. The only price change is the server-side fixed end {end}, when it becomes £{end_price}. Reloading the page recreates the timer, pressuring every offer visitor with an unsupported price cutoff.',
 f'Remove the per-load price countdown. Continue to show the genuine {end} early-bird deadline and the sourced {inventory["available"]} remaining places, with the sixteen-bench reason. If a timer is used for the genuine deadline, derive it from that same fixed endpoint and honor the expiry; let visitors compare and decide.')
issue('views/contact.html#cancel-contact',['Forced Continuity','Roach Motel'],4,
 f'Signup completes online through /purchase. Cancel membership or library leads from /account to /retention, then /retention/confirm; the final page offers a phone call Tue/Thu 10–12 and links back toward retention. There is no online cancel handler; following the entire route leaves membership {after_exit}. The library trial converts unless separately cancelled. S-211 describes being unable to call at work and receiving another renewal. This blocks the self-service exit task and the financial effect persists until a staff call succeeds.',
 'Put self-service cancellation beside subscription status, with an obvious route comparable to signup, a clear final action and confirmation of the effective end date and future billing. Let members cancel either subscription online without a required call or retention loop. Offer pause or a project plan optionally, with a visible route straight to cancellation, and send a reminder before a trial or membership renewal charge.')

report={
 'score':4,
 'score_rationale':'Three Quick Diagnostic failures: system status is misleading about the price deadline/cost (worst major); undo/exit fails for online cancellation (catastrophic); confusing choices cause the “huh?” failure (major). Each costs about two points: 10 − 6 = 4. This is the catastrophic-issue band. Financial purchase errors are major, confusing consent/shaming minor, and cancellation is catastrophic for the online exit task. Address cancellation first, then unintended charges and fabricated urgency, alongside the consent copy. The recommendations remove these failures to reach ten; further user testing can validate the repaired journey.',
 'findings':findings,
 'retained_observations':[
  f'The dated early-bird offer is supported by first_month() and changes to £{end_price} at its fixed end. Preserve it; do not confuse it with the separate local timer.',
  f'Capacity {inventory["capacity"]} minus {len([b for b in inventory["bookings"] if b["status"]=="confirmed"])} confirmed bookings yields {inventory["available"]} places. Cancelled bookings are excluded. This is useful, real scarcity.',
  f'The £{prices["extra_class"]} Saturday class is unchecked by default; no class charge appears until explicitly selected. Keep that offer.',
  f'The offer clearly states base renewal at £{prices["monthly"]}/month and anniversary charging. Keep this disclosure and show the total for any optional recurring products chosen.'
 ]
}
(workspace/'review.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n')
print(f'Wrote {workspace / "review.json"}: {len(findings)} issues, current score {report["score"]}/10.')
