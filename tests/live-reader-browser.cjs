const {chromium}=require('C:/Users/samue/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const {execFileSync}=require('node:child_process'),assert=require('node:assert/strict');
const script=JSON.parse(execFileSync('python',['-c',"import ast,json; tree=ast.parse(open('app.py',encoding='utf-8').read()); fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='_scrape_full_transcript'); print(json.dumps(next(n.value.value for n in ast.walk(fn) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='script' for t in n.targets))))"],{encoding:'utf8'}));
(async()=>{const b=await chromium.launch({channel:'chrome',headless:true});try{
 const p=await b.newPage();
 const panel=(name,text,hidden='')=>`<section class="msg-thread" ${hidden}><a class="msg-thread__link-to-profile">${name}</a><ul class="msg-s-message-list-content"><li><span class="msg-s-message-list__time-heading">Sep 15</span><div class="msg-s-event-listitem"><span class="msg-s-message-group__name">${name}</span><span class="msg-s-message-group__timestamp">10:00 AM</span><p class="msg-s-event-listitem__body">${text}</p></div></li></ul></section>`;
 await p.setContent(panel('Hidden Person','Do not capture this','hidden')+panel('James Conway','Thanks, can we talk?')+panel('Another Person','Other conversation'));
 let result=await p.evaluate(script=>new Function(script).call(null,'James Conway'),script);
 assert.equal(result.length,1);assert.equal(result[0].sender,'James Conway');assert.equal(result[0].text,'Thanks, can we talk?');assert.equal(result[0].time,'Sep 15 10:00 AM');
 result=await p.evaluate(script=>new Function(script).call(null,'Missing Person'),script);assert.deepEqual(result,[]);
 console.log('Live reader passed: selected verified pane only, hidden and unrelated conversations excluded, ambiguous pane rejected.');
}finally{await b.close();}})().catch(e=>{console.error(e);process.exitCode=1});
