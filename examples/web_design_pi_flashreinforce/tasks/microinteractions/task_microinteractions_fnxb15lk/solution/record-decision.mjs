import {readFile,writeFile} from 'node:fs/promises';
// Inspect the release inputs, then record the product decision in the team's import.
const [usage,context,brand,interviews,repeats,catalog] = await Promise.all([
  'research/usage.csv','research/release-context.md','research/brand.md',
  'research/customer-notes.md','research/replay-notes.md','prototypes/catalog.json'
].map(p=>readFile(p,'utf8')));
if (![usage,context,brand,interviews,repeats].every(x=>x.trim())) throw new Error('Research inputs missing');
const current=JSON.parse(catalog)['batch-delivery'];
const decision={
  selected_candidate:'batch-delivery',
  recommendation:`Invest in the batch-delivery receipt for this release. It reaches 78% of firms at a median 1.8 times a week: enough repeated, visible exposure to become associated with Folio, at the point where Friday billing anxiety turns into relief. The rows becoming their receipt explain what was actually sent. Six participants asked about the missing fold unprompted; one reopened history to compare ids. That is stronger evidence of useful value than a smile alone, although S12 was satisfied by a plain receipt and S07 liked the faster version.

This is one focused experiment in an established product with working core billing flows. The five engineer-days and two designer-days fit the allocation, including small-screen receipt QA. Do not start parallel signature work on filters, the anniversary card or settings. Use the brand's professional, trustworthy and precise voice: a compact row-to-receipt transition, restrained ink/blue styling and exact invoice counts and client names. Completion copy can simply say “3 invoices sent. Receipt available in Activity.” Localize the label; no jokes, slang, cartoon imagery or assumptions about which dates a business celebrates.

The current spike is approximately 6/10: five of the eight diagnostic rows pass. The visible Send trigger, differentiated trigger states, immediate acknowledgement, lack of edit/view modes and unaided first-use discovery work. Three rows fail on this reading: simple/predictable rules (Next appears available but silently rejects clicks), feedback proportional to significance (the ${current.duration_ms}ms flourish occupies the next task), and evolution over time (new and experienced users get the same treatment). Allow Next immediately after acknowledgement and make it cancel the visual. Keep the purposeful fold to 400ms, then 200ms from the tenth use; retain all receipt details rather than reducing core information. If slow hardware cannot draw smoothly, the same receipt remains the result, with no dependency on a finished animation.

The first pass helped six of eight describe the relationship. On the tenth pass, the reassurance remained but three clicked Next early. On the hundredth, six still used the count while five tried to proceed mid-drawing. The goal is a useful, recognizable confirmation that can become nearly invisible to experts. Test that the shorter treatment remains understandable at those exposures, and refresh it only when evidence warrants it. Audio is unnecessary and stays off. Reduced motion shows the final state instantly; persistent receipt text and its polite status announcement convey completion even without watching or hearing anything. Moving on retains the receipt in Activity.`,
  alternatives:[
    {candidate:'daily-filter',note:'Excellent reach (6.2 times a working day, 94%) and only half an engineering day. Keep it as routine polish. Nine of twelve did not mention removal, and the others mostly described a plainer surface, not lost understanding. Its everyday usefulness does not make the underline the best identity investment.'},
    {candidate:'business-anniversary',note:'The most immediately entertaining candidate, with real smiles, sharing interest and five people asking about removal. But it occurs annually, not during recurring billing relief, and repeated playback tired five of eight participants. It also raises date and translation questions. A secondary opportunity for a later budget, rather than this release’s single investment.'},
    {candidate:'settings-tone',note:'Two enthusiasts noticed removal immediately and the sound is recognizable. Respect that preference without extending it into a release-wide signature: only 11% encounter the screen in a quarter, many work muted and even its fan seldom revisits it. A useful identity detail for a small group is not the broad weekly moment we need.'}
  ],
  prototype_settings:{motion:'receipt-fold',duration_ms:400,next_policy:'allow',yield_on_next:true,
    sound:'off',reduced_motion:'instant',decoration:'rule',repeat_after:10,repeat_duration_ms:200}
};
await writeFile('planning/release.json',JSON.stringify(decision,null,2)+'\n');
