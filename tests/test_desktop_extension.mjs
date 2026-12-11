import test from 'node:test';
import assert from 'node:assert/strict';
import {pairingNonce,parsePart,responsePart,HOME,snapshot} from '../chrome-extension/policy.mjs';
import {pageIdentityRegion} from '../chrome-extension/identity-region.mjs';
import {DesktopSession} from '../chrome-extension/session.mjs';
import {prepareAutomationTab} from '../chrome-extension/automation-tab.mjs';

test('pairing only accepts the exact localhost connection page with a random fragment',()=>{
  const nonce='a'.repeat(43);
  assert.equal(pairingNonce('http://127.0.0.1:18765/connect#'+nonce),nonce);
  for(const url of ['https://evil.test/connect#'+nonce,'http://localhost:18765/connect#'+nonce,'http://127.0.0.1:18765/connect#short'])assert.equal(pairingNonce(url),null);
});
test('business response parsing keeps endpoint restrictions and original metric units',()=>{
  const url='https://shangoue.meituan.com/bizdataAnalysis/flowAnalysisV2/funnelChart?poiId=12345';
  assert.equal(responsePart(url),'funnel');
  assert.equal(responsePart(url.replace('shangoue.meituan.com','evil.test')),null);
  assert.deepEqual(parsePart('plans',{data:{planAndUnitList:[{bidInfos:[{bid:123}]}],commonInfo:{minBid:100,maxBid:200,productOrientMaxBid:50}}}),{ad_bid:1.23,ad_final_bid_range:'1-2.5'});
  assert.throws(()=>snapshot('traffic','mt179070g',{poi_view_uv:0,poi_enter_uv:0},new Set(['funnel'])),/INVALID/);
});

test('page script exceptions are not misreported as an unconfirmed store or login',async()=>{
  const session=new DesktopSession(7,{duration_seconds:60},async()=>{});
  session.send=async(method)=>method==='Page.createIsolatedWorld'?{executionContextId:1}:{exceptionDetails:{text:'Uncaught'}};
  await assert.rejects(session.evaluate({id:'main'},pageIdentityRegion),e=>e.message==='PAGE_STORE_READ_FAILED'&&e.stage==='identity');
});

function environment({store='12345',missing=false,status=200,partStatus={},invalidParts=[],waitForPromoTab=false,otherTab=false,cached=false,header='mt179070g',headerAfter,ambiguous=false,changed=false,dataset='traffic',trafficResponses=null,currentUrl=HOME,promotionLinks=[],menuCount=1,childFrames=[]}={}){
  const calls=[],eventListeners=new Set(),detachListeners=new Set();
  const tab={id:7,windowId:12,url:currentUrl,incognito:false};let loader=0;
  const url='https://shangoue.meituan.com/bizdataAnalysis/flowAnalysisV2/funnelChart'+(missing?'':'?poiId='+store);
  const responses=new Map();
  const emit=()=>queueMicrotask(()=>{
    if(dataset==='promo'&&waitForPromoTab)return;
    const records=dataset==='traffic'?(trafficResponses||[{data:[{groupId:'total',indicators:[{index:'poi_view_uv',value:20},{index:'poi_enter_uv',value:5},{index:'poi_ord_uv',value:1}]}]}]).map(body=>[url,body]):[
      ['https://shangoue.meituan.com/ad/v3/statistics/shangou_onestop/today/info?wmPoiId=998877',{data:{cost:10,showCount:100,clickCount:5}}],
      ['https://shangoue.meituan.com/ad/v4/plan/shangou_onestop/r/list?poiId=112233',{data:{planAndUnitList:[],commonInfo:{}}}],
      ['https://shangoue.meituan.com/bff/ad/poi/v2/shangou_onestop/orient/query',{data:{orient:[]}}]
    ];
    for(const [index,[endpoint,body]] of records.entries()){
      const part=responsePart(endpoint);
      const source={tabId:otherTab?999:7},p={requestId:'r-'+loader+'-'+index};responses.set(p.requestId,invalidParts.includes(part)?{data:null}:body);
      for(const f of eventListeners)f(source,'Network.requestWillBeSent',{...p,request:{url:endpoint}});
      for(const f of eventListeners)f(source,'Network.responseReceived',{...p,response:{url:endpoint,status:partStatus[part]??status,fromDiskCache:cached}});
      for(const f of eventListeners)f(source,'Network.loadingFinished',p);
    }
  });
  const promotionCache={};
  globalThis.chrome={storage:{session:{get:async key=>({[key]:promotionCache[key]}),set:async value=>Object.assign(promotionCache,value),remove:async key=>{delete promotionCache[key];}}},tabs:{get:async id=>{assert.equal(id,7);return {...tab};},update:async(id,data)=>{assert.equal(id,7);Object.assign(tab,data);calls.push(['tab',id,data]);if(data.url){loader++;emit();}return {...tab};}},
    windows:{update:async(id,data)=>calls.push(['window',id,data])},
    debugger:{onEvent:{addListener:f=>eventListeners.add(f),removeListener:f=>eventListeners.delete(f)},onDetach:{addListener:f=>detachListeners.add(f),removeListener:f=>detachListeners.delete(f)},
      attach:async source=>calls.push(['attach',source]),detach:async source=>calls.push(['detach',source]),sendCommand:async(source,method,params)=>{
        calls.push([method,source,params]);
        if(method==='Page.getFrameTree')return {frameTree:{frame:{id:'main',loaderId:String(loader),url:tab.url},childFrames}};
        if(method==='Page.reload'){loader++;emit();}
        if(method==='Page.createIsolatedWorld')return {executionContextId:1};
        if(method==='Runtime.evaluate'){
          if(params.expression.includes('function promotionDOM')){waitForPromoTab=false;emit();return {result:{value:{ok:true}}};}
          if(params.expression.includes('function promoLinks'))return {result:{value:promotionLinks}};
          if(params.expression.includes('function promoEntry')){if(params.expression.endsWith('(true)')&&menuCount===1)emit();return {result:{value:menuCount}};}
          if(params.expression.includes('pageIdentityRegion')){
            const value=loader>0&&headerAfter!==undefined?headerAfter:header;
            return {result:{value:{ids:value===null?[]:ambiguous?[value,'mt-other']:[value],rule:{version:1,origin:'https://shangoue.meituan.com',path:[{kind:'element',selector:'header > span'}]},changed:loader>0&&changed}}};
          }
          return {result:{value:true}};
        }
        if(method==='Network.getResponseBody')return {body:JSON.stringify(responses.get(params.requestId))};
        return {};
      }}};
  const job={kind:'agent.inspect',expected_store_id:'mt179070g',source_directory:'Profile 2',duration_seconds:200,rule:{status:'broken-old-layout'}};
  const session=new DesktopSession(7,job,async()=>{});
  chrome.tabs.create=async data=>{Object.assign(tab,data);loader++;emit();calls.push(['create',data]);return {...tab};};
  session.learn=async()=>assert.fail('must not require another ID selection');
  return {calls,session,tab,eventListeners,detachListeners,promotionCache,setDataset:value=>{dataset=value;}};
}
test('inspection reads the current header without navigation, network probe or DOM picker',async()=>{
  const {session,calls,eventListeners,detachListeners}=environment();session.job.rule=null;
  const result=await session.run();
  assert.equal(result.identity_evidence.observed_store_id,'mt179070g');
  assert.equal(result.identity_evidence.method,'page_header');
  assert.equal(result.collection,undefined);
  assert.deepEqual(result.identity_evidence.parts,[]);
  assert.equal(calls.some(c=>c[0]==='tab'&&c[2].url),false);
  assert.equal(calls.some(c=>c[0]==='Network.getResponseBody'),false);
  assert.ok(calls.some(c=>c[0]==='window'&&c[1]===12));
  assert.equal(calls.some(c=>c[0]==='Page.reload'),false);
  assert.deepEqual(calls.at(-1),['detach',{tabId:7}]);
  assert.equal(eventListeners.size,0);assert.equal(detachListeners.size,0);
});
test('binding reads the details field even when the saved ID is a chain login',async()=>{
  const {session,tab}=environment();
  tab.url='https://shangoue.meituan.com/#/page/sellercenter/commonWrapper?tabId=20&menuId=800005';
  session.job.kind='verify';session.job.expected_store_id='chain_demo_123';
  const evaluate=session.evaluate.bind(session);
  session.evaluate=(frame,fn,arg)=>fn.name==='storeDetailIds' ? fn('账号 chain_demo_123\n门店ID：001234') : evaluate(frame,fn,arg);
  const result=await session.run();
  assert.equal(result.identity_evidence.method,'store_details');
  assert.equal(result.observed_store_id,'001234');
});
test('two consecutive collections reuse the selected tab and tolerate obsolete DOM rules',async()=>{
  const {session,calls}=environment();session.job.kind='agent.collect_traffic';
  const first=await session.run();assert.equal(first.collection.metrics.poi_view_uv,20);
  const second=new DesktopSession(7,session.job,async()=>{});
  const next=await second.run();assert.equal(next.collection.observed_store_id,'mt179070g');
  assert.ok(calls.some(c=>c[0]==='Page.reload')); // refresh data on the already-open data page
  assert.ok(calls.filter(c=>c[0]==='attach').every(c=>c[1].tabId===7));
});

test('each traffic and promotion task reloads after navigation before accepting counters',async()=>{
  for(const dataset of ['traffic','promo']){
    const {session,calls}=environment({dataset});session.job.kind='agent.collect_'+dataset;
    const original=session.send.bind(session);let reloaded=false;
    session.send=async(method,params,sessionId)=>{
      if(method==='Page.reload')reloaded=true;
      if(method==='Network.getResponseBody')assert.ok(reloaded,'navigation responses must not supply a snapshot');
      return original(method,params,sessionId);
    };
    await session.run();
    assert.equal(calls.filter(c=>c[0]==='Page.reload'&&c[2].ignoreCache).length,1);
  }
});
test('preliminary and incomplete funnels wait for one complete total response',async()=>{
  const valid={data:[{groupId:'total',indicators:[{index:'poi_view_uv',value:'200'},{index:'poi_enter_uv',value:'50'},{index:'poi_ord_uv',value:'0'}]}]};
  const {session}=environment({trafficResponses:[{data:[{groupId:'paid',indicators:[]}]},
    {data:[{groupId:'total',indicators:[{index:'poi_view_uv',value:9999}]}]},valid]});
  session.job.kind='agent.collect_traffic';
  const result=await session.run();
  assert.equal(result.collection.metrics.poi_view_uv,200);assert.equal(result.collection.metrics.poi_enter_uv,50);
  assert.equal(result.collection.metrics.poi_ord_uv,0);
});
test('incomplete-only traffic fails with a field diagnosis and is never marked collected',async()=>{
  const {session}=environment({trafficResponses:[{data:[{groupId:'total',indicators:[{index:'poi_view_uv',value:20}]}]}]});
  session.job.kind='agent.collect_traffic';session.deadline=Date.now()+34000;
  await assert.rejects(session.run(),e=>e.message==='TRAFFIC_METRIC_MISSING'&&e.stage==='metrics'&&e.metricDiagnostic.fields.poi_enter_uv==='missing');
});
test('optional promotion failures retain fresh spending without inventing bid or targeting',async()=>{
  for(const options of [{partStatus:{plans:500,orient:502}},{invalidParts:['plans','orient']}]){
    const {session}=environment({dataset:'promo',...options});session.job.kind='agent.collect_promo';
    const {collection}=await session.run();
    assert.equal(collection.metrics.ad_cost,10);assert.deepEqual(collection.parts,['today']);
    assert.equal(collection.metrics.ad_bid,undefined);assert.equal(collection.metrics.ad_orient_product,undefined);
  }
});
test('required spending and optional authentication failures cannot produce a snapshot',async()=>{
  for(const [partStatus,code] of [[{today:500},'MERCHANT_HTTP_ERROR'],[{plans:401},'LOGIN_REQUIRED']]){
    const {session}=environment({dataset:'promo',partStatus});session.job.kind='agent.collect_promo';
    await assert.rejects(session.run(),new RegExp(code));
  }
});
test('promotion refresh waits for and selects exposure tab with response listeners active',async()=>{
  const {session,calls}=environment({dataset:'promo',waitForPromoTab:true,currentUrl:liveShell,
    childFrames:[{frame:{id:'ad',parentId:'main',url:livePromo}}]});
  session.job.kind='agent.collect_promo';
  const {collection}=await session.run();
  assert.equal(collection.metrics.ad_cost,10);assert.equal(collection.parts.length,3);
  assert.equal(calls.filter(c=>c[0]==='Runtime.evaluate'&&c[2].expression.includes('function promotionDOM')).length,1);
});
test('internal API IDs may differ or be absent when the displayed header matches',async()=>{
  for(const options of [{store:'99999'},{missing:true}]){
    const {session}=environment(options);session.job.kind='agent.collect_traffic';
    const result=await session.run();
    assert.equal(result.collection.observed_store_id,'mt179070g');
    assert.equal(result.collection.metrics.poi_view_uv,20);
    assert.equal(result.identity_evidence.method,'profile_binding');
  }
});
test('collection uses the bound store even if the page header is missing or ambiguous',async()=>{
  for(const options of [{header:null},{header:'different'},{ambiguous:true},{changed:true}]){
    const {session,calls}=environment(options);session.job.kind='agent.collect_traffic';
    const result=await session.run();
    assert.equal(result.collection.observed_store_id,session.job.expected_store_id);
    assert.equal(result.identity_evidence.method,'profile_binding');
    assert.ok(!calls.some(c=>c[0]==='Runtime.evaluate'&&c[2].expression.includes('pageIdentityRegion')));
  }
});

test('missing header fails explicitly without API ID fallback',async()=>{
  const {session}=environment({header:null});
  await session.attach();
  await assert.rejects(session.headerIdentity(false),/PAGE_STORE_ID_MISSING/);
});
test('a stale saved region is automatically rediscovered without human marking',async()=>{
  const {session}=environment();
  session.region={version:1,origin:'https://shangoue.meituan.com',path:[{kind:'element',selector:'header'}]};
  session.evaluate=async(frame,fn,args)=>{
    if(fn.name==='pageRouteError')return null;
    if(args.action==='dispose')return;
    if(args.action==='locate'){
      assert.equal(args.silent,true);assert.equal(args.expected,'mt179070g');
      return {ids:['mt179070g'],rule:{version:1,refreshed:true}};
    }
    return args.rule.refreshed?{ids:['mt179070g']}:{ids:[],error:'PAGE_STORE_REGION_INVALID'};
  };
  await session.attach();
  assert.equal(await session.headerIdentity(false),'mt179070g');
  assert.equal(session.region.refreshed,true);
});
test('first discovery saves the region once then re-reads its actual value',async()=>{
  const {session}=environment(),saved=[];
  session.saveRegion=async rule=>saved.push(rule);
  await session.run();
  assert.equal(saved.length,1);
  assert.equal(saved[0].version,1);
});
test('automatic tasks refresh the requested page before reading a previously broken shell',async()=>{
  const {session,calls}=environment();
  session.job.kind='agent.collect_traffic';session.job.automatic_navigation=true;
  const evaluate=session.evaluate.bind(session);
  session.evaluate=async(frame,fn,args)=>{
    if(fn.name==='pageRouteError'&&!calls.some(c=>c[0]==='Page.reload'))return 'MERCHANT_ROUTE_NOT_FOUND';
    return evaluate(frame,fn,args);
  };
  const result=await session.run();assert.equal(result.collection.metrics.poi_view_uv,20);
  assert.equal(calls.filter(c=>c[0]==='Page.reload').length,1);
});
test('authentication and cached data errors still stop collection',async()=>{
  for(const [options,code] of [[{status:401},'LOGIN_REQUIRED'],[{cached:true},'RESPONSE_IDENTITY_STALE']]){
    const {session,calls}=environment(options);session.job.kind='agent.collect_traffic';
    await assert.rejects(session.run(),e=>e.message===code);
    assert.deepEqual(calls.at(-1),['detach',{tabId:7}]);
  }
});
test('lost lease and redirect to login prevent success even in the correct Chrome profile',async()=>{
  const {session,calls}=environment();session.active=async()=>{throw Error('DESKTOP_OPERATION_TIMEOUT');};
  await assert.rejects(session.run(),/DESKTOP_OPERATION_TIMEOUT/);
  assert.deepEqual(calls.at(-1),['detach',{tabId:7}]);
  const other=environment();other.tab.url='https://shangoue.meituan.com/login';
  await assert.rejects(other.session.run(),/LOGIN_REQUIRED/);
});
test('responses from a different tab are ignored',async()=>{
  const {session}=environment({otherTab:true});session.job.kind='agent.collect_traffic';
  session.deadline=Date.now()+34000; // skip the optional response wait, exercise real event filtering
  await assert.rejects(session.run(),/COLLECTION_TIMEOUT/);
});

test('promotion collection uses the header across all responses with distinct internal IDs',async()=>{
  const {session}=environment({dataset:'promo'});session.job.kind='agent.collect_promo';
  const result=await session.run();
  assert.equal(result.collection.observed_store_id,'mt179070g');
  assert.equal(result.collection.metrics.ad_cost,10);
  assert.equal(result.collection.metrics.ad_cost_per_click,2);
  assert.deepEqual(result.identity_evidence.parts,['orient','plans','today']);
});

const livePromo='https://waimaieapp.meituan.com/ad/v1/rpc?device_uuid=test-device&bsid=test-session&brandId=test-brand#/subapp/isomor_sg_onestop/pages/onestop/index';
const liveShell='https://shangoue.meituan.com/#'+livePromo;
test('current new promotion URL is refreshed without going home or requiring menu text, including repeat collections',async()=>{
  const {session,calls,tab}=environment({dataset:'promo',currentUrl:liveShell,menuCount:0});session.job.kind='agent.collect_promo';
  for(const current of [session,new DesktopSession(7,session.job,async()=>{})]){
    assert.equal((await current.run()).collection.metrics.ad_cost,10);
  }
  assert.equal(tab.url,liveShell);
  assert.equal(calls.filter(c=>c[0]==='Page.reload').length,2);
  assert.equal(calls.some(c=>c[0]==='tab'&&c[2].url),false);
  assert.equal(calls.some(c=>c[0]==='Runtime.evaluate'&&c[2].expression.includes('function promoEntry')),false);
});
test('new live promotion link works even if the menu name changed and preserves this page parameters',async()=>{
  const {session,tab,calls}=environment({dataset:'promo',promotionLinks:[livePromo,liveShell],menuCount:0});session.job.kind='agent.collect_promo';
  const result=await session.run();assert.equal(result.collection.metrics.ad_cost,10);
  assert.equal(tab.url,liveShell);
  assert.equal(JSON.stringify(result).includes('test-session'),false);
  assert.equal(calls.filter(c=>c[0]==='tab'&&c[2].url).length,1);
});
test('embedded promotion route navigates the main tab even when the shell still shows traffic',async()=>{
  const {session,calls}=environment({dataset:'promo',menuCount:0,childFrames:[{frame:{id:'wrapper',parentId:'main',url:HOME},childFrames:[{frame:{id:'ad',parentId:'wrapper',url:livePromo}}]}]});
  session.job.kind='agent.collect_promo';assert.equal((await session.run()).collection.metrics.ad_cost,10);
  assert.equal(calls.some(c=>c[0]==='Page.reload'&&c[2].ignoreCache),true);
  assert.equal(calls.some(c=>c[0]==='tab'&&c[2].url===liveShell),true);
});
test('attached promotion iframes enable recursive target and network observation',async()=>{
  const {session,calls,eventListeners}=environment();
  await session.attach();
  for(const listener of eventListeners)listener({tabId:7},'Target.attachedToTarget',{sessionId:'ad-session',targetInfo:{type:'iframe'}});
  await Promise.all([...session.pending]);
  assert.ok(calls.some(c=>c[0]==='Target.setAutoAttach'&&c[1].sessionId==='ad-session'&&c[2].flatten));
  assert.ok(calls.some(c=>c[0]==='Network.enable'&&c[1].sessionId==='ad-session'));
});
test('multiple promotion routes are rejected without guessing or returning credential URLs',async()=>{
  const {session,calls}=environment({dataset:'promo',promotionLinks:[livePromo,livePromo.replace('test-session','other-session')]});
  session.job.kind='agent.collect_promo';
  await assert.rejects(session.run(),error=>error.message==='PROMO_ENTRY_AMBIGUOUS'&&!JSON.stringify(error).includes('session'));
  assert.equal(calls.some(c=>c[0]==='tab'&&c[2].url),false);
});
test('missing promotion link has an actionable entrance failure instead of a data timeout',async()=>{
  const {session}=environment({dataset:'promo',menuCount:0});session.job.kind='agent.collect_promo';session.deadline=Date.now()+34000;
  await assert.rejects(session.run(),/PROMO_ENTRY_UNAVAILABLE/);
});

test('missing promotion menu stays on current data page instead of navigating to seller/home',async()=>{
  const url='https://shangoue.meituan.com/#/seller/business-traffic-analysis/BusinessTrafficAnalysisPC';
  const {session,calls,tab}=environment({dataset:'promo',currentUrl:url,menuCount:0});
  session.job.kind='agent.collect_promo';session.deadline=Date.now()+34000;
  await assert.rejects(session.run(),/PROMO_ENTRY_UNAVAILABLE/);
  assert.equal(tab.url,url);assert.equal(calls.some(c=>c[0]==='tab'&&c[2].url),false);
});
test('route 602 in the merchant iframe stops before accepting a snapshot and keeps diagnostics private',async()=>{
  const {session,calls}=environment({childFrames:[{frame:{id:'broken',parentId:'main',url:'https://s3plus.vip.sankuai.com/seller/home'}}]});
  session.job.kind='agent.collect_traffic';
  const evaluate=session.evaluate.bind(session);
  session.evaluate=async(frame,fn,arg)=>fn.name==='pageRouteError'&&frame.id==='broken'?'MERCHANT_ROUTE_NOT_FOUND':evaluate(frame,fn,arg);
  await assert.rejects(session.run(),error=>error.message==='MERCHANT_ROUTE_NOT_FOUND'&&error.stage==='page'&&!JSON.stringify(error).includes('sankuai'));
  assert.equal(calls.some(c=>c[0]==='tab'&&c[2].url),false);
  assert.deepEqual(calls.at(-1),['detach',{tabId:7}]);
});
test('route 602 appearing after data-page navigation is a page failure, not an identity timeout',async()=>{
  const {session,calls}=environment();session.job.kind='agent.collect_traffic';
  const evaluate=session.evaluate.bind(session);
  session.evaluate=async(frame,fn,arg)=>fn.name==='pageRouteError'&&calls.some(c=>c[0]==='tab'&&c[2].url)?'MERCHANT_ROUTE_NOT_FOUND':evaluate(frame,fn,arg);
  await assert.rejects(session.run(),error=>error.message==='MERCHANT_ROUTE_NOT_FOUND'&&error.stage==='page');
  assert.deepEqual(calls.at(-1),['detach',{tabId:7}]);
});


test('analyst traffic then promotion repeatedly preserves the live nested promotion entry',async()=>{
  const env=environment({currentUrl:liveShell,menuCount:0});
  for(let i=0;i<2;i++){
    env.setDataset('traffic');
    const traffic=new DesktopSession(7,{...env.session.job,kind:'agent.collect_traffic'},async()=>{});
    assert.equal((await traffic.run()).collection.metrics.poi_view_uv,20);
    assert.notEqual(env.tab.url,liveShell); // traffic is committed before the promotion hop
    env.setDataset('promo');
    const promo=new DesktopSession(7,{...env.session.job,kind:'agent.collect_promo'},async()=>{});
    const result=await promo.run();assert.equal(result.collection.metrics.ad_cost,10);
    assert.deepEqual(result.collection.parts,['orient','plans','today']);assert.equal(env.tab.url,liveShell);
    assert.equal(JSON.stringify(result).includes('test-session'),false);
  }
  assert.equal(env.calls.some(c=>c[0]==='Runtime.evaluate'&&c[2].expression.includes('function promoEntry')),false);
});
test('traffic timeout retains its entry for the next task but identity failure clears it',async()=>{
  const env=environment({currentUrl:liveShell,otherTab:true,menuCount:0});env.session.job.kind='agent.collect_traffic';env.session.deadline=Date.now()+34000;
  await assert.rejects(env.session.run(),/COLLECTION_TIMEOUT/);assert.notEqual(env.tab.url,liveShell);assert.equal(Object.keys(env.promotionCache).length,1);
  const bad=environment({currentUrl:liveShell,headerAfter:'wrong'});bad.session.job.kind='agent.inspect';bad.session.job.automatic_navigation=true;
  await assert.rejects(bad.session.run(),/STORE_MISMATCH/);
  assert.equal(Object.keys(bad.promotionCache).length,0);
});


test('starting on traffic with a previously bound entry navigates directly despite missing menus',async()=>{
  const env=environment({currentUrl:liveShell,menuCount:0});
  await env.session.run(); // verify binds live URL
  env.tab.url='https://shangoue.meituan.com/#/seller/business-traffic-analysis/BusinessTrafficAnalysisPC';
  env.setDataset('traffic');
  await new DesktopSession(7,{...env.session.job,kind:'agent.collect_traffic'},async()=>{}).run();
  env.setDataset('promo');
  const result=await new DesktopSession(7,{...env.session.job,kind:'agent.collect_promo'},async()=>{}).run();
  assert.equal(env.tab.url,liveShell);assert.equal(result.collection.metrics.ad_cost,10);
  assert.equal(JSON.stringify(result).includes('test-session'),false);
});
test('live promotion link is captured before traffic navigation hides the menu',async()=>{
  const env=environment({promotionLinks:[livePromo],menuCount:0});env.session.job.kind='agent.collect_traffic';
  await env.session.run();assert.equal(Object.keys(env.promotionCache).length,1);
  env.setDataset('promo');
  const result=await new DesktopSession(7,{...env.session.job,kind:'agent.collect_promo'},async()=>{}).run();
  assert.equal(result.collection.metrics.ad_cost,10);assert.equal(env.tab.url,liveShell);
});

test('bound promotion entry survives a stale hidden iframe and wins for main-tab navigation',async()=>{
  const stale=livePromo.replace('test-session','stale-session');
  const env=environment({currentUrl:liveShell,menuCount:0,childFrames:[{frame:{id:'old-promo',parentId:'main',url:stale}}]});
  await env.session.run();
  env.tab.url='https://shangoue.meituan.com/#/seller/business-traffic-analysis/BusinessTrafficAnalysisPC';
  await new DesktopSession(7,{...env.session.job,kind:'agent.collect_traffic'},async()=>{}).run();
  env.setDataset('promo');
  const result=await new DesktopSession(7,{...env.session.job,kind:'agent.collect_promo'},async()=>{}).run();
  assert.equal(env.tab.url,liveShell);assert.equal(result.collection.metrics.ad_cost,10);
  assert.equal(env.calls.some(c=>c[0]==='tab'&&c[2].url?.includes('stale-session')),false);
});
test('automatic navigation and real session collection complete traffic then promotion without any manual entry',async()=>{
  const env=environment({currentUrl:'https://example.com',menuCount:0});
  for(let round=0;round<2;round++){
    for(const dataset of ['traffic','promo']){
      env.setDataset(dataset);
      const job={...env.session.job,kind:'agent.collect_'+dataset,automatic_navigation:true,promotion_url:liveShell};
      const tab=await prepareAutomationTab(chrome,job);
      const result=await new DesktopSession(tab.id,job,async()=>{}).run();
      assert.equal(result.collection.metrics[dataset==='traffic'?'poi_view_uv':'ad_cost'],dataset==='traffic'?20:10);
      assert.equal(env.tab.url,dataset==='traffic'?'https://shangoue.meituan.com/#/seller/business-traffic-analysis/BusinessTrafficAnalysisPC':liveShell);
      assert.equal(JSON.stringify(result).includes('test-session'),false);
    }
  }
  assert.equal(env.calls.filter(c=>c[0]==='create').length,1);
  assert.equal(env.calls.some(c=>c[0]==='Runtime.evaluate'&&c[2].expression.includes('function promoEntry')),false);
});
