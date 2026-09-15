/* Persisted job controller. Only an acknowledged job may advance the queue. */
const BASE='http://127.0.0.1:5001/api/memory';
const DEFAULTS={enabled:false,token:'',ownName:'',contacts:{},checked:{},previews:{},fingerprints:{},outbox:[],queue:[],failures:{},events:[],discoveryTab:null,readerTab:null,job:null,nextScan:0,nextSync:0,status:'Paused',last_error:'',syncStatus:'Not connected',runId:'',forceScan:false,commandAcks:[],rowCache:{},syncError:''};
let serial=Promise.resolve();
function enqueue(fn){const promise=serial.then(fn);serial=promise.catch(()=>{});return promise;}
const read=()=>chrome.storage.local.get(DEFAULTS);
function threadKey(url){try{const u=new URL(url);if(u.origin!=='https://www.linkedin.com')return '';return u.pathname.match(/^\/messaging\/thread\/([^/]+)/)?.[1]||'';}catch{return '';}}
function contactUrl(url){try{const u=new URL(url);if(u.origin==='https://www.linkedin.com'&&u.pathname.startsWith('/in/'))return u.origin+u.pathname.replace(/\/$/,'')+'/';}catch{}return canonical(url);}
function canonical(url){const key=threadKey(url);return key?'https://www.linkedin.com/messaging/thread/'+key+'/':'';}
async function event(text,level='info'){const s=await read();await chrome.storage.local.set({events:[{at:Date.now(),text,level},...s.events].slice(0,60)});}
async function sync(){
  const s=await read();if(!s.token||Date.now()<s.nextSync)return;
  const monitor={status:s.status,last_error:s.last_error,phase:s.job?.kind||'idle',current:s.job?.name||'',discovered:Object.keys(s.contacts).length,captured:Object.keys(s.checked).length,queued:s.queue.length,failed:Object.keys(s.failures).length,pending:s.outbox.length,events:s.events.slice(0,10)};
  try{
    const response=await fetch(BASE+'/sync',{method:'POST',headers:{'Content-Type':'application/json','X-Sidekick-Token':s.token},signal:AbortSignal.timeout(4000),body:JSON.stringify({items:s.outbox.slice(0,60),monitor,command_acks:s.commandAcks})});
    if(!response.ok)throw Error(response.status===401?'Pairing rejected: copy the token from Dashboard.':`App returned ${response.status}`);
    const result=await response.json();if(!Array.isArray(result.accepted))throw Error('Unrecognized sync response');
    const accepted=new Set(result.accepted);
    await chrome.storage.local.set({outbox:s.outbox.filter(item=>!accepted.has(item.id)),syncStatus:'Connected',syncError:'',lastSync:Date.now(),nextSync:Date.now()+10000});
    for(const command of result.commands||[]){
      const fresh=await read();if(fresh.commandAcks.includes(command.id))continue;
      await cancelJob(fresh.job);
      await chrome.storage.local.set({enabled:command.action==='rescan',job:null,runId:crypto.randomUUID(),...(command.action==='rescan'?{queue:[],failures:{},forceScan:true,nextScan:0}:{status:'Paused from app'}),commandAcks:[...fresh.commandAcks,command.id].slice(-100)});
      if(command.action==='rescan')await pump();
    }
  }catch(e){await chrome.storage.local.set({nextSync:Date.now()+30000,syncStatus:e.message.includes('Pairing')?e.message:'App connection failed',syncError:e.name==='TimeoutError'?'The app did not answer within 4 seconds. Start or restart run.bat.':e instanceof TypeError?'Cannot reach http://127.0.0.1:5001. Capturing can continue offline.':e.message});}
}
async function cancelJob(job){if(job)try{await chrome.tabs.sendMessage(job.tabId,{type:'cancel',jobId:job.id});}catch{}}
async function getTab(id){try{return id?await chrome.tabs.get(id):null;}catch{return null;}}
async function deliver(job){
  try{await chrome.tabs.sendMessage(job.tabId,{type:'execute',job});}
  catch{/* The document may still be loading. Its hello message retries delivery. */}
}
async function startJob(kind,target=null,attempt=0){
  let s=await read();if(!s.enabled)return;
  const field=kind==='discover'?'discoveryTab':'readerTab';let tab=await getTab(s[field]);
  const url=kind==='discover'?'https://www.linkedin.com/messaging/':target.url;
  if(!tab){tab=await chrome.tabs.create({url,active:false});await chrome.storage.local.set({[field]:tab.id});}
  const job={id:crypto.randomUUID(),runId:s.runId,kind,tabId:tab.id,url,name:target?.name||'',started:Date.now(),deadline:Date.now()+(kind==='discover'?10*60000:35000),attempt,lastProgress:Date.now(),ownName:s.ownName,knownRows:kind==='discover'?s.rowCache:{},forceScan:s.forceScan};
  await chrome.storage.local.set({job,status:kind==='discover'?'Discovering conversations':`Reading ${target?.name||'conversation'}`});
  await event(kind==='discover'?'Inbox discovery started':`Opening ${target?.name||url}`);
  // Discovery reads the sidebar even when LinkedIn redirects /messaging/ into a thread.
  // An unchanged URL is never reloaded just to wake the collector.
  if(kind==='capture'&&canonical(tab.url)!==canonical(url))await chrome.tabs.update(tab.id,{url,active:false});
  else if(kind==='discover'&&!tab.url?.startsWith('https://www.linkedin.com/messaging/'))await chrome.tabs.update(tab.id,{url,active:false});
  else await deliver(job);
}
async function pump(){
  const s=await read();if(!s.enabled||s.job)return;
  if(s.queue.length){await startJob('capture',s.queue[0]);return;}
  if(Date.now()>=s.nextScan){await startJob('discover');return;}
  await chrome.storage.local.set({status:s.last_error?'Waiting before retrying incomplete checks.':'Scan idle. Next inbox check in a few minutes.'});
}
async function failJob(job,error,login=false){
  const s=await read();if(s.job?.id!==job.id)return;
  await event(error,'error');
  if(login){await chrome.storage.local.set({enabled:false,job:null,last_error:error,status:'Sign-in required. Open the scan tab, then resume.'});return;}
  if(job.kind==='capture'&&job.attempt<1){await chrome.storage.local.set({job:null});await startJob('capture',{url:job.url,name:job.name},job.attempt+1);return;}
  const failures={...s.failures};if(job.kind==='capture')failures[job.url]={error,at:Date.now(),retryAfter:Date.now()+15*60000};
  await chrome.storage.local.set({job:null,queue:job.kind==='capture'?s.queue.filter(c=>c.url!==job.url):s.queue,failures,last_error:error,nextScan:job.kind==='discover'?Date.now()+5*60000:s.nextScan,status:'Check incomplete'});
  await pump();
}
async function recordContact(contact,extra={}){
  const s=await read(),c={...contact};c.url=contactUrl(c.url);if(!c.url)throw Error('Captured contact has no supported LinkedIn URL.');
  if(c.profile_url){const profile=contactUrl(c.profile_url);const existing=Object.values(s.contacts).find(other=>profile&&contactUrl(other.profile_url)===profile);if(existing)c.url=existing.url;}
  const old=s.contacts[c.url];if(old?.manual_name){c.name=old.name;c.manual_name=true;}
  const fingerprint=JSON.stringify(c.messages);
  if(s.fingerprints[c.url]!==fingerprint){s.outbox.push({...c,id:crypto.randomUUID()});s.fingerprints[c.url]=fingerprint;}
  s.contacts[c.url]={...old,...c};s.checked[c.url]=Date.now();delete s.failures[c.url];
  if(extra.rowKey)s.rowCache[extra.rowKey]={url:c.url,checked:Date.now(),preview:extra.preview};
  await chrome.storage.local.set({contacts:s.contacts,checked:s.checked,failures:s.failures,fingerprints:s.fingerprints,outbox:s.outbox,rowCache:s.rowCache,last_error:'',status:`Saved ${c.name}: ${c.messages.length} messages`});
  await event(`Saved ${c.name}: ${c.messages.length} messages`);
  return c;
}
async function finish(job,result){
  let s=await read();if(!s.enabled||s.job?.id!==job.id)return;
  if(result.error)return failJob(job,result.error,result.login);
  if(job.kind==='discover'){
    const queue=s.queue.slice();const queued=new Set(queue.map(c=>c.url));
    for(const item of result.entries||[]){const url=contactUrl(item.url);if(!url)continue;
      if(!s.contacts[url]){s.contacts[url]={url,name:item.name||'',messages:[]};s.outbox.push({...s.contacts[url],id:crypto.randomUUID()});}
      const changed=s.previews[url]!==item.preview;
      const retryReady=!s.failures[url]||Date.now()>=s.failures[url].retryAfter;
      if(!item.captured&&canonical(url)&&retryReady&&!queued.has(url)&&(s.forceScan||changed||!s.checked[url]||Date.now()-s.checked[url]>6*3600000)){queue.push({url,name:s.contacts[url].name||item.name||''});queued.add(url);}
      s.previews[url]=item.preview;
    }
    await chrome.storage.local.set({contacts:s.contacts,outbox:s.outbox,queue,previews:s.previews,job:null,nextScan:Date.now()+5*60000,forceScan:false,last_error:result.partial?'Discovery was partial; more rows may appear on a later pass.':'',status:`Found ${result.entries?.length||0} conversations; ${queue.length} queued`});
    await event(`Discovery: ${result.entries?.length||0} conversations, ${queue.length} queued${result.partial?' (partial)':''}`);
  }else{
    const c=result.contact;if(!c||canonical(c.url)!==canonical(job.url))return failJob(job,'Conversation identity changed during capture. No messages were assigned.');
    await recordContact(c);
    const updated=await read();
    await chrome.storage.local.set({queue:updated.queue.filter(row=>row.url!==canonical(c.url)),job:null});
  }
  await pump();await sync();
}
async function tick(){
  const s=await read();
  if(s.enabled){if(s.job&&(Date.now()>s.job.deadline||Date.now()-(s.job.lastProgress||s.job.started)>45000))await failJob(s.job,'Page did not acknowledge the conversation check before its deadline.');else if(s.job)await deliver(s.job);else await pump();}
  await sync();
}
function alarm(){chrome.alarms.create('monitor',{periodInMinutes:0.5});}
chrome.runtime.onInstalled.addListener(()=>enqueue(async()=>{
  alarm();const legacy=await chrome.storage.local.get(['tabId','discoveryTab','readerTab']);
  await chrome.storage.local.set({job:null,queue:[],nextScan:0,runId:crypto.randomUUID(),...(!legacy.discoveryTab&&legacy.tabId?{discoveryTab:legacy.tabId}:{})});
  // A one-time refresh installs the new collector into already-open managed tabs.
  // Normal scans still never reload an unchanged URL.
  for(const id of new Set([legacy.discoveryTab||legacy.tabId,legacy.readerTab].filter(Boolean))){
    const tab=await getTab(id);if(tab?.url?.startsWith('https://www.linkedin.com/'))try{await chrome.tabs.reload(id);}catch{}
  }
  await event('Collector updated for clickable inbox rows. Saved conversations retained.');await tick();
}));
chrome.runtime.onStartup.addListener(()=>enqueue(async()=>{alarm();await tick();}));
chrome.alarms.onAlarm.addListener(()=>enqueue(tick));
chrome.tabs.onUpdated.addListener((tabId,change)=>{if(change.status==='complete')enqueue(async()=>{const s=await read();if(s.job?.tabId===tabId)await deliver(s.job);});});
chrome.tabs.onRemoved.addListener(tabId=>enqueue(async()=>{const s=await read();if(s.job?.tabId===tabId){await chrome.storage.local.set({job:null});await event('Scan tab closed; recreating it on the next check.');}}));
chrome.runtime.onMessage.addListener((message,sender,reply)=>{
  enqueue(async()=>{
    const s=await read();
    if(sender.tab){
      if(!s.enabled||s.job?.tabId!==sender.tab.id)return {ok:false};
      if(message.type==='hello'){await deliver(s.job);return {ok:true};}
      if(message.type==='result'&&message.jobId===s.job.id&&message.runId===s.job.runId){await finish(s.job,message.result);return {ok:true};}
      if(message.type==='rowCapture'&&s.job.kind==='discover'&&message.jobId===s.job.id&&message.runId===s.job.runId){const saved=await recordContact(message.contact,{rowKey:message.rowKey,preview:message.preview});await sync();return {ok:true,url:saved.url};}
      if(message.type==='rowError'&&message.jobId===s.job.id&&message.runId===s.job.runId){await event(`${message.name}: ${message.error}`,'error');await chrome.storage.local.set({last_error:message.error});return {ok:true};}
      if(message.type==='progress'&&message.jobId===s.job.id){await chrome.storage.local.set({status:message.text,job:{...s.job,lastProgress:Date.now()}});return {ok:true};}
      return {ok:false};
    }
    if(message.type==='configure'||message.type==='rescan'){
      await cancelJob(s.job);
      await chrome.storage.local.set({enabled:true,job:null,runId:crypto.randomUUID(),nextScan:0,nextSync:0,...(message.type==='configure'?{token:message.token,ownName:message.ownName}:{queue:[],failures:{},forceScan:true})});await pump();await sync();
    }else if(message.type==='pause'){await cancelJob(s.job);await chrome.storage.local.set({enabled:false,job:null,status:'Paused',runId:crypto.randomUUID()});await sync();}
    else if(message.type==='openScan'){const tab=await getTab(s.job?.tabId||s.readerTab||s.discoveryTab);if(tab)await chrome.tabs.update(tab.id,{active:true});}
    else if(message.type==='syncNow'){await chrome.storage.local.set({nextSync:0});await sync();}
    else if(message.type==='rename'){const c=s.contacts[message.url];if(c){c.name=message.name;c.manual_name=true;s.outbox.push({...c,id:crypto.randomUUID()});await chrome.storage.local.set({contacts:s.contacts,outbox:s.outbox,nextSync:0});await sync();}}
    return {ok:true};
  }).then(reply,error=>reply({error:error.message}));return true;
});
