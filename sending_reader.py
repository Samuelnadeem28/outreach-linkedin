"""Read the recipient-matched sending panel without treating a loading DOM as empty."""
import time

SCRIPT = r"""
const clean=s=>(s||'').split(/\b(?:status is|mobile|active)\b/i)[0].replace(/\s+/g,' ').trim().toLowerCase();
const cleanHeaderText=s=>{
 let t=(s||'').replace(/\r/g,'\n').split('\n').map(x=>x.trim()).filter(Boolean)[0]||'';
 t=t.replace(/^remove\s+/i,'').replace(/^view\s+(.+?)['’]s\s+profile$/i,'$1').replace(/\s+from\s+recipients?$/i,'');
 t=t.split(/\b(?:status is|mobile|active)\b/i)[0].replace(/\s+/g,' ').trim();
 return t;
};
const namesMatch=(a,b)=>{
 const ca=clean(cleanHeaderText(a)||a),cb=clean(cleanHeaderText(b)||b);
 if(!ca||!cb)return false;
 if(ca===cb||ca.startsWith(cb+' ')||cb.startsWith(ca+' '))return true;
 const wa=ca.match(/[a-z0-9]+/gi)||[],wb=cb.match(/[a-z0-9]+/gi)||[];
 if(!wa.length||!wb.length)return false;
 const allIn=(small,big)=>small.every(w=>big.includes(w));
 return (wa.length<=wb.length&&allIn(wa,wb))||(wb.length<=wa.length&&allIn(wb,wa));
};
const queryAllDeep=(selector,root=document)=>{
 const out=[];const seen=new Set();
 const visit=node=>{
  if(!node||!node.querySelectorAll)return;
  try{
   for(const el of node.querySelectorAll(selector)){
    if(!seen.has(el)){seen.add(el);out.push(el);}
   }
  }catch{}
  try{
   for(const el of node.querySelectorAll('*')){
    if(el.shadowRoot)visit(el.shadowRoot);
   }
  }catch{}
 };
 visit(root);
 return out;
};
const visible=e=>{
 if(!e)return false;
 if(e.closest&&e.closest('[hidden],[aria-hidden="true"]'))return false;
 const st=getComputedStyle(e);
 if(st.display==='none'||st.visibility==='hidden')return false;
 if(e.getClientRects&&e.getClientRects().length)return true;
 if(st.display==='contents'){
  return [...(e.children||[])].some(ch=>ch.getClientRects&&ch.getClientRects().length>0);
 }
 return false;
};
const inSidebar=e=>!!(e.closest&&e.closest('.msg-conversation-listitem,.msg-conversation-card,.msg-conversations-container,.msg-conversations-container__conversations-list,nav,.global-nav,[data-view-name="conversation-list"],[data-testid*="ConversationList" i],[componentkey*="ConversationList" i],[aria-label*="list of conversations" i],[aria-label*="conversation list" i],a[href*="/messaging/thread/"]'));
const inMessageBubble=e=>!!(e.closest&&e.closest('.msg-s-event-listitem,.msg-s-message-list__event,[data-event-urn],[class*="msg-s-event-listitem"],[data-testid^="MessageList"] [role="listitem"],[componentkey^="messenger_MessageList"] [role="listitem"],.msg-s-message-list-content li[class*="message"]'));
const headers='.artdeco-pill__text,.artdeco-pill,[data-artdeco-pill],button[aria-label^="Remove " i],[data-view-name*="pill"],[data-testid*="pill"],[data-view-name*="recipient"],.msg-connections-typeahead .truncate,.msg-connections-typeahead,.msg-thread__link-to-profile,.msg-entity-lockup__entity-title,.msg-overlay-bubble-header__title,.msg-overlay-bubble-header__details .truncate,.msg-title-bar__title,.msg-thread__top-controls a[href*="/in/"] span,.msg-thread__top-controls a[href*="/in/"],.msg-s-profile-card .truncate,.msg-s-profile-card a,.msg-entity-lockup__title,[data-control-name="view_profile"],[data-view-name*="thread-header"] a[href*="/in/"],[data-view-name*="thread-header"] h1,[data-view-name*="thread-header"] h2,[data-view-name*="thread-header"] span,[id^="messengerheader_"] a[href*="/in/"],[id^="messengerheader_"] img[alt],[componentkey^="messengerheader_"] a[href*="/in/"]';
const fallbackPanelHeaders='a[href*="/in/"],h1,h2,h3,[role="heading"],img[alt]';
const extractHeaderText=el=>{
 const aria=(el.getAttribute&&el.getAttribute('aria-label'))||'';
 if(/^(?:remove\s+|view\s+.+['’]s\s+profile)/i.test(aria.trim())){
  const c=cleanHeaderText(aria);
  if(c)return c;
 }
 const raw=(el.innerText||el.textContent||'').trim();
 if(raw&&!/^[x×✕✖]$/i.test(raw)){
  const c=cleanHeaderText(raw);
  if(c)return c;
 }
 if(aria){
  const c=cleanHeaderText(aria);
  if(c)return c;
 }
 if(el.tagName==='IMG'){
  const alt=el.getAttribute('alt')||'';
  const c=cleanHeaderText(alt.replace(/^photo of\s+/i,''));
  if(c&&!/^(?:linkedin|profile|avatar|photo|image)$/i.test(c))return c;
 }
 return '';
};
const panelHeaderNames=panel=>{
 const exact=queryAllDeep(headers,panel).filter(e=>visible(e)&&!inSidebar(e)&&!inMessageBubble(e));
 if(exact.length)return exact.map(extractHeaderText).filter(Boolean);
 return queryAllDeep(fallbackPanelHeaders,panel).filter(e=>visible(e)&&!inSidebar(e)&&!inMessageBubble(e)).map(extractHeaderText).filter(Boolean);
};
const editorSelector='.msg-form__contenteditable,[contenteditable="true"][role="textbox"],.msg-form [contenteditable="true"],.msg-form [contenteditable="plaintext-only"],[contenteditable="true"][aria-label*="message" i],[contenteditable="true"][data-placeholder*="message" i],[contenteditable="true"]';
const editors=queryAllDeep(editorSelector).filter(e=>visible(e)&&e.getAttribute('contenteditable')!=='false');
if(!editors.length)return {ready:false,reason:'No visible message editor found',messages:[]};
const panels=[];
for(const editor of editors){
 let panel=editor.parentElement;
 while(panel&&panel!==document.body){
  const names=panelHeaderNames(panel);
  if(names.some(n=>namesMatch(n, arguments[0]))){
   const pillNames=new Set(queryAllDeep('.artdeco-pill__text,.artdeco-pill,button[aria-label^="Remove " i]',panel).filter(visible).map(p=>clean(extractHeaderText(p))).filter(Boolean));
   if(pillNames.size>1)return {ready:false,reason:'Multiple recipients in the compose panel',messages:[]};
   panels.push({panel,editor});break;
  }
  // Never climb out of this chat and borrow a recipient from another panel.
  if(panel.matches('.msg-overlay-conversation-bubble,.msg-convo-wrapper,.msg-thread'))break;
  panel=panel.parentElement;
 }
}
// Transcript-first mode: when the caller already opened a recipient-specific
// link, a single visible conversation editor is enough to read the thread.
// The caller still verifies the recipient from the URL URN or header names.
if(!panels.length&&arguments[2]){
 const loose=editors.filter(e=>!inSidebar(e));
 if(loose.length===1){
  const editor=loose[0];
  const panel=editor.closest('.msg-overlay-conversation-bubble,.msg-convo-wrapper,.msg-thread')||editor.parentElement;
  if(panel)panels.push({panel,editor});
 }
}
if(panels.length!==1)return {ready:false,reason:'Recipient panel is missing or ambiguous',messages:[]};
const {panel,editor}=panels[0];
if(editor.getAttribute('aria-disabled')==='true'||queryAllDeep('[aria-busy="true"],.artdeco-loader,.msg-s-message-list__loading-indicator',panel).some(visible))return {ready:false,reason:'Conversation is still loading',messages:[]};
if(arguments[1]==='editor')return editor;
if(arguments[1]==='editor_text')return editor.innerText||editor.textContent||'';
if(arguments[1]==='send_button'){
 const isSendToggle=b=>b.matches('.msg-form__send-toggle,[data-test-msg-ui-send-mode-toggle-presenter__button]')||/send option/i.test(((b.getAttribute('aria-label')||'')+' '+(b.innerText||b.textContent||'')));
 const isRealSend=b=>{
  if(!visible(b)||b.disabled||isSendToggle(b))return false;
  if(b.matches('.msg-form__send-button,.msg-form button[type="submit"],[data-control-name="send"]'))return true;
  return clean(b.innerText||b.textContent||'')==='send'||clean(b.getAttribute('aria-label')||'')==='send';
 };
 return queryAllDeep('.msg-form__send-button,.msg-form button[type="submit"],[data-control-name="send"],button',panel).find(isRealSend)||null;
}

const isSduiMetaText=t=>{
 const s=(t||'').replace(/\s+/g,' ').trim();
 if(!s)return true;
 if(/^[•·]$/.test(s))return true;
 if(/^\((?:he|she|they|ze|xe)\/[^)]+\)$/i.test(s))return true;
 if(/^\d{1,2}:\d{2}(?:\s*[ap]\.?m\.?)?$/i.test(s))return true;
 if(/^(?:show message actions|edited|\(edited\)|sent|delivered|seen)$/i.test(s))return true;
 return false;
};
const extractSduiBody=item=>{
 const ps=[...item.querySelectorAll('p')].filter(p=>{
  if(!visible(p))return false;
  if(p.closest('button,a,[id$=".reactionBar"],[componentkey$=".reactionBar"]'))return false;
  if(p.querySelector('a[href*="/in/"]'))return false;
  const txt=(p.innerText||p.textContent||'').trim();
  return !isSduiMetaText(txt);
 });
 const parts=ps.map(p=>(p.innerText||p.textContent||'').replace(/\s*\(Edited\)\s*$/i,'').trim()).filter(Boolean);
 return parts.join('\n').trim();
};

let sender='',day='',clock='';const messages=[];let hasReactions=false;
const sduiList=queryAllDeep('[data-testid^="MessageList"],[componentkey^="messenger_MessageList"]',panel)[0];
const itemSelector='.msg-s-message-list__time-heading,.msg-s-event-listitem,.msg-s-message-list__event,[data-event-urn],[class*="msg-s-event-listitem"],li[class*="message"],[data-view-name="message-thread-list"] [role="listitem"],[data-view-name*="message-item"],[data-testid^="MessageList"] [role="listitem"],[componentkey^="messenger_MessageList"] [role="listitem"]';
const rawItems=queryAllDeep(itemSelector,panel).filter(visible);
const items=rawItems.filter(el=>!rawItems.some(other=>other!==el&&other.contains(el)));
for(const item of items){
 if(item.matches('.msg-s-message-list__time-heading')){day=(item.innerText||item.textContent||'').trim();continue;}
 // Check immediately preceding SDUI date separator if any (hr[role="presentation"] sibling)
 if(sduiList&&item.matches('[role="listitem"]')){
  let prev=item.previousElementSibling;
  while(prev&&prev.querySelector&&prev.querySelector('hr[role="presentation"]')){
   const dtxt=(prev.innerText||prev.textContent||'').trim();
   if(dtxt)day=dtxt;
   break;
  }
 }
 const senderLink=[...item.querySelectorAll('a[href*="/in/"]')].find(a=>cleanHeaderText(a.innerText||a.textContent||''));
 const nameEl=senderLink||item.querySelector('.msg-s-message-group__name,[data-test-msg-sender],.msg-s-message-group__profile-link,h4,a[href*="/in/"],[data-view-name*="sender"]')||item.closest('.msg-s-message-group')?.querySelector('.msg-s-message-group__name,[data-test-msg-sender],.msg-s-message-group__profile-link,h4,a[href*="/in/"]');
 const foundSender=nameEl?extractHeaderText(nameEl):'';
 if(foundSender)sender=foundSender;
 const stampEl=item.querySelector('.msg-s-message-group__timestamp,time,[data-test-msg-timestamp]');
 if(stampEl&&(stampEl.innerText||stampEl.textContent||'').trim()){
  clock=(stampEl.innerText||stampEl.textContent||'').trim();
 }else if(item.matches('[role="listitem"]')){
  const timeP=[...item.querySelectorAll('p')].find(p=>/^\d{1,2}:\d{2}(?:\s*[ap]\.?m\.?)?$/i.test((p.innerText||p.textContent||'').trim()));
  if(timeP)clock=(timeP.innerText||timeP.textContent||'').trim();
 }
 const legacyBody=item.querySelector('.msg-s-event-listitem__body,.msg-s-event-listitem__message-bubble,[data-test-msg-body],[class*="event-listitem__body"],[class*="message-bubble"],[data-view-name*="message-body"]');
 const legacyText=legacyBody&&visible(legacyBody)?(legacyBody.innerText||legacyBody.textContent||'').trim():'';
 const sduiText=!legacyText&&item.matches('[role="listitem"]')?extractSduiBody(item):'';
 const bodyText=legacyText||sduiText;
 const mediaEl=item.querySelector('.msg-s-event-listitem__attachment,.msg-s-event-listitem__media,[class*="msg-s-event-listitem__shared"],video,audio,img[src*="dms/image"]:not([alt*="profile" i]),img[src*="media"]:not([alt*="profile" i])');
 const media=mediaEl&&!mediaEl.closest('a[href*="/in/"],figure')?mediaEl:null;
 const reactionEls=[...item.querySelectorAll('.msg-s-event-listitem__reactions,.reactions-react-button,[class*="reaction-badge"],[class*="msg-reactions"],[data-test*="reaction"],button[aria-label*="reaction" i],span[aria-label*="reacted" i],[id$=".reactionBar"] button,[id$=".reactionBar"] span,[componentkey$=".reactionBar"] button,[componentkey$=".reactionBar"] span')].filter(r=>visible(r)&&!/^add\b/i.test((r.getAttribute('aria-label')||'').trim())&&!/^react\b/i.test((r.getAttribute('aria-label')||'').trim()));
 const reactions=[];
 for(const r of reactionEls){
  const rt=((r.getAttribute('aria-label')||'')+' '+(r.innerText||r.textContent||'')).replace(/\s+/g,' ').trim();
  if(rt&&!reactions.includes(rt))reactions.push(rt);
 }
 if(reactions.length)hasReactions=true;
 const text=bodyText||(media&&visible(media)?'[Media/Attachment]':'');
 if(text){
  const entry={sender,text};
  const timeStr=[day,clock].filter(Boolean).join(' ').trim();
  if(timeStr)entry.time=timeStr;
  if(reactions.length)entry.reactions=reactions;
  messages.push(entry);
 }
}
const msgItems=items.filter(el=>!el.matches('.msg-s-message-list__time-heading'));
if(msgItems.length&&!messages.length)return {ready:false,reason:'Message content could not be read',messages:[]};
const hasList=!!queryAllDeep('.msg-s-message-list-content,.msg-s-message-list,[data-view-name="message-thread-list"],.msg-thread__conversation-container,ul[class*="msg-s-message-list"],[data-testid^="MessageList"],[componentkey^="messenger_MessageList"]',panel).length;
const hasRecipient=panelHeaderNames(panel).some(n=>namesMatch(n, arguments[0]));
const isReady=hasList||hasRecipient||(editor&&visible(editor));
return {ready:isReady,empty:messages.length===0,messages,has_reactions:hasReactions,reason:isReady?'':'Message history container has not loaded',recipient:arguments[0],headers:[...new Set(panelHeaderNames(panel))]};
"""

HEADER_SCRIPT = SCRIPT[:SCRIPT.index('const editorSelector=')] + r"""
const out=[];const seen=new Set();
const add=v=>{const t=cleanHeaderText(v);if(t&&!seen.has(t)){seen.add(t);out.push(t);}};
for(const el of queryAllDeep(headers)){
 if(visible(el)&&!inSidebar(el)&&!inMessageBubble(el))add(extractHeaderText(el));
}
if(!out.length){
 const scopes=queryAllDeep('.msg-overlay-conversation-bubble,.msg-convo-wrapper,.msg-thread,[data-view-name="message-thread"],[data-view-name="messaging-thread"],.scaffold-layout__detail,main,[role="main"]').filter(visible);
 for(const scope of scopes){
  for(const el of queryAllDeep(fallbackPanelHeaders,scope)){
   if(visible(el)&&!inSidebar(el)&&!inMessageBubble(el))add(extractHeaderText(el));
  }
 }
}
if(!out.length){
 const m=(location.pathname||'').match(/^\/messaging\/thread\/([^/]+)/);
 if(m&&m[1]){
  const tid=m[1];
  for(const link of queryAllDeep('a[href*="/messaging/thread/"]')){
   const href=link.getAttribute('href')||'';
   if(href.includes(tid)&&visible(link)){
    const row=link.closest('.msg-conversation-listitem,.msg-conversation-card,li,[role="listitem"]')||link;
    const title=row.querySelector('.msg-conversation-listitem__participant-names,.msg-conversation-card__participant-names,h3,[data-test-conversation-participant-name]');
    add(extractHeaderText(title||link));
   }
  }
 }
}
return out;
"""

DIAG_SCRIPT = SCRIPT[:SCRIPT.index('const editorSelector=')] + r"""
const ed=[...queryAllDeep('[contenteditable="true"]')].filter(visible).length;
const links=queryAllDeep('a[href*="/in/"]').filter(e=>visible(e)&&!inSidebar(e)).slice(0,5).map(extractHeaderText).filter(Boolean);
const headings=queryAllDeep('h1,h2,h3').filter(e=>visible(e)&&!inSidebar(e)).slice(0,5).map(extractHeaderText).filter(Boolean);
return {url:location.pathname,title:document.title,editors:ed,links,headings};
"""


def header_candidates(driver):
    res = driver.execute_script(HEADER_SCRIPT)
    return [c for c in res if isinstance(c, str)] if isinstance(res, list) else []


def diagnose(driver):
    try:
        res = driver.execute_script(DIAG_SCRIPT)
        return res if isinstance(res, dict) else {}
    except Exception as exc:
        return {'error': str(exc)}


def find_editor(driver, name, allow_single=False):
    result = driver.execute_script(SCRIPT, name, 'editor', allow_single)
    return result if result is not None and not isinstance(result, dict) else None


def find_send_button(driver, name, allow_single=False):
    result=driver.execute_script(SCRIPT,name,'send_button',allow_single)
    return result if result is not None and not isinstance(result,dict) else None


def editor_text(driver, name, allow_single=False):
    result=driver.execute_script(SCRIPT,name,'editor_text',allow_single)
    return result if isinstance(result,str) else None


def read(driver, name, stop=None, timeout=15, diagnostics=None, empty_settle=2, allow_single=False):
    deadline=time.monotonic()+timeout
    empty_since=None
    while time.monotonic()<deadline:
        if stop is not None and stop.is_set(): return None
        try: result=driver.execute_script(SCRIPT,name,None,allow_single)
        except Exception as exc:
            result=None
            if diagnostics is not None: diagnostics['reason']='Conversation reader error: '+type(exc).__name__
        if diagnostics is not None and result:
            diagnostics['reason']=result.get('reason') or 'Waiting for conversation to settle'
        if result and result.get('ready'):
            if result.get('messages'): return result['messages']
            if result.get('empty'):
                if empty_since is None: empty_since=time.monotonic()
                if time.monotonic()-empty_since>=empty_settle: return []
            else: empty_since=None
        else: empty_since=None
        if stop is not None: stop.wait(.25)
        else: time.sleep(.25)
    return None
