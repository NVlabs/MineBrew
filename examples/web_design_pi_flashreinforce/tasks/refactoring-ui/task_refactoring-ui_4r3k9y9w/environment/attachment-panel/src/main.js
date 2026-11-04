import {validate, upload} from '../lib/fixture-adapter.js';
const form=document.querySelector('form');
const picker=document.querySelector('#attachment');
const button=document.querySelector('#upload');
const cancel=document.querySelector('#cancel');
const feedback=document.querySelector('#feedback');
let controller;
function show(message,waiting=false) {
  feedback.replaceChildren();
  const line=document.createElement('div'); line.className='notice';
  if(waiting) {const spinner=document.createElement('span');spinner.className='spinner';spinner.setAttribute('aria-hidden','true');line.append(spinner);}
  const text=document.createElement('span');text.textContent=message;line.append(text);feedback.append(line);
}
form.addEventListener('submit',async e=>{
  e.preventDefault();
  const file=picker.files[0];
  if(!file) {show('Choose a document first.');return;}
  controller=new AbortController();
  const signal=controller.signal, scenario=document.querySelector('#scenario').value;
  button.textContent='Working…';cancel.hidden=false;
  show('Checking document…',true);
  try {
    await validate(file,{signal,scenario});
    show('Uploading document…',true);
    const item=await upload(file,{signal,scenario,onProgress:({loaded,total})=>{
      if(loaded===total) show('Attachment uploaded.');
    }});
    const row=document.createElement('li');row.textContent=item.name;document.querySelector('#attachments').append(row);
    show('Attachment uploaded.');
  } catch(error) {show(error.name==='AbortError'?'Upload cancelled.':error.message);}
  finally {button.textContent='Upload attachment';cancel.hidden=true;}
});
cancel.addEventListener('click',()=>controller?.abort());
