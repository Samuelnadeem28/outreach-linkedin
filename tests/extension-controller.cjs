const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync('extension/background.js','utf8');
function fixture({old=false,tabs=[{id:7,active:true,url:'https://www.linkedin.com/messaging/'}],fail=false}={}){
 let state={last_error:'Old deadline error'},listener,injected=0,checks=0;
 const hook={addListener(){}};const forbidden=()=>{throw Error('Unexpected tab navigation');};
 const chrome={storage:{local:{async get(defaults){return {...defaults,...state}},async set(p){Object.assign(state,p)}}},scripting:{async executeScript(){injected++;old=false;}},tabs:{async query(){return tabs},async get(id){return tabs.find(t=>t.id===id)},async sendMessage(id,m){if(m.type==='previewPing'){if(old)throw Error('No receiver');return {version:'2.8.0'}}if(m.type==='previewCheck'){checks++;if(fail)throw Error('Connection lost. Refresh inbox and try again.');return {version:'2.8.0',result:{scanned:2,unread:1,skipped:1,unlinked:[{preview_key:'Unknown|avatar',name:'Unknown',preview:'Hello'}],entries:[{url:'https://www.linkedin.com/messaging/thread/example/',name:'Riya',preview:'Riya: Hello',direction:'inbound',unread:true,dateLabel:'Today'}]}}}},create:forbidden,update:forbidden,remove:forbidden,reload:forbidden,onUpdated:hook,onRemoved:hook},runtime:{onInstalled:hook,onStartup:hook,onMessage:{addListener(fn){listener=fn}}},alarms:{create(){},onAlarm:hook}};
 const context=vm.createContext({chrome,crypto:require('node:crypto').webcrypto,TextEncoder,URL,Date,console,setTimeout,clearTimeout,AbortSignal});vm.runInContext(source,context);
 return {run:s=>vm.runInContext(s,context),get state(){return state},get injected(){return injected},get checks(){return checks},message:m=>new Promise(resolve=>listener(m,{},resolve))};
}
(async()=>{
 const f=fixture({old:true});await f.run("control('rescan')");assert.equal(f.injected,1);assert.equal(f.state.enabled,false);assert.equal(f.state.last_error,'');assert.equal(f.state.lastCheck.scanned,2);assert.equal(f.state.lastCheck.changed,2);assert.equal(f.state.outbox.length,2);assert.equal(f.state.job,null);
 await f.run("control('rescan')");assert.equal(f.injected,1);assert.equal(f.state.lastCheck.changed,0);assert.equal(f.state.outbox.length,2);
 const before=f.checks;await f.run('tick()');assert.equal(f.checks,before);
 await f.message({type:'configure',token:'',ownName:'Samuel'});assert.equal(f.state.enabled,false);assert.equal(f.checks,before);
 const bad=fixture({fail:true});await bad.run("control('rescan')");assert.equal(bad.state.enabled,false);assert.match(bad.state.last_error,/Connection lost/);assert.equal(bad.state.job,null);
 const many=fixture({tabs:[{id:1,url:'https://www.linkedin.com/messaging/'},{id:2,url:'https://www.linkedin.com/messaging/'}]});await many.run("control('rescan')");assert.equal(many.checks,0);assert.match(many.state.status,/More than one/);
 const background=fixture({tabs:[{id:1,active:false,url:'https://www.linkedin.com/messaging/'}]});await background.run("control('rescan')");assert.equal(background.checks,1);
 const none=fixture({tabs:[]});await none.run("control('rescan')");assert.equal(none.checks,0);assert.match(none.state.status,/Open your LinkedIn inbox/);
 await assert.rejects(f.run("control('sheet')"),/manually/);
 console.log('Controller passed: missing reader recovery, one-shot completion, stale error clearing, preview deduplication, immediate failure, tab choice, idle settings, no tab navigation.');
})().catch(e=>{console.error(e);process.exitCode=1});
