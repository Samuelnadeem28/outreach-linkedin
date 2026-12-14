(() => {
  const $ = id => document.getElementById(id);
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const labels = {new:'Not contacted',no_reply:'Awaiting reply',replied:'Replied',dnc:'Do not contact',needs_check:'Needs a check'};
  let workflowState = {}, inboxPreviews = [], contacts = [], selected = '', detailFor = '', busy = false, pendingDetail = false, limit = 80, revision = "", searchTimer;
  const displayName=c=>(c.name||'Unnamed contact').split(/\s+Status is\s+/i)[0].trim();
  const iso=d=>`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
  const firstDay=c=>[...(c.sent_dates||[]),c.first_sent_date].filter(Boolean).sort()[0]||'';
  const dayLabel=d=>d?new Date(d+'T12:00:00').toLocaleDateString([],{month:'short',day:'numeric',year:'numeric'}):'Not recorded';
  const calendarDays=c=>$('calendarMode').value==='all'?(c.sent_dates||[]):firstDay(c)?[firstDay(c)]:[];
  const cohort=c=>!$('batchDate').value||($('dateBasis').value==='sent'?calendarDays(c):[(workflowState[c.url]?.latest_date||'').slice(0,10)]).includes($('batchDate').value);
  const delivery=c=>c.delivery==='seen'?'Seen by recipient':c.delivery==='sent'?'Sent · no seen receipt':'No read receipt recorded for your last message';
  document.querySelector('.dashboard-grid').insertAdjacentHTML('afterend',`<article class="card outreach-calendar"><div class="section-heading"><div><span class="eyebrow">OUTREACH HISTORY</span><h3>When conversations began</h3></div><div class="calendar-options"><select id="calendarMode" aria-label="Calendar activity"><option value="first">First outreach</option><option value="all">All sends</option></select><select id="calendarYear" aria-label="Calendar year"></select></div></div><p class="subtle">First outreach uses the earliest recorded sending day. Select a day to see those contacts.</p><div class="calendar-scroll"><div id="calendarMonths" class="calendar-months"></div><div id="outreachCalendar" class="heatmap" aria-label="Outreach activity calendar"></div></div><div class="calendar-footer"><span id="calendarSummary"></span><span class="calendar-key">Less <i></i><i></i><i></i><i></i> More</span></div><div id="batchInsight" class="batch-insight"></div></article>`);
  $('memorySearch').closest('.followup-toolbar').insertAdjacentHTML('afterend',`<div class="batch-toolbar"><label><select id="dateBasis" aria-label="Filter date type"><option value="message">Latest message day</option><option value="sent">Sending day</option></select> <input id="batchDate" type="date" class="inp"></label><button type="button" id="clearBatch" class="sk-button">All dates</button><span id="batchSummary" role="status"></span></div>`);
  $('secondaryTools').append($('copyTargets'));
  $('secondaryTools').insertAdjacentHTML('beforeend','<button type="button" id="resetWorkspace" class="sk-button">Reset workspace…</button>');
  $('memoryFilter').insertAdjacentHTML('beforeend','<option value="seen">Seen by recipient</option><option value="sent">Sent · no seen receipt</option><option value="uncaptured">Needs a link</option>');
  $('memoryContacts').closest('.conversation-layout').insertAdjacentHTML('afterend','<article class="card" id="inboxPreviewPanel" hidden><div class="section-heading"><h3>Inbox previews</h3><span id="inboxPreviewCount" class="subtle"></span></div><p class="subtle">These conversations were read from the inbox list. Their message links and full history are not available yet; they are excluded from sending batches.</p><div id="inboxPreviewRows"></div></article>');
  function renderInboxPreviews(previews=inboxPreviews){
    const query=$('memorySearch').value.trim().toLocaleLowerCase();
    previews=previews.filter(c=>!c.reply_seen&&c.direction!=='inbound');
    const visible=previews.filter(c=>(!query||`${c.name} ${c.preview}`.toLocaleLowerCase().includes(query))&&(!$('batchDate').value||($('dateBasis').value==='message'&&(c.date||'').slice(0,10)===$('batchDate').value))).sort((a,b)=>(Date.parse(b.date)||0)-(Date.parse(a.date)||0)||(a.name||'').localeCompare(b.name||''));
    $('inboxPreviewPanel').hidden=true;
    $('inboxPreviewCount').textContent=visible.length+' of '+previews.length+' saved without message links';
    $('inboxPreviewRows').innerHTML=visible.map(c=>`<div class="preview-lead"><div><strong>${escape(c.name)}</strong><small>${c.direction==='inbound'?'Incoming reply':c.direction==='outbound'?'Latest message from you':'Sender needs review'}${c.unread?' · Unread':''}${c.dateLabel?' · '+escape(c.dateLabel):''}</small></div><p>${escape(c.preview)}</p></div>`).join('');
  }
  const lastDirection = c => (c.messages?.at(-1)?.direction) || c.preview_direction || '';
  const repliedLive = c => c.status==='replied' || !!c.reply_seen || lastDirection(c)==='inbound';
  const due = c => !c.preview_only && c.status === 'no_reply' && !repliedLive(c) && c.due > 0 && c.due <= Date.now()/1000;
  const rowNext = c => { const label=repliedLive(c)?'Reply':due(c)?'Follow up':c.preview_only?'Link':c.status==='no_reply'?'Awaiting':c.status==='new'?'Opener':c.status==='dnc'?'Blocked':'Review'; return `<span class="row-next ${escape(c.status)}${due(c)?' due':''}">${label}</span>`; };
  const rowReason = c => repliedLive(c)?'They replied — answer personally':due(c)?'Follow-up due '+date(c.due):c.status==='dnc'?'Do not contact this person':c.preview_only?'Inbox preview — link it before outreach':c.status==='no_reply'?'Awaiting their reply':'Not contacted yet';
  const date = t => t ? new Date(t*1000).toLocaleString([], {month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}) : 'Not recorded';
  const initials = name => (name || '?').split(/\s+/).slice(0,2).map(x => x[0]).join('').toUpperCase();
  async function api(path='', data) {
    const response = await fetch('/api/memory'+path, data ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)} : {});
    const result = await response.json(); if (!response.ok) throw Error(result.error || 'Request failed'); return result;
  }
  function action(id, fn) { $(id).onclick = async () => { const b=$(id); b.disabled=true; try { await fn(); } catch(e) { $('memoryError').textContent=e.message; } finally { b.disabled=false; } }; }
  function navigate(view) { document.querySelector(`[data-view="${view}"]`).click(); }
  $('relationshipStage').onchange=()=>{limit=80;renderList();};
  function rows() { const q=$('memorySearch').value.toLowerCase(), filter=$('memoryFilter').value; return contacts.filter(c => (!$('relationshipStage').value||workflowState[c.url]?.stage===$('relationshipStage').value) && cohort(c) && (filter==='all'||(filter==='due'?due(c):filter==='replied'?repliedLive(c):filter==='no_reply'?(!c.preview_only&&c.status==='no_reply'&&!repliedLive(c)):filter==='seen'||filter==='sent'?c.delivery===filter:filter==='uncaptured'?c.preview_only:c.status===filter)) && `${c.name} ${c.summary||''} ${c.action||''}`.toLowerCase().includes(q)).sort((a,b)=>(workflowState[b.url]?.latest_date||'').slice(0,10).localeCompare((workflowState[a.url]?.latest_date||'').slice(0,10))||(workflowState[a.url]?.inbox_rank??Infinity)-(workflowState[b.url]?.inbox_rank??Infinity)||(workflowState[b.url]?.latest_at||0)-(workflowState[a.url]?.latest_at||0)||displayName(a).localeCompare(displayName(b))); }
  function renderFollowupSummary(){
    const el=$('followupSummary'); if(!el)return;
    const active=$('memoryFilter').value, total=Math.max(1,contacts.length);
    const replied=contacts.filter(repliedLive).length;
    const dueNow=contacts.filter(due).length;
    const awaiting=contacts.filter(c=>!c.preview_only&&c.status==='no_reply'&&!repliedLive(c)).length;
    const needsLink=contacts.filter(c=>c.preview_only).length;
    const cards=[
      {key:'replied',label:'Replies',hint:'Answer personally',icon:'reply',tone:'green',value:replied},
      {key:'due',label:'Due now',hint:'Follow-ups ready',icon:'clock',tone:'amber',value:dueNow},
      {key:'no_reply',label:'Awaiting reply',hint:'Sent, no answer yet',icon:'send',tone:'blue',value:awaiting},
      {key:'uncaptured',label:'Needs a link',hint:'Inbox previews',icon:'link',tone:'slate',value:needsLink},
      {key:'all',label:'All conversations',hint:'Full saved history',icon:'users',tone:'neutral',value:contacts.length},
    ];
    el.innerHTML=cards.map(c=>`<button type="button" class="fu-kpi tone-${c.tone}${active===c.key?' on':''}" data-summary-filter="${c.key}" aria-pressed="${active===c.key}"><span class="fu-kpi-icon">${window.ico?window.ico(c.icon):''}</span><span class="fu-kpi-copy"><strong>${c.value.toLocaleString()}</strong><span>${c.label}</span><small>${c.hint}</small></span><span class="fu-kpi-bar"><i style="width:${Math.max(2,Math.round(c.value/total*100))}%"></i></span></button>`).join('');
    el.querySelectorAll('[data-summary-filter]').forEach(b=>b.onclick=()=>{$('memoryFilter').value=b.dataset.summaryFilter;limit=80;renderList();});
  }
  const BUCKETS=[
    {key:'reply',label:'Reply personally',tone:'green',test:c=>repliedLive(c)},
    {key:'due',label:'Due now',tone:'amber',test:c=>due(c)},
    {key:'link',label:'Needs a link',tone:'slate',test:c=>c.preview_only},
    {key:'awaiting',label:'Awaiting reply',tone:'blue',test:c=>c.status==='no_reply'},
    {key:'new',label:'Not contacted',tone:'violet',test:c=>c.status==='new'},
    {key:'blocked',label:'Do not contact',tone:'red',test:c=>c.status==='dnc'},
    {key:'other',label:'Review',tone:'neutral',test:()=>true},
  ];
  const rowTone=c=>repliedLive(c)?'green':due(c)?'amber':c.preview_only?'slate':c.status==='no_reply'?'blue':c.status==='new'?'violet':c.status==='dnc'?'red':'neutral';
  function rowHtml(c){
    const stage=workflowState[c.url]?.stage||'Connected';
    const latest=workflowState[c.url]?.latest_date?`Latest ${dayLabel(workflowState[c.url].latest_date.slice(0,10))}`:'';
    const first=firstDay(c)?`First sent ${dayLabel(firstDay(c))}`:'';
    const snippet=workflowState[c.url]?.latest_text||c.preview||c.summary||c.messages?.at(-1)?.text||'No conversation captured yet';
    return `<button type="button" class="conversation-row tone-${rowTone(c)} ${selected===c.url?'selected':''}" data-contact="${escape(c.url)}" title="${escape(rowReason(c))}"><span class="fu-avatar">${escape(initials(displayName(c)))}${c.unread?'<i class="fu-unread"></i>':''}</span><span class="conversation-copy"><span class="row-top"><strong>${escape(displayName(c))}</strong>${rowNext(c)}</span><span class="row-snippet">${escape(snippet)}</span><span class="row-meta"><span class="fu-stage">${escape(stage)}</span>${latest?`<span>${escape(latest)}</span>`:''}${first?`<span>${escape(first)}</span>`:''}${c.preview_only?'<span>Preview only</span>':''}</span></span><span class="fu-chevron">›</span></button>`;
  }
  function renderList() {
    const filtered=rows(),scrollTop=$('memoryContacts').scrollTop;
    if(!filtered.some(c=>c.url===selected))selected=filtered[0]?.url||'';
    const replyTotal=contacts.filter(repliedLive).length,dueTotal=contacts.filter(due).length;
    $('conversationCount').textContent=`${filtered.length.toLocaleString()} conversation${filtered.length===1?'':'s'} · ${dueTotal.toLocaleString()} need follow-up · ${replyTotal.toLocaleString()} repl${replyTotal===1?'y':'ies'}`;
    const shown=filtered.slice(0,limit);
    const buckets=new Map(BUCKETS.map(b=>[b.key,[]]));
    for(const c of shown){const b=BUCKETS.find(x=>x.test(c))||BUCKETS[BUCKETS.length-1];buckets.get(b.key).push(c);}
    const groups=BUCKETS.map(b=>({...b,items:buckets.get(b.key)})).filter(g=>g.items.length);
    let html='';
    if(!shown.length){
      html='<div class="fu-list-empty"><span class="fu-empty-icon">'+(window.ico?window.ico('search'):'')+'</span><h3>No matches</h3><p>Try another status, stage or search term.</p><button type="button" class="sk-button" id="fuClearFilters">Clear filters</button></div>';
    }else if(groups.length===1){
      html=groups[0].items.map(rowHtml).join('');
    }else{
      html=groups.map(g=>`<div class="fu-group"><span class="fu-group-dot tone-${g.tone}"></span>${escape(g.label)}<b>${g.items.length}</b></div>`+g.items.map(rowHtml).join('')).join('');
    }
    $('memoryContacts').innerHTML=html;
    if(!selected){
      $('contactDetail').innerHTML='<div class="fu-empty"><span class="fu-empty-icon">'+(window.ico?window.ico('inbox'):'')+'</span><h3>Choose a conversation</h3><p>Their history, next step and reminder will appear here.</p><button type="button" class="sk-button" data-go-filter="all">Show all conversations</button></div>';
      detailFor='';
    }
    const clear=$('fuClearFilters');if(clear)clear.onclick=()=>{$('memorySearch').value='';$('memoryFilter').value='all';$('relationshipStage').value='';$('batchDate').value='';limit=80;renderList();renderInboxPreviews();renderCalendar();};
    if(filtered.length>limit){$('memoryContacts').insertAdjacentHTML('beforeend',`<button type="button" class="sk-button load-more" id="moreContacts">Show 80 more · ${(filtered.length-limit).toLocaleString()} remaining</button>`);$('moreContacts').onclick=()=>{limit+=80;renderList();};}
    $('batchSummary').textContent=`${filtered.length.toLocaleString()} contacts · ${filtered.filter(due).length} due · newest messages first`;
    $('fuListCount').textContent=`${shown.length.toLocaleString()} of ${filtered.length.toLocaleString()} shown`;
    $('memoryContacts').scrollTop=scrollTop;
    $('memoryContacts').querySelectorAll('[data-contact]').forEach(b=>b.onclick=()=>{selected=b.dataset.contact;renderList();if(matchMedia('(max-width:900px)').matches)$('contactDetail').scrollIntoView({block:'start'});});
    renderFollowupSummary();
    if(selected&&detailFor!==selected)renderDetail().catch(e=>{$('memoryError').textContent=e.message;});
  }
  async function renderDetail() {
    const url=selected;if(!url)return;let c;try{c=await api('/detail?url='+encodeURIComponent(url));}catch(e){$('memoryError').textContent=e.message;return;}if(selected!==url)return;detailFor=url;
    if(c.preview_only){
      $('contactDetail').innerHTML=`<div class="detail-heading"><span class="avatar large">${escape(initials(c.name))}</span><div><h3>${escape(c.name)}</h3><span class="status-pill ${escape(c.status)}">${escape(labels[c.status])}</span></div></div><h4>Latest inbox preview</h4><p>${escape(c.preview)}</p><div class="next-step"><span class="eyebrow">AUTOMATED OUTREACH BLOCKED</span><p>${c.status==='replied'||c.status==='dnc'?'A reply or opt-out is recorded. Automatic outreach is blocked.':'No verified message link is available. Link this preview to a conversation before preparing outreach.'}</p></div><h4>Conversation history</h4><p>Not captured yet. Keep this person's row loaded in your LinkedIn inbox, then capture it below. Opening the conversation may mark it read.</p>${['replied','dnc'].includes(c.status)?'<button type="button" class="sk-button primary" id="captureReply">Capture this replied conversation</button>':'<button type="button" class="sk-button primary" id="scanPreviewLink">Check previews now</button><p class="subtle">Keep their row visible in your LinkedIn inbox. Checking previews never opens the conversation.</p>'}`;
      if($('captureReply'))action('captureReply',async()=>{await api('/command',{action:'capture_replies',preview_key:c.preview_key});$('memoryError').textContent='Capture requested. Keep the LinkedIn inbox open; this conversation may be marked read.';});if($('scanPreviewLink'))action('scanPreviewLink',async()=>{await api('/command',{action:'rescan'});$('memoryError').textContent='Preview check requested. Keep the LinkedIn inbox open; no conversation will be opened.';});window.Workspace.detail(c);return;
    }
    const d=c.due?new Date(c.due*1000):null;if(d)d.setMinutes(d.getMinutes()-d.getTimezoneOffset());
    $('contactDetail').innerHTML=`<div class="detail-heading"><span class="avatar large">${escape(initials(displayName(c)))}</span><div><h3>${escape(displayName(c))}</h3><span class="status-pill ${c.status}">${escape(labels[c.status]||c.status)}</span></div></div><div class="detail-meta"><span>First recorded send<strong>${c.first_sent&&iso(new Date(c.first_sent*1000))===firstDay(c)?date(c.first_sent):escape(dayLabel(firstDay(c)))}</strong></span><span>Latest send<strong>${date(c.last_sent)}</strong></span><span>Next reminder<strong>${c.status==='no_reply'?date(c.due):'Personal follow-up'}</strong></span></div><p class="receipt-status">${c.unread?'Unread on LinkedIn · ':''}${escape(delivery(c))}</p><h4>${c.preview?'Latest inbox preview':'Conversation summary'}</h4><p>${escape((c.preview||c.summary)||(c.summary_pending?'Request a summary when needed.':'No summary yet. Capture this conversation or request a summary below.'))}</p>${c.summary&&!c.summary.startsWith('Inbox preview:')?`<h4>Conversation summary</h4><p>${escape(c.summary)}</p>`:''}<div class="next-step"><span class="eyebrow">NEXT STEP</span><p>${escape(c.status==='dnc'?'Do not send outreach to this contact.':c.status==='replied'?'Read their reply and continue personally.':c.action||(due(c)?'Review your follow-up message, then prepare a due batch.':'Set a reminder for your next follow-up.'))}</p></div><div class="detail-actions"><a class="sk-button primary" target="_blank" rel="noopener" href="${escape(c.url)}">${c.status==='replied'||c.reply_seen?'Reply on LinkedIn ↗':due(c)?'Follow up on LinkedIn ↗':'Open LinkedIn ↗'}</a><button type="button" class="sk-button" id="summarizeContact">Summarize</button></div><label class="detail-label">Next reminder<input class="inp" id="contactDue" type="datetime-local" value="${d?d.toISOString().slice(0,16):''}"></label><button type="button" class="sk-button" id="saveReminder">Save reminder</button><details class="detail-edit"><summary>Edit contact</summary><label>Name<input id="editContactName" class="inp" value="${escape(displayName(c))}"></label><label>LinkedIn URL<input id="editContactUrl" class="inp" value="${escape(c.url)}"></label><button type="button" class="sk-button" id="saveContact">Save changes</button></details><p class="subtle">${escape(c.capture_note||'History includes only messages captured so far.')}</p><details class="transcript"><summary>Conversation history · ${c.messages?.length||0} messages</summary>${(c.messages||[]).map(m=>`<div class="message-bubble ${m.direction==='outbound'?'outbound':''}"><small>${escape(m.sender||m.direction||'Unknown sender')} · ${escape(m.date_label||m.date||'Date unknown')}</small><p>${escape(m.text)}</p></div>`).join('')}</details><button type="button" class="sk-button danger" id="protectContact">${c.status==='dnc'?'Clear Do Not Contact':'Mark Do Not Contact'}</button>`;
    window.Workspace.detail(c);
    const duplicates=contacts.filter(other=>other.url!==c.url&&other.name?.trim().toLowerCase()===c.name?.trim().toLowerCase());
    if(duplicates.length){$('contactDetail').insertAdjacentHTML('beforeend',`<details class="duplicate-review"><summary>${duplicates.length} other record(s) with this name</summary><p>Merge only if these are the same person. Reply and opt-out protections are retained.</p><select class="inp" id="mergeOther">${duplicates.map(other=>`<option value="${escape(other.url)}">${escape(other.url)} · ${escape(labels[other.status])}</option>`).join('')}</select><button type="button" class="sk-button" id="mergeContact">Merge into this contact</button></details>`);action('mergeContact',async()=>{if(!confirm('Merge these records as the same person?'))return;await api('/merge',{url:c.url,other:$('mergeOther').value});await refresh(true);});}
    if(['replied','dnc'].includes(c.status)&&c.preview_keys?.length){$('summarizeContact').insertAdjacentHTML('afterend','<button type="button" class="sk-button" id="captureLinkedReply">Capture history (marks read)</button>');action('captureLinkedReply',async()=>{await api('/command',{action:'capture_replies',preview_key:c.preview_keys[0]});$('memoryError').textContent='History capture requested. Keep this conversation loaded in your inbox.';});}
    action('summarizeContact',async()=>{await api('/summarize',{url:c.url});await refresh(true);});
    action('saveReminder',async()=>{await api('/contact',{url:c.url,due:$('contactDue').value?new Date($('contactDue').value).getTime()/1000:0});$('memoryError').textContent='Reminder saved';await refresh(true);});
    action('saveContact',async()=>{const url=$('editContactUrl').value.trim(), name=$('editContactName').value.trim();await api('/contact',{url:c.url,name});if(url!==c.url){await api('/contact',{url:c.url,new_url:url});selected=url;}await refresh(true);});
    action('protectContact',async()=>{if(c.status==='dnc'&&!confirm('Clear this contact’s opt-out protection?'))return;await api('/contact',{url:c.url,status:c.status==='dnc'?'replied':'dnc'});await refresh(true);});
  }
  function renderCalendar(){
    const years=new Set([new Date().getFullYear()]);for(const c of contacts)for(const day of calendarDays(c))years.add(Number(day.slice(0,4)));
    const picker=$('calendarYear'),previous=picker.value;picker.innerHTML=[...years].sort((a,b)=>b-a).map(y=>`<option>${y}</option>`).join('');picker.value=previous&&years.has(Number(previous))?previous:String(new Date().getFullYear());
    const year=Number(picker.value),counts=new Map();for(const c of contacts)for(const day of new Set(calendarDays(c)))counts.set(day,(counts.get(day)||0)+1);
    const peak=Math.max(1,...counts.values()),start=new Date(year,0,1),end=new Date(year,11,31);let html='',total=0,activeDays=0;
    for(let i=0;i<start.getDay();i++)html+='<span></span>';
    for(let d=new Date(start);d<=end;d.setDate(d.getDate()+1)){const day=iso(d),n=counts.get(day)||0;total+=n;if(n)activeDays++;const label=dayLabel(day)+': '+n+' contacts';html+=`<button type="button" class="heatmap-day level-${n?Math.max(1,Math.ceil(n/peak*4)):0}" data-day="${day}" aria-label="${escape(label)}" title="${escape(label)}" aria-pressed="${$('batchDate').value===day}"></button>`;}
    $('outreachCalendar').innerHTML=html;
    $('calendarMonths').innerHTML=Array.from({length:12},(_,m)=>{const d=new Date(year,m,1),week=Math.floor((Math.round((d-start)/86400000)+start.getDay())/7)+1;return `<span style="grid-column:${week}/span 4">${d.toLocaleDateString([],{month:'short'})}</span>`;}).join('');
    $('calendarSummary').textContent=`${total} ${$('calendarMode').value==='first'?'first outreaches':'contact sending days'} · ${activeDays} active days`;
    $('batchInsight').textContent=$('batchDate').value?`${dayLabel($('batchDate').value)} · ${contacts.filter(cohort).length} contacts · ${contacts.filter(c=>cohort(c)&&due(c)).length} due`:`${contacts.filter(c=>!firstDay(c)).length} contacts have no sending date yet. Add known dates through a sheet import.`;
    $('outreachCalendar').querySelectorAll('[data-day]').forEach(b=>b.onclick=()=>{$('dateBasis').value='sent';$('batchDate').value=b.dataset.day;$('memoryFilter').value='all';limit=80;renderCalendar();renderList();navigate('followups');});
  }
  function renderDashboard(monitor) {
    monitor=monitor||{};
    $('pauseFromApp').hidden=!monitor.enabled;
    const stale=!monitor.synced||Date.now()/1000-monitor.synced>100;
    $('monitorBadge').textContent=(stale?'Disconnected':monitor.enabled?'Checking':'Ready')+(monitor.version?' · '+monitor.version:'');$('monitorBadge').className='status-pill '+(stale?'':'connected');
    $('monitorState').textContent=monitor.status||'Waiting for the extension';
    $('monitorMetrics').innerHTML=monitor.last_check?`<span>Checked<strong>${monitor.last_check.scanned}</strong></span><span>Updated<strong>${monitor.last_check.changed}</strong></span><span>Unread<strong>${monitor.last_check.unread}</strong></span><span>Need a link<strong>${monitor.last_check.skipped}</strong></span>`:'<p class="subtle">Your next preview check will appear here.</p>';
    $('scanEvents').innerHTML=(monitor.events||[]).filter(e=>!monitor.last_check||e.at>=monitor.last_check.at).map(e=>`<div class="activity-row"><span>${escape(e.text)}</span><time>${date(e.at/1000)}</time></div>`).join('')||'<p class="subtle">No scan events received yet.</p>';
    $('monitorHelp').textContent=monitor.last_error||(monitor.pending?`${monitor.pending} saved updates are syncing automatically. Last connection: ${date(monitor.synced)}.`:`Last sync: ${date(monitor.synced)}. Open your inbox to refresh previews.`);
    $('recentActivity').innerHTML=contacts.slice().sort((a,b)=>(b.updated||0)-(a.updated||0)).slice(0,8).map(c=>`<div class="activity-row"><span class="activity-dot"></span><span><strong>${escape(displayName(c))}</strong> · ${escape(labels[c.status]||c.status)}</span><time>${date(c.updated)}</time></div>`).join('')||'<p class="subtle">Activity appears as you add contacts, scrape conversations and send outreach.</p>';
  }
  async function refresh(detail=false) {
    if(busy){pendingDetail=pendingDetail||detail;return;}
    busy=true;
    try {
      const j=await api('?workspace=1');
      const leads=j.workspace??await window.Workspace.load();
      const nextContacts=j.contacts||[];
      if(nextContacts.some(c=>!leads[c.url]||!Array.isArray(leads[c.url].attention)))throw Error('Relationship data is incomplete. Restart run.bat, then refresh this page.');
      const nextRevision=j.revision??JSON.stringify([nextContacts,j.previews,leads]);
      const changed=nextRevision!==revision;
      workflowState=window.Workspace.accept(leads);contacts=nextContacts;inboxPreviews=j.previews||[];
      if(selected.startsWith('preview:')&&!contacts.some(c=>c.url===selected)){const linked=contacts.find(c=>c.preview_keys?.includes(selected.slice(8)));if(linked){selected=linked.url;detail=true;}}
      renderDashboard(j.monitor);
      if(changed||detail){renderInboxPreviews();$('inboxPreviewPanel').hidden=true;renderCalendar();detailFor='';renderList();window.Workspace.render(contacts,inboxPreviews);}
      revision=nextRevision;
      $('dashboardNotice').hidden=true;
      if(detail)await renderDetail();
    } catch(e) {
      $('dashboardNotice').hidden=false;
      $('dashboardNotice').textContent='Dashboard could not refresh. '+e.message;
      if(!revision){$('todaySummary').textContent='Your saved relationships have not loaded yet.';$('attentionCount').textContent='Unavailable';$('nextActions').textContent='Refresh after restarting the app. No empty counts have been assumed.';}
      throw e;
    } finally{busy=false;if(pendingDetail){pendingDetail=false;refresh(true).catch(e=>$('memoryError').textContent=e.message);}}
  }
  async function importText(csv){const j=await api('/import',{csv});$('memoryError').textContent=`${j.imported} rows accepted · ${j.unique_contacts??''} saved contacts · ${j.rejected?.length||0} rejected. ${j.invalid_dates?j.invalid_dates+' dates could not be read. Use DD/MM/YY. ':''}Reply and opt-out protections preserved.${j.rejected?.length?' Rejected rows: '+j.rejected.slice(0,25).map(r=>r.row+' ('+r.reason+')').join(', '):''}`;await refresh(true);}
  action('addMemory',async()=>{await api('/contact',{url:$('memoryUrl').value.trim(),name:$('memoryName').value.trim()});selected=$('memoryUrl').value.trim();await refresh(true);});
  action('copyTargets',async()=>{const names=$('names').value.split('\n'),urls=$('urls').value.split('\n');if(names.length!==urls.length)throw Error('Names and URLs must have the same number of rows.');await api('/targets',{rows:urls.map((url,i)=>({name:names[i].trim(),url:url.trim()})).filter(c=>c.url)});await refresh();});
  action('importPaste',()=>importText($('sheetPaste').value));
  $('memoryImport').onchange=async()=>{try{if($('memoryImport').files[0])await importText(await $('memoryImport').files[0].text());}catch(e){$('memoryError').textContent=e.message;}};
  action('pairMemory',async()=>{$('pairToken').textContent=(await api('/pair')).token;});
  action('scanFromApp',async()=>{await api('/command',{action:'rescan'});$('monitorHelp').textContent='Scan requested. The extension will pick it up on its next sync.';});
  action('pauseFromApp',async()=>{await api('/command',{action:'pause'});$('monitorHelp').textContent='Pause requested. Waiting for the extension to acknowledge it.';});
  $('secondaryTools').insertAdjacentHTML('beforeend','<button type="button" id="captureReplies" class="sk-button">Capture replied conversations (marks read)</button>');
  action('captureReplies',async()=>{await api('/command',{action:'capture_replies'});$('memoryError').textContent='Capturing loaded replied conversations. They may be marked read; no messages will be sent.';});
  action('refreshMemory',()=>refresh(true));action('dashboardFollowups',()=>navigate('followups'));
  action('fuScan',async()=>{await api('/command',{action:'rescan'});$('memoryError').textContent='Preview check requested. Keep your LinkedIn inbox open; no conversation will be opened.';});
  action('dashboardScan',async()=>{await api('/command',{action:'rescan'});$('dashboardNotice').hidden=false;$('dashboardNotice').textContent='Preview check requested. Keep your LinkedIn inbox open; no conversation will be opened.';});
  document.addEventListener('click',e=>{const b=e.target.closest('[data-go-filter]');if(!b)return;$('memoryFilter').value=b.dataset.goFilter;limit=80;renderList();});
  action('dueBatch',()=>{const list=rows().filter(c=>due(c)&&workflowState[c.url]?.stage!=='Nurture'&&!c.pending_delivery);if(!list.length)throw Error('No unanswered contacts are due yet. Add a reminder to set the next follow-up date.');$('names').value=list.map(c=>c.name).join('\n');$('urls').value=list.map(c=>c.url).join('\n');window.followupBatch=true;navigate('setup');$('memoryError').textContent=`${list.length} due contacts prepared. Review the batch to start.`;});
  $('memorySearch').oninput=()=>{clearTimeout(searchTimer);searchTimer=setTimeout(()=>{limit=80;renderList();renderInboxPreviews();},150);};$('memoryFilter').onchange=()=>{limit=80;renderList();};
  $('dateBasis').onchange=$('batchDate').onchange=()=>{limit=80;renderList();renderInboxPreviews();renderCalendar();};$('clearBatch').onclick=()=>{$('batchDate').value='';renderList();renderInboxPreviews();renderCalendar();};$('calendarYear').onchange=renderCalendar;$('calendarMode').onchange=()=>{renderCalendar();renderList();};
  document.querySelectorAll('[data-quick-filter]').forEach(b=>b.onclick=()=>{$('memoryFilter').value=b.dataset.quickFilter;limit=80;renderList();});
  action('resetWorkspace',async()=>{if(prompt('Back up and clear this workspace? Reply and opt-out protections remain archived. Type RESET to continue.')!=='RESET')return;const result=await api('/reset',{confirm:'RESET'});selected='';$('contactDetail').innerHTML='<div class="empty-state"><h3>Select a conversation</h3></div>';$('memoryError').textContent='Backup saved: '+result.backup;await refresh();});
  action('addCheckUrls',async()=>{const r=await api('/message-urls',{text:$('messageUrls').value,sent_date:$('messageUrlsDate').value});$('messageUrlsFeedback').textContent=`${r.queued} message links saved. Review older conversations manually.`;await refresh();});
  ['names','urls'].forEach(id=>$(id).addEventListener('input',()=>window.followupBatch=false));
  document.querySelectorAll('[data-view="dashboard"],[data-view="followups"]').forEach(b=>b.addEventListener('click',()=>refresh().catch(e=>$('memoryError').textContent=e.message)));
  // Live refresh that never fights the person using the page: pause while an
  // input/textarea/select has focus, while a dialog is open, or when the tab is
  // hidden. Refresh immediately when the tab becomes visible again.
  const editing=()=>{const a=document.activeElement;return !!a&&(a.matches('input,textarea,select')||a.isContentEditable)&&!a.closest('dialog');};
  setInterval(()=>{if(!document.hidden&&!editing()&&!document.querySelector('dialog[open]'))refresh().catch(()=>{});},8000);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden&&!editing())refresh().catch(()=>{});});
  document.addEventListener('workspace-changed',()=>refresh(true).catch(e=>$('memoryError').textContent=e.message));
  document.addEventListener('workspace-open',e=>{selected=e.detail;$('memorySearch').value='';$('memoryFilter').value='all';$('relationshipStage').value='';$('batchDate').value='';navigate('followups');renderList();renderDetail();});
  document.addEventListener('workspace-stage',e=>{$('relationshipStage').value=e.detail;$('memoryFilter').value='all';$('batchDate').value='';$('memorySearch').value='';navigate('followups');renderList();});
  document.addEventListener('workspace-filter',e=>{$('relationshipStage').value='';$('memoryFilter').value=e.detail;$('batchDate').value='';$('memorySearch').value='';limit=80;navigate('followups');renderList();});
  const calendar=document.querySelector('.outreach-calendar');const fold=document.createElement('details');fold.className='history-fold';fold.innerHTML='<summary>Sending history <span>Calendar and first-contact dates</span></summary>';calendar.before(fold);fold.append(calendar);
  refresh().catch(e=>$('memoryError').textContent=e.message);
})();
