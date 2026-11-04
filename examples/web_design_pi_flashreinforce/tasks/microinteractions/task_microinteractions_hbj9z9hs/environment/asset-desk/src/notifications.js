export function notify(event) {
 const host=document.querySelector('#notifications');
 const item=document.createElement('div');item.className='notice '+event.type;
 const text=document.createElement('span');text.textContent=event.message;item.append(text);
 let actionAvailable=true;
 if(event.action){
  const action=document.createElement('button');action.textContent=event.action.label;
  action.onclick=()=>{if(actionAvailable){event.action.run();item.remove();}};
  item.append(action);setTimeout(()=>{actionAvailable=false;},2500);
 }
 host.append(item);
 const focus=item.querySelector('button');if(focus)focus.focus();
 setTimeout(()=>item.remove(),4000);
}
