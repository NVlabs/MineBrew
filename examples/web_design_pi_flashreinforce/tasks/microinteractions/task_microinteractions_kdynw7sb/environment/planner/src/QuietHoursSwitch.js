import {loadPreferences,savePreferences} from './preferences.js';
export async function mountQuietHoursSwitch(root){
 let value=false; const cached=false;
 root.innerHTML=`<div class="preference"><div><h3 id="quiet-label">Quiet hours</h3><p>Pause notification delivery on your schedule.</p></div><div id="quiet-switch" role="switch" tabindex="0" aria-labelledby="quiet-label" aria-checked="false"><span class="track"><span class="thumb"><img src="/icons/off.svg" alt=""></span></span></div><span class="value-label">Off</span></div><p class="save-state" role="status"></p><fieldset id="quiet-times"><legend>Daily schedule</legend><label>Start <input type="time" value="22:00"></label><label>End <input type="time" value="07:00"></label></fieldset><p class="error"></p>`;
 const toggle=root.querySelector('#quiet-switch');
 function render(){toggle.classList.toggle('is-on',value);toggle.setAttribute('aria-checked',String(cached));root.querySelector('.value-label').textContent=value?'On':'Off';root.querySelector('img').src=value?'/icons/on.svg':'/icons/off.svg';}
 root.querySelector('.thumb').addEventListener('click',async()=>{value=!value;render();try{const result=await savePreferences(value);value=result.quietHours;render();}catch{root.querySelector('.error').textContent='Request failed';}});
 toggle.addEventListener('keydown',e=>{if(e.key==='Enter')root.querySelector('.thumb').click();});
 await loadPreferences();render();
}
