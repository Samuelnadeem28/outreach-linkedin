const $=id=>document.getElementById(id);
let pending=false,contactsSignature='';
const shortName=name=>(name||'Unnamed contact').split(/\s+Status is\s+/i)[0];
async function render(initial=false){
 const s=await chrome.runtime.sendMessage({type:'popupState'});
 if(!s||s.error||!s.contacts||!Array.isArray(s.events))throw Error(s?.error||'Reload Sidekick in Chrome Extensions to finish the update.');
 if(initial){$('token').value=s.token;$('ownName').value=s.ownName;}
 $('connection').textContent=s.syncError?'App offline':s.syncStatus==='Connected'?'App connected':s.token?'Not connected':'Not paired';
 const auto=$('autoCheck');if(document.activeElement!==auto)auto.checked=!!s.autoCheck;
 if(document.activeElement!==$('autoMinutes'))$('autoMinutes').value=String(s.autoCheckMinutes||1);
 const scroll=$('scrollScan');if(document.activeElement!==scroll)scroll.checked=!!s.scrollScan;
 $('autoState').textContent=s.autoCheck?(s.lastAutoCheck?'Last automatic check '+new Date(s.lastAutoCheck).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'}):'Waiting for the next automatic check'):'Off — use the button above';
 const waiting=s.status.startsWith('Open ')||s.status.startsWith('More than')||s.status.startsWith('Waiting ');
 $('heading').textContent=s.enabled?'Checking your inbox…':s.last_error?'Let’s try that again.':waiting?'Watching your open LinkedIn tab.':s.lastCheck?'Your check is complete.':'Ready when you are.';
 $('status').textContent=s.enabled?(s.job?.kind==='capture_replies'?'Capturing replied conversations. Opening them may mark them read.':s.job?.scroll?'Reading the conversation list and scrolling for more previews.':'Reading the previews already loaded in your inbox.'):s.last_error?'Check the issue below before trying again.':s.lastCheck?.capture?s.status:waiting?s.status:s.lastCheck?'Only loaded previews were checked. Unread conversations stayed unopened.':'Open LinkedIn with your messaging box visible, then check the loaded previews.';
 $('error').textContent=s.last_error||s.syncError||'';$('error').hidden=!$('error').textContent;
 $('rescan').disabled=pending||s.enabled;$('rescan').innerHTML=s.enabled?'Checking…':'Check inbox previews <span>↗</span>';
 $('checkTime').textContent=s.lastCheck?new Date(s.lastCheck.at).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'}):'Not checked yet';
 $('counts').replaceChildren();for(const [label,value] of [['Checked',s.lastCheck?.scanned],['Saved / updated',s.lastCheck?.changed],['Unread',s.lastCheck?.unread]]){const cell=document.createElement('span');cell.textContent=label;const n=document.createElement('strong');n.textContent=value??'—';cell.append(n);$('counts').append(cell);}
 $('resultHelp').textContent=s.lastCheck?.capture?s.status:s.lastCheck?`${s.lastCheck.unread?`${s.lastCheck.unread} unread conversation${s.lastCheck.unread===1?'':'s'} left unopened. `:''}${s.lastCheck.linked} previews linked to contacts. ${s.lastCheck.skipped?`${s.lastCheck.skipped} saved as inbox previews; message links are still missing.`:'Unchanged previews were not uploaded again.'}`:'Counts describe your latest check, not your saved history.';
 $('savedCount').textContent=`${Object.keys(s.contacts).length} contacts · ${s.previewCount||0} inbox previews`;
 $('syncState').textContent=(s.pendingCount||0)?`${s.pendingCount||0} updates waiting to sync`:s.lastSync?'All saved updates synced · '+new Date(s.lastSync).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'}):'No sync yet';
 const unlinked=s.lastCheck?.unlinked||[];$('unlinkedSection').hidden=!unlinked.length;if(initial&&unlinked.some(c=>c.unread))$('unlinkedSection').open=true;$('unlinkedList').replaceChildren();for(const c of unlinked.slice().sort((a,b)=>Number(!!b.unread)-Number(!!a.unread))){const row=document.createElement('div');row.className='preview-row';const name=document.createElement('strong');name.textContent=shortName(c.name)+(c.unread?' · Unread':'');const body=document.createElement('p');body.textContent=c.preview;row.append(name,body);$('unlinkedList').append(row);}
 $('eventLog').replaceChildren();for(const item of s.events.filter(e=>e.version==='2.14.0'&&e.at>=(s.lastCheck?.at||0)).slice(0,5)){const row=document.createElement('p');row.className='event '+(item.level==='error'?'error':'');row.textContent=new Date(item.at).toLocaleTimeString()+' · '+item.text;$('eventLog').append(row);}
 const select=$('contacts'),signature=JSON.stringify(s.contacts);
 if(signature!==contactsSignature){contactsSignature=signature;const previous=select.value;select.replaceChildren();for(const c of Object.values(s.contacts)){const option=document.createElement('option');option.value=c.url;option.textContent=shortName(c.name);select.append(option);}if(s.contacts[previous])select.value=previous;}
 select.onchange=()=>{$('contactName').value=s.contacts[select.value]?.name||'';};if(initial||document.activeElement!==$('contactName'))select.onchange();
}
function showError(e){$('error').textContent=e.message;$('error').hidden=false;}
async function command(message){const r=await chrome.runtime.sendMessage(message);if(r?.error)throw Error(r.error);}
for(const [id,message] of Object.entries({rescan:()=>({type:'rescan',scroll:$('scrollScan').checked}),syncNow:()=>({type:'syncNow'}),start:()=>({type:'configure',token:$('token').value.trim(),ownName:$('ownName').value.trim()}),saveName:()=>({type:'rename',url:$('contacts').value,name:$('contactName').value.trim()})}))$(id).onclick=async()=>{pending=true;$(id).disabled=true;if(id==='rescan'){$('heading').textContent='Checking your inbox…';$('error').hidden=true;}try{await command(message());}catch(e){showError(e);}finally{pending=false;$(id).disabled=false;await render().catch(showError);}};
function download(data,name){const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);}
$('diagnostics').onclick=async()=>{const s=await chrome.runtime.sendMessage({type:'popupState'});download({version:chrome.runtime.getManifest().version,status:s.status,error:s.last_error,sync:s.syncStatus,pending:s.pendingCount||0,lastCheck:s.lastCheck?{...s.lastCheck,unlinked:undefined}:null},'sidekick-diagnostics.json');};
$('export').onclick=async()=>{const s=await chrome.storage.local.get({contacts:{}});download(s.contacts,'outreach-conversations.json');};
const saveAuto=async()=>{try{await command({type:'autoCheck',enabled:$('autoCheck').checked,minutes:Number($('autoMinutes').value)});await render();}catch(e){showError(e);}};
const saveScroll=async()=>{try{await command({type:'scrollScan',enabled:$('scrollScan').checked});await render();}catch(e){showError(e);}};
$('autoCheck').onchange=saveAuto;$('autoMinutes').onchange=saveAuto;$('scrollScan').onchange=saveScroll;
render(true).catch(showError);setInterval(()=>{if(!pending)render().catch(showError);},2000);
