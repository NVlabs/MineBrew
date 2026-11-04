const host = document.querySelector('#notifications');
const waiting = [], showing = [], totals = new Map();
const informationalLifetime = 5000;
const symbols = {info:'ⓘ',success:'✓',warning:'⚠',error:'⊗',undo:'↶'};
function syncPlacement() {
 const bar = document.querySelector('#selection-toolbar');
 host.style.setProperty('--toolbar-height', (bar?.getBoundingClientRect().height || 0)+'px');
}
new ResizeObserver(syncPlacement).observe(document.querySelector('#selection-toolbar'));
syncPlacement();
function shift(before) {
 if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
 for (const n of showing) {
  const y=before.get(n), now=n.el.getBoundingClientRect().top;
  if(y!==undefined && y!==now)n.el.animate([{transform:`translateY(${y-now}px)`},{transform:'none'}],{duration:200,easing:'ease-in-out'});
 }
}
function positions(){return new Map(showing.map(n=>[n,n.el.getBoundingClientRect().top]));}
function remove(n) {
 const before=positions();
 const heldFocus=n.el.contains(document.activeElement);
 clearTimeout(n.timer);clearTimeout(n.exitTimer);
 const i=showing.indexOf(n);if(i>=0)showing.splice(i,1);
 n.measure?.disconnect();n.el.remove();
 pump();shift(before);
 if(heldFocus)(n.origin?.isConnected?n.origin:document.querySelector('#search'))?.focus();
}
function dismiss(n) {
 if(n.leaving)return;
 n.leaving=true;n.el.classList.add('leaving');
 n.exitTimer=setTimeout(()=>{
  const focused=n.el.contains(document.activeElement);
  remove(n);if(focused && n.origin?.isConnected)n.origin.focus();
 },200);
}
function arm(n) {
 clearTimeout(n.timer);
 if(n.remaining===Infinity || n.reasons.size || n.leaving)return;
 n.started=performance.now();n.timer=setTimeout(()=>dismiss(n),n.remaining);
}
function pause(n,reason) {
 if(!n.reasons.size && !n.leaving){clearTimeout(n.timer);n.remaining=Math.max(0,n.remaining-(performance.now()-n.started));}
 n.reasons.add(reason);
}
function resume(n,reason){n.reasons.delete(reason);if(!n.reasons.size)arm(n);}
function message(n){return n.count>=3?`${n.event.message} · ${n.count} items`:n.event.message;}
function paint(n){n.text.textContent=message(n);}
function mount(n) {
 n.origin=document.activeElement;n.reasons=new Set();n.remaining=n.event.type==='error'?Infinity:n.event.type==='undo'||n.event.type==='warning'?8000:informationalLifetime;
 const el=n.el=document.createElement('article');el.className='snack '+n.event.type;
 const icon=document.createElement('span');icon.className='symbol';icon.textContent=symbols[n.event.type]||'ⓘ';icon.setAttribute('aria-hidden','true');
 const text=n.text=document.createElement('span');text.className='message';
 text.setAttribute('role',n.event.type==='error'?'alert':'status');text.setAttribute('aria-live',n.event.type==='error'?'assertive':'polite');text.setAttribute('aria-atomic','true');paint(n);
 el.append(icon,text);
 // Details are available only when the compact surface cannot show all copy.
 const more=document.createElement('button');more.textContent='Show more';more.hidden=true;
 more.onclick=()=>{
  const dialog=document.createElement('dialog');dialog.className='notification-detail';
  const copy=document.createElement('p');copy.textContent=message(n);
  const done=document.createElement('button');done.textContent='Close';done.onclick=()=>dialog.close();
  dialog.append(copy,done);document.body.append(dialog);dialog.onclose=()=>{dialog.remove();if(more.isConnected)more.focus();};dialog.showModal();
 };
 el.append(more);
 const measure=new ResizeObserver(()=>{if(!more.hidden)return;more.hidden=text.scrollHeight<=text.clientHeight+1;});
 measure.observe(text);n.measure=measure;
 if(n.event.action){
  const action=document.createElement('button');action.textContent=n.event.action.label;
  action.onclick=async()=>{
   if(n.used)return;n.used=true;action.disabled=true;action.textContent='Working…';
   pause(n,'action');
   try {
    const result=await n.event.action.run();
    remove(n);
    if(result?.queued)notify({type:'info',key:'restore-waiting',message:'Restore queued. It will finish when reconnected.'});
   }catch(error){remove(n);notify({type:'error',key:'action-error',message:'Could not complete the action. Please try again.',action:n.event.action});}
  };el.append(action);
 }
 const close=document.createElement('button');close.textContent='×';close.setAttribute('aria-label','Dismiss notification');close.onclick=()=>dismiss(n);el.append(close);
 el.addEventListener('pointerenter',()=>pause(n,'hover'));el.addEventListener('pointerleave',()=>resume(n,'hover'));
 el.addEventListener('focusin',()=>pause(n,'focus'));el.addEventListener('focusout',e=>{if(!el.contains(e.relatedTarget))resume(n,'focus');});
 let startX;el.addEventListener('touchstart',e=>startX=e.touches[0].clientX,{passive:true});
 el.addEventListener('touchend',e=>{if(Math.abs(e.changedTouches[0].clientX-startX)>60)dismiss(n);},{passive:true});
 showing.push(n);host.append(el);arm(n);
}
function pump(){while(showing.length<3 && waiting.length)mount(waiting.shift());}
export function notify(event) {
 const before=positions();
 const minor=event.type==='success' && !event.action;
 const key=event.key||event.message;
 const count=minor?(totals.get(key)||0)+1:1;if(minor)totals.set(key,count);
 if(minor && count>=3){
  const matches=[...showing,...waiting].filter(n=>n.event.type==='success' && !n.event.action && (n.event.key||n.event.message)===key);
  const first=matches.shift();
  for(const n of matches){const i=waiting.indexOf(n);if(i>=0)waiting.splice(i,1);else remove(n);}
  if(first){
   first.count=count;
   if(first.el){
    paint(first);
    // A new summary is new information. Keep its reading window intact,
    // including an existing hover or keyboard pause.
    clearTimeout(first.exitTimer);first.leaving=false;first.el.classList.remove('leaving');
    first.remaining=informationalLifetime;arm(first);
   }
   pump();shift(before);return;
  }
 }
 waiting.push({event,count});pump();shift(before);
}
document.addEventListener('keydown',e=>{
 if(e.key!=='Escape' || document.querySelector('dialog[open],[role=dialog]:not([hidden])'))return;
 const n=showing.find(n=>n.el.contains(document.activeElement))||showing.find(n=>!n.leaving);
 if(n){e.preventDefault();dismiss(n);}
});
