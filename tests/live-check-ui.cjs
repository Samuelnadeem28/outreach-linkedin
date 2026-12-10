const {chromium}=require('C:/Users/samue/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const assert=require('node:assert/strict');
(async()=>{const browser=await chromium.launch({channel:'chrome',headless:true});try{
 const p=await browser.newPage({viewport:{width:1440,height:1000}});p.setDefaultTimeout(12000);const errors=[],requests=[],sends=[];p.on('pageerror',e=>errors.push(e.message));
 let started=false;
 await p.route('**/api/memory/live-check',r=>{
  if(r.request().method()==='POST'){requests.push(r.request().postDataJSON());started=true;return r.fulfill({json:{running:true,done:0,total:146,current:'Person 0',results:[],error:''}});}
  return r.fulfill({json:started?{running:false,done:146,total:146,current:'',error:'',results:Array.from({length:146},(_,i)=>({name:'Person '+i,status:i===1?'replied':'no_reply',reason:i===1?'An incoming reply was found.':'Live history checked; follow-up only.'}))}:{running:false,done:0,total:0,current:'',results:[],error:''}});
 });
 await p.route('**/start',r=>{sends.push(true);return r.fulfill({json:{status:'error'}});});
 await p.goto('http://127.0.0.1:5002');
 await p.locator('#names').fill(Array.from({length:146},(_,i)=>'Person '+i).join('\n'));
 await p.locator('#urls').fill(Array.from({length:146},(_,i)=>'https://www.linkedin.com/messaging/thread/'+i+'/').join('\n'));
 await p.locator('#li_at').evaluate(el=>{el.value='fixture-session';});
 await p.locator('#checkOutreachList').click();await p.locator('[data-begin-live]').click();
 await p.waitForFunction(()=>document.querySelector('.live-progress')?.textContent.includes('146 / 146'),null,{timeout:12000});
 assert.equal(requests.length,1);assert.equal(requests[0].names.split('\n').length,146);assert.equal(requests[0].urls.split('\n').length,146);assert.equal(await p.locator('[data-live-results] .review-row').count(),146);assert.equal(await p.locator('[data-review-live]').isDisabled(),false);assert.equal(sends.length,0);
 await p.screenshot({path:'data/live-check-list.png'});await p.setViewportSize({width:390,height:844});assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);await p.locator('[data-close-live]').click();assert.deepEqual(errors,[]);
 console.log('Live-check UI passed: exact 146-row payload, complete progress and all results, mobile fit, no send request. Live worker was mocked.');
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exitCode=1});
