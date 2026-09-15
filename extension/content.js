(() => {
  let route='',started=Date.now(),stable=0,lastSignature='',sent=false,busy=false,lastScroll=-1,scrollStable=0;
  const clean = text => (text||'').replace(/\s+/g,' ').trim();
  const visible = element => !!(element?.getClientRects().length);
  const generic = name => !name||/messaging overlay|press enter|list of conversations|^messaging$|^new message$/i.test(name);
  const send = message => chrome.runtime.sendMessage(message);
  function firstVisible(root,selectors){return [...root.querySelectorAll(selectors)].find(visible);}
  async function scan() {
    if(busy)return;busy=true;
    try {
      const settings=await chrome.storage.local.get({enabled:false,ownName:''});if(!settings.enabled)return;
      if(route!==location.pathname){route=location.pathname;started=Date.now();stable=0;lastSignature='';sent=false;lastScroll=-1;scrollStable=0;}
      if(sent)return;
      if(/login|checkpoint|authwall/.test(location.pathname)){sent=true;await send({type:'captureError',login:true,error:'LinkedIn requires sign-in. Open the managed tab and sign in, then resume Sidekick.'});return;}
      if(!location.pathname.includes('/messaging/thread/')){
        const entries=[];
        for(const a of document.querySelectorAll('a[href*="/messaging/thread/"]')){
          const row=a.closest('.msg-conversation-listitem,.msg-conversation-card')||a;
          const title=row.querySelector('.msg-conversation-listitem__participant-names,.msg-conversation-card__participant-names,h3');
          entries.push({url:a.href.split('?')[0],name:clean(title?.textContent||a.getAttribute('aria-label')||a.textContent).slice(0,150),preview:clean(row.textContent)});
        }
        const list=firstVisible(document,'.msg-conversations-container__conversations-list,.msg-conversations-container__convo-list,.msg-conversations-container');
        let complete=false;
        if(list){const signature=entries.map(e=>e.url).join('|')+list.scrollHeight;scrollStable=signature===lastScroll?scrollStable+1:0;lastScroll=signature;list.scrollTop=list.scrollHeight;complete=scrollStable>=3;}
        const timeout=Date.now()-started>30000;
        if(entries.length||timeout){await send({type:'discovery',entries,complete:complete||timeout,error:timeout&&!complete?'Inbox scan was partial. More conversations will be discovered on subsequent scans.':''});if(complete||timeout)sent=true;}
        return;
      }
      const root=firstVisible(document,'.msg-thread,.msg-convo-wrapper,.msg-overlay-conversation-bubble')||document;
      const header=firstVisible(root,'.msg-thread__link-to-profile,.msg-thread__name,.msg-entity-lockup__entity-title,.msg-overlay-bubble-header__title,.msg-s-profile-card__profile-link');
      const name=clean(header?.textContent);
      const messages=[];let senderName='';
      for(const item of root.querySelectorAll('.msg-s-event-listitem,.msg-s-message-list__event')){
        const author=item.querySelector('.msg-s-message-group__name,.msg-s-message-group__profile-link');if(author)senderName=clean(author.textContent);
        const body=item.querySelector('.msg-s-event-listitem__body,.msg-s-event-listitem__message-bubble');if(!body)continue;
        const text=body.innerText.trim();if(!text)continue;
        const outgoing=item.matches('.msg-s-event-listitem--self,.msg-s-message-list__event--self')||(settings.ownName&&senderName.toLocaleLowerCase()===settings.ownName.toLocaleLowerCase());
        const direction=outgoing?'outbound':senderName&&senderName.toLocaleLowerCase()===name.toLocaleLowerCase()?'inbound':'unknown';
        messages.push({sender:senderName,text,direction,date:item.querySelector('time')?.getAttribute('datetime')||''});
      }
      const signature=JSON.stringify(messages);stable=signature===lastSignature?stable+1:0;lastSignature=signature;
      if(!generic(name)&&messages.length&&stable>=1){sent=true;await send({type:'snapshot',contact:{url:location.href.split('?')[0],name,messages,profile_url:root.querySelector('a[href*="/in/"]')?.href,observed_at:Date.now()/1000}});return;}
      if(Date.now()-started>18000){sent=true;await send({type:'captureError',error:generic(name)?'Recipient header could not be read. This conversation was not marked checked.':'No readable messages appeared. This conversation was not marked checked.'});}
    }catch(e){/* Navigation may detach the content script; the worker timeout resumes the queue. */}finally{busy=false;}
  }
  let timer;new MutationObserver(()=>{clearTimeout(timer);timer=setTimeout(scan,400);}).observe(document.documentElement,{childList:true,subtree:true});
  setInterval(scan,1200);scan();
})();
