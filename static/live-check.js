(() => {
  const $=id=>document.getElementById(id);
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  let opened=false;
  async function api(path='',data){const r=await fetch('/api/memory/live-check'+path,data?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}:{});const j=await r.json();if(!r.ok)throw Error(j.error||'Live check failed.');return j;}
  async function open(options={}){
    if(opened)return;opened=true;
    const data=options.data||{names:$('names').value,urls:$('urls').value,li_at:$('li_at').value};
    const count=data.urls.split('\n').filter(x=>x.trim()).length;
    const dialog=document.createElement('dialog');dialog.className='review-dialog live-check-dialog';
    dialog.innerHTML=`<div class="review-heading"><div><span class="eyebrow">LIVE CONVERSATION CHECK</span><h2>Check your Outreach list</h2></div><button type="button" class="sk-button" data-close-live>Close</button></div><p class="review-summary">${count} rows from the names and message URLs in Outreach. Uses one Chrome window to check the loaded messages for each recipient. May mark messages read. Sends nothing.</p><div class="live-controls"><button type="button" class="sk-button primary" data-begin-live>Check all ${count} recipients</button><button type="button" class="sk-button" data-stop-live hidden>Stop check</button><label><input type="checkbox" data-full-history> Also load older history</label><details><summary>Your display name, if not saved in Sidekick</summary><label>Your LinkedIn name<input class="inp" data-own-name placeholder="Your full display name"></label></details></div><p class="live-progress" role="status">Ready to check this exact list.</p><progress class="live-meter" max="${count||1}" value="0"></progress><div class="review-rows" data-live-results></div><div class="review-footer"><p>Results are saved as each recipient is checked. The sender checks again before Send.</p><button type="button" class="sk-button" data-review-live disabled>Return to batch review</button></div>`;
    document.body.append(dialog);dialog.showModal();let timer,closed=false,hasRun=false,visibleLimit=40,cursor=0,results=[],startedAt=null,runId='';
    const close=()=>{closed=true;clearTimeout(timer);dialog.close();dialog.remove();opened=false;document.dispatchEvent(new Event('workspace-changed'));};
    dialog.querySelector('[data-close-live]').onclick=close;dialog.oncancel=e=>{e.preventDefault();close();};
    const display=j=>{
      if(closed)return;
      if(j.started_at!==startedAt){results=[];cursor=0;startedAt=j.started_at;}
      runId=j.run_id||'';results.push(...j.results);cursor=j.cursor??j.done;
      hasRun=hasRun||j.running||j.done>0;
      if(hasRun)dialog.querySelector('.review-summary').textContent=`${j.total} recipients in this check. The list was captured when the check started; edits to Outreach apply to the next check. Opening conversations may mark them read. Sends nothing.`;
      dialog.querySelector('[data-begin-live]').disabled=j.running;
      dialog.querySelector('[data-stop-live]').hidden=!j.running;
      dialog.querySelector('[data-review-live]').disabled=j.running||!j.done;
      dialog.querySelector('[data-close-live]').textContent=j.running?'Close · check continues':'Close';
      const unresolved=results.filter(r=>r.status==='needs_check').length;
      dialog.querySelector('.live-progress').textContent=j.error|| (j.running?`${j.done} / ${j.total} checked · Checking ${j.current||'LinkedIn session'}…`:hasRun?`${j.stopped?'Stopped':'Finished'} · ${j.done} / ${j.total} checked · ${unresolved} need review`:'Ready to check this exact list.');
      dialog.querySelector('progress').max=j.total||count||1;dialog.querySelector('progress').value=j.done;
      const labels={new:'New',no_reply:'Previously contacted',replied:'Replied',dnc:'Opted out',needs_check:'Needs checking'};
      dialog.querySelector('[data-live-results]').innerHTML=results.slice(-visibleLimit).map(r=>`<article class="review-row"><div><h3>${esc(r.name)}</h3><span class="status-pill ${esc(r.status)}">${esc(labels[r.status]||r.status)}</span></div><p>${esc(r.reason)}</p></article>`).join('');
    };
    const poll=async()=>{try{const j=await api("?after="+cursor+"&run_id="+encodeURIComponent(runId));display(j);if(!closed&&j.running)timer=setTimeout(poll,1500);}catch(e){if(!closed){dialog.querySelector('.live-progress').textContent=e.message;timer=setTimeout(poll,4000);}}};
    dialog.querySelector('[data-begin-live]').onclick=async e=>{e.currentTarget.disabled=true;try{const cookie=(data.li_at||'').trim();if(!cookie||/\s/.test(cookie))throw Error('Add a valid li_at session cookie in Outreach \u2192 LinkedIn session first.');clearTimeout(timer);cursor=0;results=[];startedAt=null;const j=await api('',{...data,li_at:cookie,full_history:dialog.querySelector('[data-full-history]').checked,own_name:dialog.querySelector('[data-own-name]').value.trim()});hasRun=true;display(j);timer=setTimeout(poll,750);}catch(error){dialog.querySelector('.live-progress').textContent=error.message;e.currentTarget.disabled=false;}};
    dialog.querySelector('[data-stop-live]').onclick=async e=>{e.currentTarget.disabled=true;try{await api('/stop',{});dialog.querySelector('.live-progress').textContent='Stopping after the current page finishes loading…';}catch(error){dialog.querySelector('.live-progress').textContent=error.message;}finally{e.currentTarget.disabled=false;}};
    dialog.querySelector('[data-review-live]').onclick=()=>{close();if(options.onComplete)options.onComplete();else $('dmForm').requestSubmit();};
    await poll();
  }
  window.LiveCheck={open};
  $('checkOutreachList').onclick=()=>open();
})();
