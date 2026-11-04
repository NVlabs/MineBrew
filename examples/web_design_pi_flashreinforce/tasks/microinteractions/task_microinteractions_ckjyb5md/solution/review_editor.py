"""Read the handoff captures and produce a scoped review of the existing interaction."""
import json
from pathlib import Path
import sys
from html.parser import HTMLParser

class VisibleElements(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.ids = set()
        self.feed(html)
    def handle_starttag(self, tag, attrs):
        props = dict(attrs)
        if 'id' in props:
            self.ids.add(props['id'])

def read_captures(root):
    return {p.stem: json.loads(p.read_text()) for p in sorted((root/'sessions').glob('*.json'))}

def selection_measurements(recording):
    measurements = []
    for index, event in enumerate(recording['events']):
        if event['type'] != 'click' or not event.get('target','').startswith('block:'):
            continue
        if event['state']['mode'] != 'edit':
            continue
        block = event['target'].split(':',1)[1]
        for end_index, later in enumerate(recording['events'][index:],index):
            if later['state']['selected'] == block:
                measurements.append((index,end_index,later['at']-event['at']))
                break
    return measurements

def examine(root, captures):
    config = json.loads((root/'config/editor.json').read_text())
    css = (root/'public/style.css').read_text()
    hover = captures['S031']['events']
    hover_index = next(i for i,e in enumerate(hover) if e['type']=='pointerenter' and e['target']=='edit-page')
    entry_index = next(i for i,e in enumerate(hover[hover_index:],hover_index) if e['state']['mode']=='edit')
    conscious = any(e['type'] in ('click','keydown','pointerdown') for e in hover[hover_index:entry_index+1])
    edit_frames = [(i,e) for i,e in enumerate(captures['S044']['events']) if e['state']['mode']=='edit']
    contextual = all(VisibleElements(e['html']).ids & {'mode-notice','mode-switch','done-editing'} for _,e in edit_frames)
    exit_visible = all(VisibleElements(e['html']).ids & {'done-editing','view-page'} for _,e in edit_frames)
    hidden_index = next(i for i,e in edit_frames if not e['state']['notice'])
    start_index,ack_index,delay = max(selection_measurements(captures['S028']),key=lambda v:v[2])
    first = captures['S017']['events']
    resumed = captures['S053']['events']
    keyboard = captures['S052']['events']
    passes = {
        1: 'id="edit-page"' in first[0]['html'] and '>Edit Page<' in first[0]['html'],
        2: all('.trigger.'+state in css for state in ['hover','pressed','disabled','loading']),
        3: conscious,
        4: delay <= 100,
        5: 'selection-note' in first[acknowledged_first(first)]['html'] and '.block.selected' in css,
        6: not resumed[1]['state']['tip'] and resumed[2]['state']['tip'],
        7: contextual and exit_visible,
        8: any(e['state']['selected']=='intro' for e in first)
    }
    assert keyboard[-1]['state']['mode']=='view' and keyboard[-1]['state']['focus']=='edit-page'
    return passes,dict(hover=entry_index,selection=ack_index,delay=delay,hidden=hidden_index,config=config)

def acknowledged_first(events):
    return next(i for i,e in enumerate(events) if e['state']['selected']=='intro')

def observation(location, criteria, result, detail, recommendation):
    return dict(location=location,criteria=criteria,result=result,detail=detail,recommendation=recommendation)

def write_review(root):
    captures = read_captures(root)
    passes, evidence = examine(root,captures)
    findings = [
        observation(f"sessions/S031.json#/events/{evidence['hover']}",['Are the rules simple and predictable?','Make mode transitions deliberate'],'fail',
            'A pointer crossing Edit Page at 560ms has opened editing at 640ms, without activation. The subsequent directions click opens its text panel instead of following the link. Accidental editing is the main handoff risk.',
            'Set entryEvent to click. Pointer proximity should only show the hover state; button activation and keyboard activation should enter editing.'),
        observation(f"sessions/S028.json#/events/{evidence['selection']}",['Is there immediate feedback?'],'fail',
            f"The hours paragraph click at 2100ms receives its selection border and panel {evidence['delay']}ms later. There is no acknowledgment at either 2150ms or 2200ms. This can invite repeated clicks, though it is less risky than entering editing unintentionally.",
            'Set selectionAckMs to 0 so the existing inline selection acknowledgment appears immediately. Keep this small response rather than adding a toast or celebration.'),
        observation(f"sessions/S044.json#/events/{evidence['hidden']}",['Is the interaction free of unnecessary modes?','Provide mode escape'],'fail',
            'The notice has gone at 1880ms while editing remains active through the later reading pause. No visible Done or View control replaces it. Escape works, but a remembered shortcut does not show people how to finish.',
            'Set noticeLifetimeMs to null and exitPresentation to button. Keep Editing page and Done Editing visible throughout the session, with Escape still available.')
    ]
    findings.extend([
        observation('sessions/S017.json#/events/0','Is there a clear, discoverable trigger?','pass','Edit Page is a labeled, visible action in the header.','Retain the control and label.'),
        observation('sessions/S061.json#/events/0','Does the trigger show its current state?','pass','Normal, hover, pressed, disabled and loading have different treatments; a lock explains unavailability and pending entry shows activity.','Retain these states and the focus ring.'),
        observation('sessions/S017.json#/events/6',"Does feedback match the event’s significance?",'pass','The selected paragraph gets a border, small label and its local draft panel. Its magnitude is appropriate even though its timing needs repair.','Keep the inline feedback.'),
        observation('sessions/S053.json#/events/1','Does the interaction evolve over time?','pass','The page-editor hint remains dismissed in a new session; requesting help still brings it back.','Retain feature-specific persistence and on-demand recovery.'),
        observation('sessions/S017.json#/events/7','Could a first-time user figure it out without help?','pass','The first visitor finds entry and selects the intended paragraph while the moderator stays silent. The keyboard capture also completes selection and returns focus on Escape.','Retain the straightforward flow and keyboard access.')
    ])
    score = round(sum(passes.values())/len(passes)*10)
    review = dict(score=score,failed_rows=[row for row,passed in passes.items() if not passed],observations=findings,
        proposed_config=dict(interaction='page',entryEvent='click',noticeLifetimeMs=None,exitPresentation='button',selectionAckMs=0),
        summary=f'Hold this build for the interaction settings change. Current score: {score}/10, with {sum(passes.values())} of {len(passes)} diagnostics passing. The edit/view split is justified: checking published links and layout is a different activity from modifying their content, and explicit entry provides a useful safety boundary. Keep that binary split, repair accidental entry and hidden context, and remove the selection acknowledgment delay. The existing states, proportionate selection treatment, keyboard path and retired coaching do not need a redesign. This is the current assessment, not a projected post-change score.')
    (root/'release/editor-review.json').write_text(json.dumps(review,ensure_ascii=False,indent=2)+'\n')
    print(f"Wrote release/editor-review.json: current {score}/10; failed rows {review['failed_rows']}")

if __name__ == '__main__':
    write_review(Path(sys.argv[1]))
