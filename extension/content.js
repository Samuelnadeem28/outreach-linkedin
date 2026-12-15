/* Preview reader: no conversation clicks or navigation. The list is only
   scrolled when the user enables the scroll option for a preview check. */
(() => {
  const VERSION='2.14.0';
  if(window.__sidekickPreview?.version===VERSION)return;
  if(window.__sidekickPreview?.listener)chrome.runtime.onMessage.removeListener(window.__sidekickPreview.listener);
  const clean=value=>(value||'').replace(/\s+/g,' ').trim();
  const normalize=value=>clean(value).normalize('NFKD').replace(/\p{M}/gu,'').toLocaleLowerCase().replace(/[^\p{L}\p{N}]+/gu,' ').trim();
  function namesMatch(a,b){
    const x=normalize(a),y=normalize(b);
    if(!x||!y)return false;
    if(x===y)return true;
    const xs=x.split(' '),ys=y.split(' ');
    // A first name can safely identify a saved full name, but two different
    // full names never collapse into each other.
    return xs.length===1?ys.includes(x):ys.length===1?xs.includes(y):false;
  }
  const shown=el=>!!el?.getClientRects().length;
  const compParent=node=>node?.parentElement||(node?.getRootNode?.().host||null);
  const key=url=>{if(!url?.trim())return '';try{const u=new URL(url,location.origin);return u.origin==='https://www.linkedin.com'?u.pathname.match(/^\/messaging\/thread\/([^/]+)/)?.[1]||'':'';}catch{return '';}};
  const generic=text=>!text||/messaging overlay|press enter|list of conversations|^messaging$|^new message$/i.test(text);
  const cleanName=text=>clean(text)
    .replace(/\s+Status is\s+.*$/i,'')
    .replace(/[’']s (?:profile picture|profile photo|photo|avatar)$/i,'')
    .replace(/\s+(?:profile picture|profile photo|photo|avatar)$/i,'');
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
  const snippetSelector='.msg-overlay-list-bubble__message-snippet--v2,.msg-conversation-card__message-snippet,.msg-conversation-listitem__message-snippet,[class*="message-snippet"],[data-test-message-snippet],[data-test-conversation-snippet]';
  const titleSelector='.msg-overlay-list-bubble__convo-card-container--v2 h3 .truncate,.msg-overlay-list-bubble__convo-card h3 .truncate,.msg-conversation-listitem__participant-names,.msg-conversation-card__participant-names,.msg-conversation-listitem__participant-name,[data-test-conversation-participant-name],h3 .truncate,h3';
  const rowSelector='.msg-overlay-list-bubble__convo-item--v2,[id^="overlay-conversation-card-"],.msg-overlay-list-bubble__convo-card-container--v2,.msg-conversation-listitem,.msg-conversation-card,[data-test-conversation-list-item],[role="listitem"],li';
  function rowTitle(row){
    const preferred=row.querySelector('.msg-overlay-list-bubble__convo-card-container--v2 h3 .truncate,.msg-overlay-list-bubble__convo-card h3 .truncate,.msg-conversation-listitem__participant-names,.msg-conversation-card__participant-names,.msg-conversation-listitem__participant-name,[data-test-conversation-participant-name],h3 .truncate');
    const title=preferred||row.querySelector(titleSelector);
    const avatarImage=row.querySelector('img[alt]');
    return cleanName(title?.textContent||avatarImage?.getAttribute('alt')||'');
  }
  function previewDirection(preview,name){
    const text=clean(preview);
    if(/^you(?::|\s+(?:sent|shared|reacted|replied|attached)\b)/i.test(text))return 'outbound';
    let sender=clean(text.match(/^([^:]{1,80}):\s*/)?.[1]||'');
    if(!sender)sender=clean(text.match(/^(.{1,80}?)\s+(?:sent|shared|reacted|replied|attached)\b/i)?.[1]||'');
    if(!sender)return 'unknown';
    const person=normalize(name),from=normalize(sender);
    if(!from)return 'unknown';
    const parts=person.split(' ');
    return person===from||parts.includes(from)||person.startsWith(from+' ')||from.startsWith(person+' ')?'inbound':'unknown';
  }

  // Class-name-agnostic fallback for LinkedIn's newer messaging markup (and
  // shadow-DOM builds). It reads only already-loaded, visible text.
  const MONTHS='jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?';
  const WEEKDAYS='mon(?:day)?|tue(?:s|sday)?|wed(?:nesday)?|thu(?:rs|rsday)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?';
  const timePattern=new RegExp('^(?:just now|now|today|yesterday|\\d{1,2}:\\d{2}(?:\\s*[ap]\\.?m\\.?)?|\\d{1,2}\\s*(?:s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours|d|day|days|w|wk|wks|week|weeks|mo|mos|month|months|y|yr|yrs|year|years)(?:\\s+ago)?|(?:'+WEEKDAYS+')|(?:'+MONTHS+')\\s+\\d{1,2}(?:,?\\s*\\d{4})?|\\d{1,2}\\s+(?:'+MONTHS+')(?:\\s+\\d{4})?|\\d{1,2}\\/\\d{1,2}(?:\\/\\d{2,4})?|\\d{4}-\\d{2}-\\d{2})$','i');
  const previewPattern=/^(?:you(?::|\s+(?:sent|shared|reacted|replied|attached)\b)|[^:\n]{1,60}:\s|[^\n]{1,60}\s+(?:sent|shared|reacted|replied|attached)\b)/i;
  function styleVisible(el){
    for(let node=el;node&&node.nodeType===1;node=compParent(node)){
      if(node.hidden||node.getAttribute('aria-hidden')==='true')return false;
      const style=getComputedStyle(node);
      if(style.display==='none'||style.visibility==='hidden'||style.opacity==='0')return false;
    }
    return true;
  }
  function rendered(el){
    if(!shown(el))return false;
    for(let node=el;node&&node.nodeType===1;node=compParent(node)){
      if(node.hidden||node.getAttribute('aria-hidden')==='true')return false;
      const style=getComputedStyle(node);if(style.display==='none'||style.visibility==='hidden')return false;
    }
    return true;
  }
  function eachTextNode(root,fn){
    const visit=scope=>{
      for(let child=scope.firstChild;child;child=child.nextSibling){
        if(child.nodeType===3){fn(child);}
        else if(child.nodeType===1){
          const tag=child.tagName;
          if(tag==='SCRIPT'||tag==='STYLE'||tag==='NOSCRIPT'||tag==='TEMPLATE'||tag==='SVG'||tag==='TEXTAREA'||tag==='INPUT')continue;
          if(child.shadowRoot)visit(child.shadowRoot);
          visit(child);
        }
      }
    };
    visit(root);
  }
  function eachElement(root,fn){
    const visit=scope=>{
      for(const el of scope.querySelectorAll('*')){
        fn(el);
        if(el.shadowRoot)visit(el.shadowRoot);
      }
    };
    visit(root);
  }
  function fragmentsIn(root){
    const out=[];
    eachTextNode(root,node=>{
      const text=clean(node.nodeValue);if(!text)return;
      const el=node.parentElement;if(!el||!styleVisible(el))return;
      const range=document.createRange();range.selectNodeContents(node);
      const rects=[...range.getClientRects()].filter(r=>r.width>=2&&r.height>=2);
      if(!rects.length)return;
      const rect=rects[0];
      out.push({el,text,rect,top:rect.top,left:rect.left,bottom:rect.bottom,right:rect.right});
    });
    return out;
  }
  function inAvatar(el,row){
    let node=el;
    for(let depth=0;depth<5&&node&&node!==row;depth++,node=compParent(node)){
      if(node.nodeType!==1)continue;
      const cls=String(node.getAttribute('class')||'');
      const rect=node.getBoundingClientRect();
      if(/avatar|profile-photo|presence-indicator/i.test(cls)&&rect.width<=120&&rect.height<=120)return true;
      if(rect.width>=20&&rect.width<=96&&rect.height>=20&&rect.height<=96&&Math.abs(rect.width-rect.height)<=Math.max(8,Math.min(rect.width,rect.height)*0.3)){
        const radius=parseFloat(getComputedStyle(node).borderTopLeftRadius)||0;
        if(radius>=Math.min(rect.width,rect.height)*0.3)return true;
      }
    }
    return false;
  }
  function insideNoise(f,row){
    if(/^(?:unread|new|new notification|mark as read|\d+\s+new notifications?)$/i.test(f.text))return true;
    for(let node=f.el;node&&node!==row;node=compParent(node)){
      if(node.nodeType!==1)continue;
      const cls=String(node.getAttribute('class')||''),aria=String(node.getAttribute('aria-label')||'');
      if(/unread|new notification/i.test(aria)){
        const rect=node.getBoundingClientRect();
        if(rect.width<=110&&rect.height<=32)return true;
      }
      if(/badge|notification/i.test(cls)){
        const rect=node.getBoundingClientRect();
        if(rect.width<=110&&rect.height<=32)return true;
      }
      // A preview row can carry an "--unread" modifier on its snippet wrapper;
      // only treat it as a badge when its text is actually a count/status.
      if(/unread/i.test(cls)&&/^\d{1,3}$/.test(f.text)){
        const rect=node.getBoundingClientRect();
        if(rect.width<=110&&rect.height<=32)return true;
      }
    }
    return false;
  }
  function groupLines(frags){
    const lines=[];
    for(const f of [...frags].sort((a,b)=>a.rect.top-b.rect.top||a.rect.left-b.rect.left)){
      const line=lines.find(l=>{
        const overlap=Math.min(l.bottom,f.rect.bottom)-Math.max(l.top,f.rect.top);
        return overlap>=Math.max(2,Math.min(l.height,f.rect.height)*0.45);
      });
      if(line){
        line.frags.push(f);
        line.top=Math.min(line.top,f.rect.top);line.bottom=Math.max(line.bottom,f.rect.bottom);
        line.height=line.bottom-line.top;line.cy=(line.top+line.bottom)/2;
      }else{
        lines.push({frags:[f],top:f.rect.top,bottom:f.rect.bottom,height:f.rect.height,cy:(f.rect.top+f.rect.bottom)/2});
      }
    }
    for(const line of lines){
      line.frags.sort((a,b)=>a.rect.left-b.rect.left);
      line.text=clean(line.frags.map(f=>f.text).join(' '));
    }
    return lines.sort((a,b)=>a.top-b.top||a.frags[0].rect.left-b.frags[0].rect.left);
  }
  function timeInfo(f){
    const timeEl=f.el.closest('time');
    const datetime=timeEl?.getAttribute('datetime')||f.el.closest('[datetime]')?.getAttribute('datetime')||'';
    if(timeEl)return {text:clean(timeEl.textContent)||f.text,datetime};
    if(f.text.length<=30&&timePattern.test(f.text))return {text:f.text,datetime};
    if(f.text.length<=30&&/^(?:just now|now|today|yesterday|.*\d{1,2}:\d{2}.*)$/i.test(f.text)){
      let node=f.el;
      for(let depth=0;depth<4&&node&&node.nodeType===1;depth++,node=compParent(node)){
        const cls=String(node.getAttribute('class')||'');
        if(/(^|[-_\s])(?:timestamp|time-stamp|timeStamp|conversation-time|message-time|date)(?:$|[-_\s])/i.test(cls)&&clean(node.textContent).length<=30)return {text:clean(node.textContent),datetime};
      }
    }
    return null;
  }
  function analyzeRow(el){
    if(!styleVisible(el))return null;
    const box=el.getBoundingClientRect();
    if(box.width<140||box.width>620||box.height<34||box.height>190)return null;
    const all=fragmentsIn(el);
    if(!all.length||all.length>40)return null;
    const filtered=[];
    for(const f of all){
      if(inAvatar(f.el,el)||insideNoise(f,el))continue;
      filtered.push(f);
    }
    if(!filtered.length)return null;
    const lines=groupLines(filtered);
    const images=[...el.querySelectorAll('img')].filter(img=>{
      if(!rendered(img))return false;
      const rect=img.getBoundingClientRect();
      return rect.width>=18&&rect.height>=18&&rect.width<=110&&rect.height<=110;
    });
    if(images.length>1)return null;
    let timeLabel='',datetime='',timeCount=0;
    const content=[];
    for(const line of lines){
      const kept=[];
      const previewLine=previewPattern.test(line.text);
      for(const f of line.frags){
        const info=timeInfo(f);
        const rightSide=f.rect.right>=box.left+box.width*0.65;
        const isTime=!!info&&(!!f.el.closest('time')||(!previewLine&&(line.frags.length===1||rightSide||(line.text.length<=30&&timePattern.test(line.text)))));
        if(isTime){
          timeCount++;
          if(timeCount>1)return null;
          if(!timeLabel)timeLabel=info.text;
          if(!datetime&&info.datetime)datetime=info.datetime;
        }else{
          kept.push(f);
        }
      }
      if(kept.length){
        kept.sort((a,b)=>a.rect.left-b.rect.left);
        content.push({text:clean(kept.map(f=>f.text).join(' ')),frags:kept});
      }
    }
    if(!content.length)return null;
    const heading=[...el.querySelectorAll('h1,h2,h3,h4,h5,h6,[role="heading"]')].find(h=>rendered(h)&&cleanName(h.textContent));
    let name=heading?cleanName(heading.textContent):'';
    const texts=content.map(line=>line.text).filter(Boolean);
    if(!texts.length)return null;
    if(name){
      const target=normalize(name);
      const index=texts.findIndex(text=>normalize(text)===target||normalize(text).startsWith(target+' '));
      if(index>=0)texts.splice(index,1);
    }else{
      name=cleanName(texts.shift()||'');
    }
    if(!name||name.length>90||generic(name)||/^\d+$/.test(name))return null;
    if(!timeLabel)return null;
    const preview=clean(texts.join(' '));
    if(!preview||preview.length>600)return null;
    const previewEl=content.find(line=>previewPattern.test(line.text))?.frags[0]?.el||content[content.length-1]?.frags[0]?.el||el;
    return {name,preview,timeLabel,datetime,previewEl,avatarImage:images[0]||null};
  }
  function findThreadAnchor(row){
    const candidates=[row,...row.querySelectorAll('a[href],[data-href],[data-url]')];
    return candidates.find(el=>key(el.getAttribute?.('href')||el.getAttribute?.('data-href')||el.getAttribute?.('data-url')||el.href||''))||null;
  }
  function isOverlayRow(el){
    const rect=el.getBoundingClientRect();
    const vw=window.innerWidth||document.documentElement.clientWidth||0;
    const vh=window.innerHeight||document.documentElement.clientHeight||0;
    if(!vw||!vh||rect.width>480||rect.left<vw*0.35)return false;
    for(let node=el,depth=0;node&&node.nodeType===1&&depth<14;depth++,node=compParent(node)){
      const style=getComputedStyle(node);
      if(style.position==='fixed'||style.position==='sticky'){
        const box=node.getBoundingClientRect();
        if((box.width>=220&&box.width<=620&&box.height>=120&&box.left>=vw*0.25)||(rect.left>=vw*0.45&&rect.top>=vh*0.1))return true;
      }
    }
    // Outside the messaging page, a right-lower stack is the floating box.
    return !location.pathname.startsWith('/messaging/')&&rect.left>=vw*0.5&&rect.top>=vh*0.12;
  }
  function genericEntries(){
    const seeds=new Set();
    let scanned=0;
    eachTextNode(document,node=>{
      if(scanned>=12000)return;
      const text=clean(node.nodeValue);
      if(!text||text.length>400)return;
      scanned++;
      const isTime=text.length<=30&&timePattern.test(text);
      if(!isTime&&!previewPattern.test(text))return;
      const el=node.parentElement;
      if(!el||!styleVisible(el))return;
      if(el.closest('.msg-s-message-list-content,.msg-s-message-list__event-list,.msg-s-message-list'))return;
      seeds.add(el);
      if(seeds.size>=900)return;
    });
    // Avatars and semantic/class time nodes also seed rows, even when the
    // preview text has no sender prefix or the displayed time is unusual.
    eachElement(document,el=>{
      if(seeds.size>=900)return;
      const tag=el.tagName;
      if(tag==='IMG'){
        if(!styleVisible(el))return;
        const rect=el.getBoundingClientRect();
        if(rect.width<18||rect.width>96||rect.height<18||rect.height>96)return;
        if(Math.abs(rect.width-rect.height)>Math.max(8,Math.min(rect.width,rect.height)*0.35))return;
        if(el.closest('.msg-s-message-list-content,.msg-s-message-list__event-list,.msg-s-message-list'))return;
        seeds.add(el);
      }else if(tag==='TIME'||el.hasAttribute?.('datetime')){
        if(!styleVisible(el)||clean(el.textContent).length>30)return;
        if(el.closest('.msg-s-message-list-content,.msg-s-message-list__event-list,.msg-s-message-list'))return;
        seeds.add(el);
      }else{
        const cls=String(el.getAttribute?.('class')||'');
        if(!/(^|[-_\s])(?:timestamp|time-stamp|timeStamp|conversation-time|message-time)(?:$|[-_\s])/i.test(cls))return;
        if(!styleVisible(el)||clean(el.textContent).length>30)return;
        if(el.closest('.msg-s-message-list-content,.msg-s-message-list__event-list,.msg-s-message-list'))return;
        seeds.add(el);
      }
    });
    if(!seeds.size)return [];
    const analysis=new Map(),rowMap=new Map();
    for(const seed of seeds){
      let best=null,bestParsed=null,node=seed;
      for(let depth=0;node&&node.nodeType===1&&node!==document.documentElement&&depth<9;depth++,node=compParent(node)){
        const rect=node.getBoundingClientRect();
        if(rect.width>620||rect.height>190)break;
        if(rect.width<140||rect.height<34)continue;
        if(!analysis.has(node))analysis.set(node,analyzeRow(node));
        const parsed=analysis.get(node);
        if(parsed){
          // Do not swallow wrappers that add headers or neighbouring rows.
          if(bestParsed&&(normalize(parsed.name)!==normalize(bestParsed.name)||parsed.preview!==bestParsed.preview))break;
          best=node;bestParsed=parsed;
        }
      }
      if(best&&!rowMap.has(best))rowMap.set(best,bestParsed);
    }
    const rows=[];
    for(const [el,parsed] of rowMap){
      if(rows.some(item=>item.el===el||item.el.contains(el)))continue;
      for(let i=rows.length-1;i>=0;i--)if(el.contains(rows[i].el))rows.splice(i,1);
      rows.push({el,...parsed});
    }
    rows.sort((a,b)=>{
      const ra=a.el.getBoundingClientRect(),rb=b.el.getBoundingClientRect();
      return ra.top-rb.top||ra.left-rb.left;
    });
    // The floating messaging box at the lower right is the source of truth
    // when it is visible; otherwise read the full-page conversation list.
    const overlayRows=rows.filter(item=>isOverlayRow(item.el));
    const inboxPath=location.pathname.startsWith('/messaging/');
    const selected=overlayRows.length?overlayRows:(inboxPath?rows:[]);
    const found=[];
    for(const item of selected){
      const row=item.el;
      const {unread,unreadCount}=unreadState(row,item.previewEl||row);
      const dateLabel=clean(item.timeLabel||'');
      const resolved=item.datetime&&/^\d{4}-\d{2}-\d{2}/.test(item.datetime)?{date:item.datetime}:messageDate(/^(\d{1,2}):/.test(dateLabel)?'today':dateLabel,/^(\d{1,2}):/.test(dateLabel)?dateLabel:'',Date.now());
      const anchor=findThreadAnchor(row);
      const id=key(anchor?.getAttribute?.('href')||anchor?.getAttribute?.('data-href')||anchor?.getAttribute?.('data-url')||anchor?.href||'');
      let avatar='';try{avatar=new URL(item.avatarImage?.src||'').pathname;}catch{}
      const keyEl=row.matches?.('[data-conversation-urn],[data-entity-urn],[data-thread-id]')?row:row.querySelector?.('[data-conversation-urn],[data-entity-urn],[data-thread-id]');
      const rowKey=keyEl?.getAttribute('data-conversation-urn')||keyEl?.getAttribute('data-entity-urn')||keyEl?.getAttribute('data-thread-id')||[item.name,avatar].join('|');
      const legacyKey=[item.name,avatar,item.preview].join('|');
      const profile=row.querySelector?.('a[href*="/in/"]')?.href||'';
      found.push({inbox_rank:found.length,element:row,url:id?'https://www.linkedin.com/messaging/thread/'+id+'/':'',name:item.name,preview:item.preview,rowKey,legacyKey,profile,unread,unreadCount,direction:previewDirection(item.preview,item.name),date:resolved?.date||'',dateLabel});
    }
    return found;
  }

  function layoutDiagnostics(){
    const count=selector=>document.querySelectorAll(selector).length;
    const visible=selector=>[...document.querySelectorAll(selector)].filter(rendered).length;
    let shadowRoots=0;
    const scanRoots=root=>{for(const el of root.querySelectorAll('*'))if(el.shadowRoot){shadowRoots++;scanRoots(el.shadowRoot);}};
    try{scanRoots(document);}catch{}
    let timeLabels=0,previewLines=0,textNodes=0;
    eachTextNode(document,node=>{
      if(textNodes>=12000)return;
      const text=clean(node.nodeValue);if(!text||text.length>400)return;textNodes++;
      const el=node.parentElement;
      if(!el||!styleVisible(el))return;
      if(text.length<=30&&timePattern.test(text))timeLabels++;
      else if(previewPattern.test(text))previewLines++;
    });
    return {
      path:location.pathname,
      overlayBubbles:count('.msg-overlay-list-bubble'),
      overlayRows:count('.msg-overlay-list-bubble__convo-item--v2,.msg-overlay-list-bubble__convo-card-container--v2'),
      overlaySnippets:visible('.msg-overlay-list-bubble__message-snippet--v2,[class*="message-snippet"]'),
      conversationCards:count('.msg-conversation-card,.msg-conversation-listitem'),
      threadLinks:count('a[href*="/messaging/thread/"]'),
      shadowRoots,
      frames:window.frames.length,
      timeLabels,
      previewLines
    };
  }
  function unreadState(row,snippet){
    const marked=!!snippet?.matches?.('[class*="--unread"],[class*="unread" i],[data-unread="true"]')||row.matches?.('[class*="--unread"],[class*="unread" i],[data-unread="true"]')||[...(row.querySelectorAll?.('[class*="unread" i],[data-unread="true"]')||[])].some(rendered);
    const badges=[...row.querySelectorAll('.notification-badge--show,.notification-badge__count,[data-test-notification-a11y],[data-testid*="unread" i],[class*="unread-badge" i],[class*="unread-count" i],[class*="notification" i],[class*="badge" i],[aria-label]')];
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
  function primaryEntries(){
    const found=[],elements=new Set();
    // Search the rendered document, not the first inbox container: LinkedIn can
    // keep a hidden inbox/overlay mounted before the active list in DOM order.
    const seeds=document.querySelectorAll(snippetSelector+',.msg-overlay-list-bubble__convo-item--v2,.msg-conversation-listitem__link,.msg-conversations-container__convo-item-link,a[href*="/messaging/thread/"]');
    for(const seed of seeds){
      if(!rendered(seed)||seed.closest('.msg-s-message-list-content,.msg-s-message-list__event-list'))continue;
      let row=seed.closest(rowSelector);
      if(!row){
        // Some layouts use plain focusable DIVs rather than links or list items.
        for(let parent=seed;parent&&parent!==document.body;parent=parent.parentElement){
          if(parent.querySelector(titleSelector)&&parent.querySelector(snippetSelector)&&parent.querySelectorAll(snippetSelector).length===1){row=parent;break;}
        }
      }
      // Overlay cards nest an inner card inside the clickable row link. Walk out to
      // the outermost row that still owns exactly this one preview snippet.
      for(let parent=row?.parentElement;parent&&parent!==document.body;parent=parent.parentElement){
        if(parent.matches(rowSelector)&&parent.querySelectorAll(snippetSelector).length===1)row=parent;
      }
      if(!row||elements.has(row)||row.querySelectorAll(snippetSelector).length>1)continue;
      const snippet=row.querySelector(snippetSelector);if(!snippet||!rendered(snippet))continue;
      const avatarImage=row.querySelector('img[alt]');
      const name=rowTitle(row);if(generic(name))continue;
      elements.add(row);
      const preview=clean(snippet.textContent);if(!preview)continue;
      const anchor=(row.matches('a[href*="/messaging/thread/"]')?row:row.querySelector('a[href*="/messaging/thread/"]'))||(row.closest('a[href*="/messaging/thread/"]'));
      const id=key(anchor?.getAttribute('href')||'');let avatar='';try{avatar=new URL(avatarImage?.src||'').pathname;}catch{}
      const rowKey=row.getAttribute('data-conversation-urn')||row.getAttribute('data-entity-urn')||[name,avatar].join('|');
      const legacyKey=[name,avatar,preview].join('|');
      const profile=row.querySelector('a[href*="/in/"]')?.href||'';
      const {unread,unreadCount}=unreadState(row,snippet);
      const time=row.querySelector('time,.msg-overlay-list-bubble-item__time-stamp,.msg-conversation-listitem__time-stamp,.msg-conversation-card__time-stamp');
      const dateLabel=clean(time?.textContent||''),absolute=time?.getAttribute('datetime');
      const resolved=absolute&&/^\d{4}-\d{2}-\d{2}/.test(absolute)?{date:absolute}:messageDate(/^(\d{1,2}):/.test(dateLabel)?'today':dateLabel,/^(\d{1,2}):/.test(dateLabel)?dateLabel:'',Date.now());
      const direction=previewDirection(preview,name);
      found.push({inbox_rank:found.length,element:row,url:id?'https://www.linkedin.com/messaging/thread/'+id+'/':'',name,preview,rowKey,legacyKey,profile,unread,unreadCount,direction,date:resolved?.date||'',dateLabel});
    }
    return found;
  }
  function entries(){
    const found=primaryEntries();
    if(found.length){
      // Prefer the visible lower-right messaging box over a full-page list.
      const overlay=found.filter(row=>isOverlayRow(row.element));
      return overlay.length?overlay:found;
    }
    return genericEntries();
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

  function findScroller(row){
    let node=row;
    for(let depth=0;node&&node.nodeType===1&&depth<18;depth++,node=compParent(node)){
      if(node===document.body||node===document.documentElement)break;
      const style=getComputedStyle(node);
      if(/(auto|scroll|overlay)/.test(style.overflowY)&&node.scrollHeight>node.clientHeight+4)return node;
    }
    // Some overlay builds hide overflow on the inner list and scroll a nearby
    // wrapper (or the bubble itself), so check the known containers as well.
    const containers=[row.closest?.('.msg-overlay-list-bubble'),document.querySelector('.msg-overlay-list-bubble')];
    if(location.pathname.startsWith('/messaging/'))containers.push(row.closest?.('.msg-conversations-container__conversations-list,.msg-conversations-container'));
    for(const container of containers){
      if(!container)continue;
      for(const el of [container,...container.querySelectorAll('*')]){
        if(!el.contains(row))continue;
        const style=getComputedStyle(el);
        if(/(auto|scroll|overlay)/.test(style.overflowY)&&el.scrollHeight>el.clientHeight+4)return el;
      }
    }
    if(location.pathname.startsWith('/messaging/')){
      const doc=document.scrollingElement;
      if(doc&&doc.scrollHeight>doc.clientHeight+4)return doc;
    }
    return null;
  }
  async function scrollAndCollect(initial){
    const map=new Map();
    const add=list=>{for(const row of list){const id=row.rowKey||row.legacyKey||row.name;if(!map.has(id))map.set(id,{...row,inbox_rank:map.size});}};
    add(initial);
    const scroller=findScroller(initial[0].element);
    if(!scroller)return [...map.values()];
    const originalTop=scroller.scrollTop,originalBehavior=scroller.style.scrollBehavior;
    const move=top=>{
      try{scroller.style.scrollBehavior='auto';scroller.scrollTop=top;scroller.dispatchEvent(new Event('scroll',{bubbles:true}));}catch{}
    };
    let stagnant=0,lastHeight=scroller.scrollHeight,lastCount=map.size;
    try{
      for(let step=0;step<32;step++){
        const before=scroller.scrollTop;
        const maxTop=Math.max(0,scroller.scrollHeight-scroller.clientHeight);
        const stepSize=Math.max(200,Math.round(scroller.clientHeight*0.8));
        move(Math.min(maxTop,Math.min(scroller.scrollHeight,before+stepSize)));
        await pause(750);
        add(entries());
        const height=scroller.scrollHeight,count=map.size;
        const atBottom=scroller.scrollTop>=Math.max(0,height-scroller.clientHeight)-2;
        if(count===lastCount&&height===lastHeight&&(atBottom||Math.abs(scroller.scrollTop-before)<2))stagnant++;
        else stagnant=0;
        lastCount=count;lastHeight=height;
        if(stagnant>=2)break;
      }
    }finally{
      move(originalTop);
      scroller.style.scrollBehavior=originalBehavior;
      await pause(150);
    }
    return [...map.values()];
  }

  async function collect(job){
    const initial=await loadedRows();
    const rows=job.scroll&&initial.length?await scrollAndCollect(initial):initial,found=[],seen=new Set(),unlinked=[];
    for(const row of rows){
      const sender=clean(row.preview.match(/^([^:]+):/)?.[1]);
      const confirmed=(job.confirmedNames||[]).filter(c=>namesMatch(c.name,row.name)||namesMatch(c.name,sender));
      const urls=new Set(confirmed.map(c=>c.url));
      const url=row.url||row.profile||job.knownRows?.[row.rowKey]?.url||job.knownRows?.[row.legacyKey]?.url||(urls.size===1?[...urls][0]:'');
      const {element,rowKey,legacyKey,profile,...entry}=row;
      if(!url){unlinked.push({inbox_rank:row.inbox_rank,preview_key:row.rowKey,date:row.date,dateLabel:row.dateLabel,name:row.name,preview:row.preview,unread:row.unread,unreadCount:row.unreadCount,direction:row.direction});continue;}
      if(seen.has(url))continue;seen.add(url);found.push({...entry,inbox_rank:row.inbox_rank,url,preview_key:row.rowKey});
    }
    if(!rows.length)throw Error('Sidekick could not recognize this inbox layout. Your conversations were left untouched.'+(location.pathname.startsWith('/messaging/')?'':' Open the LinkedIn messaging box at the bottom right so its conversation list is visible, then check again.')+' Export diagnostics from Help so the layout can be checked. Layout: '+JSON.stringify(layoutDiagnostics()));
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
        const trigger=row.element.matches('a,button,[role="button"],[role="link"],[tabindex]')
          ?row.element
          :(row.element.querySelector('.msg-overlay-list-bubble__convo-item--v2,.msg-conversation-listitem__link,.msg-conversations-container__convo-item-link,a[href*="/messaging/thread/"],[role="link"],button,[role="button"],[tabindex]')||row.element);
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
