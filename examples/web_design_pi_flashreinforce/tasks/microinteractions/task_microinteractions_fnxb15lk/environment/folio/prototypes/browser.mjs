import {Demo, configFor} from './model.mjs';
const $ = id => document.getElementById(id);
const catalog = await (await fetch('/prototypes/catalog.json')).json();
const invoices = await (await fetch('/fixtures/invoices.json')).json();
for (const [id,c] of Object.entries(catalog)) $('candidate').add(new Option(c.title,id));
let demo, config, lastSound = false, lastStatus = '', epoch;
async function reset() {
  const id = $('candidate').value;
  const plan = $('plan').checked ? await (await fetch('/planning/release.json')).json() : null;
  config = configFor(catalog,id,plan);
  demo = new Demo(id,config,invoices,{use:Number($('use').value), audio:$('audio').checked,
    reducedMotion:$('reduced').checked || matchMedia('(prefers-reduced-motion: reduce)').matches});
  $('title').textContent = config.title;
  $('source').textContent = $('plan').checked ? 'Planning proposal preview' : 'Current spike';
  $('action').textContent = config.action;
  $('invoices').replaceChildren(...invoices.map(i => {const p=document.createElement('p');p.textContent=`${i.id} · ${i.client} · ${new Intl.NumberFormat('en-GB',{style:'currency',currency:i.currency}).format(i.amount_minor/100)}`;return p;}));
  lastSound=false;lastStatus='';epoch=performance.now();
}
$('action').onclick = () => {if(demo.trigger(performance.now()-epoch)) setTimeout(() => demo.acknowledge(performance.now()-epoch),600);};
$('next').onclick = () => demo.next(performance.now()-epoch);
$('reset').onclick=reset;
for (const id of ['candidate','plan','reduced','audio','use']) $(id).onchange=reset;
function sound() {
  const Audio = window.AudioContext || window.webkitAudioContext;
  if (!Audio) return;
  const context = new Audio();const osc=context.createOscillator();const gain=context.createGain();
  osc.connect(gain);gain.connect(context.destination);gain.gain.value=0.025;
  osc.frequency.setValueAtTime(660,context.currentTime);osc.frequency.setValueAtTime(880,context.currentTime+0.08);
  osc.start();osc.stop(context.currentTime+0.16);osc.onended=()=>context.close();
}
function draw() {
  if (demo) {
    const f=demo.frame(performance.now()-epoch);
    $('action').disabled=f.phase!=='idle';
    // The spike retains the enabled appearance after acknowledgement, even when its handler rejects Next.
    $('next').disabled=demo.ack===null;
    const status = f.phase==='next-client' ? 'Next client. Previous receipt is in Activity.' : f.text;
    if(status!==lastStatus){$('status').textContent=status;lastStatus=status;}
    const activity=JSON.stringify(f.receipt);
    if($('activity').dataset.value!==activity){$('activity').dataset.value=activity;$('activity').textContent=f.receipt?`${f.receipt.id}: ${f.receipt.invoice_ids.join(', ')} — ${f.receipt.clients.join(', ')} — sent`:'';}
    const d=$('drawing');d.replaceChildren();d.style.opacity='1';d.style.transform='none';d.style.border='0';
    if(demo.ack!==null && (!demo.left || f.moving)) {
      d.className=f.decoration;
      if(f.decoration==='party') d.textContent='🎉 ✦ 🎊 ✦ 🎉';
      else if(f.decoration==='mascot') d.textContent='🐙 Ta-da!';
      else if(f.visual==='checkmark') {
        d.innerHTML='<svg width="80" height="44" viewBox="0 0 80 44"><path d="M10 22 L28 37 L67 7" fill="none" stroke="currentColor" stroke-width="3" pathLength="1"/></svg>';
        d.querySelector('path').style.strokeDasharray='1';d.querySelector('path').style.strokeDashoffset=String(1-f.progress);
      } else if(f.visual==='receipt-fold') {
        const lines = f.connection?.from ?? [];
        d.textContent=f.progress<0.65?lines.join('   '):`✓ ${f.receipt?.count ?? ''} invoices → Receipt`;
        d.style.transform=`translateX(${(1-f.progress)*-30}px) scaleY(${0.55+f.progress*0.45})`;
      } else {
        d.textContent=f.receipt?`✓ ${f.receipt.count} invoices → Receipt`:'✓';
        if(['fade','crossfade'].includes(f.visual)) d.style.opacity=String(f.progress);
        if(f.visual==='slide') d.style.transform=`translateX(${(1-f.progress)*-60}px)`;
        if(f.visual==='expand') d.style.transform=`scaleY(${f.progress})`;
        if(f.visual==='bounce') d.style.transform=`translateY(${-Math.sin(f.progress*Math.PI)*14}px)`;
      }
      if(f.decoration==='rule') d.style.borderBottom='1px solid #b0bcc8';
    }
    if(f.sound&&!lastSound){sound();lastSound=true;}
  }
  requestAnimationFrame(draw);
}
await reset();draw();
