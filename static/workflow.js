/* Relationship planning and an explicit, exact-message batch review. */
(() => {
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const $ = id => document.getElementById(id);
  const humanDate=value=>{const d=new Date(value.length===10?value+'T12:00:00':value);return Number.isNaN(d.getTime())?value:d.toLocaleDateString([],{month:'short',day:'numeric',year:'numeric'});};
  const stages = ['Connected','Conversation started','Qualified','Call arranged','Opportunity','Nurture'];
  let current = {}, reviewPending = false, attentionLimit=40;
  async function api(path, data) {
    const r = await fetch('/api/memory/'+path, {signal:AbortSignal.timeout(20000),...(data ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)} : {})});
    const j = await r.json(); if(!r.ok)throw Error(j.error || 'Could not save. Try again.'); return j;
  }
  function open(url) { document.dispatchEvent(new CustomEvent('workspace-open',{detail:url})); }
  async function save(button, data) {
    button.disabled = true;
    try { await api('workflow',data); document.dispatchEvent(new Event('workspace-changed')); }
    catch(e) { $('memoryError').textContent=e.message; }
    finally { button.disabled=false; }
  }
  function detail(c) {
    const w = current[c.url]; if(!w)return;
    const el = document.createElement('section');el.className='relationship-editor';
    const active = w.promises.filter(p=>!['dismissed','done'].includes(p.status));
    el.innerHTML=`<div class="relationship-title"><h4>Relationship</h4><span>${w.stage_manual?'Set by you':'From conversation history'}</span></div><label class="sr-only" for="leadStage">Relationship stage</label><select id="leadStage" class="inp">${stages.map(s=>`<option ${w.stage===s?'selected':''}>${esc(s)}</option>`).join('')}</select>${w.stage_suggestion?`<div class="stage-suggestion"><span>Suggested: ${esc(w.stage_suggestion)}<small>${esc(w.stage_reason)}</small></span><button type="button" class="sk-button" data-stage-accept>Apply</button></div>`:''}<div class="reply-tools">${w.reply_pending?'<button type="button" class="sk-button" data-handled>Mark reply handled</button>':''}${w.snoozed_until?`<span>Snoozed until ${esc(w.snoozed_until)}</span><button type="button" class="sk-button" data-unsnooze>Bring back</button>`:'<label>Snooze attention until<input type="date" class="inp" data-snooze-date></label><button type="button" class="sk-button" data-snooze>Snooze</button>'}</div><div class="relationship-title"><h4>Promises & reminders</h4><span>${active.length} open</span></div>${active.length?active.map(p=>`<div class="promise-item" data-promise="${esc(p.id)}"><div class="promise-label">${p.status==='confirmed'?'Reminder saved':'Suggestion · review first'}</div><blockquote>${esc(p.quote)}</blockquote><small>${esc(p.source==='preview'?'Inbox preview':'Captured message')}${p.source_date?' · '+esc(humanDate(p.source_date)):' · Date unknown'}</small><p class="subtle">${esc(p.status==='confirmed'?'':p.date_note||'')}</p>${p.status==='confirmed'?`<div class="promise-actions"><span>Due ${esc(humanDate(p.due))}</span><button type="button" class="sk-button" data-done>Mark done</button></div>`:`<div class="promise-actions"><label>Remind me on<input type="date" class="inp" value="${esc(p.suggested_date)}" data-promise-date></label><button type="button" class="sk-button" data-confirm>Save reminder</button><button type="button" class="text-button" data-dismiss>Dismiss</button></div>`}</div>`).join(''):'<p class="quiet-empty">No open promises. Suggestions appear when a captured message contains a commitment or a request to reconnect.</p>'}`;
    const heading=$('contactDetail').querySelector('.detail-heading'); heading.after(el);
    el.querySelector('#leadStage').onchange=e=>save(e.target,{url:c.url,action:'stage',stage:e.target.value});
    el.querySelector('[data-stage-accept]')?.addEventListener('click',e=>save(e.currentTarget,{url:c.url,action:'stage',stage:w.stage_suggestion}));
    el.querySelector('[data-handled]')?.addEventListener('click',e=>save(e.currentTarget,{url:c.url,action:'handled'}));
    el.querySelector('[data-unsnooze]')?.addEventListener('click',e=>save(e.currentTarget,{url:c.url,action:'unsnooze'}));
    el.querySelector('[data-snooze]')?.addEventListener('click',e=>save(e.currentTarget,{url:c.url,action:'snooze',date:el.querySelector('[data-snooze-date]').value}));
    el.querySelectorAll('[data-promise]').forEach(row=>{
      for(const [selector,status] of [['[data-confirm]','confirmed'],['[data-dismiss]','dismissed'],['[data-done]','done']])row.querySelector(selector)?.addEventListener('click',e=>save(e.currentTarget,{url:c.url,action:'promise',id:row.dataset.promise,status,date:row.querySelector('[data-promise-date]')?.value}));
    });
  }
  function render(contacts,previews=[]) {
    const queue=contacts.flatMap(c=>(current[c.url]?.attention||[]).map(a=>({...a,url:c.url,name:c.name,stage:current[c.url].stage})));
    const nowSeconds=Date.now()/1000;
    const liveInbound=c=>c.reply_seen||(c.messages?.at(-1)?.direction||c.preview_direction||'')==='inbound';
    const dueCount=contacts.filter(c=>!c.preview_only&&c.status==='no_reply'&&!liveInbound(c)&&c.due>0&&c.due<=nowSeconds).length;
    const navDue=document.getElementById('navFollowups');
    if(navDue)navDue.textContent=dueCount;
    // Inbox previews with no verified message link cannot be messaged yet. Show
    // them in the same queue so they are not silently forgotten.
    for(const c of contacts){
      if(!c.preview_only||queue.some(a=>a.url===c.url))continue;
      queue.push({kind:'link',reason:'Inbox preview saved without a message link. Link it before outreach.',priority:3,at:c.updated||0,url:c.url,name:c.name,stage:current[c.url]?.stage||'Connected'});
    }
    queue.sort((a,b)=>a.priority-b.priority||Number(!a.at)-Number(!b.at)||(a.kind==='reply'?(b.at||0)-(a.at||0):(a.at||0)-(b.at||0))||a.name.localeCompare(b.name));
    const groups=[
      {kind:'reply',label:'Reply personally',hint:'They replied. Answer as yourself.',mark:'↩',items:queue.filter(a=>a.kind==='reply')},
      {kind:'followup',label:'Follow up',hint:'Due reminders, promises and follow-ups.',mark:'◷',items:queue.filter(a=>['promise','reminder','followup'].includes(a.kind))},
      {kind:'link',label:'Link inbox previews',hint:'Saved from the inbox list, but no message link yet.',mark:'⌁',items:queue.filter(a=>a.kind==='link')},
    ];
    $('todaySummary').textContent=queue.length?`${new Set(queue.map(a=>a.url)).size} people need attention. Replies first, then due follow-ups.`:'Nothing due in saved history. Check visible previews for recent replies.';
    const rowHtml=a=>{
      const when=a.date?humanDate(a.date):a.at?new Date(a.at*1000).toLocaleDateString([],{month:'short',day:'numeric',year:'numeric'}):'Date unknown';
      const linkedin=/^https?:/i.test(a.url)?`<a class="sk-button mini" href="${esc(a.url)}" target="_blank" rel="noopener">LinkedIn ↗</a>`:'';
      return `<div class="action-row"><button type="button" class="action-main" data-open="${esc(a.url)}"><strong>${esc(a.name)}</strong><span>${esc(a.reason)}</span><small>${esc(when)} · ${esc(a.stage)}</small></button><div class="action-buttons"><button type="button" class="sk-button mini" data-open="${esc(a.url)}">Open</button>${linkedin}</div></div>`;
    };
    const visible=queue.slice(0,attentionLimit);
    $('nextActions').innerHTML=visible.length?groups.map(g=>{
      const rows=g.items.filter(a=>visible.includes(a));
      if(!rows.length)return '';
      const groupAction=g.kind==='followup'&&dueCount?'<button type="button" class="sk-button mini" data-due-batch>Prepare due batch</button>':g.kind==='link'?'<button type="button" class="sk-button mini" data-scan>Check previews</button>':'';
      return `<section class="action-group"><div class="action-group-head"><span class="attention-mark ${g.kind}">${g.mark}</span><div><h4>${g.label} <b>${g.items.length}</b></h4><p>${g.hint}</p></div>${groupAction}</div>${rows.map(rowHtml).join('')}</section>`;
    }).join(''):'<div class="quiet-empty spacious"><strong>Nothing needs you right now.</strong><p>Recent replies and due follow-ups will appear here. Check visible previews to refresh.</p></div>';
    if(queue.length>attentionLimit){$('nextActions').insertAdjacentHTML('beforeend',`<button type="button" class="sk-button load-more" id="moreAttention">Show 40 more · ${queue.length-attentionLimit} remaining</button>`);$('moreAttention').onclick=()=>{attentionLimit+=40;render(contacts,previews);};}
    $('nextActions').querySelectorAll('[data-open]').forEach(b=>b.onclick=()=>open(b.dataset.open));
    $('nextActions').querySelectorAll('[data-due-batch]').forEach(b=>b.onclick=()=>document.getElementById('dueBatch')?.click());
    $('nextActions').querySelectorAll('[data-scan]').forEach(b=>b.onclick=()=>document.getElementById('scanFromApp')?.click());
    const replyCount=queue.filter(a=>a.kind==='reply').length;
    $('attentionCount').textContent=queue.length+' actions · replies first, then due follow-ups';
    const stats=[
      ['replied',replyCount,'Replies waiting','Read and answer personally','reply','green'],
      ['due',dueCount,'Follow-ups due','Reminders that have come due','clock','amber'],
      ['no_reply',contacts.filter(c=>!c.preview_only&&c.status==='no_reply'&&!liveInbound(c)).length,'Awaiting reply','You reached out; no reply yet','send','blue'],
      ['new',contacts.filter(c=>c.status==='new').length,'Not contacted','Ready for an opener','sparkles','violet'],
      ['uncaptured',contacts.filter(c=>c.preview_only).length,'Needs a link','Previews without a message link','link','slate'],
      [null,contacts.length,'Saved conversations','History available for outreach','users','neutral'],
    ];
    const icon=name=>window.ico?window.ico(name):'';
    const total=Math.max(1,contacts.length);
    $('memoryStats').innerHTML=stats.map(([filter,count,label,help,iconName,tone])=>filter
      ?`<button type="button" class="fu-kpi tone-${tone}" data-stat-filter="${filter}"><span class="fu-kpi-icon">${icon(iconName)}</span><span class="fu-kpi-copy"><strong>${count.toLocaleString()}</strong><span>${label}</span><small>${help}</small></span><span class="fu-kpi-bar"><i style="width:${Math.max(2,Math.round(count/total*100))}%"></i></span></button>`
      :`<div class="fu-kpi tone-${tone}"><span class="fu-kpi-icon">${icon(iconName)}</span><span class="fu-kpi-copy"><strong>${count.toLocaleString()}</strong><span>${label}</span><small>${help}</small></span><span class="fu-kpi-bar"><i style="width:100%"></i></span></div>`).join('');
    $('memoryStats').querySelectorAll('[data-stat-filter]').forEach(b=>b.onclick=()=>document.dispatchEvent(new CustomEvent('workspace-filter',{detail:b.dataset.statFilter})));
    const stageCounts=stages.map(s=>contacts.filter(c=>current[c.url]?.stage===s).length);
    const stagePeak=Math.max(1,...stageCounts);
    $('relationshipPipeline').innerHTML=stages.map((s,i)=>{
      const count=stageCounts[i];
      return `<button type="button" class="pipe-stage tone-${i}" data-stage="${esc(s)}"><span class="stage-label">${esc(s)}</span><strong>${count}</strong><span class="pipe-bar"><i style="width:${count?Math.max(5,Math.round(count/stagePeak*100)):0}%"></i></span></button>`;
    }).join('');
    $('relationshipPipeline').querySelectorAll('[data-stage]').forEach(b=>b.onclick=()=>document.dispatchEvent(new CustomEvent('workspace-stage',{detail:b.dataset.stage})));
  }
  async function review(data) {
    if(reviewPending)return null;reviewPending=true;
    const dialog=document.createElement('dialog');dialog.className='review-dialog';
    dialog.innerHTML=`<div class="review-heading"><div><span class="eyebrow">BATCH REVIEW</span><h2>Ready to send?</h2></div><button type="button" class="sk-button" data-close>Cancel</button></div><p class="review-summary" role="status">Matching recipients with saved history…</p><div class="batch-review-counts"></div><div class="review-live-action"><button type="button" class="sk-button" data-check-needed disabled>Check unresolved recipients</button><details><summary>Check the whole list first</summary><p>Optional extra pass. Opens conversations and may mark them read. Each recipient is checked again during sending.</p><button type="button" class="sk-button" data-check-all disabled>Check all on LinkedIn</button></details></div><div class="review-toolbar"><label class="sr-only" for="batchReviewSearch">Find a recipient</label><input id="batchReviewSearch" class="inp" type="search" placeholder="Find a recipient or reason…"><select aria-label="Show recipients" data-review-filter><option value="ready">Ready to send</option><option value="held">Held / skipped</option><option value="all">All recipients</option></select></div><div class="review-rows"></div><div class="review-pagination"></div><div class="review-footer"><p>Recipient, reply, draft and delivery checks run for every send.</p><button type="button" class="sk-button primary" data-start disabled>Start batch</button></div>`;
    document.body.append(dialog);dialog.showModal();
    return new Promise(resolve=>{
      let result,settled=false,page=0,loading=false;const pageSize=40;
      const finish=value=>{if(settled)return;settled=true;dialog.close();dialog.remove();reviewPending=false;resolve(value);};
      dialog.querySelector('[data-close]').onclick=()=>finish(null);dialog.oncancel=e=>{e.preventDefault();finish(null);};
      dialog.querySelector('[data-start]').onclick=()=>finish(result?.review_id||null);
      const labels={new:'New contact',no_reply:'Follow-up',replied:'Replied',dnc:'Opted out',needs_check:'Check needed'};
      function renderRows(){
        if(!result)return;
        const query=dialog.querySelector('input[type="search"]').value.trim().toLowerCase(),filter=dialog.querySelector('[data-review-filter]').value;
        const rows=result.rows.filter(r=>(filter==='all'||(filter==='ready'?r.eligible:!r.eligible))&&`${r.name} ${r.matched_name} ${r.reason}`.toLowerCase().includes(query));
        const pages=Math.max(1,Math.ceil(rows.length/pageSize));page=Math.min(page,pages-1);
        dialog.querySelector('.review-rows').innerHTML=rows.length?rows.slice(page*pageSize,(page+1)*pageSize).map(r=>`<article class="review-row compact-review"><div><h3>${esc(r.matched_name||r.name)}</h3><span class="status-pill ${esc(r.status)}">${r.requires_live_check?'Verify follow-up':labels[r.status]||esc(r.status)}</span></div><p>${esc(r.reason)}</p>${r.checked_at?`<small>Last history check: ${esc(new Date(r.checked_at*1000).toLocaleString())}</small>`:''}${r.messages.length?`<details class="review-copy"><summary>${r.kind==='opener'?'Opener':'Follow-up'} · ${r.messages.length} message${r.messages.length===1?'':'s'} · ${esc(r.messages[0].slice(0,64))}${r.messages[0].length>64?'…':''}</summary>${r.messages.map((m,i)=>`<div class="review-message"><small>Message ${i+1}</small><p>${esc(m)}</p></div>`).join('')}</details>`:'<span class="review-held">Held from this batch</span>'}</article>`).join(''):'<p class="quiet-empty">No recipients match this view.</p>';
        dialog.querySelector('.review-pagination').innerHTML=`<span>${rows.length? page*pageSize+1:0}–${Math.min((page+1)*pageSize,rows.length)} of ${rows.length}</span><button class="sk-button" type="button" data-prev ${page===0?'disabled':''}>Previous</button><button class="sk-button" type="button" data-next ${page===pages-1?'disabled':''}>Next</button>`;
        dialog.querySelector('[data-prev]').onclick=()=>{page--;renderRows();};dialog.querySelector('[data-next]').onclick=()=>{page++;renderRows();};
        dialog.querySelector('.review-rows').scrollTop=0;
      }
      dialog.querySelector('input[type="search"]').oninput=()=>{page=0;renderRows();};dialog.querySelector('[data-review-filter]').onchange=()=>{page=0;renderRows();};
      async function loadReview(){
        if(loading||settled)return;loading=true;dialog.querySelector('[data-start]').disabled=true;
        try{
          const {li_at,...safe}=data;const j=await api('review',safe);if(settled)return;result=j;
          const held=j.rows.length-j.eligible,needed=j.rows.filter(r=>r.status==='needs_check'),openers=j.rows.filter(r=>r.eligible&&r.kind==='opener').length,followups=j.rows.filter(r=>r.eligible&&r.kind==='follow-up').length;
          dialog.querySelector('.review-summary').textContent=`${j.eligible} ready · ${held} held · ${j.rows.length} total. Sending uses one live check per recipient, plus a final reply check.`;
          dialog.querySelector('.batch-review-counts').innerHTML=`<span><strong>${openers}</strong> openers</span><span><strong>${followups}</strong> follow-ups</span><span><strong>${needed.length}</strong> unresolved</span><span><strong>${held}</strong> held</span>`;
          dialog.querySelector('[data-check-needed]').disabled=!needed.length;dialog.querySelector('[data-check-needed]').textContent=`Check ${needed.length} unresolved recipient${needed.length===1?'':'s'}`;
          dialog.querySelector('[data-check-all]').disabled=false;
          const start=dialog.querySelector('[data-start]');start.disabled=!j.eligible;start.textContent=`Start ${j.eligible} recipient${j.eligible===1?'':'s'}`;renderRows();
        }catch(e){if(!settled)dialog.querySelector('.review-summary').textContent=e.message;}
        finally{loading=false;}
      }
      function live(rows){
        if(!rows.length||!window.LiveCheck)return;
        window.LiveCheck.open({data:{names:rows.map(r=>r.name).join('\n'),urls:rows.map(r=>r.url).join('\n'),li_at:data.li_at},onComplete:loadReview});
      }
      dialog.querySelector('[data-check-needed]').onclick=()=>live(result?.rows.filter(r=>r.status==='needs_check')||[]);
      dialog.querySelector('[data-check-all]').onclick=()=>live(result?.rows||[]);
      loadReview();
    });
  }
  window.Workspace={accept(leads){current=leads;return current;},async load(){const j=await api('workspace');if(!j.leads||typeof j.leads!=='object')throw Error('Relationship data unavailable. Restart run.bat.');return j.leads;},detail,render,review};
})();
