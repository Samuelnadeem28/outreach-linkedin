/* Preview reader: no conversation clicks, scrolling, or navigation. */
(() => {
  const VERSION='2.10.0';
  if(window.__sidekickPreview?.version===VERSION)return;
  if(window.__sidekickPreview?.listener)chrome.runtime.onMessage.removeListener(window.__sidekickPreview.listener);
  const clean=value=>(value||'').replace(/\s+/g,' ').trim();
  const normalize=value=>clean(value).normalize('NFKD').replace(/\p{M}/gu,'').toLocaleLowerCase().replace(/[^\p{L}\p{N}]+/gu,' ').trim();
  const shown=el=>!!el?.getClientRects().length;
  const key=url=>{if(!url?.trim())return '';try{const u=new URL(url,location.origin);return u.origin==='https://www.linkedin.com'?u.pathname.match(/^\/messaging\/thread\/([^/]+)/)?.[1]||'':'';}catch{return '';}};
  const generic=text=>!text||/messaging overlay|press enter|list of conversations|^messaging$|^new message$/i.test(text);
  function messageDate(dayLabel,clock,reference){
    const label=clean(dayLabel).replace(/,/g,'').toLowerCase();
    const anchor=new Date(reference), day=new Date(anchor.getFullYear(),anchor.getMonth(),anchor.getDate());
    let source='calendar_heading';
    if(label==='today'||label==='yesterday'){
      day.setDate(day.getDate()-(label==='yesterday'?1:0));source='relative_day';
    }else if(['sunday','monday','tuesday','wednesday','thursday','friday','saturday'].includes(label)){
      const weekday=['sunday','monday','tuesday','wednesday','thursday','friday','saturday'].indexOf(label);
      day.setDate(day.getDate()-(day.getDay()-weekday+7)%7);source='relative_weekday';
    }else{
      const months=['jan','feb','mar','apr','may','jun','jul','aug','sep','oct','nov','dec'];
      const normalized=label.replace(/^(sunday|monday|tuesday|wednesday|thursday|friday|saturday)\s+/, '');
      const iso=normalized.match(/^(\d{4})-(\d{2})-(\d{2})$/);
      const named=normalized.match(/^([a-z]+)\s+(\d{1,2})(?:\s+(\d{4}))?$/);
      const reversed=normalized.match(/^(\d{1,2})\s+([a-z]+)(?:\s+(\d{4}))?$/);
      const month=iso?Number(iso[2])-1:months.indexOf((named?.[1]||reversed?.[2]||'').slice(0,3));
      const date=Number(iso?.[3]||named?.[2]||reversed?.[1]);
      const year=Number(iso?.[1]||named?.[3]||reversed?.[3]||anchor.getFullYear());
      if(month<0||month>11||!date)return null;
      day.setFullYear(year,month,date);
      if(day.getMonth()!==month||day.getDate()!==date)return null;
      if(!iso&&!named?.[3]&&!reversed?.[3]&&day>anchor){day.setFullYear(year-1);source='inferred_year';if(day.getMonth()!==month||day.getDate()!==date)return null;}
    }
    if(day>anchor)return null;
    const pad=n=>String(n).padStart(2,'0');
    const dayText=`${day.getFullYear()}-${pad(day.getMonth()+1)}-${pad(day.getDate())}`;
    const time=clean(clock).match(/^(\d{1,2}):(\d{2})(?:\s*([ap])\.?m\.?)?$/i);
    if(!time)return {date:dayText,date_source:source};
    let hour=Number(time[1]),minute=Number(time[2]);
    if(minute>59||hour>(time[3]?12:23)||(time[3]&&hour<1))return {date:dayText,date_source:source};
    if(time[3])hour=hour%12+(time[3].toLowerCase()==='p'?12:0);
    day.setHours(hour,minute,0,0);
    if(day.getTime()>reference+60000)return null;
    const offset=-day.getTimezoneOffset(),sign=offset>=0?'+':'-';
    return {date:`${dayText}T${pad(hour)}:${pad(minute)}:00${sign}${pad(Math.floor(Math.abs(offset)/60))}:${pad(Math.abs(offset)%60)}`,date_source:source};
  }
  const snippetSelector='.msg-conversation-card__message-snippet,.msg-conversation-listitem__message-snippet,[data-test-message-snippet],[data-test-conversation-snippet]';
  const titleSelector='.msg-conversation-listitem__participant-names,.msg-conversation-card__participant-names,.msg-conversation-listitem__participant-name,[data-test-conversation-participant-name],h3';
  const rowSelector='.msg-conversation-listitem,.msg-conversation-card,[data-test-conversation-list-item],[role="listitem"],li';
  function rendered(el){
    if(!shown(el))return false;
    for(let node=el;node&&node!==document.documentElement;node=node.parentElement){
      if(node.hidden||node.getAttribute('aria-hidden')==='true')return false;
      const style=getComputedStyle(node);if(style.display==='none'||style.visibility==='hidden')return false;
    }
    return true;
  }
  function unreadState(row,snippet){
    const marked=!!snippet?.matches('[class*="--unread"],[data-unread="true"]')||row.matches('[class*="--unread"],[data-unread="true"]');
    const badges=[...row.querySelectorAll('.notification-badge--show,.notification-badge__count,[data-test-notification-a11y],[aria-label]')];
    let count=0,accessible=false;
    for(const badge of badges){
      if(!shown(badge)||badge.hidden)continue;
      if(badge.matches('.notification-badge--show')&&badge.querySelector('.notification-badge__count,[data-test-notification-a11y]'))continue;
      const text=clean(badge.getAttribute('aria-label')||badge.textContent);
      if(/\b(?:unread|new (?:message|notification))s?\b/i.test(text)){accessible=true;count=Math.max(count,Number(text.match(/\d+/)?.[0]||1));}
      if(badge.matches('.notification-badge__count,.notification-badge--show')&&/^\d+$/.test(text))count=Math.max(count,Number(text));
    }
    return {unread:marked||accessible||count>0,unreadCount:count||(marked||accessible?1:0)};
  }
  function entries(){
    const found=[],elements=new Set();
    // Search the rendered document, not the first inbox container: LinkedIn can
    // keep a hidden inbox/overlay mounted before the active list in DOM order.
    const seeds=document.querySelectorAll(snippetSelector+',.msg-conversation-listitem__link,.msg-conversations-container__convo-item-link,a[href*="/messaging/thread/"]');
    for(const seed of seeds){
      if(!rendered(seed)||seed.closest('.msg-s-message-list-content,.msg-s-message-list__event-list'))continue;
      let row=seed.closest(rowSelector);
      if(!row){
        // Some layouts use plain focusable DIVs rather than links or list items.
        for(let parent=seed;parent&&parent!==document.body;parent=parent.parentElement){
          if(parent.querySelector(titleSelector)&&parent.querySelector(snippetSelector)&&parent.querySelectorAll(snippetSelector).length===1){row=parent;break;}
        }
      }
      if(!row||elements.has(row)||row.querySelectorAll(snippetSelector).length>1)continue;
      const snippet=row.querySelector(snippetSelector);if(!snippet||!rendered(snippet))continue;
      const title=row.querySelector(titleSelector);
      const avatarImage=row.querySelector('img[alt]');
      const name=clean(title?.textContent||avatarImage?.getAttribute('alt')||'');if(generic(name))continue;
      elements.add(row);
      const preview=clean(snippet.textContent);if(!preview)continue;
      const anchor=row.matches('a[href*="/messaging/thread/"]')?row:row.querySelector('a[href*="/messaging/thread/"]');
      const id=key(anchor?.getAttribute('href')||'');let avatar='';try{avatar=new URL(avatarImage?.src||'').pathname;}catch{}
      const rowKey=row.getAttribute('data-conversation-urn')||row.getAttribute('data-entity-urn')||[name,avatar].join('|');
      const legacyKey=[name,avatar,preview].join('|');
      const profile=row.querySelector('a[href*="/in/"]')?.href||'';
      const {unread,unreadCount}=unreadState(row,snippet);
      const time=row.querySelector('time,.msg-conversation-listitem__time-stamp,.msg-conversation-card__time-stamp');
      const dateLabel=clean(time?.textContent||''),absolute=time?.getAttribute('datetime');
      const resolved=absolute&&/^\d{4}-\d{2}-\d{2}/.test(absolute)?{date:absolute}:messageDate(/^(\d{1,2}):/.test(dateLabel)?'today':dateLabel,/^(\d{1,2}):/.test(dateLabel)?dateLabel:'',Date.now());
      const sender=preview.match(/^([^:]+):/);
      const direction=/^You:/i.test(preview)?'outbound':sender&&(normalize(name).split(' ').includes(normalize(sender[1]))||normalize(sender[1])===normalize(name)||normalize(name).startsWith(normalize(sender[1])+' '))?'inbound':'unknown';
      found.push({inbox_rank:found.length,element:row,url:id?'https://www.linkedin.com/messaging/thread/'+id+'/':'',name,preview,rowKey,legacyKey,profile,unread,unreadCount,direction,date:resolved?.date||'',dateLabel});
    }
    return found;
  }
  async function loadedRows(){
    const rows=entries();if(rows.length)return rows;
    // Wait briefly for SPA rendering without reloading, scrolling, or clicking.
    return new Promise(resolve=>{
      let done=false,timer;
      const finish=rows=>{if(done)return;done=true;observer.disconnect();clearTimeout(timer);resolve(rows);};
      const observer=new MutationObserver(()=>{const rows=entries();if(rows.length)finish(rows);});
      observer.observe(document.documentElement,{childList:true,subtree:true,attributes:true,attributeFilter:['class','hidden','style']});
      timer=setTimeout(()=>finish(entries()),1800);
    });
  }

  async function collect(job){
    if(!location.pathname.startsWith('/messaging/'))throw Error('Open the LinkedIn messaging inbox, then check again.');
    const rows=await loadedRows(),found=[],seen=new Set(),unlinked=[];
    for(const row of rows){
      const sender=clean(row.preview.match(/^([^:]+):/)?.[1]);
      const confirmed=(job.confirmedNames||[]).filter(c=>normalize(c.name)===normalize(row.name)||normalize(c.name)===normalize(sender));
      const urls=new Set(confirmed.map(c=>c.url));
      const url=row.url||row.profile||job.knownRows?.[row.rowKey]?.url||job.knownRows?.[row.legacyKey]?.url||(urls.size===1?[...urls][0]:'');
      const {element,rowKey,legacyKey,profile,...entry}=row;
      if(!url){unlinked.push({inbox_rank:row.inbox_rank,preview_key:row.rowKey,date:row.date,dateLabel:row.dateLabel,name:row.name,preview:row.preview,unread:row.unread,unreadCount:row.unreadCount,direction:row.direction});continue;}
      if(seen.has(url))continue;seen.add(url);found.push({...entry,inbox_rank:row.inbox_rank,url,preview_key:row.rowKey});
    }
    if(!rows.length)throw Error('Sidekick could not recognize this inbox layout. Your conversations were left untouched. Export diagnostics from Help so the layout can be checked.');
    return {entries:found,skipped:unlinked.length,scanned:rows.length,unread:rows.filter(r=>r.unread).length,unreadMessages:rows.reduce((n,r)=>n+r.unreadCount,0),unlinked};
  }

  const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  function threadPanel(expected){
    const panels=[...document.querySelectorAll('.msg-thread,.msg-conversation-container,.msg-overlay-conversation-bubble')].filter(rendered);
    return panels.find(panel=>[...panel.querySelectorAll('.msg-thread__link-to-profile,.msg-entity-lockup__entity-title,.msg-overlay-bubble-header__title,.msg-thread__top-controls a[href*="/in/"]')].some(el=>rendered(el)&&normalize(el.textContent)===normalize(expected)));
  }
  function transcript(panel,ownName){
    let sender='',day='',clock='';const messages=[];
    for(const el of panel.querySelectorAll('.msg-s-message-list__time-heading,.msg-s-event-listitem')){
      if(el.matches('.msg-s-message-list__time-heading')){day=clean(el.textContent);continue;}
      const name=clean(el.querySelector('.msg-s-message-group__name')?.textContent);
      if(name)sender=name;
      const stamp=clean(el.querySelector('.msg-s-message-group__timestamp')?.textContent);if(stamp)clock=stamp;
      const text=clean(el.querySelector('.msg-s-event-listitem__body')?.textContent);if(!text)continue;
      const direction=normalize(sender)===normalize(ownName)||/^you$/i.test(sender)?'outbound':sender?'inbound':'unknown';
      const resolved=messageDate(day,clock,Date.now());
      const id=el.getAttribute('data-event-urn')||el.getAttribute('data-urn');
      messages.push({...id?{id}:{},sender,text,direction,date:resolved?.date||'',date_source:resolved?.date_source||'unresolved',date_label:clean(day+' '+clock)});
    }
    return messages;
  }
  async function captureReplies(job){
    if(!clean(job.ownName))throw Error('Save your LinkedIn display name in Sidekick settings before capturing history.');
    const initial=await loadedRows();
    const wanted=initial.filter(r=>{if(job.target)return r.rowKey===job.target;const previous=job.capturedPreviews?.[r.rowKey];return (r.direction==='inbound'||(job.repliedKeys||[]).includes(r.rowKey))&&!(previous&&previous.preview===r.preview&&previous.date===r.date&&previous.dateLabel===r.dateLabel);});
    if(!wanted.length)throw Error('No uncaptured matching reply is loaded. Choose a specific conversation to recapture it, or scroll to more replies and try again.');
    const captured=[],failures=[];
    for(const original of wanted.slice(0,10)){
      try{
        const matches=entries().filter(r=>r.rowKey===original.rowKey);
        if(matches.length!==1)throw Error('The inbox row is missing or ambiguous');
        const row=matches[0];
        if(row.direction!=='inbound'&&row.rowKey!==job.target&&!(job.repliedKeys||[]).includes(row.rowKey))throw Error('Latest preview is no longer an incoming reply; review manually');
        const trigger=row.element.querySelector('.msg-conversation-listitem__link,.msg-conversations-container__convo-item-link,a[href*="/messaging/thread/"],[role="button"]')||row.element;
        trigger.click();
        let panel=null;
        for(let i=0;i<30;i++){await pause(200);panel=threadPanel(row.name);if(panel&&key(location.href)&&panel.querySelector('.msg-s-event-listitem__body'))break;panel=null;}
        if(!panel)throw Error('Could not verify the opened conversation header and message list');
        const url='https://www.linkedin.com/messaging/thread/'+key(location.href)+'/';
        const seen=new Map();let stable=0,previous='',coverage='partial';
        for(let round=0;round<20;round++){
          if(!threadPanel(row.name)||!location.href.startsWith(url))throw Error('Conversation changed during capture');
          for(const m of transcript(panel,job.ownName))seen.set(m.id||JSON.stringify([m.sender,m.text,m.date_label]),m);
          const list=panel.querySelector('.msg-s-message-list-content');
          let scroller=list;
          while(scroller&&scroller!==panel&&scroller.scrollHeight<=scroller.clientHeight+2)scroller=scroller.parentElement;
          const fingerprint=[seen.size,list?.textContent?.slice(0,200)].join('|');
          stable=fingerprint===previous?stable+1:0;previous=fingerprint;
          if(stable>=3){coverage='loaded_history';break;}
          if(!scroller)break;
          scroller.scrollTop=0;scroller.dispatchEvent(new Event('scroll',{bubbles:true}));await pause(450);
        }
        if(!seen.size)throw Error('No messages could be read');
        // Observed history is never labelled complete without evidence of its beginning.
        const messages=[...seen.values()].sort((a,b)=>a.date&&b.date?a.date.localeCompare(b.date):0);
        captured.push({url,name:row.name,preview_key:row.rowKey,preview:row.preview,direction:row.direction,unread:false,date:row.date,dateLabel:row.dateLabel,messages,history_coverage:coverage,captured_at:Date.now()/1000,capture_note:coverage==='loaded_history'?'Captured the history LinkedIn loaded after scrolling back. Older unavailable messages may be missing.':'Partial capture: the history loading limit was reached. Capture again to check for older messages.'});
      }catch(e){failures.push({name:original.name,error:e.message});}
    }
    return {entries:captured,unlinked:[],scanned:wanted.length,unread:0,skipped:0,capture:true,failures,remaining:Math.max(0,wanted.length-10)};
  }
  const listener=(message,sender,reply)=>{
    if(message.type==='previewPing'){reply({version:VERSION});return;}
    if(!['previewCheck','captureReplies'].includes(message.type)||message.version!==VERSION)return;
    (message.type==='captureReplies'?captureReplies:collect)(message.job||{}).then(result=>reply({version:VERSION,result}),e=>reply({version:VERSION,result:{error:e.message}}));
    return true;
  };
  window.__sidekickPreview={version:VERSION,listener};
  chrome.runtime.onMessage.addListener(listener);
})();
