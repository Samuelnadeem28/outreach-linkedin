/* Collector: explicit jobs, never inferred from the current LinkedIn URL. */
(() => {
  if(window.__outreachCollectorV2)return;window.__outreachCollectorV2=true;
  let active=null,finished=null;
  const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  const clean=value=>(value||'').replace(/\s+/g,' ').trim();
  const shown=el=>!!el?.getClientRects().length;
  const key=url=>{try{return new URL(url,location.href).pathname.match(/^\/messaging\/thread\/([^/]+)/)?.[1]||'';}catch{return '';}};
  const visible=(root,selector)=>[...root.querySelectorAll(selector)].find(shown);
  const generic=text=>!text||/messaging overlay|press enter|list of conversations|^messaging$|^new message$/i.test(text);
  const tell=message=>chrome.runtime.sendMessage(message);
  function current(job){return active?.id===job.id;}
  function assertSession(){if(/\/login|\/checkpoint|\/authwall/.test(location.pathname)||document.querySelector('input[name="session_key"]'))throw Object.assign(Error('LinkedIn sign-in is required. Open the scan tab and sign in, then resume.'),{login:true});}
  async function progress(job,text){if(current(job))await tell({type:'progress',jobId:job.id,text}).catch(()=>{});}
  function entries(){
    const found=new Map();
    for(const anchor of document.querySelectorAll('a[href*="/messaging/thread/"]')){
      const id=key(anchor.href);if(!id)continue;
      const row=anchor.closest('.msg-conversation-listitem,.msg-conversation-card,li')||anchor;
      const title=row.querySelector('.msg-conversation-listitem__participant-names,.msg-conversation-card__participant-names,.msg-conversation-listitem__participant-name,h3');
      const name=clean(title?.textContent||anchor.getAttribute('aria-label')||'');
      found.set(id,{url:'https://www.linkedin.com/messaging/thread/'+id+'/',name:generic(name)?'':name,preview:clean(row.textContent)});
    }
    return [...found.values()];
  }
  function scrollContainer(){
    const list=visible(document,'.msg-conversations-container__conversations-list,.msg-conversations-container__convo-list,.msg-conversations-container');
    if(!list)return null;
    const candidates=[list,...list.querySelectorAll('ul,div')];let parent=list.parentElement;
    for(let i=0;parent&&i<3;i++,parent=parent.parentElement)candidates.push(parent);
    return candidates.find(el=>shown(el)&&el.scrollHeight>el.clientHeight+10&&/auto|scroll/.test(getComputedStyle(el).overflowY))||list;
  }
  async function discover(job){
    const found=new Map();let container=null,last='',steady=0,passes=0;
    while(current(job)&&Date.now()<job.deadline-2000){
      assertSession();for(const row of entries())found.set(row.url,row);
      container=scrollContainer();
      if(container){
        if(!passes)container.scrollTop=0;
        const bottom=container.scrollTop+container.clientHeight>=container.scrollHeight-8;
        const signature=[found.size,container.scrollHeight,Math.round(container.scrollTop)].join(':');
        steady=bottom&&signature===last?steady+1:0;last=signature;
        if(found.size&&steady>=3)return {entries:[...found.values()],partial:false};
        container.scrollTop=Math.min(container.scrollTop+Math.max(container.clientHeight*.8,260),container.scrollHeight);
        passes++;
      }
      if(passes%4===0)await progress(job,`Discovering inbox: ${found.size} conversations found`);
      await sleep(800);
      if(!container&&Date.now()-job.started>15000)break;
    }
    if(!found.size)throw Error('No conversation links were found in the inbox. Open the scan tab; the inbox may not be loaded or LinkedIn may have changed its layout.');
    return {entries:[...found.values()],partial:true};
  }
  function readConversation(job){
    if(key(location.href)!==key(job.url))return null;
    const list=visible(document,'.msg-s-message-list,.msg-s-message-list-content,.msg-s-message-list__event-list');
    const root=list?.closest('.msg-thread,.msg-convo-wrapper,.msg-overlay-conversation-bubble')||visible(document,'.msg-thread,.msg-convo-wrapper');
    if(!root)return null;
    const header=visible(root,'.msg-thread__link-to-profile,.msg-thread__name,.msg-entity-lockup__entity-title,.msg-overlay-bubble-header__title,.msg-s-profile-card__profile-link,.profile-card-one-to-one__profile-link');
    const name=clean(header?.textContent);if(generic(name))return null;
    const messages=[];let sender='';
    for(const item of root.querySelectorAll('.msg-s-event-listitem,.msg-s-message-list__event')){
      const author=item.querySelector('.msg-s-message-group__name,.msg-s-message-group__profile-link');if(author)sender=clean(author.textContent);
      const body=item.querySelector('.msg-s-event-listitem__body,.msg-s-event-listitem__message-bubble');if(!body)continue;
      const text=body.innerText.trim();if(!text)continue;
      const self=item.matches('.msg-s-event-listitem--self,.msg-s-message-list__event--self')||(job.ownName&&sender.toLocaleLowerCase()===job.ownName.toLocaleLowerCase());
      messages.push({id:item.getAttribute('data-event-urn')||item.id||'',sender,text,direction:self?'outbound':sender&&sender.toLocaleLowerCase()===name.toLocaleLowerCase()?'inbound':'unknown',date:item.querySelector('time')?.getAttribute('datetime')||''});
    }
    if(!messages.length)return null;
    const profile=header?.closest('a[href*="/in/"]')||root.querySelector('.msg-thread__top-controls a[href*="/in/"],.msg-s-profile-card a[href*="/in/"]');
    return {url:job.url,name,messages,profile_url:profile?.href,observed_at:Date.now()/1000};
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
