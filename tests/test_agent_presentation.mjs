import test from 'node:test';
import assert from 'node:assert/strict';
import {mountAgentOperations as mountOperations} from '../frontend/assets/agent-operations.mjs';
import {agentPresentation,operationsLoadError} from '../frontend/assets/agent-presentation.mjs';
import {mountAgentHistory} from '../frontend/assets/agent-history.mjs';
import {renderCollectionDetail} from '../frontend/assets/collection-detail.mjs';


async function mountAgentOperations(root,options){
  let fixture;
  return mountOperations(root,{...options,api:async(path,...args)=>{
    if(path.includes('/history')){
      const kind=options.agent.kind;
      const items=kind==='manager'?(fixture.deliveries||[]).map(x=>({...x,record_type:'delivery'})):
        kind==='analyst'?(fixture.cycles||[]).map(x=>({...x,record_type:'cycle'})):
        [...(fixture.proposals||[]).map(x=>({...x,record_type:'proposal'})),...(fixture.executions||[]).map(x=>({...x,record_type:'execution'}))];
      return {items:items.map((x,i)=>({...x,id:x.id||String(i)})),date:'2026-11-19',timezone:'Asia/Shanghai',next_cursor:null};
    }
    const value=await options.api(path,...args);if(path.endsWith('/operations'))fixture=value;return value;
  }});
}

// Minimal DOM for exercising the real module's async loading and recovery.
class Element{
  constructor(tag){this.tag=tag;this.children=[];this.parent=null;this.textContent='';this.events={};this.root=false;this.style={};if(tag==='select')Object.defineProperty(this,'type',{get:()=> 'select-one'});}
  get elements(){return {namedItem:name=>this.descendants().find(x=>x.name===name)||null};}
  get isConnected(){return this.root||!!this.parent?.isConnected;}
  append(...items){for(const item of items){if(item.parent)item.parent.children=item.parent.children.filter(x=>x!==item);item.parent=this;this.children.push(item);}}
  replaceChildren(...items){this.children.forEach(x=>x.parent=null);this.children=[];this.append(...items);}
  setAttribute(){}
  addEventListener(type,fn){this.events[type]=fn;}
  querySelectorAll(selector){const names=selector.split(',');return this.children.flatMap(child=>[...(names.includes(child.tag)?[child]:[]),...child.querySelectorAll(selector)]);}
  get text(){return this.textContent+this.children.map(x=>x.text).join('\n');}
  descendants(){return this.children.flatMap(c=>[c,...c.descendants()]);}
}
function dom(){globalThis.document={createElement:tag=>new Element(tag)};const root=new Element('main');root.root=true;return root;}
function data(kind){return {config:{enabled:false,note:'',...(kind==='manager'?{subscriptions:[]}:kind==='analyst'?{products_time:'23:30',daily_time:'23:55'}:{mode:'suggest',targeting:[]})},version:1,reports:[],cycles:[],targets:[],deliveries:[],proposals:[],write_reason:'平台写入待接入'};}
test('each role renders its own functional panel, including when Chrome is not connected',async()=>{
  for(const kind of ['manager','analyst','bidder']){
    const root=dom();
    await mountAgentOperations(root,{agent:{id:kind,kind,relation_version:1},api:async()=>data(kind),writable:true,admin:true});
    assert.match(root.text,new RegExp(agentPresentation[kind].title));
    assert.match(root.text,/保存配置|保存播报设置/);
    if(kind==='manager')assert.match(root.text,/飞书接收目标/);
    if(kind==='analyst')assert.match(root.text,/采集并分析当前时段/);
    if(kind==='bidder')assert.match(root.text,/推广出价（元）/);
    const heading={manager:'推送记录',analyst:'计划记录',bidder:'投放历史评估'};
    assert.match(root.text,new RegExp(heading[kind]));
    for(const other of Object.values(heading).filter(x=>x!==heading[kind]))assert.ok(!root.text.includes(other),other);
    assert.doesNotMatch(root.text,/最近报告|推广执行记录/);
  }
});

const historyItems=(start,count)=>Array.from({length:count},(_,i)=>({id:String(start+i),record_type:'cycle',kind:'business_daily',
  state:'complete',trigger_source:'automatic',slot:'2026-11-19T08:30:00+08:00'}));
const historyFixture=(items,cursor=null,date='2026-11-19')=>({items,next_cursor:cursor,date,timezone:'Asia/Shanghai'});
const historyRows=root=>root.descendants().filter(x=>x.className==='history-item');
test('history initially renders ten rows and scroll appends older records using the cursor',async()=>{
  const root=dom(),calls=[],selection={date:null};
  await mountAgentHistory(root,{agent:{id:'a',kind:'analyst'},selection,writable:false,api:async path=>{
    calls.push(path);return calls.length===1?historyFixture(historyItems(0,10),'older-page'):historyFixture(historyItems(10,3));
  }});
  assert.equal(historyRows(root).length,10);assert.equal(named(root,'history_date').value,'2026-11-19');
  const viewport=root.descendants().find(x=>x.className==='history-viewport');
  viewport.scrollTop=640;viewport.clientHeight=640;viewport.scrollHeight=1280;
  await viewport.events.scroll();
  assert.equal(historyRows(root).length,13);assert.match(calls[1],/cursor=older-page/);assert.match(calls[1],/date=2026-11-19/);
  await viewport.events.scroll();assert.equal(calls.length,2);assert.match(root.text,/已显示该日期全部记录/);
});
test('date changes clear prior rows and stale in-flight pages cannot replace the selected date',async()=>{
  const root=dom(),calls=[];let resolveOlder;
  await mountAgentHistory(root,{agent:{id:'a',kind:'analyst'},selection:{date:null},writable:false,api:async path=>{
    calls.push(path);
    if(path.includes('cursor='))return new Promise(resolve=>{resolveOlder=resolve;});
    if(path.includes('2026-11-18'))return historyFixture(historyItems(30,1),null,'2026-11-18');
    return historyFixture(historyItems(0,10),'older');
  }});
  const older=btn(root,'加载更早记录').events.click();
  const date=named(root,'history_date');date.value='2026-11-18';await date.events.change();
  assert.equal(historyRows(root).length,1);
  resolveOlder(historyFixture(historyItems(10,10)));await older;
  assert.equal(historyRows(root).length,1);assert.equal(date.value,'2026-11-18');
  await btn(root,'今天').events.click();assert.equal(date.value,'2026-11-19');assert.equal(historyRows(root).length,10);
  assert.equal(calls.at(-1),'/local/agents/a/history');
});
test('pagination errors retain loaded history and retry the same cursor without duplicate rows',async()=>{
  const root=dom();let attempt=0;
  await mountAgentHistory(root,{agent:{id:'a',kind:'analyst'},selection:{date:null},writable:false,api:async path=>{
    if(!path.includes('cursor='))return historyFixture(historyItems(0,10),'older');
    if(++attempt===1)throw Error('记录暂时不可用');
    return historyFixture(historyItems(9,2));
  }});
  await btn(root,'加载更早记录').events.click();assert.equal(historyRows(root).length,10);assert.match(root.text,/记录暂时不可用/);
  await btn(root,'重试加载记录').events.click();assert.equal(historyRows(root).length,11);
});
test('slow API shows role heading immediately and missing old API offers visible retry',async()=>{
  const root=dom();let fail;
  let api=()=>new Promise((_,reject)=>{fail=reject;});
  const pending=mountAgentOperations(root,{agent:{id:'m',kind:'manager'},api:(...args)=>api(...args),writable:true,admin:true});
  assert.match(root.text,/经营播报与飞书群/);assert.match(root.text,/正在加载/);
  fail(Object.assign(Error('Not Found'),{status:404}));await pending;
  assert.match(root.text,/当前后台未提供新版 Agent 功能接口/);
  assert.doesNotMatch(root.text,/保存配置/);
  api=async()=>data('manager');
  const retry=root.descendants().find(x=>x.tag==='button'&&x.textContent==='重新加载功能');
  await retry.events.click();
  assert.match(root.text,/飞书接收目标/);assert.match(root.text,/保存配置|保存播报设置/);
});
test('stale detached response does not replace another Agent view and database errors are actionable',async()=>{
  const root=dom();let resolve;
  const pending=mountAgentOperations(root,{agent:{id:'a',kind:'analyst'},api:()=>new Promise(r=>{resolve=r;}),writable:true,admin:true});
  root.replaceChildren(new Element('aside'));resolve(data('analyst'));await pending;
  assert.equal(root.children[0].tag,'aside');
  assert.match(operationsLoadError({status:503}),/数据库/);
});

import vm from 'node:vm';
import {readFileSync} from 'node:fs';
const appSource=readFileSync(new URL('../frontend/assets/app.js',import.meta.url),'utf8');
test('Agent center renders distinct primary entry buttons that open the matching instance',()=>{
  const root=dom(),opened=[];
  const agents=['manager','analyst','bidder'].map(kind=>({id:kind,kind,label:kind,channel_store_id:'store',current_version:1}));
  const el=(tag,cls='',text='')=>{const e=new Element(tag);e.className=cls;e.textContent=text;return e;};
  const append=(p,...children)=>{p.append(...children);return p;};
  const context=vm.createContext({agentPresentation,state:{data:{agents,channel_stores:[{id:'store',name:'测试店',platform:'meituan'}]}},
    $:()=>root,platforms:{meituan:'美团'},kinds:{},el,append,writable:()=>true,
    button:(title,fn)=>{const b=el('button','',title);b.events.click=fn;return b;},agentDetail:a=>opened.push(a.id)});
  vm.runInContext(appSource.slice(appSource.indexOf('function renderAgents(){'),appSource.indexOf('\nasync function renderSystem()'))+'\nrenderAgents();',context);
  const buttons=root.descendants().filter(x=>x.tag==='button');
  assert.deepEqual(buttons.map(b=>b.textContent),agents.map(a=>agentPresentation[a.kind].entry));
  buttons.forEach(b=>b.events.click());assert.deepEqual(opened,['manager','analyst','bidder']);
  assert.doesNotMatch(root.text,/新增备注版本/);
});

const submit=async form=>form.onsubmit({preventDefault(){}});
const named=(root,name)=>root.descendants().find(x=>x.name===name);
const btn=(root,title)=>root.descendants().find(x=>x.tag==='button'&&x.textContent===title);
const webhook='https://open.feishu.cn/open-apis/bot/v2/hook/'+'a'.repeat(32);

test('bidder saves the two basic settings and original strategy thresholds without discarding legacy configuration',async()=>{
  const root=dom();let saved;
  const fixture=data('bidder');fixture.config={...fixture.config,note:'',base_bid:1.7,daily_budget:100,conversion_rate:30,
    min_enter_users:3,increase_cpo:3,decrease_cpo:3.5,no_order_spend:3,step:.1,min_bid:.1,max_bid:5,
    plan_id:'old-plan',max_cpc:2,targeting:[{type:'product',value:'old-product',premium:.1}]};
  await mountAgentOperations(root,{agent:{id:'b',kind:'bidder',relation_version:2},writable:true,admin:true,
    api:async(path,method,body)=>{if(method==='POST'){saved=body;return {};}return fixture;}});
  const basic=root.descendants().find(x=>x.tag==='fieldset'&&x.text.includes('投放基础设置'));
  assert.deepEqual(basic.descendants().filter(x=>x.tag==='input').map(x=>x.name),['daily_budget','base_bid']);
  assert.equal(named(root,'max_cpc'),undefined);assert.equal(named(root,'plan_id'),undefined);
  named(root,'daily_budget').value='200';named(root,'base_bid').value='1.8';named(root,'conversion_rate').value='35';
  await submit(btn(root,'保存配置').parent);
  assert.equal(saved.config.daily_budget,200);assert.equal(saved.config.base_bid,1.8);assert.equal(saved.config.conversion_rate,35);
  assert.deepEqual(saved.config.targeting,fixture.config.targeting);assert.equal(saved.config.plan_id,'old-plan');
});

test('bidder execution uses saved settings and retains request identity after ambiguous network error',async()=>{
  const root=dom(),calls=[];let reject=true;
  const fixture=data('bidder');fixture.config={...fixture.config,base_bid:1.7,daily_budget:100,mode:'suggest',auto_budget:false};
  await mountAgentOperations(root,{agent:{id:'b',kind:'bidder'},writable:true,admin:true,api:async(path,method,body)=>{
    if(method==='POST'){calls.push({path,body});if(reject)throw Error('连接中断');return {id:'command'};}return fixture;
  }});
  assert.equal(calls.length,0);
  named(root,'base_bid').value='4.5'; // unsaved edits must never become execution amounts
  await btn(root,'执行推广出价修改').events.click();reject=false;
  await btn(root,'执行推广出价修改').events.click();
  assert.equal(calls[0].body.request_id,calls[1].body.request_id);
  assert.equal(calls[1].body.expected_version,1);assert.equal(calls[1].body.action,'base_bid');
  assert.equal(calls[1].body.target,undefined);assert.match(calls[1].path,/promotion-executions$/);
  await btn(root,'读取当前推广设置').events.click();assert.equal(calls.at(-1).body.action,'read');
});

test('bidder displays unknown and confirmed execution separately and exposes proposal execution',async()=>{
  const root=dom(),calls=[],fixture=data('bidder');
  fixture.proposals=[{id:'proposal',created_at:'2026-11-18T01:00:00Z',decision:{operation:'increase',before:1.7,target:1.8,reason:'orders_without_spend'}}];
  fixture.executions=[{kind:'agent.promotion_write',status:'failed',error_code:'PROMOTION_RESULT_UNKNOWN',created_at:'2026-11-18T01:00:00Z',payload:{field:'base_bid',target:1.8}},
    {kind:'agent.promotion_write',status:'succeeded',created_at:'2026-11-18T01:00:00Z',payload:{field:'daily_budget',target:100},result:{promotion_result:{before:80,after:100}}}];
  await mountAgentOperations(root,{agent:{id:'b',kind:'bidder'},writable:true,admin:true,api:async(path,method,body)=>{if(method==='POST'){calls.push(body);return {id:'command'};}return fixture;}});
  assert.match(root.text,/结果待核实/);assert.match(root.text,/页面回读已确认 80 → 100/);
  await btn(root,'执行此调价建议').events.click();assert.equal(calls[0].proposal_id,'proposal');
  assert.equal(calls[0].action,'proposal');
});
async function manager(api){const root=dom();await mountAgentOperations(root,{agent:{id:'m',kind:'manager',relation_version:1},api,writable:true,admin:true});return root;}
test('robot save persists visible metadata, clears secrets, and subsequent save edits same target',async()=>{
  const posts=[];const root=await manager(async(path,method,body)=>{
    if(method!=='POST')return data('manager');
    posts.push({path,body});return {id:'robot',version:posts.length,name:body.name,enabled:body.enabled};
  });
  named(root,'name').value='  经营群  ';named(root,'webhook').value=' '+webhook+'\n';
  const form=btn(root,'保存机器人').parent;
  await submit(form);
  assert.equal(posts.length,1);assert.equal(posts[0].body.secret.webhook,webhook);
  assert.match(root.text,/经营群 · 停用 · 已保存/);assert.equal(named(root,'name').value,'经营群');
  assert.equal(named(root,'webhook').value,'');
  named(root,'name').value='新名称';await submit(form);
  assert.equal(posts[1].body.id,'robot');assert.equal(posts[1].body.expected_version,1);
  assert.equal(posts[1].body.secret,undefined);assert.match(root.text,/新名称 · 停用 · 已保存/);
  assert.ok(posts.every(x=>x.path.endsWith('/targets')),'saving does not send messages');
});
test('failed target save retains draft and shows adjacent error, successful retry works',async()=>{
  let fail=true;const root=await manager(async(path,method,body)=>{
    if(method!=='POST')return data('manager');
    if(fail)throw Error('数据库暂不可用');
    return {id:'robot',version:1,name:body.name,enabled:body.enabled};
  });
  named(root,'name').value='经营群';named(root,'webhook').value=webhook;
  const form=btn(root,'保存机器人').parent;await submit(form);
  assert.match(form.text,/数据库暂不可用/);assert.equal(named(root,'webhook').value,webhook);
  assert.equal(btn(root,'保存机器人').disabled,false);
  fail=false;await submit(form);assert.match(form.text,/经营群」已保存/);
});
test('saving broadcast settings and refreshing status preserve robot draft',async()=>{
  const root=await manager(async()=>data('manager'));
  const form=btn(root,'保存机器人').parent;
  named(root,'name').value='未保存的群';named(root,'webhook').value=webhook;
  await submit(btn(root,'保存播报设置').parent);
  assert.equal(btn(root,'保存机器人').parent,form);assert.equal(named(root,'webhook').value,webhook);
  await btn(root,'刷新业务状态').events.click();
  assert.equal(named(root,'name').value,'未保存的群');assert.equal(named(root,'webhook').value,webhook);
});

test('manager saves the daily broadcast window and shows workbook/window blockers',async()=>{
  let saved;
  const root=await manager(async(path,method,body)=>{
    if(method==='POST'){saved=body;return {};}
    return {...data('manager'),timezone:'Asia/Shanghai',deliveries:[
      {id:'a',status:'skipped',error_code:'OUTSIDE_BROADCAST_WINDOW',automatic:true,target_name:'群',created_at:'2026-11-19T00:00:00Z',report_slot:'2026-11-19T00:00:00Z'},
      {id:'b',status:'pending',automatic:true,report_kind:'traffic_halfhour',workbook_state:'failed',target_name:'群',created_at:'2026-11-19T01:00:00Z'}]};
  });
  assert.equal(named(root,'broadcast_start').value,'00:00');assert.match(root.text,/时段外已跳过/);
  assert.match(root.text,/报告落表失败，等待重试/);assert.match(root.text,/Asia\/Shanghai/);
  named(root,'broadcast_start').value='08:30';named(root,'broadcast_end').value='00:00';
  await submit(btn(root,'保存播报设置').parent);
  assert.equal(saved.config.broadcast_start,'08:30');assert.equal(saved.config.broadcast_end,'00:00');
});
test('an old status response cannot roll back a newly saved target or report destination',async()=>{
  let resolveGet,delay=false;
  const root=await manager(async(path,method,body)=>{
    if(method==='POST')return {id:'robot',version:2,name:body.name,enabled:true};
    if(delay)return new Promise(resolve=>{resolveGet=resolve;});return data('manager');
  });
  named(root,'name').value='新群';named(root,'webhook').value=webhook;
  delay=true;const refresh=btn(root,'刷新业务状态').events.click();
  await submit(btn(root,'保存机器人').parent);
  resolveGet({...data('manager'),targets:[{id:'robot',version:1,name:'旧群',enabled:false}]});await refresh;
  assert.match(root.text,/新群 · 启用 · 已保存/);assert.doesNotMatch(root.text,/旧群/);
});
test('editing an existing robot preserves credentials unless replacement is explicitly requested',async()=>{
  let posted;const root=await manager(async(path,method,body)=>{
    if(method==='POST'){posted=body;return {...body,version:4};}
    return {...data('manager'),targets:[{id:'existing',name:'原群',enabled:true,version:3}]};
  });
  await btn(root,'编辑机器人').events.click();
  assert.equal(named(root,'name').value,'原群');
  await submit(btn(root,'保存机器人').parent);
  assert.equal(posted.id,'existing');assert.equal(posted.expected_version,3);assert.equal(posted.secret,undefined);
  named(root,'replace_secret').checked=true;named(root,'replace_secret').onchange();
  named(root,'webhook').value=webhook;await submit(btn(root,'保存机器人').parent);
  assert.equal(posted.secret.webhook,webhook);assert.equal(posted.expected_version,4);
});

test('analyst hides reports and retains only its plan history',async()=>{
  const root=dom();const fixture=data('analyst');
  fixture.reports=[{kind:'traffic_halfhour',slot:'2026-08-12T22:30:00+08:00',content:{quality:'complete',workbook_state:'saved',table:{paid_traffic_share:200,paid_entry_share:75},broadcast_text:'📊 美团半小时报告 · 2026-08-12 22:30'}}];
  await mountAgentOperations(root,{agent:{id:'analyst',kind:'analyst'},api:async()=>fixture,writable:true,admin:true});
  assert.match(root.text,/计划记录/);
  for(const label of ['最近报告','200%','75%','查看店长播报内容','推送记录','投放历史评估'])assert.ok(!root.text.includes(label),label);
});

test('analyst buttons create a fresh manual request on every click, even in the same slot',async()=>{
  const root=dom(),calls=[];
  await mountAgentOperations(root,{agent:{id:'a',kind:'analyst'},writable:true,admin:true,api:async(path,method,body)=>{
    if(method==='POST'){calls.push({path,body});return {id:'run-'+calls.length,state:'pending'};}return data('analyst');
  }});
  for(const label of ['采集并分析当前时段','采集商品并生成库存建议','生成今日经营总结','采集并分析当前时段'])await btn(root,label).events.click();
  assert.deepEqual(calls.map(x=>x.body.kind),['traffic_halfhour','inventory_daily','business_daily','traffic_halfhour']);
  assert.equal(new Set(calls.map(x=>x.body.request_id)).size,4);
  assert.match(root.text,/手动任务已创建/);assert.doesNotMatch(root.text,/复用原任务/);
});
test('manager immediate broadcast posts only on click and displays chosen report source and time',async()=>{
  const calls=[];const root=await manager(async(path,method,body)=>{
    if(method==='POST'){calls.push({path,body});return {source:'manual',report_time:'2026-08-12T22:47:00+08:00',deliveries:[{id:'delivery'}]};}
    return data('manager');
  });
  assert.equal(calls.length,0);
  await btn(root,'立即播报时段数据').events.click();await btn(root,'立即播报时段数据').events.click();
  assert.ok(calls.every(x=>x.path.endsWith('/broadcast-latest')));
  assert.notEqual(calls[0].body.request_id,calls[1].body.request_id);
  assert.match(root.text,/手动采集/);assert.match(root.text,/已提交 1 个飞书目标/);
});

test('cycle progress distinguishes missing promotion dispatch from actual collection failure',async()=>{
  const root=dom(),fixture=data('analyst');
  fixture.cycles=[{kind:'traffic_halfhour',slot:'2026-08-12T22:30:00+08:00',state:'running',trigger_source:'manual',command_statuses:{traffic:{status:'succeeded'}}}];
  await mountAgentOperations(root,{agent:{id:'a',kind:'analyst'},api:async()=>fixture,writable:true,admin:true});
  assert.match(root.text,/已采集入库/);assert.match(root.text,/尚未派发/);
  fixture.cycles[0].command_statuses.promo={status:'failed',error_code:'PROMO_ENTRY_UNAVAILABLE'};
  await btn(root,'刷新业务状态').events.click();
  assert.match(root.text,/采集失败 · PROMO_ENTRY_UNAVAILABLE/);
});

const collectionDetailFixture=()=>({timezone:'Asia/Shanghai',cycle:{id:'cycle-1',kind:'traffic_halfhour',state:'complete',trigger_source:'manual',slot:'2026-11-19T06:00:00Z',created_at:'2026-11-19T06:00:00Z'},
  collections:[{dataset:'traffic',source:'current',command:{id:'traffic-1',status:'failed',error_code:'TRAFFIC_METRIC_MISSING',error_stage:'metrics'},snapshot:null},
    {dataset:'promo',source:'current',command:{id:'promo-1',status:'succeeded'},collected_at:'2026-11-19T06:01:00Z',snapshot:{quality:'complete',parts:['today','plans','orient'],metrics:{ad_cost:0,ad_click:0}}}],
  report:{created_at:'2026-11-19T06:02:00Z',content:{quality:'partial',workbook_state:'saved',window_start:'2026-11-19T05:30:00Z',window_end:'2026-11-19T06:01:00Z',table:{ad_cost:0,ad_cost_interval:0,paid_entry_share:0},notes:['测试说明']}}});
test('order failures distinguish page reading from completeness checks including older receipts',()=>{
  for(const [code,stage,message] of [
    ['ORDER_LIST_INCOMPLETE','page','订单列表或取消列表未完整采集'],
    ['ORDER_LIST_UNRECOGNIZED','page','筛选后未识别到订单卡片或明确的空列表'],
    ['ORDER_LIST_STALLED','page','滚动或翻页后未读取到新订单'],
    ['ORDER_SEQUENCE_GAP','metrics','中间订单序号有缺失'],
    ['ORDER_COUNT_MISMATCH','metrics','已采集订单数量与页面总数不一致'],
    ['ORDER_PAGE_REPEATED','metrics','翻页后读到了前页重复的订单'],
    ['ORDER_CANCELLED_MISMATCH','metrics','取消列表中有订单未出现在已采集的全部订单中']
  ]){
    const root=dom(),data=collectionDetailFixture();data.cycle.kind='orders_daily';data.report=null;
    data.collections=[{dataset:'orders',source:'current',command:{id:'orders-1',status:'failed',error_code:code,error_stage:stage},snapshot:null}];
    renderCollectionDetail(root,data);
    assert.ok(root.text.includes(message));assert.match(root.text,stage==='metrics'?/订单完整性核对/:/订单页面读取/);
    assert.doesNotMatch(root.text,/页面加载/);
  }
});
test('analyst detail loads on demand for read-only users and distinguishes failed collection from stored zero',async()=>{
  const root=dom(),calls=[];
  await mountAgentHistory(root,{agent:{id:'analyst',kind:'analyst'},writable:false,selection:{},api:async path=>{
    calls.push(path);return path.includes('/cycles/')?collectionDetailFixture():historyFixture([{...historyItems(0,1)[0],id:'cycle-1'}]);
  }});
  assert.equal(calls.length,1);await btn(root,'查看采集详情').events.click();
  assert.equal(calls[1],'/local/agents/analyst/cycles/cycle-1');
  assert.match(root.text,/缺少必要流量人数 · TRAFFIC_METRIC_MISSING · 指标校验/);
  assert.match(root.text,/尚无入库数据/);assert.match(root.text,/已入库/);assert.match(root.text,/已落表/);
  assert.match(root.text,/推广花费（元）\n0/);assert.match(root.text,/暂无/);
  assert.ok(root.descendants().filter(x=>x.tag==='button').every(x=>!x.textContent.includes('执行')));
  const panel=root.descendants().find(x=>x.className==='collection-detail');assert.equal(panel.hidden,false);
  await btn(root,'收起采集详情').events.click();assert.equal(panel.hidden,true);
});
test('detail failure retries locally and a closed panel ignores late data',async()=>{
  const root=dom();let attempt=0,resolve;
  await mountAgentHistory(root,{agent:{id:'a',kind:'analyst'},writable:false,selection:{},api:async path=>{
    if(!path.includes('/cycles/'))return historyFixture(historyItems(0,1));
    if(++attempt===1)throw Error('详情暂时不可用');
    if(attempt===2)return collectionDetailFixture();
    return new Promise(r=>resolve=r);
  }});
  await btn(root,'查看采集详情').events.click();assert.match(root.text,/详情暂时不可用/);
  assert.equal(historyRows(root).length,1);
  await btn(root,'刷新详情').events.click();assert.match(root.text,/加工与分析结果/);
  const request=btn(root,'刷新详情').events.click();await btn(root,'收起采集详情').events.click();
  resolve(collectionDetailFixture());await request;
  assert.doesNotMatch(root.text,/加工与分析结果/);
});
test('processed cumulative entry cost displays zero with the new formula and unit',async()=>{
  const root=dom(),data=collectionDetailFixture();
  Object.assign(data.report.content,{interval_cost_formula:'entries_per_spend',cumulative_cost_formula:'entries_per_spend'});
  Object.assign(data.report.content.table,{ad_cost_per_click:0,ad_cost_per_click_interval:0});
  await mountAgentHistory(root,{agent:{id:'a',kind:'analyst'},writable:false,selection:{},api:async path=>path.includes('/cycles/')?data:historyFixture(historyItems(0,1))});
  await btn(root,'查看采集详情').events.click();
  assert.match(root.text,/人均进店成本（人\/元）\n0\n0/);
  assert.match(root.text,/时段及累计人均进店成本=对应推广进店量÷推广花费/);
  assert.doesNotMatch(root.text,/累计=推广花费÷推广进店量/);
});
test('inventory detail pages product rows and daily summary identifies reused data',async()=>{
  const root=dom();const data=collectionDetailFixture();data.cycle.kind='inventory_daily';data.report=null;
  data.collections=[{dataset:'products',source:'current',command:{status:'succeeded',id:'products-1'},snapshot:{quality:'complete',parts:['products'],metrics:{total:51,pages:2,expected_pages:2,
    products:Array.from({length:51},(_,i)=>({sku_id:String(i),name:`商品${i}`,stock:0,month_sale:1}))}}}];
  await mountAgentHistory(root,{agent:{id:'a',kind:'analyst'},writable:false,selection:{},api:async path=>path.includes('/cycles/')?data:historyFixture(historyItems(0,1))});
  await btn(root,'查看采集详情').events.click();assert.match(root.text,/商品49/);assert.doesNotMatch(root.text,/商品50/);
  await btn(root,'加载更多商品（已显示 50/51）').events.click();assert.match(root.text,/商品50/);
  data.cycle.kind='business_daily';data.collections=[];await btn(root,'刷新详情').events.click();assert.match(root.text,/本任务不会重新打开页面采集/);
});

test('bidder keeps advice concise while distinguishing unavailable evaluation and execution failure',async()=>{
  const root=dom();
  const items=[{id:'hold',record_type:'proposal',created_at:'2026-11-19T06:00:30Z',decision:{operation:'hold',reason:'window_mismatch'},
    window_evidence:{traffic:{window_start:'2026-11-19T13:00:00+08:00',collected_at:'2026-11-19T14:00:00+08:00'},
      promo:{window_start:'2026-11-19T13:30:30+08:00',collected_at:'2026-11-19T14:00:30+08:00'},start_gap_seconds:1830,end_gap_seconds:30,tolerance_seconds:120}},
    {id:'failed',record_type:'proposal',decision:{operation:'decrease',reason:'conversion_below_target',before:1.7,target:1.6},command_id:'cmd',execution_status:'failed',execution_error:'PROMOTION_FRAME_NOT_FOUND'}];
  await mountAgentHistory(root,{agent:{id:'bidder',kind:'bidder'},writable:true,selection:{},api:async()=>historyFixture(items)});
  const rows=historyRows(root);
  assert.match(rows[0].text,/暂不调价：流量与推广窗口未对齐/);
  assert.doesNotMatch(rows[0].text,/起点差|终点差/);

  assert.equal(rows[0].querySelectorAll('button').length,0);
  assert.match(rows[1].text,/调价失败：未找到推广操作页面/);assert.doesNotMatch(rows[1].text,/未触发调价/);
});

test('bidder hides old server price advice and normal hold has no extra explanation',async()=>{
  const root=dom();
  await mountAgentHistory(root,{agent:{id:'b',kind:'bidder'},writable:false,selection:{},api:async()=>historyFixture([
    {id:'normal',record_type:'proposal',decision:{operation:'hold',reason:'within_target'},summary:['投放无异常']},
    {id:'advice',record_type:'proposal',decision:{operation:'decrease',reason:'conversion_below_target'},summary:['降价建议：1.70 → 1.60 元','理由：进店转化率 0.00% < 30%。']},
    {id:'failure',record_type:'proposal',decision:{operation:'decrease'},summary:['调价失败：未找到推广操作页面']}
  ])});
  const rows=historyRows(root);assert.match(rows[0].text,/投放无异常/);assert.doesNotMatch(rows[0].text,/保持|理由|未派发/);
  assert.match(rows[1].text,/本次未执行调价/);assert.doesNotMatch(rows[1].text,/建议|1.70|1.60|理由/);
  assert.match(rows[2].text,/调价失败：未找到推广操作页面/);assert.doesNotMatch(root.text,/暂无数据|起点差|以上为/);
});
test('manager waiting result is visible and finalized bidder cannot be executed later',async()=>{
  let root=dom();
  await mountAgentHistory(root,{agent:{id:'manager',kind:'manager'},writable:false,selection:{},api:async()=>historyFixture([
    {id:'delivery',status:'pending',error_code:'WAITING_BID_RESULT',report_kind:'traffic_halfhour',workbook_state:'saved',automatic:true}
  ])});
  assert.match(root.text,/等待投手确认最终执行结果/);
  root=dom();
  await mountAgentHistory(root,{agent:{id:'bidder',kind:'bidder'},writable:true,selection:{},api:async()=>historyFixture([
    {id:'proposal',record_type:'proposal',status:'skipped',execution_status:'skipped',decision:{operation:'decrease',non_execution_reason:'AUTO_EXECUTION_DISABLED'}}
  ])});
  assert.match(root.text,/本次未调价：自动执行未开启/);
  assert.equal(historyRows(root)[0].querySelectorAll('button').length,0);
});

test('bidder floor skips are concise and expose no execution button',async()=>{
  const root=dom();
  await mountAgentHistory(root,{agent:{id:'bidder',kind:'bidder'},writable:true,selection:{},api:async()=>historyFixture([
    {id:'floor-hold',record_type:'proposal',status:'skipped',execution_status:'skipped',decision:{operation:'hold',reason:'platform_min_bid',before:.5,target:.5}},
    {id:'old-floor-proposal',record_type:'proposal',status:'skipped',execution_status:'skipped',decision:{operation:'decrease',before:.5,target:.4,non_execution_reason:'PLATFORM_MIN_BID'}}
  ])});
  for(const row of historyRows(root)){
    assert.match(row.text,/本次未调价：已达平台最低出价 0.50 元/);
    assert.doesNotMatch(row.text,/调价失败|执行中|0.40|降价建议/);
    assert.equal(row.querySelectorAll('button').length,0);
  }
});
test('analyst order button creates an immediate order cycle and date export uses selected day',async()=>{
  const root=dom(),calls=[],downloads=[];
  await mountAgentOperations(root,{agent:{id:'a',kind:'analyst',relation_version:1},writable:true,admin:true,downloadOrders:async day=>downloads.push(day),api:async(path,method,body)=>{
    calls.push({path,method,body});return path.endsWith('/cycles')?{id:'orders',state:'running'}:data('analyst');
  }});
  assert.match(root.text,/23:50/);
  const orderButton=btn(root,'采集当日订单');
  assert.equal(orderButton.className,'primary small');
  assert.deepEqual(orderButton.parent.children.map(x=>x.textContent),['采集并分析当前时段','采集商品并生成库存建议','生成今日经营总结','采集当日订单']);
  assert.ok(root.descendants().indexOf(orderButton)<root.descendants().findIndex(x=>x.tag==='form'));
  await orderButton.events.click();
  const submitted=calls.find(c=>c.path.endsWith('/cycles'));
  assert.equal(submitted.body.kind,'orders_daily');assert.ok(submitted.body.request_id);
  const date=root.descendants().find(x=>x.tag==='input'&&x.type==='date'&&!x.name);date.value='2026-11-25';
  await btn(root,'下载本店订单表').events.click();assert.deepEqual(downloads,['2026-11-25']);
});

test('read-only analyst still shows order entry with a disabled action',async()=>{
  const root=dom(),calls=[];
  await mountAgentOperations(root,{agent:{id:'a',kind:'analyst'},writable:false,admin:false,api:async(path,method)=>{
    if(method==='POST')calls.push(path);return data('analyst');
  }});
  assert.equal(btn(root,'采集当日订单').disabled,true);
  assert.match(root.text,/当前门店为只读/);assert.deepEqual(calls,[]);
});


test('failed order task offers its own checkpoint workbook with partial rows',async()=>{
  const root=dom(),data=collectionDetailFixture(),downloads=[];
  data.cycle.kind='orders_daily';data.report=null;
  data.collections=[{dataset:'orders',source:'current',snapshot:null,
    command:{id:'orders-2',status:'failed',error_code:'ORDER_INCOME_DIALOG_LOST',error_stage:'page'},
    progress:{date:'2026-11-26',orders:[{fields:{订单序号:'2',佣金:1.75},items:[],
      phase:'正在读取收入明细',error_code:'ORDER_INCOME_DIALOG_LOST'}]}}];
  await mountAgentHistory(root,{agent:{id:'analyst',kind:'analyst'},writable:false,selection:{},
    downloadOrders:async(...args)=>downloads.push(args),
    api:async path=>path.includes('/cycles/')?data:historyFixture([{...historyItems(0,1)[0],id:'cycle-1'}])});
  await btn(root,'查看采集详情').events.click();
  assert.match(root.text,/1.75/);
  assert.match(root.text,/待核对/);
  assert.doesNotMatch(root.text,/订单及取消列表已完整核对/);
  await btn(root,'下载本次订单采集诊断表').events.click();
  assert.deepEqual(downloads,[['2026-11-26','orders-2']]);
});

test('successful order history downloads the selected command, including a verified empty batch',async()=>{
  for(const orders of [[],[{fields:{订单序号:'8'},items:[]}],undefined]){
    const root=dom(),data=collectionDetailFixture(),downloads=[];
    data.cycle.kind='orders_daily';data.report=null;
    data.collections=[{dataset:'orders',source:'current',command:{id:'run-8',status:'succeeded'},
      snapshot:{quality:'complete',metrics:{days:[{date:'2026-11-26',total:orders?.length??1,orders}]}}}];
    await mountAgentHistory(root,{agent:{id:'analyst',kind:'analyst'},writable:false,selection:{},
      downloadOrders:async(...args)=>downloads.push(args),
      api:async path=>path.includes('/cycles/')?data:historyFixture([{...historyItems(0,1)[0],id:'cycle-1'}])});
    await btn(root,'查看采集详情').events.click();
    if(orders){
      await btn(root,'下载本次采集订单表').events.click();
      assert.deepEqual(downloads,[['2026-11-26','run-8','complete']]);
    }else{
      assert.match(root.text,/只保留了摘要/);
      assert.doesNotMatch(root.text,/下载本次采集订单表/);
    }
  }
});
