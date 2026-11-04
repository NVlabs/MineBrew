// Connection profiles used by the studio's local browser sessions.
export const profiles = {
 ordinary: {latency: 0},
 congested: {latency: 6200},
 disconnected: {drop: true},
 silent: {hold: true}
};

// Pass an existing Playwright page. The venue can commit a booking before its
// response reaches the visitor, as with the production HTTP service.
export async function installConnection(page, profile='ordinary') {
 const configuration=typeof profile==='string'?profiles[profile]:profile;
 if(!configuration)throw new Error('Unknown connection profile');
 await page.clock.install();
 const pending=[];let elapsed=0, arrivals=0;
 const waiters=[];
 function notify(){for(const w of waiters.splice(0))w();}
 async function flush(force=false) {
  for(const item of pending){
   if(item.done || (!force && (configuration.hold || item.due>elapsed)))continue;
   item.done=true;
   try{await item.route.fulfill({response:item.response});}catch{}
  }
 }
 await page.route('**/api/bookings',async route=>{
  if(configuration.drop){arrivals++;notify();await route.abort('failed');return;}
  try{
   const response=await route.fetch();
   pending.push({route,response,due:elapsed+(configuration.latency||0),done:false});
   arrivals++;notify();await flush();
  }catch{}
 });
 return {
  async received(count=1){while(arrivals<count)await new Promise(r=>waiters.push(r));},
  async advance(milliseconds){elapsed+=milliseconds;await page.clock.runFor(milliseconds);await flush();},
  async release(){await flush(true);}
 };
}
