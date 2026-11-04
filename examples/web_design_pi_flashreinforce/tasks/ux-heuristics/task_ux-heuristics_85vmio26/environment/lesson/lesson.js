const $ = id => document.getElementById(id);
const video = $('demonstration');
$('playPause').onclick = () => video.paused ? video.play() : video.pause();
video.onplay = () => $('playPause').textContent = 'Pause';
video.onpause = () => $('playPause').textContent = 'Play';
$('backFive').onclick = () => video.currentTime = Math.max(0, video.currentTime - 5);
$('forwardFive').onclick = () => video.currentTime = Math.min(video.duration || 28, video.currentTime + 5);
$('seek').oninput = e => video.currentTime = Number(e.target.value);
video.ontimeupdate = () => { $('seek').value = video.currentTime; $('position').textContent = `0:${String(Math.floor(video.currentTime)).padStart(2,'0')} / 0:28`; };
function showView() {
  const view = ['watch','route','practice'].includes(location.hash.slice(1)) ? location.hash.slice(1) : 'watch';
  for (const id of ['watch','route','practice']) $(id).hidden = id !== view;
  for (const [id, hash] of [['navWatch','watch'],['navRoute','route'],['navPractice','practice']]) {
    if (hash === view) $(id).setAttribute('aria-current','step'); else $(id).removeAttribute('aria-current');
  }
  if (view !== 'watch') video.pause();
}
window.addEventListener('hashchange', showView);showView();
let chosen = null, remaining = 45, ticker = null;
function startAttempt() {
  clearInterval(ticker);chosen=null;remaining=45;
  $('attempt').hidden=false;$('begin').hidden=true;$('attemptMessage').textContent='';
  $('reflection').value='';$('remaining').textContent=remaining;
  $('checkAnswer').disabled=true;$('finish').disabled=true;$('feedbackBox').style.background='#ddd';
  document.querySelectorAll('.answer').forEach(el=>el.classList.remove('selected'));
  ticker = setInterval(() => {
    remaining -= 1;$('remaining').textContent=remaining;
    if (remaining <= 0) {
      clearInterval(ticker);chosen=null;$('reflection').value='';
      document.querySelectorAll('.answer').forEach(el=>el.classList.remove('selected'));
      $('attempt').hidden=true;$('begin').hidden=false;
      $('attemptMessage').textContent='Practice ended. Start again.';
    }
  },1000);
}
$('begin').onclick=startAttempt;$('restart').onclick=startAttempt;
document.querySelectorAll('.answer').forEach(el=>el.onclick=()=>{
  chosen=el.dataset.value;document.querySelectorAll('.answer').forEach(a=>a.classList.toggle('selected',a===el));
  $('checkAnswer').disabled=false;
});
$('checkAnswer').onclick=()=>{
  const correct=chosen==='latch';$('feedbackBox').style.background=correct?'#1e8546':'#bb3434';$('finish').disabled=!correct;
};
$('finish').onclick=()=>{clearInterval(ticker);$('attempt').hidden=true;$('attemptMessage').textContent='Lesson complete. Thank you.';};
