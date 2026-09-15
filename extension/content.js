/* Collector: explicit jobs, never inferred from the current LinkedIn URL. */
(() => {
  if(window.__outreachCollectorV21)return;window.__outreachCollectorV21=true;
  let active=null,finished=null;
  const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  const clean=value=>(value||'').replace(/\s+/g,' ').trim();
  const shown=el=>!!el?.getClientRects().length;
  const key=url=>{if(!url)return '';try{return new URL(url,location.href).pathname.match(/^\/messaging\/thread\/([^/]+)/)?.[1]||'';}catch{return '';}};
  const visible=(root,selector)=>[...root.querySelectorAll(selector)].find(shown);
  const generic=text=>!text||/messaging overlay|press enter|list of conversations|^messaging$|^new message$/i.test(text);
  const tell=message=>chrome.runtime.sendMessage(message);
  function current(job){return active?.id===job.id;}
  function assertSession(){if(/\/login|\/checkpoint|\/authwall/.test(location.pathname)||document.querySelector('input[name="session_key"]'))throw Object.assign(Error('LinkedIn sign-in is required. Open the scan tab and sign in, then resume.'),{login:true});}
  async function progress(job,text){if(current(job))await tell({type:'progress',jobId:job.id,text}).catch(()=>{});}
  function entries(){
    const found=[];const elements=new Set();
    const selector='.msg-conversation-listitem__link,.msg-conversations-container__convo-item-link,a[href*="/messaging/thread/"]';
    const inbox=document.querySelector('.msg-conversations-container')||document;
    for(const element of inbox.querySelectorAll(selector)){
      if(!shown(element))continue;
      const clickTarget=element.closest('.msg-conversation-listitem__link,.msg-conversations-container__convo-item-link')||element;
      if(elements.has(clickTarget))continue;elements.add(clickTarget);
      const row=clickTarget.closest('.msg-conversation-listitem,.msg-conversation-card,li')||clickTarget;
      const title=row.querySelector('.msg-conversation-listitem__participant-names,.msg-conversation-card__participant-names,.msg-conversation-listitem__participant-name,h3');
      const name=clean(title?.textContent||clickTarget.getAttribute('aria-label')||'');if(generic(name))continue;
      const preview=clean(row.querySelector('.msg-conversation-card__message-snippet')?.textContent||'');
      const anchor=clickTarget.matches('a[href]')?clickTarget:row.querySelector('a[href*="/messaging/thread/"]');
      const id=key(anchor?.href||'');let avatar='';try{avatar=new URL(row.querySelector('img')?.src||'').pathname;}catch{}
      const rowKey=row.getAttribute('data-conversation-urn')||row.getAttribute('data-entity-urn')||[name,avatar,preview].join('|');
      found.push({url:id?'https://www.linkedin.com/messaging/thread/'+id+'/':'',name,preview,rowKey,element:clickTarget});
    }
    return found;
  }
  function scrollContainer(){
    const list=visible(document,'.msg-conversations-container__conversations-list,.msg-conversations-container__convo-list,.msg-conversations-container');
    if(!list)return null;
    const candidates=[list,...list.querySelectorAll('ul,div')];let parent=list.parentElement;
    for(let i=0;parent&&i<3;i++,parent=parent.parentElement)candidates.push(parent);
    return candidates.find(el=>shown(el)&&el.scrollHeight>el.clientHeight+10&&/auto|scroll/.test(getComputedStyle(el).overflowY))||list;
  }
  async function openRow(job,row){
    if(!row.element.isConnected)return null;
    const beforeUrl=location.href;const beforeContact=readConversation({...job,url:null});
    row.element.scrollIntoView({block:'nearest'});
    // Click the conversation container, never its selection checkbox.
    row.element.click();
    const until=Math.min(Date.now()+12000,job.deadline-2000);let last='',steady=0;
    while(current(job)&&Date.now()<until){
      assertSession();await sleep(500);
      const selectedRow=entries().find(candidate=>candidate.rowKey===row.rowKey)?.element||row.element;
      const isSelected=selectedRow.classList.contains('msg-conversations-container__convo-item-link--active')||
        !!selectedRow.querySelector('.msg-conversation-listitem__active-text')||selectedRow.getAttribute('aria-selected')==='true';
      const contact=readConversation({...job,url:null,expectedName:row.name});
      if(contact&&isSelected){
        const signature=JSON.stringify([contact.url,contact.name,contact.messages]);
        steady=signature===last?steady+1:0;last=signature;
        if(steady>=2){
          // Some inbox variants switch content without changing the route. Never assign
          // that new person's messages to the previous conversation's thread URL.
          if(location.href===beforeUrl&&beforeContact?.profile_url!==contact.profile_url){if(!contact.profile_url)return null;contact.url=contact.profile_url;}
          return contact;
        }
      }
    }
    return null;
  }
  async function discover(job){
    const found=new Map(),seen=new Set();let container=null,last='',steady=0,passes=0,attempted=0,failed=0;
    while(current(job)&&Date.now()<job.deadline-2000){
      assertSession();container=scrollContainer();
      if(!passes&&container){container.scrollTop=0;await sleep(650);}
      const rows=entries();
      for(const row of rows){
        if(!current(job)||Date.now()>=job.deadline-2000)break;
        if(seen.has(row.rowKey))continue;seen.add(row.rowKey);
        if(row.url){found.set(row.url,{url:row.url,name:row.name,preview:row.preview});continue;}
        const cached=job.knownRows?.[row.rowKey];
        if(!job.forceScan&&cached&&Date.now()-cached.checked<6*3600000){found.set(cached.url,{url:cached.url,name:row.name,preview:row.preview,captured:true});continue;}
        attempted++;await progress(job,`Opening ${row.name} · ${attempted} inbox rows checked`);
        const contact=await openRow(job,entries().find(candidate=>candidate.rowKey===row.rowKey)||row);
        if(contact){
          const saved=await tell({type:'rowCapture',jobId:job.id,runId:job.runId,rowKey:row.rowKey,preview:row.preview,contact});
          if(saved?.ok){const url=saved.url||contact.url;found.set(url,{url,name:contact.name,preview:row.preview,captured:true});}
        }else{
          failed++;
          await tell({type:'rowError',jobId:job.id,runId:job.runId,name:row.name,error:'Clicked the inbox row, but its selected state and message header did not settle. Continuing to the next row.'});
        }
      }
      if(!current(job))return {entries:[...found.values()],partial:true};
      if(container){
        const bottom=container.scrollTop+container.clientHeight>=container.scrollHeight-8;
        const signature=[seen.size,container.scrollHeight,Math.round(container.scrollTop)].join(':');
        steady=bottom&&signature===last?steady+1:0;last=signature;
        if(seen.size&&steady>=3)return {entries:[...found.values()],partial:failed>0};
        container.scrollTop=Math.min(container.scrollTop+Math.max(container.clientHeight*.8,260),container.scrollHeight);
      }
      passes++;
      await progress(job,`Inbox: ${seen.size} rows found · ${found.size} conversations identified`);
      await sleep(800);
      if(!container&&Date.now()-job.started>15000)break;
    }
    if(!seen.size)throw Error('No clickable conversation rows appeared in the inbox. Open the scan tab and check that the conversation list is visible.');
    return {entries:[...found.values()],partial:true};
  }
  function readConversation(job){
    if(job.url&&key(location.href)!==key(job.url))return null;
    // The supplied LinkedIn markup places the profile card and messages inside this UL.
    const lists=[...document.querySelectorAll('ul.msg-s-message-list-content,.msg-s-message-list-content,.msg-s-message-list__event-list')].filter(shown);
    const list=job.expectedName?lists.find(candidate=>clean(candidate.querySelector('.profile-card-one-to-one__profile-link')?.textContent).toLocaleLowerCase()===clean(job.expectedName).toLocaleLowerCase()):lists[0];
    if(!list)return null;
    const root=list.closest('.msg-thread,.msg-convo-wrapper,.msg-overlay-conversation-bubble')||list;
    const profile=visible(list,'.msg-s-profile-card a.profile-card-one-to-one__profile-link')||
      visible(root,'.msg-thread__link-to-profile,.profile-card-one-to-one__profile-link');
    const header=profile||visible(root,'.msg-thread__name,.msg-entity-lockup__entity-title,.msg-overlay-bubble-header__title');
    const name=clean(header?.textContent);if(generic(name))return null;
    if(job.expectedName&&name.toLocaleLowerCase()!==clean(job.expectedName).toLocaleLowerCase())return null;
    const profileUrl=profile?.href||list.querySelector('.msg-s-profile-card a[href*="/in/"]')?.href;
    const thread=key(location.href);const url=job.url||(thread?'https://www.linkedin.com/messaging/thread/'+thread+'/':profileUrl);
    if(!url)return null;
    const messages=[];let sender='',heading='',senderProfile='';const ids=new Set();
    // Only actual message DIVs: selecting their enclosing LI too duplicates each message.
    for(const item of list.querySelectorAll('.msg-s-event-listitem')){
      const event=item.closest('li.msg-s-message-list__event');
      const day=event?.querySelector('.msg-s-message-list__time-heading');if(day)heading=clean(day.textContent);
      const author=item.querySelector('.msg-s-message-group__name');if(author)sender=clean(author.textContent);
      const body=item.querySelector('.msg-s-event-listitem__body');if(!body)continue;
      const text=body.innerText.trim();if(!text)continue;
      const id=item.getAttribute('data-event-urn')||item.id||'';if(id&&ids.has(id))continue;if(id)ids.add(id);
      const authorUrl=item.querySelector('.msg-s-message-group__meta a[href*="/in/"],a.msg-s-event-listitem__link[href*="/in/"]')?.href;
      if(authorUrl)senderProfile=authorUrl;
      const owner=id.match(/^urn:li:msg_message:\(urn:li:fsd_profile:([^,]+),/)?.[1];
      let authorId='';try{authorId=new URL(senderProfile).pathname.split('/').filter(Boolean).at(-1)||'';}catch{}
      const self=(owner&&authorId===owner)||item.classList.contains('msg-s-event-listitem--self')||(job.ownName&&sender.toLocaleLowerCase()===job.ownName.toLocaleLowerCase());
      const inbound=!self&&(item.classList.contains('msg-s-event-listitem--other')||
        (profileUrl&&authorUrl===profileUrl)||sender.toLocaleLowerCase()===name.toLocaleLowerCase());
      const timestamp=item.querySelector('.msg-s-message-group__timestamp');
      messages.push({id,sender,text,direction:self?'outbound':inbound?'inbound':'unknown',date:timestamp?.getAttribute('datetime')||clean(heading+' '+(timestamp?.textContent||''))});
    }
    if(!messages.length)return null;
    return {url,name,messages,profile_url:profileUrl,observed_at:Date.now()/1000};
  }
  async function capture(job){
    let last='',steady=0;
    while(current(job)&&Date.now()<job.deadline-2000){
      assertSession();const contact=readConversation(job);
      if(contact){const signature=JSON.stringify([contact.name,contact.messages]);steady=signature===last?steady+1:0;last=signature;if(steady>=2)return {contact};}
      await sleep(650);
    }
    throw Error(key(location.href)!==key(job.url)?'LinkedIn did not open the requested conversation.':'The requested conversation opened, but its recipient or messages could not be read.');
  }
  async function execute(job){
    active=job;let result;
    try{result=job.kind==='discover'?await discover(job):await capture(job);}
    catch(error){result={error:error.message,login:!!error.login};}
    if(!current(job))return;
    finished={type:'result',jobId:job.id,runId:job.runId,result};
    await tell(finished).catch(()=>{});
  }
  chrome.runtime.onMessage.addListener((message,sender,reply)=>{
    if(message.type==='cancel'){if(active?.id===message.jobId){active=null;finished=null;}reply({ok:true});return;}
    if(message.type!=='execute')return;
    const job=message.job;
    if(active?.id===job.id){if(finished?.jobId===job.id)tell(finished).catch(()=>{});reply({accepted:true});return;}
    finished=null;execute(job);reply({accepted:true});
  });
  // Reconnect after service-worker suspension without reloading the page.
  tell({type:'hello'}).catch(()=>{});
  setInterval(()=>tell({type:'hello'}).catch(()=>{}),10000);
})();
