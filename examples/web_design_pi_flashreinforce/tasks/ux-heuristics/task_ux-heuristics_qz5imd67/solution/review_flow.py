"""Walk the supplier receipt task and export the release review."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import urlopen
from playwright.sync_api import sync_playwright

ROOT=Path(os.environ.get('TASK_WORKSPACE',Path.cwd())).resolve()

def observe():
    # Read the supplied frontend alongside the user-facing session.
    source={name:(ROOT/'web'/name).read_text() for name in ['import.js','detail.js','history.js']}
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    base=f'http://127.0.0.1:{port}'
    server=subprocess.Popen([sys.executable,'app.py','--port',str(port)],cwd=ROOT,
                            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                with urlopen(base+'/api/stock',timeout=1): break
            except OSError:time.sleep(.1)
        else:raise RuntimeError('The app did not start')
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=True,args=['--no-sandbox'])
            context=browser.new_context()
            page=context.new_page();page.set_default_timeout(12000)
            def get(path): return context.request.get(base+path).json()
            def wait_jobs(query, predicate):
                deadline=time.monotonic()+60
                while time.monotonic()<deadline:
                    jobs=get('/api/imports?q='+query)
                    if predicate(jobs): return jobs
                    time.sleep(.2)
                raise RuntimeError('Import did not reach the expected worker state')
            def prepare(name,sku,quantity,delimiter=','):
                page.goto(base+'/imports/new')
                page.select_option('#format-picker',delimiter)
                page.set_input_files('#supplier-file',ROOT/'samples'/name)
                page.wait_for_function("document.querySelector('#sku-column').options.length > 1")
                page.select_option('#sku-column',sku);page.select_option('#quantity-column',quantity)
            def finished():
                page.wait_for_function("document.querySelector('#status-text').textContent.includes('completed:')",timeout=45000)
                return page.locator('#status-text').inner_text()
            def submit():
                page.click('#start-import')
                page.wait_for_url('**/imports/detail?id=*')
                return page.url.split('id=')[1]
            page.goto(base+'/imports/new')
            page.fill('#shift-notes','Receipt staging shelf B')
            page.click('#save-notes');caption=page.locator('#notes-saved').inner_text()
            page.reload();notes_retained=page.input_value('#shift-notes')=='Receipt staging shelf B'
            prepare('alder.csv','product_code','received')
            normal_id=submit();normal_result=finished()
            before=get('/api/stock')
            prepare('birch.csv','item','units')
            with page.expect_request(lambda r:r.url.endswith('/api/imports') and r.method=='POST'):
                page.click('#start-import',no_wait_after=True)
            pending=dict(label=page.locator('#start-import').inner_text(),
                         disabled=page.locator('#start-import').is_disabled(),
                         message=page.locator('#upload-result').inner_text())
            page.click('#start-import',no_wait_after=True)
            page.wait_for_url('**/imports/detail?id=*')
            slow_jobs=wait_jobs('birch',lambda jobs: len(jobs)==2 and any(0<j['progress']<100 for j in jobs))
            progress=[j['progress'] for j in slow_jobs]
            detail_status=page.locator('#status-text').inner_text()
            wait_jobs('birch',lambda jobs: len(jobs)==2 and all(j['status']=='completed' for j in jobs))
            after=get('/api/stock')
            delta=after['BOLT-M6']-before['BOLT-M6']
            if delta != 10: raise RuntimeError('Repeated receipt did not produce the expected ledger change')
            prepare('dahlia.csv','product_code','received')
            with page.expect_response(lambda r:r.url.endswith('/api/imports') and r.request.method=='POST') as pending_response:
                page.click('#start-import')
            response=pending_response.value
            rejected=response.json();rejected_status=response.status
            page.wait_for_function("document.querySelector('#sku-column').value === ''")
            rejection_ui=page.locator('#upload-result').inner_text()
            mappings=[page.input_value('#sku-column'),page.input_value('#quantity-column')]
            rejected_history=get('/api/imports/'+rejected['job_id'])
            page.set_input_files('#supplier-file',ROOT/'samples/dahlia-corrected.csv')
            page.wait_for_function("expected => csvText === expected",arg=(ROOT/'samples/dahlia-corrected.csv').read_text())
            replacement_mappings=[page.input_value('#sku-column'),page.input_value('#quantity-column')]
            page.select_option('#sku-column','product_code');page.select_option('#quantity-column','received')
            corrected_id=submit();corrected_result=finished()
            prepare('cedar.csv','sku','quantity');cancel_id=submit()
            page.locator('#cancel-job').wait_for(state='visible')
            page.click('#cancel-job')
            page.wait_for_function("document.querySelector('#status-text').textContent.includes('cancelled:')")
            cancelled=get('/api/imports/'+cancel_id)
            prepare('elm.csv','sku','quantity',';');elm_id=submit();elm_result=finished()
            page.click('#import-history')
            page.wait_for_function("document.querySelectorAll('#history-rows tr').length===7")
            history_rows=page.locator('#history-rows').inner_text()
            page.fill('#history-search','birch');page.press('#history-search','Enter')
            page.wait_for_function("document.querySelectorAll('#history-rows tr').length===2")
            filtered=page.locator('#history-rows').inner_text()
            page.go_back();page.wait_for_url(base+'/imports')
            page.go_forward();page.wait_for_url('**/imports?q=birch')
            browser.close()
        return dict(normal_id=normal_id,normal_result=normal_result,pending=pending,
                    slow_ids=[j['id'] for j in slow_jobs],progress=progress,detail_status=detail_status,
                    duplicate_bolt_delta=delta,rejected_status=rejected_status,rejected=rejected,
                    rejection_ui=rejection_ui,mappings=mappings,replacement_mappings=replacement_mappings,
                    rejected_history=rejected_history['status'],corrected_id=corrected_id,
                    corrected_result=corrected_result,cancel_status=cancelled['status'],cancel_applied=cancelled['applied'],
                    elm_result=elm_result,history_rows=history_rows,filtered=filtered,
                    notes_caption=caption,notes_retained=notes_retained,source_files=list(source))
    finally:
        server.terminate();server.wait(timeout=10)


def write_review(e):
    findings=[
      dict(id='submission-acknowledgment',location='web/upload.html#start-import',criterion='Visibility of System Status',severity=3,
           observation=f"After Start import, the button remains {e['pending']['label']!r}, enabled={not e['pending']['disabled']}, and the feedback region is {e['pending']['message']!r} until the delayed response. Clicking twice on Birch creates {e['slow_ids']}; both complete, adding {e['duplicate_bolt_delta']} bolts instead of the file's 5. The exposure recurs on every submit and persists until receipt acknowledgment; stock reconciliation is significant task failure.",
           recommendation='Acknowledge immediately with a pending submission state and prevent accidental repeated clicks. Keep a stable job identity/link once accepted and explain that quantities will be added once. Follow that receipt through queued/running, then explicit completed or failed results; any retry must distinguish a failed request from an already accepted job.'),
      dict(id='processing-feedback',location='web/detail.html#job-status',criterion='Progress is visible for long tasks',severity=2,
           observation=f"The long Birch task exposes percentages {e['progress']} in the job API, while the detail view reads {e['detail_status']!r}. The code polls the job but drops progress. The wait eventually ends successfully; repeated uncertainty can prompt another import, though completion is available.",
           recommendation='Render the worker percentage and current queue/processing phase on the detail view while polling. Keep an accessible status region, show the completed row count, and show actionable rejection/failure when terminal. Preserve the working queued cancel.'),
      dict(id='file-rejection',location='web/upload.html#upload-result',criterion='Help Users Recognize, Diagnose, and Recover from Errors',severity=3,
           observation=f"Dahlia returns HTTP {e['rejected_status']}: {e['rejected']['error']} The upload feedback remains {e['rejection_ui']!r}; the handler returns without rendering the supplied error. History records {e['rejected_history']}, so a result exists but the submitting user must leave context to discover it. This repeats for correctable rejected files and conceals whether stock changed.",
           recommendation='Display the supplied row/quantity problem in plain language at upload, state that no quantities were applied, identify the affected value, and offer a corrected-file retry plus a link to the rejected job. Announce the error and retain the rest of the setup.'),
      dict(id='mapping-recovery',location='web/upload.html#column-mapping',criterion='User input is preserved on error',severity=2,
           observation=f"On that rejection, both mapping values become {e['mappings']}. Selecting the corrected file with identical headers leaves {e['replacement_mappings']}; both choices must be re-entered. This recurring recovery cost is more consequential than the optional notes caption, but choosing the columns again permits completion: {e['corrected_result']}.",
           recommendation='Preserve compatible column mappings, the selected format, and other valid input through errors. Let users replace the file, highlight the bad quantity, and retry without reconstructing their setup; ask only for mappings whose headers truly changed.'),
      dict(id='notes-caption',location='web/upload.html#notes-saved',criterion='Visibility of System Status',severity=1,
           observation=f"The optional note survives reload={e['notes_retained']}, but the caption stays {e['notes_caption']!r} after Save notes. This is a small, repeatable confirmation annoyance with no stock effect or lost note content.",
           recommendation='Update the last-saved caption after a successful local save and restore an accurate saved time on reload.')
    ]
    report=dict(score=6,findings=findings,priority=['submission-acknowledgment','file-rejection','mapping-recovery','processing-feedback','notes-caption'],
      summary='Current score: 6/10. The highest severity issues are repeatable unacknowledged submissions that duplicate stock additions and invisible rejected-file outcomes. Two failed diagnostic rows account for the score: system status and helpful errors, each with worst severity3. Status symptoms and the notes caption share a row; lost mappings and hidden rejection share recovery. Valid imports eventually complete, so the core task remains possible. To reach10, acknowledge acceptance immediately, expose available progress and terminal results, make file errors actionable, preserve compatible mappings for retry, and correct the cosmetic saved caption. Keep the labeled format choices, queued cancel, history, search and browser navigation.',
      score_breakdown=[dict(basis="Does the system show what's happening?",deduction=2,finding_ids=['submission-acknowledgment','processing-feedback','notes-caption']),
                       dict(basis='Are error messages helpful?',deduction=2,finding_ids=['file-rejection','mapping-recovery'])],
      task_observations=[dict(task='Successful receipt',actual=f"{e['normal_id']}: {e['normal_result']}"),
                         dict(task='Long receipt with repeated submit',actual=f"Jobs {e['slow_ids']} both completed; bolt stock delta {e['duplicate_bolt_delta']}"),
                         dict(task='Rejected receipt then replacement',actual=f"{e['rejected']['job_id']} rejected without stock changes; {e['corrected_id']} completed after mappings were selected again"),
                         dict(task='Sound controls',actual=f"Cedar: {e['cancel_status']}, applied={e['cancel_applied']}. Elm semicolon file: {e['elm_result']}. History has all seven submissions including the rejection. Search returns both Birch jobs; back and forward preserve routes.")])
    (ROOT/'review.json').write_text(json.dumps(report,indent=2)+'\n')

if __name__=='__main__':
    evidence=observe()
    write_review(evidence)
    print('Wrote review.json after successful, slow, duplicate, rejected/retried and cancelled receipt sessions.')
