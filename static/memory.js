(() => {
  const $ = id => document.getElementById(id);
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const labels = {new:'Not contacted',no_reply:'Awaiting reply',replied:'Replied',dnc:'Do not contact',needs_check:'Needs a check'};
  let contacts = [], selected = '', busy = false;
  const due = c => c.status === 'no_reply' && c.due > 0 && c.due <= Date.now()/1000;
  const date = t => t ? new Date(t*1000).toLocaleString([], {month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}) : 'Not recorded';
  const initials = name => (name || '?').split(/\s+/).slice(0,2).map(x => x[0]).join('').toUpperCase();
  async function api(path='', data) {
    const response = await fetch('/api/memory'+path, data ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)} : {});
    const result = await response.json(); if (!response.ok) throw Error(result.error || 'Request failed'); return result;
  }
  function action(id, fn) { $(id).onclick = async () => { const b=$(id); b.disabled=true; try { await fn(); } catch(e) { $('memoryError').textContent=e.message; } finally { b.disabled=false; } }; }
  function navigate(view) { document.querySelector(`[data-view="${view}"]`).click(); }
  function rows() { const q=$('memorySearch').value.toLowerCase(), filter=$('memoryFilter').value; return contacts.filter(c => (filter==='all'||(filter==='due'?due(c):c.status===filter)) && `${c.name} ${c.summary||''} ${c.action||''}`.toLowerCase().includes(q)).sort((a,b)=>Number(due(b))-Number(due(a))||(b.updated||0)-(a.updated||0)); }
  function renderList() {
    const filtered=rows(),scrollTop=$('memoryContacts').scrollTop;$('conversationCount').textContent=`${filtered.length} conversations · ${contacts.filter(due).length} due for follow-up`; $('memoryContacts').innerHTML=filtered.length ? filtered.map(c=>`<button type="button" class="conversation-row ${selected===c.url?'selected':''}" data-contact="${escape(c.url)}"><span class="avatar">${escape(initials(c.name))}</span><span class="conversation-copy"><strong>${escape(c.name||'Unnamed contact')}</strong><span>${escape(c.summary||c.messages?.at(-1)?.text||'No conversation captured yet')}</span><small>${escape(labels[c.status]||c.status)}${due(c)?' · Due now':''}</small></span><span class="row-chevron">›</span></button>`).join('') : '<div class="empty-state"><h3>No conversations here yet</h3><p>Use your Outreach targets, paste sheet rows, or enable Sidekick. Your contacts stay in this app.</p></div>';
    $('memoryContacts').scrollTop=scrollTop;
    $('memoryContacts').querySelectorAll('[data-contact]').forEach(b=>b.onclick=()=>{selected=b.dataset.contact;renderList();renderDetail();});
  }
  function renderDetail() {
    const c=contacts.find(c=>c.url===selected);if(!c)return;
    const d=c.due?new Date(c.due*1000):null;if(d)d.setMinutes(d.getMinutes()-d.getTimezoneOffset());
    $('contactDetail').innerHTML=`<div class="detail-heading"><span class="avatar large">${escape(initials(c.name))}</span><div><h3>${escape(c.name||'Unnamed contact')}</h3><span class="status-pill ${c.status}">${escape(labels[c.status]||c.status)}</span></div></div><div class="detail-meta"><span>Last sent<strong>${date(c.last_sent)}</strong></span><span>Last checked<strong>${date(c.checked)}</strong></span></div><h4>Conversation summary</h4><p>${escape(c.summary||(c.summary_pending?'Summary queued for Gemini.':'No summary yet. Capture this conversation or request a summary below.'))}</p><div class="next-step"><span class="eyebrow">NEXT STEP</span><p>${escape(c.action||(c.status==='dnc'?'Do not send outreach to this contact.':c.status==='replied'?'Read their reply and continue personally.':due(c)?'Review your follow-up message, then prepare a due batch.':'Set a reminder for your next follow-up.'))}</p></div><div class="detail-actions"><a class="sk-button" target="_blank" rel="noopener" href="${escape(c.url)}">Open LinkedIn ↗</a><button type="button" class="sk-button" id="summarizeContact">Summarize</button></div><label class="detail-label">Next reminder<input class="inp" id="contactDue" type="datetime-local" value="${d?d.toISOString().slice(0,16):''}"></label><button type="button" class="sk-button" id="saveReminder">Save reminder</button><details class="detail-edit"><summary>Edit contact</summary><label>Name<input id="editContactName" class="inp" value="${escape(c.name)}"></label><label>LinkedIn URL<input id="editContactUrl" class="inp" value="${escape(c.url)}"></label><button type="button" class="sk-button" id="saveContact">Save changes</button></details><details class="transcript"><summary>Conversation history · ${c.messages?.length||0} messages</summary>${(c.messages||[]).map(m=>`<div class="message-bubble ${m.direction==='outbound'?'outbound':''}"><small>${escape(m.sender||m.direction||'Unknown sender')}</small><p>${escape(m.text)}</p></div>`).join('')}</details><button type="button" class="sk-button danger" id="protectContact">${c.status==='dnc'?'Clear Do Not Contact':'Mark Do Not Contact'}</button>`;
    action('summarizeContact',async()=>{await api('/summarize',{url:c.url});await refresh(true);});
    action('saveReminder',async()=>{await api('/contact',{url:c.url,due:$('contactDue').value?new Date($('contactDue').value).getTime()/1000:0});$('memoryError').textContent='Reminder saved';await refresh(true);});
    action('saveContact',async()=>{const url=$('editContactUrl').value.trim(), name=$('editContactName').value.trim();await api('/contact',{url:c.url,name});if(url!==c.url){await api('/contact',{url:c.url,new_url:url});selected=url;}await refresh(true);});
    action('protectContact',async()=>{if(c.status==='dnc'&&!confirm('Clear this contact’s opt-out protection?'))return;await api('/contact',{url:c.url,status:c.status==='dnc'?'replied':'dnc'});await refresh(true);});
  }
  function renderDashboard(monitor) {
    $('todaySummary').textContent=`${contacts.filter(due).length} follow-ups due · ${contacts.filter(c=>c.status==='replied').length} conversations with replies`;
    const metrics=[['Contacts',contacts.length,'In this workspace'],['Due',contacts.filter(due).length,'Follow-ups to review'],['Replied',contacts.filter(c=>c.status==='replied').length,'Conversation in progress'],['Do not contact',contacts.filter(c=>c.status==='dnc').length,'Sending blocked']];
    $('memoryStats').innerHTML=metrics.map(([label,value,hint])=>`<div class="metric-card"><span>${label}</span><strong>${value}</strong><small>${hint}</small></div>`).join('');
    const stale=!monitor.synced||Date.now()/1000-monitor.synced>100;
    $('monitorBadge').textContent=stale?'Offline':'Connected';$('monitorBadge').className='status-pill '+(stale?'':'connected');
    $('monitorState').textContent=monitor.status||'Waiting for the extension';
    $('monitorMetrics').innerHTML=`<span>Discovered<strong>${monitor.discovered||0}</strong></span><span>Captured<strong>${monitor.captured||0}</strong></span><span>Queued<strong>${monitor.queued||0}</strong></span><span>Failed<strong>${monitor.failed||0}</strong></span>`;
    $('scanEvents').innerHTML=(monitor.events||[]).map(e=>`<div class="activity-row"><span>${escape(e.text)}</span><time>${date(e.at/1000)}</time></div>`).join('')||'<p class="subtle">No scan events received yet.</p>';
    $('monitorHelp').textContent=monitor.last_error||(!contacts.length?'A sync connection alone does not mean conversations were captured. Use Outreach targets now, or connect the extension and start a scan.':`Last sync: ${date(monitor.synced)}. ${stale?'Open Chrome and enable Sidekick to resume.':'New observations appear automatically.'}`);
    const next=contacts.filter(c=>due(c)||c.status==='replied'||c.status==='needs_check').slice(0,5);
    $('nextActions').innerHTML=next.length?next.map(c=>`<button type="button" class="priority-row" data-next="${escape(c.url)}"><span class="avatar">${escape(initials(c.name))}</span><span><strong>${escape(c.name)}</strong><small>${due(c)?'Follow-up due':c.status==='replied'?'New reply to review':'Check sender identity'}</small></span><span>↗</span></button>`).join(''):'<div class="empty-state compact"><h3>No pending actions</h3><p>Replies and due reminders will appear here.</p></div>';
    $('nextActions').querySelectorAll('[data-next]').forEach(b=>b.onclick=()=>{selected=b.dataset.next;navigate('followups');renderList();renderDetail();});
    $('recentActivity').innerHTML=contacts.slice().sort((a,b)=>(b.updated||0)-(a.updated||0)).slice(0,8).map(c=>`<div class="activity-row"><span class="activity-dot"></span><span><strong>${escape(c.name)}</strong> · ${escape(labels[c.status]||c.status)}</span><time>${date(c.updated)}</time></div>`).join('')||'<p class="subtle">Activity appears as you add contacts, scrape conversations and send outreach.</p>';
  }
  async function refresh(detail=false) {if(busy)return;busy=true;try{const j=await api();contacts=j.contacts;renderDashboard(j.monitor);renderList();if(detail)renderDetail();}finally{busy=false;}}
  async function importText(csv){const j=await api('/import',{csv});$('memoryError').textContent=`${j.imported} rows imported. Existing reply and opt-out protections were preserved.`;await refresh(true);}
  action('addMemory',async()=>{await api('/contact',{url:$('memoryUrl').value.trim(),name:$('memoryName').value.trim()});selected=$('memoryUrl').value.trim();await refresh(true);});
  action('copyTargets',async()=>{const names=$('names').value.split('\n'),urls=$('urls').value.split('\n');if(names.length!==urls.length)throw Error('Names and URLs must have the same number of rows.');await api('/targets',{rows:urls.map((url,i)=>({name:names[i].trim(),url:url.trim()})).filter(c=>c.url)});await refresh();});
  action('importPaste',()=>importText($('sheetPaste').value));
  $('memoryImport').onchange=async()=>{try{if($('memoryImport').files[0])await importText(await $('memoryImport').files[0].text());}catch(e){$('memoryError').textContent=e.message;}};
  action('pairMemory',async()=>{$('pairToken').textContent=(await api('/pair')).token;});
  action('scanFromApp',async()=>{await api('/command',{action:'rescan'});$('monitorHelp').textContent='Scan requested. The extension will pick it up on its next sync.';});
  action('pauseFromApp',async()=>{await api('/command',{action:'pause'});$('monitorHelp').textContent='Pause requested. Waiting for the extension to acknowledge it.';});
  action('refreshMemory',()=>refresh(true));action('dashboardFollowups',()=>navigate('followups'));
  action('dueBatch',()=>{const list=contacts.filter(due);if(!list.length)throw Error('No unanswered contacts are due yet. Add a reminder to set the next follow-up date.');$('names').value=list.map(c=>c.name).join('\n');$('urls').value=list.map(c=>c.url).join('\n');window.followupBatch=true;navigate('setup');alert(`${list.length} due contacts prepared. Your existing follow-up slots will be used. Press Start when ready.`);});
  $('memorySearch').oninput=renderList;$('memoryFilter').onchange=renderList;
  ['names','urls'].forEach(id=>$(id).addEventListener('input',()=>window.followupBatch=false));
  document.querySelectorAll('[data-view="dashboard"],[data-view="followups"]').forEach(b=>b.addEventListener('click',()=>refresh().catch(e=>$('memoryError').textContent=e.message)));
  setInterval(()=>{if(!document.hidden&&!$('contactDetail').contains(document.activeElement))refresh().catch(()=>{});},15000);
  (async()=>{const names=$('names').value.split('\n'),urls=$('urls').value.split('\n');if(names.length===urls.length){const rows=urls.map((url,i)=>({url:url.trim(),name:names[i].trim()})).filter(c=>c.url&&c.name);if(rows.length)await api('/targets',{rows});}await refresh();})().catch(e=>$('memoryError').textContent=e.message);
})();
