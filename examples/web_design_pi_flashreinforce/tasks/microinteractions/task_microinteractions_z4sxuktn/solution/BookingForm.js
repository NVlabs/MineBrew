import {createBooking} from '../lib/bookings.js';
import {readDraft,saveDraft,clearDraft} from '../lib/draft.js';

export function BookingForm(root, workshop) {
 const keys=['name','email','seats'];
 const saved=readDraft(workshop.id) || {};
 let phase='idle', intent=saved.intent || crypto.randomUUID();
 root.innerHTML=`<h2>Book your place</h2>
 <form novalidate>
  <div class="field">
   <label for="booking-name">Name</label>
   <input id="booking-name" name="name" autocomplete="name" required aria-describedby="booking-name-error">
   <p id="booking-name-error" class="error" role="alert"></p>
  </div>
  <div class="field">
   <label for="booking-email">Email</label>
   <input id="booking-email" name="email" type="email" autocomplete="email" required aria-describedby="booking-email-error">
   <p id="booking-email-error" class="error" role="alert"></p>
  </div>
  <div class="field">
   <label for="booking-seats">Seats</label>
   <input id="booking-seats" name="seats" type="number" min="1" max="${workshop.remaining}" step="1" required aria-describedby="booking-seat-hint booking-seats-error">
   <small id="booking-seat-hint">${workshop.remaining} seats available for this workshop.</small>
   <p id="booking-seats-error" class="error" role="alert"></p>
  </div>
  <button type="submit">Book places</button>
  <p class="message" role="status" aria-live="polite"></p>
  <div class="error" role="alert" aria-live="assertive" id="booking-failure"></div>
 </form>`;
 const form=root.querySelector('form'), button=form.querySelector('button');
 const status=form.querySelector('[role=status]'), failure=form.querySelector('#booking-failure');
 for(const k of keys) form.elements[k].value=saved[k] ?? (k==='seats'?'1':'');

 function readInput() {return Object.fromEntries(keys.map(k=>[k,form.elements[k].value]));}
 function store() {if(phase!=='success')saveDraft(workshop.id,{...readInput(),intent});}
 function showProblem(k,message) {
  form.querySelector('#booking-'+k+'-error').textContent=message;
  form.elements[k].setAttribute('aria-invalid',String(Boolean(message)));
 }
 function problem(k,required) {
  const v=readInput();
  if(!v[k] && !required)return '';
  if(k==='name')return v.name.trim() ? '' : 'Enter the name for your booking.';
  if(k==='email')return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v.email) ? '' : 'Enter a complete email address, such as name@example.org.';
  const n=Number(v.seats);
  return v.seats && Number.isInteger(n) && n>=1 && n<=workshop.remaining ? '' :
   workshop.remaining ? `Choose a whole number from 1 to ${workshop.remaining} seats.` : 'This workshop is full. Please choose another workshop.';
 }
 function validate() {
  let first;
  for(const k of keys){const message=problem(k,true);showProblem(k,message);if(message && !first)first=form.elements[k];}
  if(first){first.focus();first.scrollIntoView({block:'nearest'});return false;}
  return true;
 }
 function transition(next,text='') {
  phase=next;
  form.setAttribute('aria-busy',String(next==='pending'));
  button.disabled=next==='pending'||next==='success'||workshop.remaining===0;
  button.textContent=next==='pending'?'Booking…':next==='success'?'Booked':next==='error'?'Retry booking':'Book places';
  status.textContent=next==='error'?'':text;
  failure.textContent=next==='error'?text:'';
  for(const k of keys)form.elements[k].readOnly=next==='pending'||next==='success';
 }
 form.addEventListener('input',e=>{
  if(!keys.includes(e.target.name))return;
  showProblem(e.target.name,'');store();
 });
 form.addEventListener('focusout',e=>{
  if(keys.includes(e.target.name) && e.target.value)showProblem(e.target.name,problem(e.target.name,false));
 });
 window.addEventListener('pagehide',store);
 window.addEventListener('beforeunload',e=>{
  store();if(phase==='pending'){e.preventDefault();e.returnValue='';}
 });
 if(!workshop.remaining)transition('idle','This workshop is full. Please choose another workshop.');

 async function submit(event) {
  event.preventDefault();
  if(phase==='pending'||phase==='success'||workshop.remaining===0)return;
  if(!validate())return;
  const payload={workshopId:workshop.id,...readInput(),seats:Number(readInput().seats)};
  store();transition('pending','Sending your booking to the venue…');
  const controller=new AbortController();let timer;
  const timeout=new Promise((_,reject)=>{
   timer=setTimeout(()=>{const error=new Error('Booking response timed out');error.timeout=true;reject(error);controller.abort();},15000);
  });
  try {
   const booking=await Promise.race([createBooking(payload,{signal:controller.signal,key:intent}),timeout]);
   transition('success',`Your places are booked. Reference ${booking.id}.`);
   clearDraft(workshop.id);
  } catch(error) {
   const conflicts=keys.filter(k=>error.fields?.[k]);
   if(conflicts.length){
    transition('error','Check the highlighted details and try again.');
    for(const k of conflicts)showProblem(k,error.fields[k]);
    form.elements[conflicts[0]].focus();
   }else if(error.timeout){
    transition('error','The venue is taking too long to reply. Your details are saved. Retry to confirm this booking.');
   }else if(error.status){
    transition('error','The venue could not accept your booking. Your details are saved. Please try again.');
   }else{
    transition('error','The connection was lost. Your details are saved. Check your connection and try again.');
   }
   store();
  } finally {clearTimeout(timer);}
 }
 form.addEventListener('submit',submit);
}
