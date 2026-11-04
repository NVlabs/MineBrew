import {createBooking} from '../lib/bookings.js';
import {readDraft, saveDraft, clearDraft} from '../lib/draft.js';
export function BookingForm(root, workshop) {
 let values=readDraft(workshop.id) || {name:'',email:'',seats:'1'};
 root.innerHTML=`<h2>Book your place</h2><form novalidate>
 <div class="field"><label for="name">Name</label><input id="name" name="name" autocomplete="name"><p class="error" id="name-error"></p></div>
 <div class="field"><label for="email">Email</label><input id="email" name="email" type="email" autocomplete="email"><p class="error" id="email-error"></p></div>
 <div class="field"><label for="seats">Seats</label><input id="seats" name="seats" type="number" step="1"><p class="error" id="seats-error"></p></div>
 <button type="button">Submit</button><div class="message"></div></form>`;
 const form=root.querySelector('form'), button=root.querySelector('button'), message=root.querySelector('.message');
 function draw() { for(const k of ['name','email','seats']) form.elements[k].value=values[k]; }
 draw();
 form.addEventListener('input',e=>{
  values[e.target.name]=e.target.value;
  root.querySelector('#email-error').textContent=/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(values.email)?'':'Enter a valid email address.';
 });
 async function send() {
  const payload={workshopId:workshop.id,...values,seats:Number(values.seats)};
  values={name:'',email:'',seats:'1'}; draw(); clearDraft(workshop.id);
  button.disabled=true;
  try {const booking=await createBooking(payload); message.textContent=`Booked! Your reference is ${booking.id}.`;}
  catch(error) {message.textContent=error.message || 'Unable to book.';}
  finally {button.disabled=false;}
 }
 button.addEventListener('click',send);
 form.addEventListener('submit',e=>{e.preventDefault();send();});
 form.addEventListener('keydown',e=>{if(e.key==='Enter') {e.preventDefault();send();}});
}
