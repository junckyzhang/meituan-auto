import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFileSync} from 'node:fs';
import {BASE,pairingNonce,TRAFFIC,HOME,STORE_DETAILS} from '../chrome-extension/policy.mjs';
import {regionStorageKey} from '../chrome-extension/identity-region.mjs';
import {prepareAutomationTab,automationTabKey,taskPage,DEFAULT_PROMO} from '../chrome-extension/automation-tab.mjs';
import {promotionEntryStore} from '../chrome-extension/promotion-entry.mjs';
import {PRODUCT_PAGE} from '../chrome-extension/products.mjs';
import {SampleLease} from '../chrome-extension/order-sample-core.mjs';

import {storeDetailIds} from '../chrome-extension/store-details.mjs';
test('连锁登录账号与资料页门店编号分别识别',()=>{
  assert.deepEqual(storeDetailIds('登录账号：chain_demo_123\n门店ID：\n001234'),['001234']);
  assert.deepEqual(storeDetailIds('登录账号：123456\n门店ID：chain_demo_123'),[]);
  assert.deepEqual(storeDetailIds('门店id 1234\n门店 ID：5678'),['1234','5678']);
});
const promo=HOME+'#https://waimaieapp.meituan.com/ad/v1/rpc?bsid=test-only#/subapp/isomor_sg_onestop/pages/onestop/index';
const job={id:'job',protocol:3,automatic_navigation:true,kind:'agent.collect_traffic',source_directory:'Profile 2',expected_store_id:'store-a'};
function fixture(initial=[]){
  const tabs=new Map(initial.map(t=>[t.id,{...t}])),session={},local={},calls=[];let next=100;
  const storage=data=>({get:async key=>typeof key==='string'?{[key]:data[key]}:{...data},set:async values=>Object.assign(data,values),remove:async key=>delete data[key],setAccessLevel:async()=>{}});
  const api={storage:{session:storage(session),local:storage(local)},tabs:{
    get:async id=>{if(!tabs.has(id))throw Error('closed');return {...tabs.get(id)};},
    query:async()=>[...tabs.values()],
    create:async data=>{const tab={...data,id:next++,windowId:1};tabs.set(tab.id,tab);calls.push(['create',data]);return {...tab};},
    update:async(id,data)=>{const tab={...tabs.get(id),...data};tabs.set(id,tab);calls.push(['update',id,data]);return {...tab};},
    onUpdated:{addListener:()=>{}}
  }};
  return {api,tabs,session,local,calls};
}
test('any foreground page, zero or multiple merchant tabs needs no manual selection',async()=>{
  for(const initial of [[],[{id:1,url:'chrome://newtab/'}],[{id:1,url:'https://example.com'}],
    [{id:1,url:HOME},{id:2,url:promo},{id:3,url:'https://example.com'}]]){
    const f=fixture(initial);const tab=await prepareAutomationTab(f.api,job);
    assert.equal(tab.url,TRAFFIC);assert.equal(f.calls[0][0],'create');
    for(const old of initial)assert.deepEqual(f.tabs.get(old.id),old);
    assert.equal(f.session[automationTabKey(job)],tab.id);
  }
});
test('traffic then promotion uses one owned tab and exact configured route without menu lookup',async()=>{
  const f=fixture([{id:1,url:'https://example.com'}]);
  const traffic=await prepareAutomationTab(f.api,job);
  const ad=await prepareAutomationTab(f.api,{...job,kind:'agent.collect_promo',promotion_url:promo});
  assert.equal(ad.id,traffic.id);assert.equal(ad.url,promo);
  assert.equal(f.tabs.get(1).url,'https://example.com');
  assert.equal(f.calls.filter(c=>c[0]==='create').length,1);
  assert.equal((await prepareAutomationTab(f.api,job)).url,TRAFFIC);
});
test('task tab navigated elsewhere or closed is recovered automatically',async()=>{
  const f=fixture();const first=await prepareAutomationTab(f.api,job);
  for(const url of ['https://example.com','chrome://newtab/',HOME+'#/broken']){
    f.tabs.get(first.id).url=url;
    assert.equal((await prepareAutomationTab(f.api,job)).url,TRAFFIC);
  }
  f.tabs.delete(first.id);
  const replacement=await prepareAutomationTab(f.api,job);
  assert.notEqual(replacement.id,first.id);assert.equal(replacement.url,TRAFFIC);
});
test('tab and live route caches are isolated by store and browser profile',async()=>{
  const f=fixture();const first=await prepareAutomationTab(f.api,job);
  await promotionEntryStore(f.api,job.expected_store_id,first.id).save(promo);
  const live=await prepareAutomationTab(f.api,{...job,kind:'agent.collect_promo'});
  assert.equal(live.url,promo);
  for(const change of [{expected_store_id:'other-store'},{source_directory:'Profile 3'}]){
    const other=await prepareAutomationTab(f.api,{...job,...change,kind:'agent.collect_promo'});
    assert.notEqual(other.id,first.id);assert.equal(other.url,DEFAULT_PROMO);
  }
});
test('read, write, inventory and verification have explicit destinations',()=>{
  for(const kind of ['agent.collect_promo','agent.promotion_read','agent.promotion_write'])assert.equal(taskPage({...job,kind,promotion_url:promo}),promo);
  assert.equal(taskPage({...job,kind:'agent.collect_products'}),PRODUCT_PAGE);
  assert.equal(taskPage({...job,kind:'verify'}),STORE_DETAILS);
});
test('invalid routes and cancelled jobs cannot navigate and login redirects remain explicit',async()=>{
  const f=fixture();
  await assert.rejects(prepareAutomationTab(f.api,{...job,kind:'agent.collect_promo',promotion_url:'https://evil.test'}),/PROMO_ROUTE_INVALID/);
  await assert.rejects(prepareAutomationTab(f.api,job,async()=>{throw Error('expired');}),/expired/);
  assert.equal(f.calls.length,0);
  const create=f.api.tabs.create;f.api.tabs.create=async data=>{const t=await create(data);f.tabs.get(t.id).url='https://shangoue.meituan.com/login';return t;};
  await assert.rejects(prepareAutomationTab(f.api,job),/LOGIN_REQUIRED/);
});

const flush=()=>new Promise(resolve=>setImmediate(resolve));
const workerSource=readFileSync(new URL('../chrome-extension/worker.js',import.meta.url),'utf8');
async function worker(command=job,{lease=null,checkpointResponse=null}={}){
  const f=fixture([{id:1,url:'https://example.com'}]);
  if(lease)f.session.orderSampleLease=lease;
  Object.assign(f.local,{connection:{token:'test',source_directory:'Profile 2'},selectedTab:999});
  const sessions=[],requests=[];let delivered=false;
  let listener;
  Object.assign(f.api,{runtime:{id:'extension',getURL:path=>'chrome-extension://extension/'+path,onMessage:{addListener:fn=>{listener=fn;}}},alarms:{create:async()=>{},onAlarm:{addListener:()=>{}}},action:{setBadgeText:()=>{}}});
  const context=vm.createContext({chrome:f.api,BASE,pairingNonce,prepareAutomationTab,regionStorageKey,SampleLease,
    DesktopSession:class{constructor(tabId,job){sessions.push({tabId,job});}async run(){if(checkpointResponse)await this.saveOrderProgress({phase:'card',revision:1,order:{}});return {source_directory:'Profile 2',collection:{parts:['funnel'],metrics:{}}};}},
    AbortSignal:{timeout:()=>undefined},setTimeout:()=>1,clearTimeout:()=>{},
    fetch:async(url,options)=>{requests.push([url,JSON.parse(options.body)]);if(url.endsWith('/order-progress')&&checkpointResponse)return checkpointResponse;return {ok:true,json:async()=>{
      if(url.endsWith('/poll')){if(delivered)return null;delivered=true;return command;}
      return {active:true,ok:true};
    }};}});
  vm.runInContext(workerSource.replace(/^import .*;$/gm,''),context);
  for(let i=0;i<5;i++)await flush();
  return {...f,sessions,requests,context,message:(message,sender)=>new Promise(resolve=>listener(message,sender,resolve))};
}
test('real worker dispatch automatically opens the task page despite obsolete selectedTab',async()=>{
  const f=await worker();assert.equal(f.sessions.length,1);
  assert.equal(f.tabs.get(f.sessions[0].tabId).url,TRAFFIC);
  assert.equal(f.sessions[0].job.automatic_navigation,true);
  assert.equal(f.requests.find(([url])=>url.endsWith('/poll'))[1].supports_auto_navigation,true);
  assert.ok(f.requests.some(([url])=>url.endsWith('/complete')));
  assert.equal(f.local.lastCollection.error_code,null);
  assert.equal(f.tabs.get(1).url,'https://example.com');
});
test('worker refuses a job from a different bound Chrome profile before navigation',async()=>{
  const f=await worker({...job,source_directory:'Profile 8'});
  assert.equal(f.sessions.length,0);assert.equal(f.calls.length,0);
  assert.equal(f.local.lastCollection.error_code,'SOURCE_PROFILE_ACK_MISMATCH');
});
test('old connectors receive an update error instead of silently losing configured navigation',async()=>{
  const f=await worker({...job,automatic_navigation:undefined});
  assert.equal(f.sessions.length,0);assert.equal(f.calls.length,0);
  assert.equal(f.local.lastCollection.error_code,'BROWSER_WORKER_UPDATE_REQUIRED');
});
test('configured promotion route reaches execution but never appears in receipts or status',async()=>{
  const f=await worker({...job,kind:'agent.collect_promo',promotion_url:promo});
  assert.equal(f.tabs.get(f.sessions[0].tabId).url,promo);
  assert.equal(JSON.stringify(f.local).includes('test-only'),false);
  assert.equal(JSON.stringify(f.requests.filter(([url])=>url.endsWith('/complete'))).includes('test-only'),false);
});

const popupSource=readFileSync(new URL('../chrome-extension/popup.js',import.meta.url),'utf8');
async function popup(state){
  const elements=Object.fromEntries(['#status','#version','#collection-status','#order-sample'].map(id=>[id,{textContent:'',addEventListener(name,fn){this[name]=fn;}}]));
  const context=vm.createContext({document:{querySelector:id=>elements[id]},crypto,
    chrome:{runtime:{getManifest:()=>({version:'1.7.4'}),getURL:path=>'chrome-extension://extension/'+path},
      tabs:{query:async()=>[{id:42}]},windows:{create:async value=>{elements.opened=value;}},storage:{local:{get:async()=>state}}}});
  vm.runInContext(popupSource,context);await flush();return elements;
}
test('popup explains automatic navigation and shows failures without confirmation controls',async()=>{
  const p=await popup({connection:{name:'测试店',source_directory:'Profile 2'},collectionSteps:{'agent.collect_promo':{
    state:'failed',error_code:'LOGIN_REQUIRED',stage:'page',at:'2026-11-19T04:00:00Z',storeId:'store-a'}}});
  assert.match(p['#status'].textContent,/无需选择标签页或人工核验确认/);
  assert.match(p['#version'].textContent,/1.7.4/);
  assert.match(p['#collection-status'].textContent,/推广：LOGIN_REQUIRED/);
  const html=readFileSync(new URL('../chrome-extension/popup.html',import.meta.url),'utf8');
  assert.equal((html.match(/<button/g)||[]).length,1);assert.match(html,/单笔订单演示/);assert.doesNotMatch(html,/<input/);
  await p['#order-sample'].click();assert.match(p.opened.url,/order-sample.html\?tab=42&view=/);assert.equal(p.opened.type,'popup');
});
test('worker does not claim automated jobs during a demo and resumes after its lease expires',async()=>{
  const f=await worker(job,{lease:{owner:'sample',id:'lease',until:Date.now()+30000}});
  assert.equal(f.requests.length,0);assert.equal(f.sessions.length,0);
  f.session.orderSampleLease.until=Date.now()-1;
  await vm.runInContext('poll()',f.context);
  assert.equal(f.sessions.length,1);assert.ok(f.requests.some(([url])=>url.endsWith('/complete')));
});
test('worker accepts demo acquisition only from its recorder page and requires ownership for release',async()=>{
  const f=await worker(null);
  const recorder={id:'extension',url:'chrome-extension://extension/order-sample.html?view=1',documentId:'doc1'};
  const bad=await f.message({type:'order-sample:acquire'},{...recorder,url:'https://example.com'});assert.equal(bad.error,'ORDER_SAMPLE_EXPIRED');
  const {lease}=await f.message({type:'order-sample:acquire'},recorder);assert.ok(lease.id);
  const other=await f.message({type:'order-sample:release',id:lease.id},{...recorder,documentId:'doc2'});assert.equal(other.error,'ORDER_SAMPLE_EXPIRED');
  const released=await f.message({type:'order-sample:release',id:lease.id},recorder);assert.equal(released.lease.released,true);
});

test('worker continues after a durable local progress receipt and reports the backup folder',async()=>{
  const f=await worker({...job,kind:'agent.collect_orders'},{checkpointResponse:{ok:true,
    json:async()=>({saved:false,local_file:'/private/test/订单-15.xlsx',cause:'ORDER_PROGRESS_API_UNAVAILABLE'})}});
  assert.equal(f.local.lastCollection.error_code,null);
  assert.equal(f.local.lastCollection.localProgress.folder,'/private/test');
  assert.ok(f.requests.find(([url])=>url.endsWith('/complete'))[1].result.collection);
});
test('worker propagates an expired checkpoint lease without retrying or reporting collection success',async()=>{
  const f=await worker({...job,kind:'agent.collect_orders'},{checkpointResponse:{ok:false,status:409,
    json:async()=>({error:'BROWSER_LEASE_EXPIRED'})}});
  assert.equal(f.local.lastCollection.error_code,'BROWSER_LEASE_EXPIRED');
  assert.equal(f.requests.filter(([url])=>url.endsWith('/order-progress')).length,1);
  assert.equal(f.requests.find(([url])=>url.endsWith('/complete'))[1].result.collection,undefined);
});
