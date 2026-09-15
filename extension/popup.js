const $=id=>document.getElementById(id);
async function render(initial=false){const s=await chrome.storage.local.get({token:'',ownName:'',status:'Paused',syncStatus:'',outbox:[],contacts:{},checked:{},last_error:''});
  if(initial){$('token').value=s.token;$('ownName').value=s.ownName;}
  $('status').textContent=s.status+' · '+s.syncStatus;$('error').textContent=s.last_error;
  $('counts').replaceChildren();for(const [label,value] of [['Found',Object.keys(s.contacts).length],['Captured',Object.keys(s.checked).length],['Pending',s.outbox.length]]){const cell=document.createElement('span');cell.textContent=label;const number=document.createElement('strong');number.textContent=value;cell.append(number);$('counts').append(cell);}
  const select=$('contacts'),previous=select.value;select.replaceChildren();for(const c of Object.values(s.contacts)){const option=document.createElement('option');option.value=c.url;option.textContent=c.name||'Unnamed conversation';select.append(option);}if(s.contacts[previous])select.value=previous;select.onchange=()=>{$('contactName').value=s.contacts[select.value]?.name||'';};if(initial||document.activeElement!==$('contactName'))select.onchange();
}
async function command(message){const r=await chrome.runtime.sendMessage(message);if(r?.error)throw Error(r.error);await render();}
for(const [id,fn] of Object.entries({start:()=>command({type:'configure',token:$('token').value.trim(),ownName:$('ownName').value.trim()}),stop:()=>command({type:'pause'}),rescan:()=>command({type:'rescan'}),saveName:()=>command({type:'rename',url:$('contacts').value,name:$('contactName').value.trim()})}))$(id).onclick=async()=>{$(id).disabled=true;try{await fn();}catch(e){$('error').textContent=e.message;}finally{$(id).disabled=false;}};
$('export').onclick=async()=>{const s=await chrome.storage.local.get({contacts:{}});const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(s.contacts,null,2)],{type:'application/json'}));a.download='outreach-conversations.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);};
render(true);setInterval(()=>render(),3000);
