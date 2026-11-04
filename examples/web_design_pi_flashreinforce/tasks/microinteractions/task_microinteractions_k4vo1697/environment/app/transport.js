// Local implementation of the ingest transport used by Archive Desk.
// Byte events are acknowledgements, not file reads. The server commits separately.
const recordings=await (await fetch('./recordings.json')).json();
const config=await (await fetch('./catalog.json')).json();
class ArchiveTransport extends EventTarget {
  history=[];
  jobs=new Map();
  sequence=0;
  start(archive, recording='office') {
    const id='upload-'+(++this.sequence);
    const job={id,archive:{...archive},recording,phase:'sending',acknowledgedBytes:0,timers:[],attempt:1};
    this.jobs.set(id,job);
    this.history.push({action:'start',id,archive:{...archive},at:Date.now()});
    this.run(job,recordings[recording].events);
    return id;
  }
  run(job,events) {
    for(const [delay,type,value] of events) job.timers.push(setTimeout(()=>{
      if(['cancelled','failed','committed'].includes(job.phase)) return;
      if(type==='ack') job.acknowledgedBytes=Math.round(value*job.archive.bytes);
      if(type==='committing') job.phase='committing';
      if(type==='committed') job.phase='committed';
      if(type==='failed') job.phase='failed';
      this.dispatchEvent(new CustomEvent('upload',{detail:{id:job.id,type,at:Date.now(),
        acknowledgedBytes:job.acknowledgedBytes,totalBytes:job.archive.bytes,
        ...(type==='failed'?value:{})}}));
    },delay));
  }
  cancel(id) {
    const job=this.jobs.get(id);
    if(!job||!['sending','committing'].includes(job.phase)) return;
    job.timers.forEach(clearTimeout);job.phase='cancelled';
    this.history.push({action:'cancel',id,at:Date.now()});
    this.dispatchEvent(new CustomEvent('upload',{detail:{id,type:'cancelled',at:Date.now()}}));
  }
  retry(id) {
    const job=this.jobs.get(id);
    if(!job||job.phase!=='failed') return false;
    job.timers.forEach(clearTimeout);job.phase='sending';job.attempt++;
    this.history.push({action:'retry',id,at:Date.now()});
    this.run(job,recordings[job.recording].retryEvents||recordings[job.recording].events);
    return true;
  }
}
export const transport=new ArchiveTransport();
export const catalog=config;
export const profiles=Object.fromEntries(Object.entries(recordings).map(([k,v])=>[k,v.label]));
// Kept for the engineer's local replay console.
window.archiveTransport=transport;
