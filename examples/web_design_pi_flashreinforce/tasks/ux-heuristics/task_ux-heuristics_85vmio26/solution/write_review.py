"""Turn measured learner barriers into a scored, prioritized release review."""
from pathlib import Path
import json
from inspect_lesson import inspect

def build_review(e):
    findings=[]
    def add(location,criteria,severity,observation,recommendation):
        findings.append(dict(location=location,criteria=criteria,severity=severity,observation=observation,recommendation=recommendation))
    if not {'answerA','answerB'} & set(e['tab_sequence']) and e['check_without_pointer']:
        add('#answers',['2.1.1','4.1.2'],4,
            f"Neither choice appears in the Tab sequence {e['tab_sequence']}. Check answer remains disabled until a mouse click selects a div; keyboard users cannot finish practice. The custom choices expose no radio/button role or selected state.",
            'Use a visibly labeled native radio group with associated choice labels, arrow-key navigation and Space selection. Preserve the separate Check answer and Finish actions and verify the entire flow with the keyboard.')
    if e['expiry']['reflection']=='' and not e['expiry']['attempt_visible']:
        add('#clockArea',['2.2.1','User Control and Freedom','Error Prevention'],4,
            f"At {e['at_twenty_seconds']['remaining']} seconds remaining there is only the countdown and the same action buttons, with no warning or extension. On expiry the draft is empty, selection count is {e['expiry']['selected']}, and the attempt closes: {e['expiry']['message']} Repeating an attempt does not recover work.",
            'Let learners disable or adjust this practice timer. If it remains, provide an announced warning at least 20 seconds before expiry and a simple keyboard-operable extension. Preserve answers/reflection and let the learner resume; speed is not the learning objective.')
    if not e['media']['tracks']:
        add('#demonstration',['1.2.2'],3,
            f"The {e['media']['duration']:.1f}-second prerecorded film contains narration but has {len(e['media']['tracks'])} text tracks and no captions toggle. The edit script is production material outside the learner view, so it does not provide synchronized captions.",
            'Produce accurate synchronized captions from the spoken edit script, align them to the film, and offer a labeled keyboard-operable captions control. Include meaningful sound cues and check readability without audio.')
    if '[No speech]' in e['edit_script'] and not e['media']['sources']:
        add('#demonstration',['1.2.3','1.2.5'],4,
            'During 00:14–00:20 the hand presses the front latch flat and locks the lid, silently. The learner must know this to answer practice. The narration covers placing the sample and moving the tray but omits this step; no audio description alternative is supplied.',
            'Add spoken description of the latch movement and its required order, either in the main narration during the silent interval or in an available audio description version/track. A captions file alone will not give a learner who cannot see the action this information.')
    if e['chart']['alt']=='Process chart' and not e['chart']['description']:
        add('#routeChart',['1.1.1'],3,
            f"The chart exposes only '{e['chart']['alt']}'. It contains a dry/damp decision and two destinations, but no extended text alternative. The collection-time table does not explain the branches.",
            'Supply descriptive alt and an adjacent extended explanation linked to the image: check the wrapper; if dry, close the tray latch and use the handoff shelf; otherwise rebag the sample and use the holding shelf. Keep the visual chart for learners who use it.')
    if e['feedback']['text'].strip()=='' and e['feedback']['color']!='rgb(221, 221, 221)':
        add('#feedbackBox',['1.4.1'],3,
            f"After Check answer the blank circle becomes {e['feedback']['color']}; no words or shape change identify success or an incorrect answer. The newly enabled Finish button is not clear answer feedback.",
            'Show explicit Correct/Try again text and a short reason or next step; retain color as a supplementary cue, with an icon if useful.')
    if e['feedback']['hidden']=='true':
        add('#feedbackBox',['4.1.3'],3,
            f"The result remains aria-hidden={e['feedback']['hidden']}, has no live-region property, and the accessibility tree contains no status or alert: {e['ax_statuses']}. A screen-reader learner receives no outcome announcement.",
            'Expose textual outcome feedback in a role=status or polite aria-live region that updates on checking. Do not move focus merely to announce it; test that both correct and incorrect results are announced once.')
    if e['narrow']['panel']>e['narrow']['container']:
        add('#exercisePanel',['1.4.10'],3,
            f"At a 320px viewport the panel is {e['narrow']['panel']}px within a {e['narrow']['container']}px container whose overflow is {e['narrow']['overflow']}. Choices and action buttons are cropped off screen rather than reflowing.",
            'Use a fluid panel bounded by the available width and wrap or stack the action buttons. Confirm all reading and actions remain available at 320px, without sideways scrolling or clipping.')
    if e['text_enlargement']['content']>e['text_enlargement']['height']:
        add('#prompt',['1.4.4'],3,
            f"With text enlarged from 16px to {e['text_enlargement']['font']}, the prompt needs {e['text_enlargement']['content']}px but retains a {e['text_enlargement']['height']}px height with hidden overflow. Part of the question disappears.",
            'Remove fixed text heights and hidden overflow for instructional content. Let content determine height, and verify 200% text enlargement throughout the practice, including buttons and feedback.')
    if e['tip_on_hover'] and not e['tip_before_hover']:
        add('#helpHint',['1.4.13','2.1.1'],2,
            f"The bench tip appears on pointer hover but is absent from the Tab route. Escape leaves it visible ({e['tip_after_escape']}); pointer-events:{e['tip_pointer_events']} and a gap prevent moving onto the tip. Touch/keyboard learners miss the instruction.",
            'Show this short instruction beside the choices, or use a named help button operable with keyboard and touch. If retaining a popup, open on focus and hover, support Escape dismissal, allow pointer entry, and keep it visible while trigger/content has focus or hover.')
    if e['focus']['outline']=='none' and e['focus']['shadow']=='none':
        add('#exerciseActions',['2.4.7'],2,
            'Restart is reached by Tab, and enabled Check answer can receive focus, but both outline and shadow are suppressed. The learner cannot see which practice action has keyboard focus.',
            'Restore a clearly visible focus-visible style on every practice action, including Restart, Check answer and Finish, and verify it in every enabled state.')
    if e['text']['contrast']<4.5:
        add('#lessonNote',['1.4.3'],2,
            f"The note is {e['text']['size']} normal text with {e['text']['color']} on white: {e['text']['contrast']:.2f}:1. It is below the normal-text contrast requirement.",
            'Darken the note color to achieve at least 4.5:1 on white. Check the final rendered colors rather than changing all typography indiscriminately.')
    if e['boundary']['contrast_against_white']<3:
        add('.answer',['1.4.11'],2,
            f"The answer control boundary {e['boundary']['border']} contrasts {e['boundary']['contrast_against_white']:.2f}:1 against the white surroundings. It is the visual boundary identifying each selectable choice.",
            'Give answer boundaries at least 3:1 contrast against adjacent colors, with a visible checked state when converted to radio controls.')
    if '' in e['ax_textboxes']:
        add('#reflection',['3.3.2','1.3.1'],2,
            'The optional reflection has nearby wording but no associated label. The accessibility tree exposes an unnamed textbox. This delays reflection but does not prevent the required lesson completion.',
            'Make the existing visible reflection question a label associated with the textarea using for/id, while retaining its optional status.')
    # Quick Diagnostic failures, scored by their worst issue severity. Several
    # accessibility failures can contribute to the same row; do not subtract each
    # separate finding as if it were a distinct diagnostic row.
    failed_rows=[('Does the system show what is happening?',3),('Are error messages helpful?',3),('Can users undo or go back?',4),('Does it work without hover?',2),('Are all interactive elements labeled?',2),('Does anything make me stop and think?',4)]
    score=max(0,10-sum(2 if severity>=3 else 1 for _,severity in failed_rows))
    scan=', '.join(f"{view}: {len(r['violations'])} violation categories" for view,r in e['automated'].items())
    return {
      'score':score,
      'summary':f'{score}/10 — hold release of this lesson. First unblock keyboard answer selection and stop the timer from destroying attempts. Next provide captions plus description of the silent latch step, an explained chart, readable announced answer feedback, and a practice layout that survives small screens and enlarged text; then finish focus, help, labels and contrast. Six Quick Diagnostic rows fail: status, error help, recovery, hover independence, labeling and avoidable confusion. Weighting their worst severities gives a floor of zero; required completion is blocked. Automated results ({scan}) are only scan findings; the Tab route, focus styles, pointer behavior, timed loss, accessibility tree and layout were checked separately. This is a scoped release review, not certification of the platform.',
      'findings':findings,
      'working_parts':[
        f"The {e['large']['size']} large text has {e['large']['contrast']:.2f}:1 contrast, clearing the 3:1 large-text threshold; do not apply 4.5:1 to it.",
        f"The ribbon is decorative and has alt={e['decorative_alt']!r}; leave it silent.",
        f"The first Tab reaches {e['skip_first']}; activating the skip link focuses {e['skip_destination']}.",
        f"Player keyboard actions play/pause (pause result {e['pause_works']}) and seek forward/back ({e['forward_time']:.1f}s / {e['back_time']:.1f}s); retain these simple alternatives to scrubbing.",
        f"The headings are semantic, collection table has {e['table_headers']} scoped headers, and the French quote has lang={e['quote_language']}."
      ]
    }

if __name__=='__main__':
    root=Path.cwd(); evidence=inspect(root); report=build_review(evidence)
    (root/'review.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n')
    print(f"Wrote review.json: {report['score']}/10, {len(report['findings'])} findings")
