const BASE = 'http://127.0.0.1:5001/api/memory';
const DEFAULTS = {enabled:false, token:'', ownName:'', tabId:null, queue:[], outbox:[], contacts:{}, checked:{}, previews:{}, fingerprints:{}, status:'Paused', last_error:'', phase:'idle', navigationAt:0, lastDiscovery:0, nextSync:0};
let serial = Promise.resolve();
const enqueue = fn => { const task=serial.then(fn); serial=task.catch(()=>{}); return task; };
const read = () => chrome.storage.local.get(DEFAULTS);
const valid = url => {try{const u=new URL(url);return u.origin==='https://www.linkedin.com'&&u.pathname.startsWith('/messaging/thread/');}catch{return false;}};
function counts(s) {return {status:s.status,last_error:s.last_error,discovered:Object.keys(s.contacts).length,captured:Object.keys(s.checked).length,queued:s.queue.length,pending:s.outbox.length,phase:s.phase};}
async function sync() {
  const s=await read();if(!s.token||Date.now()<s.nextSync)return;
  try {
    const response=await fetch(BASE+'/sync',{method:'POST',headers:{'Content-Type':'application/json','X-Sidekick-Token':s.token},signal:AbortSignal.timeout(5000),body:JSON.stringify({items:s.outbox.slice(0,100),monitor:counts(s)})});
    if(!response.ok)throw Error(response.status===401?'Pairing token rejected. Copy a fresh token from Dashboard.':`App returned ${response.status}`);
    const result=await response.json();if(!Array.isArray(result.accepted))throw Error('Unexpected app response');
    const accepted=new Set(result.accepted);await chrome.storage.local.set({outbox:s.outbox.filter(x=>!accepted.has(x.id)),syncStatus:'Connected',lastSync:Date.now(),nextSync:0});
  } catch(e) {await chrome.storage.local.set({nextSync:Date.now()+30000,syncStatus:e.name==='TimeoutError'||e instanceof TypeError?'App offline — observations saved locally':e.message});}
}
async function navigate(tabId,url,phase) {
  await chrome.storage.local.set({phase,navigationAt:Date.now(),status:phase==='discovering'?'Discovering inbox conversations':'Reading conversation'});
  await chrome.tabs.update(tabId,{url,active:false});
}
async function advance() {
  const s=await read();if(!s.enabled)return;
  let tab;try{tab=await chrome.tabs.get(s.tabId);}catch{}
  if(!tab){tab=await chrome.tabs.create({url:'https://www.linkedin.com/messaging/',active:false});await chrome.storage.local.set({tabId:tab.id,phase:'discovering',navigationAt:Date.now(),status:'Opening LinkedIn inbox'});return;}
  const next=s.queue[0];
  if(next){await chrome.storage.local.set({queue:s.queue.slice(1)});await navigate(tab.id,next,'reading');}
  else if(Date.now()-s.lastDiscovery>120000){await navigate(tab.id,'https://www.linkedin.com/messaging/','discovering');}
  else await chrome.storage.local.set({phase:'idle',status:'Scan finished — watching for changes'});
}
async function tick() {
  await sync();const s=await read();if(!s.enabled)return;
  if(s.phase==='idle'||!s.tabId)return advance();
  if(Date.now()-s.navigationAt>45000){await chrome.storage.local.set({last_error:'A page did not finish loading. Skipped this check; it will be retried on the next inbox scan.',phase:'idle'});await advance();}
}
chrome.runtime.onInstalled.addListener(()=>chrome.alarms.create('monitor',{periodInMinutes:0.5}));
chrome.runtime.onStartup.addListener(()=>{chrome.alarms.create('monitor',{periodInMinutes:0.5});enqueue(tick);});
chrome.alarms.onAlarm.addListener(()=>enqueue(tick));
chrome.runtime.onMessage.addListener((msg,sender,reply)=>{
  enqueue(async()=>{
    let s=await read();
    if(!sender.tab){
      if(msg.type==='configure'){await chrome.storage.local.set({token:msg.token,ownName:msg.ownName,enabled:true,phase:'idle'});await advance();await sync();}
      if(msg.type==='pause'){await chrome.storage.local.set({enabled:false,phase:'idle',status:'Paused'});await sync();}
      if(msg.type==='rescan'){await chrome.storage.local.set({enabled:true,checked:{},lastDiscovery:0,queue:[],phase:'idle'});await advance();}
      if(msg.type==='rename'){const c=s.contacts[msg.url];if(c){c.name=msg.name;c.manual_name=true;s.outbox.push({...c,id:crypto.randomUUID()});await chrome.storage.local.set({contacts:s.contacts,outbox:s.outbox});await sync();}}
      return {ok:true};
    }
    if(!s.enabled||sender.tab.id!==s.tabId)return {ok:false};
    if(msg.type==='discovery'){
      for(const entry of msg.entries||[]){if(!valid(entry.url))continue;const old=s.contacts[entry.url];if(!old){s.contacts[entry.url]={url:entry.url,name:entry.name||'',messages:[]};s.outbox.push({...s.contacts[entry.url],id:crypto.randomUUID()});}
        if(!s.queue.includes(entry.url)&&(s.previews[entry.url]!==entry.preview||Date.now()-(s.checked[entry.url]||0)>6*3600000))s.queue.push(entry.url);
        s.previews[entry.url]=entry.preview;
      }
      await chrome.storage.local.set({contacts:s.contacts,outbox:s.outbox,queue:s.queue,previews:s.previews,status:`Found ${Object.keys(s.contacts).length} conversations · ${s.queue.length} queued`,last_error:msg.error||''});
      if(msg.complete){await chrome.storage.local.set({lastDiscovery:Date.now(),phase:'idle'});await sync();await advance();}
    }
    if(msg.type==='snapshot'){
      const c=msg.contact;if(!valid(c.url))return {ok:false};
      const old=s.contacts[c.url];if(old?.manual_name){c.name=old.name;c.manual_name=true;}
      const fingerprint=JSON.stringify(c.messages);
      if(s.fingerprints[c.url]!==fingerprint||!old?.messages?.length){s.fingerprints[c.url]=fingerprint;s.outbox.push({...c,id:crypto.randomUUID()});}
      s.contacts[c.url]={...old,...c};s.checked[c.url]=Date.now();
      await chrome.storage.local.set({contacts:s.contacts,outbox:s.outbox,checked:s.checked,fingerprints:s.fingerprints,phase:'idle',status:`Captured ${c.name||'conversation'} · ${s.queue.length} remaining`});
      await sync();await advance();
    }
    if(msg.type==='captureError'){await chrome.storage.local.set({phase:'idle',last_error:msg.error,status:'Conversation check incomplete'});await sync();if(!msg.login)await advance();else await chrome.storage.local.set({enabled:false,status:'LinkedIn sign-in required'});}
    return {ok:true};
  }).then(reply,e=>reply({error:e.message}));return true;
});
