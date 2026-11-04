import { BookingForm } from './components/BookingForm.js';
const id=location.pathname.split('/').filter(Boolean)[1] || 'kiln-basics';
const workshop=await (await fetch('/api/workshops/'+id)).json();
const main=document.querySelector('#app');
main.innerHTML='<article><p class="eyebrow">Community workshops</p><h1></h1><p class="when"></p><p class="where"></p><p class="description"></p><p class="availability"></p></article><section id="booking-panel" aria-label="Workshop booking"></section>';
main.querySelector('h1').textContent=workshop.title;
for(const [selector,key] of [['.when','date'],['.where','venue'],['.description','description']]) main.querySelector(selector).textContent=workshop[key];
main.querySelector('.availability').textContent=`${workshop.remaining} seats available · ${workshop.capacity} places in the studio`;
BookingForm(main.querySelector('#booking-panel'),workshop);
