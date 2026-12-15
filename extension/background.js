/* Persisted job controller. Only an acknowledged job may advance the queue. */
const VERSION='2.14.0';
const BASE='http://127.0.0.1:5001/api/memory';
const linkedInTab=tab=>{try{const u=new URL(tab?.url||'');return u.protocol==='https:'&&u.hostname==='www.linkedin.com'&&!/^\/(?:login|checkpoint|authwall|signup|uas\/)/.test(u.pathname);}catch{return false;}};
const DEFAULTS={enabled:false,token:'',ownName:'',contacts:{},checked:{},previews:{},fingerprints:{},outbox:[],queue:[],failures:{},events:[],discoveryTab:null,readerTab:null,job:null,nextScan:0,nextSync:0,status:'Paused',last_error:'',syncStatus:'Not connected',runId:'',forceScan:false,commandAcks:[],rowCache:{},syncError:'',discoveredRows:0,targets:[],readerUses:0,generation:0,sheetMode:false,batchDone:0,batchTotal:0,lastCheck:null,lastSync:0,targetsAt:0,syncFailures:0,autoCheck:true,autoCheckMinutes:1,lastAutoCheck:0,scrollScan:false};
let serial=Promise.resolve();
function enqueue(fn){const promise=serial.then(fn);serial=promise.catch(()=>{});return promise;}
let cached;
let syncTimer;
function scheduleSync(delay){
  clearTimeout(syncTimer);
  syncTimer=setTimeout(()=>enqueue(sync),delay);
  // Alarm is the durable fallback when Chrome suspends the worker.
  chrome.alarms.create('sync-retry',{when:Date.now()+Math.max(30000,delay)});
}
const read=async()=>{
  if(cached)return cached;
  const stored=await chrome.storage.local.get(DEFAULTS);cached={...DEFAULTS,...stored};
  for(const key of ['outbox','queue','events','commandAcks','targets'])if(!Array.isArray(cached[key]))cached[key]=[];
  for(const key of ['contacts','checked','previews','fingerprints','failures','rowCache'])if(!cached[key]||typeof cached[key]!=='object'||Array.isArray(cached[key]))cached[key]={};
  return cached;
};
const write=async patch=>{await chrome.storage.local.set(patch);if(cached)Object.assign(cached,patch);};
function messageUrl(url){try{const u=new URL(url);return u.origin==='https://www.linkedin.com'&&(/^\/messaging\/thread\//.test(u.pathname)||(/^\/messaging\/compose\//.test(u.pathname)&&(u.searchParams.has('recipient')||u.searchParams.has('profileUrn'))))?u.href:'';}catch{return '';}}
function savedMessageUrl(c){
  const known=messageUrl(c.message_url)||messageUrl(c.url);if(known)return known;
  try{const u=new URL(c.profile_url||c.url),id=u.pathname.match(/^\/in\/(ACo[^/]+)/)?.[1];return id&&u.hostname==='www.linkedin.com'?'https://www.linkedin.com/messaging/compose/?recipient='+encodeURIComponent(id):'';}catch{return '';}
}
async function control(action, requestedTargets=null){
  const s=await read();
  if(action!=='pause'&&s.job)return;
  if(action==='sheet')throw Error('Open old sheet conversations manually. Automatic opening is disabled to preserve unread messages.');
  await cancelJob(s.job);
  await write({enabled:action!=='pause',job:null,queue:[],sheetMode:false,runId:crypto.randomUUID(),nextSync:0,nextScan:0,last_error:'',status:action==='pause'?'Paused':'Checking inbox previews once'});
  if(action==='capture_replies')await startJob('capture_replies',requestedTargets);else if(action!=='pause')await pump();
}
function threadKey(url){try{const u=new URL(url);if(u.origin!=='https://www.linkedin.com')return '';return u.pathname.match(/^\/messaging\/thread\/([^/]+)/)?.[1]||'';}catch{return '';}}
function contactUrl(url){try{const u=new URL(url);if(u.origin==='https://www.linkedin.com'&&u.pathname.startsWith('/in/'))return u.origin+u.pathname.replace(/\/$/,'')+'/';}catch{}return messageUrl(url)||canonical(url);}
function canonical(url){const key=threadKey(url);return key?'https://www.linkedin.com/messaging/thread/'+key+'/':'';}
async function event(text,level='info'){const s=await read();await write({events:[{at:Date.now(),text,level,version:VERSION},...s.events].slice(0,60)});}
async function sync(){
  const s=await read();if(!s.token||Date.now()<s.nextSync)return;
  const monitor={version:VERSION,own_name:s.ownName,last_check:s.lastCheck?{...s.lastCheck,unlinked:undefined}:null,enabled:s.enabled,status:s.status,last_error:s.last_error,phase:s.job?.kind||'idle',current:s.job?.name||'',discovered:Math.max(s.discoveredRows,Object.keys(s.contacts).length),captured:Object.values(s.contacts).filter(c=>c.messages?.length).length,queued:s.queue.length,failed:Object.keys(s.failures).length,pending:s.outbox.length,batch_total:s.batchTotal,batch_done:s.batchDone,sheet_mode:s.sheetMode,events:s.events.filter(e=>e.version===VERSION&&e.at>=(s.lastCheck?.at||0)).slice(0,10)};
  try{
    const includeTargets=Date.now()-(s.targetsAt||0)>60000;
    const response=await fetch(BASE+'/sync',{method:'POST',headers:{'Content-Type':'application/json','X-Sidekick-Token':s.token},signal:AbortSignal.timeout(6000),body:JSON.stringify({generation:s.generation||0,items:s.outbox.slice(0,25),monitor,command_acks:s.commandAcks,include_targets:includeTargets})});
    if(!response.ok)throw Error(response.status===401?'Pairing rejected: copy the token from Dashboard.':`App returned ${response.status}`);
    const result=await response.json();if(!Array.isArray(result.accepted))throw Error('Unrecognized sync response');
    if(result.reset_required){
      await cancelJob(s.job);
      await chrome.storage.local.set({['backup-generation-'+(s.generation||0)]:{contacts:s.contacts,outbox:s.outbox,at:Date.now()}});
      await write({generation:result.generation,contacts:{},checked:{},previews:{},fingerprints:{},rowCache:{},outbox:[],queue:[],targets:[],failures:{},events:[],enabled:false,job:null,sheetMode:false,batchDone:0,batchTotal:0,discoveredRows:0,runId:crypto.randomUUID(),nextSync:0,status:'Workspace reset received. Import your sheet, sync, then check sheet URLs.'});return;
    }
    const accepted=new Set(result.accepted);
    if(Array.isArray(result.targets))await write({targets:result.targets.filter(c=>messageUrl(c.url)),targetsAt:Date.now()});
    const outbox=s.outbox.filter(item=>!accepted.has(item.id));
    const delay=outbox.length&&accepted.size?250:10000;
    await write({outbox,syncFailures:0,syncStatus:'Connected',syncError:'',lastSync:Date.now(),nextSync:Date.now()+delay});
    for(const command of result.commands||[]){
      const fresh=await read();if(fresh.commandAcks.includes(command.id))continue;
      if(command.action==='sheet'){await write({status:'Sheet conversations remain manual.'});}else await control(command.action,command.targets);
      await write({commandAcks:[...fresh.commandAcks,command.id].slice(-100)});
    }
    if(outbox.length&&accepted.size)scheduleSync(delay);
  }catch(e){
    const failures=Math.min((s.syncFailures||0)+1,6),delay=Math.min(60000,3000*2**(failures-1));
    const pairing=e.message.includes('Pairing');
    await write({nextSync:Date.now()+delay,syncFailures:failures,syncStatus:pairing?e.message:'Reconnecting',syncError:e.name==='TimeoutError'?'The app is slow to respond. Saved updates are kept; retrying automatically.':e instanceof TypeError?'The local app is unavailable. Start run.bat; saved updates will reconnect automatically.':e.message});
    if(!pairing)scheduleSync(delay);
  }
}
async function cancelJob(job){if(job)try{await bounded(chrome.tabs.sendMessage(job.tabId,{type:'cancel',jobId:job.id}),1000);}catch{}}
async function getTab(id){try{return id?await chrome.tabs.get(id):null;}catch{return null;}}
async function bounded(promise,ms=4000){
  let timer;try{return await Promise.race([promise,new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error('The inbox did not respond. Refresh that LinkedIn tab manually, then try again.')),ms);})]);}finally{clearTimeout(timer);}
}
const activeDeliveries=new Set();
function launchDelivery(job){
  if(activeDeliveries.has(job.id))return;
  activeDeliveries.add(job.id);
  deliver(job).catch(()=>{}).finally(()=>activeDeliveries.delete(job.id));
}
async function deliver(job){
  try{
    const state=await read();if(!state.enabled||state.job?.id!==job.id)return;
    const tab=await getTab(job.tabId);
    if(!tab||!linkedInTab(tab))throw Error('The LinkedIn tab was closed or changed. Open the messaging box or inbox and check again.');
    let ping;try{ping=await bounded(chrome.tabs.sendMessage(job.tabId,{type:'previewPing'}));}catch{}
    if(ping?.version!==VERSION){
      await enqueue(()=>write({status:'Connecting to your open inbox…'}));
      await bounded(chrome.scripting.executeScript({target:{tabId:job.tabId},files:['content.js']}));
    }
    await enqueue(()=>write({status:'Reading loaded conversation previews…'}));
    const answer=await bounded(chrome.tabs.sendMessage(job.tabId,{type:job.kind==='capture_replies'?'captureReplies':'previewCheck',version:VERSION,job}),job.kind==='capture_replies'?300000:job.scroll?60000:4000);
    if(answer?.version!==VERSION||!answer.result)throw Error('The inbox reader needs an update. Reload Sidekick in Chrome Extensions and try again.');
    await enqueue(async()=>{await finish(job,answer.result);await sync();});
  }catch(error){await enqueue(()=>failJob(job,error.message));}
}
async function startJob(kind,target=null,attempt=0,opts={}){
  let s=await read();if(!s.enabled)return;
  if(!['discover','capture_replies'].includes(kind))throw Error('Automatic conversation opening is disabled.');
  const tabs=(await chrome.tabs.query({url:'https://www.linkedin.com/*'})).filter(linkedInTab);
  const current=await chrome.tabs.query({active:true,currentWindow:true});
  const preferred=current.find(t=>t.active&&tabs.some(inbox=>inbox.id===t.id));
  const inboxTabs=tabs.filter(t=>t.url?.startsWith('https://www.linkedin.com/messaging/'));
  const wanted=opts.tabId?tabs.find(t=>t.id===opts.tabId):null;
  if(opts.tabId&&!wanted){await write({enabled:false,status:'The LinkedIn tab was closed. Open it again to resume previews.'});return;}
  const tab=wanted||preferred||(inboxTabs.length===1?inboxTabs[0]:null)||(tabs.length===1?tabs[0]:null);
  if(!tab&&tabs.length>1){await write({enabled:false,status:'More than one LinkedIn tab is open. Select the tab with the messaging box or inbox, then check from Sidekick.'});return;}
  if(!tab){await write({enabled:false,status:'Open your LinkedIn inbox or messaging box, then request a preview check.'});return;}
  const linkedNames=new Map();
  for(const c of s.targets){
    for(const name of new Set([...(c.preview_names||[]),c.name].map(v=>String(v||'').trim()).filter(Boolean))){
      const key=name.toLowerCase(), previous=linkedNames.get(key);
      if(previous&&previous.url!==c.url){previous.ambiguous=true;continue;}
      linkedNames.set(key,{name,url:c.url,ambiguous:!!previous?.ambiguous});
    }
  }
  const scroll=kind==='discover'&&(opts.scroll===undefined?!!s.scrollScan:!!opts.scroll);
  const job={id:crypto.randomUUID(),runId:s.runId,kind,target,scroll,auto:!!opts.auto,capturedPreviews:Object.fromEntries(Object.values(s.contacts).filter(c=>c.captured_preview&&c.preview_key).map(c=>[c.preview_key,c.captured_preview])),repliedKeys:s.targets.filter(c=>['replied','dnc'].includes(c.status)).flatMap(c=>c.preview_keys||[]),tabId:tab.id,url:tab.url,started:Date.now(),deadline:Date.now()+(kind==='capture_replies'?310000:scroll?65000:15000),attempt:0,lastProgress:Date.now(),ownName:s.ownName,knownRows:{...Object.fromEntries(s.targets.flatMap(c=>(c.preview_keys||[]).map(key=>[key,{url:c.url}]))),...s.rowCache},confirmedNames:[...linkedNames.values()].filter(item=>!item.ambiguous).map(({name,url})=>({name,url}))};
  await write({job,status:'Checking visible inbox previews'});
  launchDelivery(job);
}
async function pump(){
  const s=await read();if(!s.enabled||s.job)return;
  await startJob('discover');
}

async function failJob(job,error,login=false){
  const s=await read();if(s.job?.id!==job.id)return;
  await cancelJob(job);
  if(job.auto&&!login&&/could not recognize this inbox layout/i.test(error)){
    await write({enabled:false,job:null,queue:[],last_error:'',status:'Waiting for the messaging box on your open LinkedIn tab. Open it at the bottom right to refresh previews.'});
    return;
  }
  await event(error,'error');
  await write({enabled:false,job:null,queue:[],last_error:error,status:'Preview check stopped. Request another check when ready.'});
}
async function finish(job,result){
  let s=await read();if(!s.enabled||s.job?.id!==job.id)return;
  if(result.error)return failJob(job,result.error,result.login);
  let changed=0;
  for(const item of result.entries||[]){
    const url=contactUrl(item.url);if(!url)continue;
    const old=s.contacts[url]||{url,name:item.name,messages:[]};
    const c={...old,name:old.manual_name&&old.name?.trim()?old.name:item.name||old.name,manual_name:!!(old.manual_name&&old.name?.trim()),observed_name:item.name||old.observed_name,inbox_rank:item.inbox_rank,preview_key:item.preview_key,preview:item.preview,preview_direction:item.direction,unread:item.unread,preview_date:item.date||'',preview_date_label:item.dateLabel||'',...(item.messages?{messages:item.messages,captured_preview:{preview:item.preview,date:item.date||'',dateLabel:item.dateLabel||''},history_coverage:item.history_coverage,capture_note:item.capture_note,captured_at:item.captured_at,preview_keys:[item.preview_key]}:{})};
    s.contacts[url]=c;
    if(item.preview_key)delete s.previews['unlinked:'+item.preview_key];
    if(JSON.stringify(s.previews[url])!==JSON.stringify(item)){s.outbox=s.outbox.filter(p=>p.url!==url||!p.preview);s.outbox.push({...c,id:crypto.randomUUID()});s.previews[url]=item;changed++;}
  }
  for(const item of result.unlinked||[]){
    if(!item.preview_key)continue;
    const key='unlinked:'+item.preview_key;
    if(JSON.stringify(s.previews[key])!==JSON.stringify(item)){
      s.outbox=s.outbox.filter(p=>p.preview_key!==item.preview_key);
      s.outbox.push({...item,id:crypto.randomUUID(),kind:'inbox_preview'});
      s.previews[key]=item;changed++;
    }
  }
  await write({contacts:s.contacts,outbox:s.outbox,previews:s.previews,enabled:false,job:null,queue:[],last_error:'',nextSync:0,lastCheck:{capture:!!result.capture,failures:result.failures||[],remaining:result.remaining||0,at:Date.now(),scanned:result.scanned||0,linked:result.entries?.length||0,changed,unread:result.unread||0,unreadMessages:result.unreadMessages||0,skipped:result.skipped||0,unlinked:result.unlinked||[]},status:result.capture?`Captured ${result.entries.length} replied conversations. ${result.failures.length} could not be captured. ${result.remaining} beyond this batch. ${result.failures.map(f=>f.name+': '+f.error).join(' ')}`:`Preview check finished: ${result.entries?.length||0} linked; ${result.skipped||0} without a reliable link. Unread conversations left unopened.`});
}
async function tick(){
  const s=await read();
  if(s.enabled){if(s.job&&(Date.now()>s.job.deadline||(s.job.kind!=='capture_replies'&&Date.now()-(s.job.lastProgress||s.job.started)>(s.job.scroll?60000:45000))))await failJob(s.job,'The previous inbox check was interrupted. Request a new check.');else if(s.job)launchDelivery(s.job);else await pump();}
  else if(s.autoCheck){
    // Safe live mode: only re-read an already-open LinkedIn tab's loaded
    // previews (including /feed/foryou). It never opens a tab or conversation,
    // activates a tab, or scrolls unless the user enabled list scrolling.
    const interval=Math.max(1,Number(s.autoCheckMinutes)||1)*60000;
    if(Date.now()-(s.lastAutoCheck||0)>=interval){
      const tabs=(await chrome.tabs.query({url:'https://www.linkedin.com/*'})).filter(t=>t.status==='complete'&&linkedInTab(t));
      if(tabs.length){
        const active=await chrome.tabs.query({active:true,currentWindow:true});
        const current=active.find(t=>t.active&&tabs.some(other=>other.id===t.id));
        const inbox=tabs.find(t=>t.url?.startsWith('https://www.linkedin.com/messaging/'));
        const feed=tabs.find(t=>/^https:\/\/www\.linkedin\.com\/feed(?:\/|$)/.test(t.url||''));
        const target=current||(tabs.length===1?tabs[0]:inbox||feed||null);
        if(target){
          await write({lastAutoCheck:Date.now(),enabled:true,runId:crypto.randomUUID(),status:'Automatic preview check'});
          await startJob('discover',null,0,{scroll:!!s.scrollScan,tabId:target.id,auto:true});
        }
      }
    }
  }
  await sync();
}
function alarm(){chrome.alarms.create('monitor',{periodInMinutes:0.5});}
chrome.runtime.onInstalled.addListener(()=>enqueue(async()=>{
  alarm();const legacy=await chrome.storage.local.get(['tabId','discoveryTab','readerTab']);
  const state=await read();
  // Older versions stored whole transcripts as fingerprints. Retain observations,
  // discard only redundant comparison strings; each is replaced with SHA-256.
  await write({fingerprints:Object.fromEntries(Object.entries(state.fingerprints).filter(([,v])=>/^[a-f0-9]{64}$/.test(v)))});
  await write({job:null,nextScan:0,runId:crypto.randomUUID(),...(!legacy.discoveryTab&&legacy.tabId?{discoveryTab:legacy.tabId}:{})});
  await cancelJob(state.job);
  await write({enabled:false,job:null,queue:[],discoveryTab:null,readerTab:null,last_error:'',autoCheck:true,autoCheckMinutes:1,lastAutoCheck:0,status:'Ready. Watching your open LinkedIn tab for previews.'});
  await sync();
}));
chrome.runtime.onStartup.addListener(()=>enqueue(async()=>{alarm();await write({enabled:false,job:null,queue:[],status:'Ready. Watching your open LinkedIn tab for previews.'});await sync();}));
chrome.alarms.onAlarm.addListener(()=>enqueue(tick));
chrome.tabs.onUpdated.addListener((tabId,change)=>{if(change.status==='complete')enqueue(async()=>{const s=await read();if(s.job?.tabId===tabId)launchDelivery(s.job);});});
chrome.tabs.onRemoved.addListener(tabId=>enqueue(async()=>{const s=await read();if(s.job?.tabId===tabId){await write({enabled:false,job:null,status:'Inbox closed. Check stopped.'});}}));
chrome.runtime.onMessage.addListener((message,sender,reply)=>{
  // Opening the popup must not wait behind a capture or network request.
  if(!sender.tab&&message.type==='popupState'){
    read().then(s=>reply({version:VERSION,token:s.token,ownName:s.ownName,status:s.status,last_error:s.last_error,syncStatus:s.syncStatus,syncError:s.syncError,lastSync:s.lastSync,autoCheck:!!s.autoCheck,autoCheckMinutes:s.autoCheckMinutes||1,scrollScan:!!s.scrollScan,lastAutoCheck:s.lastAutoCheck||0,enabled:s.enabled,job:s.job,capturedCount:Object.values(s.contacts).filter(c=>c.messages?.length).length,contacts:Object.fromEntries(Object.entries(s.contacts).map(([url,c])=>[url,{url,name:c.name}])),previewCount:Object.keys(s.previews).filter(k=>k.startsWith('unlinked:')).length,events:s.events.slice(0,10),lastCheck:s.lastCheck?{...s.lastCheck,unlinked:(s.lastCheck.unlinked||[]).slice(0,50)}:null,pendingCount:s.outbox.length,outbox:[],queue:s.queue,failures:s.failures})).catch(e=>reply({error:e.message}));return true;
  }
  enqueue(async()=>{
    const s=await read();
    if(sender.tab){
      if(!s.enabled||s.job?.tabId!==sender.tab.id)return {ok:false};
      return {ok:false};
    }
    if(['resume','sheet','rescan','capture_replies'].includes(message.type)){
      if(message.type==='sheet'){await write({nextSync:0});await sync();}
      if(message.type==='rescan'&&message.scroll!==undefined)await write({scrollScan:!!message.scroll,nextSync:0});
      await control(message.type);await sync();
    }
    else if(message.type==='configure'){
      await cancelJob(s.job);
      await write({enabled:false,job:null,queue:[],last_error:'',status:'Settings saved. Ready for a preview check.',runId:crypto.randomUUID(),nextScan:0,nextSync:0,...(message.type==='configure'?{token:message.token,ownName:message.ownName}:{queue:[],failures:{},forceScan:true})});await pump();await sync();
    }else if(message.type==='pause'){await cancelJob(s.job);await write({enabled:false,job:null,status:'Paused',runId:crypto.randomUUID()});await sync();}
    else if(message.type==='openScan'){const tab=await getTab(s.job?.tabId||s.readerTab||s.discoveryTab);if(tab)await chrome.tabs.update(tab.id,{active:true});}
    else if(message.type==='syncNow'){await write({nextSync:0});await sync();}
    else if(message.type==='autoCheck'){const minutes=Math.max(1,Number(message.minutes)||1);await write({autoCheck:!!message.enabled,autoCheckMinutes:minutes,lastAutoCheck:message.enabled?0:(await read()).lastAutoCheck||0,nextSync:0});await sync();}
    else if(message.type==='scrollScan'){await write({scrollScan:!!message.enabled,nextSync:0});await sync();}
    else if(message.type==='rename'){if(!message.name?.trim())throw Error('Enter a contact name before saving.');const c=s.contacts[message.url];if(c){c.name=message.name;c.manual_name=true;s.outbox.push({...c,id:crypto.randomUUID()});await write({contacts:s.contacts,outbox:s.outbox,nextSync:0});await sync();}}
    return {ok:true};
  }).then(reply,error=>reply({error:error.message}));return true;
});
