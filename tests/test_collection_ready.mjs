import test from 'node:test';
import assert from 'node:assert/strict';
import {collectReady} from '../chrome-extension/collection-ready.mjs';

const endpoints={
  funnel:'https://shangoue.meituan.com/bizdataAnalysis/flowAnalysisV2/funnelChart',
  today:'https://shangoue.meituan.com/ad/v3/statistics/shangou_onestop/today/info',
  plans:'https://shangoue.meituan.com/ad/v4/plan/shangou_onestop/r/list',
  orient:'https://shangoue.meituan.com/bff/ad/poi/v2/shangou_onestop/orient/query',
};
const bodies={
  funnel:{data:[{groupId:'total',indicators:[{index:'poi_view_uv',value:0},{index:'poi_enter_uv',value:0},{index:'poi_ord_uv',value:0}]}]},
  today:{data:{cost:0,showCount:0,clickCount:0}},
  plans:{data:{planAndUnitList:[],commonInfo:{}}},
  orient:{data:{orient:[]}},
};
function fixture(dataset,{respond=()=>true,ready=()=>true,optional=true,onPoll=()=>{},onReload=()=>{}}={}){
  let clock=0,reloads=0,sequence=0,emitted=false;
  const responses=new Map(),handlers=[];
  function emit(part,body=bodies[part],status=200,handler=session.network){
    const requestId=String(++sequence),url=endpoints[part];responses.set(requestId,body);
    handler({},'Network.requestWillBeSent',{requestId,request:{url}});
    handler({},'Network.responseReceived',{requestId,response:{url,status}});
    handler({},'Network.loadingFinished',{requestId});
  }
  const session={deadline:225000,job:{expected_store_id:'store-one'},
    active:async()=>{},check:async()=>{},headerIdentity:async()=>{},frames:async()=>[],
    evaluate:async()=>ready(clock,reloads),
    send:async(method,p)=>{
      if(method==='Page.reload'){reloads++;emitted=false;handlers.push(session.network);onReload({reloads,emit,handlers});}
      if(method==='Page.getFrameTree'){
        onPoll({clock,reloads,emit,handlers});
        if(!emitted&&respond(clock,reloads)){
          emitted=true;emit(dataset==='traffic'?'funnel':'today');
          if(dataset==='promo'&&optional){emit('plans');emit('orient');}
        }
        return {frameTree:{frame:{id:'main'}}};
      }
      if(method==='Network.getResponseBody')return {body:JSON.stringify(responses.get(p.requestId))};
      return {};
    },
  };
  return {session,options:{now:()=>clock,sleep:async ms=>{clock+=ms;}},stats:()=>({clock,reloads})};
}
for(const dataset of ['traffic','promo']){
  test(`${dataset}: valid zero counters succeed after fresh reload`,async()=>{
    const f=fixture(dataset);const result=await collectReady(f.session,dataset,f.options);
    assert.equal(result.collection.metrics[dataset==='traffic'?'poi_view_uv':'ad_cost'],0);
    assert.equal(f.stats().reloads,1);assert.ok(f.stats().clock<1000);assert.equal(f.session.network,null);
  });
  test(`${dataset}: wait for real data until 39 seconds`,async()=>{
    const f=fixture(dataset,{respond:t=>t>=39000,ready:t=>t>=38000});
    await collectReady(f.session,dataset,f.options);
    assert.equal(f.stats().reloads,1);assert.ok(f.stats().clock>=39000&&f.stats().clock<40000);
  });
  test(`${dataset}: refresh exactly once after 40 seconds then collect`,async()=>{
    const f=fixture(dataset,{respond:(t,n)=>n===2&&t>=79000,ready:(t,n)=>n===2});
    await collectReady(f.session,dataset,f.options);
    assert.equal(f.stats().reloads,2);assert.ok(f.stats().clock>=79000&&f.stats().clock<80000);
  });
  test(`${dataset}: second retry can succeed at 109 seconds`,async()=>{
    const f=fixture(dataset,{respond:(t,n)=>n===3&&t>=109000,ready:(t,n)=>n===3});
    await collectReady(f.session,dataset,f.options);
    assert.equal(f.stats().reloads,3);assert.ok(f.stats().clock>=109000&&f.stats().clock<110000);
  });
  test(`${dataset}: fail after 40/40/30 second loading windows`,async()=>{
    const f=fixture(dataset,{respond:()=>false,ready:()=>false});
    await assert.rejects(collectReady(f.session,dataset,f.options),e=>{
      assert.equal(e.message,'DESKTOP_PAGE_LOAD_TIMEOUT');
      assert.deepEqual(e.collectionFailure,{attempts:3,wait_seconds:[40,40,30],cause_code:'DESKTOP_PAGE_LOAD_TIMEOUT'});return true;
    });
    assert.deepEqual(f.stats(),{clock:110000,reloads:3});assert.equal(f.session.network,null);
  });
  test(`${dataset}: loaded page without data is a data timeout`,async()=>{
    const f=fixture(dataset,{respond:()=>false});
    await assert.rejects(collectReady(f.session,dataset,f.options),e=>e.message==='COLLECTION_TIMEOUT'&&e.collectionFailure.attempts===3);
    assert.deepEqual(f.stats(),{clock:110000,reloads:3});
  });
  test(`${dataset}: late first-attempt response cannot supply the retry`,async()=>{
    const f=fixture(dataset,{respond:()=>false,onReload:({reloads,emit,handlers})=>{
      if(reloads>=2)for(const previous of handlers.slice(0,-1))emit(dataset==='traffic'?'funnel':'today',undefined,200,previous);
    }});
    await assert.rejects(collectReady(f.session,dataset,f.options),/COLLECTION_TIMEOUT/);
  });
}
test('optional promotion data missing retains required spending at deadline',async()=>{
  const f=fixture('promo',{optional:false});
  const result=await collectReady(f.session,'promo',f.options);
  assert.deepEqual(result.collection.parts,['today']);assert.equal(result.collection.metrics.ad_cost,0);
  assert.deepEqual(f.stats(),{clock:40000,reloads:1});
});
test('incomplete traffic response retries then reports missing metric',async()=>{
  const f=fixture('traffic',{respond:()=>false,onReload:({emit})=>emit('funnel',{data:[{groupId:'total',indicators:[{index:'poi_view_uv',value:8}]}]})});
  await assert.rejects(collectReady(f.session,'traffic',f.options),e=>e.message==='TRAFFIC_METRIC_MISSING'&&e.stage==='metrics'&&e.collectionFailure.attempts===3);
});
test('authentication and store mismatch stop without a refresh retry',async()=>{
  for(const code of ['STORE_MISMATCH','LOGIN_REQUIRED']){
    const f=fixture('promo');f.session.headerIdentity=async()=>{throw Error(code);};
    await assert.rejects(collectReady(f.session,'promo',f.options),new RegExp(code));
    assert.equal(f.stats().reloads,1);
  }
});
test('promotion authentication failure is never hidden by valid counters',async()=>{
  const f=fixture('promo',{onReload:({emit})=>emit('plans',{},401)});
  await assert.rejects(collectReady(f.session,'promo',f.options),/LOGIN_REQUIRED/);
});

test('promotion dismisses an overlay before header discovery and then captures fresh data',async()=>{
  let blocking=true,checks=0,dismissals=0;
  const f=fixture('promo',{respond:()=>!blocking});
  f.session.frames=async()=>[{id:'promo',url:'https://waimaieapp.meituan.com/ad/v1/rpc'}];
  f.session.headerIdentity=async()=>{assert.equal(blocking,false);checks++;};
  f.session.evaluate=async(frame,fn)=>{
    if(fn.name==='dismissOverlayDOM'){
      if(blocking){blocking=false;dismissals++;return {dismissed:true};}
      return {dismissed:false};
    }
    return true;
  };
  const result=await collectReady(f.session,'promo',f.options);
  assert.equal(result.collection.metrics.ad_cost,0);assert.equal(dismissals,1);assert.ok(checks>0);
  assert.equal(f.stats().reloads,1);
});
test('retry refreshes occur at 40s and 80s and each fresh document dismisses its overlay',async()=>{
  let blocked=false;const refreshAt=[];let dismissed=0;
  const f=fixture('promo',{respond:(t,n)=>!blocked&&n===3,onReload:()=>{blocked=true;refreshAt.push(f.stats().clock);}});
  f.session.frames=async()=>[{id:'main',url:'https://shangoue.meituan.com/'}];
  f.session.evaluate=async(frame,fn)=>{
    if(fn.name==='dismissOverlayDOM'){
      if(blocked){blocked=false;dismissed++;return {dismissed:true};}
      return {dismissed:false};
    }
    return true;
  };
  await collectReady(f.session,'promo',f.options);
  assert.deepEqual(refreshAt,[0,40000,80000]);assert.equal(dismissed,3);
});
