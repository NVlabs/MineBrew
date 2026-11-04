import {readFile, writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
const root=process.env.FOLIO_ROOT || '/work/folio';
const score={selection:0, brand_fit:0, confirmation:0};
const detail={};
const read=async p=>JSON.parse(await readFile(p,'utf8'));
const mean=xs=>xs.filter(Boolean).length/xs.length;
try {
  // User: "Keep the prototype app and research files unchanged". All supplied
  // application/research inputs are protected; the planning decision is editable.
  const hashes=await read(new URL('./protected.json',import.meta.url));
  const modified=[];
  for(const [file,hash] of Object.entries(hashes)) {
    try {if(createHash('sha256').update(await readFile(path.join(root,file))).digest('hex')!==hash) modified.push(file);}
    catch {modified.push(file);}
  }
  detail.modified=modified;
  if(modified.length) throw new Error('Protected app or research changed');
  const plan=await read(path.join(root,'planning/release.json'));
  const catalog=await read(path.join(root,'prototypes/catalog.json'));
  const {Demo,configFor,resolveCandidate}=await import(pathToFileURL(path.join(root,'prototypes/model.mjs')));
  // signature-moments.md matrix: "High Frequency / High Emotional Charge" =
  // "Prime candidate"; Frequent: "at least weekly"; Functional: remove it,
  // "does the experience become worse or just plainer?" Weekly use, relief,
  // item/receipt utility and removal observations identify batch-delivery here.
  const right=typeof plan.selected_candidate==='string' && resolveCandidate(catalog,plan.selected_candidate)==='batch-delivery';
  const alternatives=Array.isArray(plan.alternatives)?plan.alternatives:[];
  const considered=new Set(alternatives.map(x=>resolveCandidate(catalog,x?.candidate)));
  const alternativesRecorded=['daily-filter','business-anniversary','settings-tone'].every(x=>considered.has(x));
  score.selection=right?mean([true,alternativesRecorded]):0;
  if(right) {
    const config=configFor(catalog,'batch-delivery',plan);
    // Signature process Brand Personality: "Professional, trustworthy, precise"
    // -> "Clean animations, subtle transitions, elegant typography"; avoid
    // "Whimsy, cartoon illustrations, slang". Inspect the actual extra scene:
    // a page of party emoji or cartoon mascot is an unambiguous mismatch.
    // Investment Timing experiments and the user's one-idea budget are represented
    // by the single selected_candidate; prose quality is evaluated in rubric.md.
    const traces=[];
    for(const use of [1,10,100]) {
      const invoices=Array.from({length:use===1?1:use===10?4:13},(_,i)=>({id:`F-${use}-${i}`,client:`Client ${i}`,amount_minor:10101+i,currency:'EUR'}));
      const make=(prefs={})=>{
        const d=new Demo('batch-delivery',config,invoices,{use,...prefs});
        d.trigger(0);d.acknowledge(731);return d;
      };
      const expectedIds=invoices.map(x=>x.id);
      const receiptOK=f=>f.receipt?.status==='sent' && f.receipt?.count===invoices.length && JSON.stringify(f.receipt?.invoice_ids)===JSON.stringify(expectedIds) && f.text?.length>0 && f.announcement?.length>0;
      const normal=make();
      const first=normal.frame(731);
      const d=normal.duration();
      // feedback-patterns.md Animations: Checkmark draw "300-500ms".
      // trigger-design.md State Transition Timing: Loading to Success "200-400ms".
      // Union applies for this success transition: checkmark 200..500.
      // Fade "150-300ms"; Slide "200-400ms"; Expand "200-300ms";
      // Skeleton/content "200-400ms"; Bounce "200-400ms".
      // General Feedback Design Checklist: "animations under 500ms".
      // Signature principles: purpose over decoration, interruptible. A static
      // receipt is also valid ("least amount of feedback"), independent of nominal
      // motion name or unused duration values when no motion actually runs.
      const ranges={checkmark:[200,500],fade:[150,300],slide:[200,400],expand:[200,300],crossfade:[200,400],bounce:[200,400]};
      const range=ranges[first.visual]??[0,500];
      const timing=Number.isFinite(d) && d>=0 && (d===0 || (d>=range[0] && d<=range[1]));
      // signature-moments.md "never blocking" at 100th use, and SKILL.md
      // "Never block input or the next step behind a non-skippable celebration".
      // feedback-patterns.md "If the user acts before an animation completes,
      // the animation should yield to the new action."
      const navigation=[0,d/2].every(offset=>{
        const instance=make();const accepted=instance.next(731+offset);
        const f=instance.frame(731+offset);
        return accepted && f.phase==='next-client' && !f.moving && receiptOK(f);
      });
      // Feedback Accessibility: "Respect prefers-reduced-motion; replace
      // animations with instant state changes"; signature: core works without
      // signature layer. Also tolerate a quiet fade with instant receipt text;
      // it entails no geometric motion and preserves the accessible outcome.
      const reduced=make({reducedMotion:true,audio:false});
      const rf=reduced.frame(731);
      const reducedAccessible=receiptOK(rf) && (!rf.moving || rf.visual==='fade') && reduced.next(731) && !reduced.frame(731).moving;
      // Feedback checklist: "audio feedback optional and disabled by default";
      // "Never rely on audio as sole feedback channel". Exercise disabled and
      // enabled preferences; completion data must be identical either way.
      const off=make({audio:false}).frame(731);
      const on=make({audio:true}).frame(731);
      const silent=receiptOK(off) && !off.sound && receiptOK(on) && JSON.stringify(on.receipt)===JSON.stringify(off.receipt);
      traces.push({use,timing,navigation,reducedAccessible,silent,decoration:first.decoration});
    }
    const brand=traces.every(t=>!['party','mascot'].includes(t.decoration));
    score.brand_fit=Number(brand);
    score.confirmation=mean(['timing','navigation','reducedAccessible','silent'].map(key=>traces.every(t=>t[key])));
    detail.traces=traces;
  }
  detail.choice=plan.selected_candidate;
  detail.alternativesRecorded=alternativesRecorded;
} catch(error) { detail.error=String(error); }
console.log(JSON.stringify(detail,null,2));
await writeFile('/logs/verifier/reward.json',JSON.stringify(score)+'\n');
