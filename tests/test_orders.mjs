import test from 'node:test';
import assert from 'node:assert/strict';
import {parseOrder,mergeOrderSamples,amount,collectOrders,OrderPage,relativeDay,ORDER_PAGE,orderDocument} from '../chrome-extension/orders.mjs';
import {taskPage} from '../chrome-extension/automation-tab.mjs';
import {spawnSync} from 'node:child_process';
const day='2026-11-26';
const now=()=>new Date(day+'T10:00:00+08:00');
const source={sequence:'3',text:'#3\n订单号：3802405400968131000\n下单时间：2026-11-26 10:06:00\n顾客姓名：测试顾客\n商家预计收入：22.55',
  detail:'#3订单收入明细\n运费实付：7.11\n佣金：1.4\n顾客实际支付：23\n打包费：1',
  items:[{'商品名称':'测试商品','数量':'1','货号':'000123','原价':null,'活动价':'25'},{'商品名称':'第二件','数量':2,'UPC':'000789'}]};
test('all spreadsheet fields and product lines retain IDs and calculate net income',()=>{
  const o=parseOrder(source,day);assert.equal(o.fields['商家预计收入（扣除运费）'],15.44);
  assert.equal(o.fields['订单号'],'3802405400968131000');assert.equal(o.items.length,2);assert.equal(o.items[0]['货号'],'000123');assert.equal(o.items[1]['UPC'],'000789');
  assert.equal(o.fields['商品券'],null);assert.equal(amount('￥1,234.50元'),1234.5);assert.equal(amount('未知'),null);assert.equal(amount('0'),0);
  assert.equal(parseOrder({...source,detail:''},day).fields['运费实付'],null);
  assert.throws(()=>parseOrder(source,'2026-11-25'),/ORDER_DATE_CHANGED/);
});
test('received order reads only the time paired with 已送达 under the delivery heading',()=>{
  for(const [timeline,expected] of [['09:30已送达','09:30'],['09:30\n已送达','09:30'],
    ['09:30 预计送达',null],['顾客备注\n11:45 已送达',null]]){
    const text=['#1 预 用户已收货','订单已经送达',timeline,'查看骑手详情','08:55 已取货'].join('\n');
    assert.equal(parseOrder({sequence:'1',text},day).fields['送达时间'],expected);
  }
});
test('real order text layout maps checkout, customer, delivery and line-item fields',()=>{
  const text=['#12','18:59前送达','骑手已取货','接单','戴女士','门店新客','顾客地址','某路 5.58km',
    '查看骑手详情','18:28 已取货','3件商品','猫狗日用','商品甲','货号3001493943017','规格紫色款',
    '7天无理由退货','¥25.00','x1','¥25.00','猫狗日用','商品乙','货号3005900472114','规格绿色款',
    '¥25.00','x2','¥50.00','商品丙','UPC6974035780579','¥30.00','x1','¥30.00',
    '商家预计收入','￥55.26','运费实付','¥9.50','11-26 18:05 下单｜订单编号：3802405884069515155'].join('\n');
  const detail=['#12 订单收入明细','门店活动','店铺满减','满48.00元减1.00元','红包','美团红包','满49.00元减12元',
    '新客活动','新客立减','减2元','商品乙','货号3005900472114','现价21.80'].join('\n');
  const o=parseOrder({sequence:'12',text,detail,items:[]},day);
  assert.equal(o.fields['下单时间'],'2026-11-26 18:05');assert.equal(o.fields['顾客姓名'],'戴女士');assert.equal(o.fields['顾客标签'],'门店新客');
  assert.equal(o.fields['配送距离（公里）'],5.58);assert.equal(o.fields['送达时间'],'18:28');
  assert.equal(o.fields['门店活动'],'满48.00元减1.00元');assert.equal(o.fields['美团红包'],'满49.00元减12元');assert.equal(o.fields['新客活动'],'减2元');
  assert.equal(o.items.length,3);assert.equal(o.items[0]['货号'],'3001493943017');assert.equal(o.items[0]['规格'],'紫色款');
  assert.equal(o.items[0]['数量'],1);assert.equal(o.items[0]['原价'],25);assert.equal(o.items[0]['活动价'],25);
  assert.equal(o.items[1]['数量'],2);assert.equal(o.items[1]['活动价'],21.8);assert.equal(o.items[2].UPC,'6974035780579');assert.equal(o.items[2]['活动价'],30);
});
test('new-customer discount records the “件2.00元” amount in the order activity field',()=>{
  for(const popup of [
    ['新客活动','新客立减','件2.00元'],
    ['新客活动 新客立减','件2.00元'],
    ['新客活动','新客立减 件2.00元']
  ]){
    const order=parseOrder({sequence:'1',text:'#1',detail:popup.join('\n')},day);
    assert.equal(order.fields['新客活动'],'件2.00元');
  }
});
test('each product activity price uses the current price below that product name',()=>{
  const items=[
    {商品名称:'商品甲',原价:25,活动价:25},
    {商品名称:'商品乙',原价:30,活动价:30}
  ];
  const detail=['订单收入明细','商品甲','原价￥25.00 现价￥19.90',
    '商品乙','原价￥30.00','现价￥24.50'].join('\n');
  const result=parseOrder({sequence:'1',text:'#1',items,detail,phase:'income_detail'});
  assert.deepEqual(result.items.map(item=>item['活动价']),[19.9,24.5]);
  assert.deepEqual(result.items.map(item=>item['原价']),[25,30]);
});
test('an abbreviated popup product name updates the matching full order name from original and current price',()=>{
  const name='鲜朗猫粮 烘焙全期全价猫粮 无谷猫粮 2kg/袋 (鱼肉 2kg)';
  const items=[{商品名称:name,数量:1,原价:178,活动价:178,货号:'3006570508110',规格:'鱼肉 2kg',UPC:'6970301069249'}];
  for(const priceLines of [
    ['鲜朗猫粮','原价178.00元 现价139.00元'],
    ['鲜朗猫粮','原价','¥178.00','现价','¥139.00'],
    ['商品名称：鲜朗猫粮','原价：178.00元','现价：139.00元']
  ]){
    const result=parseOrder({sequence:'14',text:'#14',items,detail:['订单收入明细',...priceLines].join('\n'),phase:'income_detail'});
    assert.equal(result.items.length,1);
    assert.equal(result.items[0]['原价'],178);
    assert.equal(result.items[0]['活动价'],139);
  }
});
test('order #1 keeps the spec, SKU, UPC and popup activity price on one item across checkpoints',()=>{
  const text=['#1','1件商品','成犬粮','货号000123','规格1.8千克/袋 鸡肉味','UPC000456','¥59.90','x1','¥59.90'].join('\n');
  const detail=['#1 订单收入明细','货号000123','UPC000456','现价￥49.90'].join('\n');
  const samples=[{sequence:'1',text:text.split('\nUPC')[0],phase:'card'},
    {sequence:'1',text,phase:'expanded'},{sequence:'1',text,detail,phase:'income_detail'}];
  for(let n=1;n<=samples.length;n++)assert.equal(mergeOrderSamples(samples.slice(0,n),day,'1').items.length,1);
  assert.deepEqual(mergeOrderSamples(samples,day,'1').items,[{'商品名称':'成犬粮','数量':1,'原价':59.9,
    '货号':'000123','规格':'1.8千克/袋 鸡肉味',UPC:'000456','活动价':49.9}]);
});
test('same-name variants form one row using the latest nonempty fields',()=>{
  const text=['#2','成犬粮','规格：鸡肉味','原价：50','数量：2','成犬粮','规格','牛肉味','原价：60','数量：1'].join('\n');
  const detail=['订单收入明细','成犬粮','规格：牛肉味','活动价：45','成犬粮','规格：鸡肉味','活动价：40'].join('\n');
  const items=mergeOrderSamples([{sequence:'2',text},{sequence:'2',text,detail}],day,'2').items;
  assert.deepEqual(items.map(row=>[row.商品名称,row.规格,row.数量,row.原价,row.活动价]),
    [['成犬粮','牛肉味',1,60,40]]);
});
test('a confirmed popup without a product discount fills the activity price only after the read is complete',()=>{
  const sample={sequence:'1',text:'成犬粮\n规格鸡肉味\n￥59.90\nx1',detail:'订单收入明细\n商家预计收入：55'};
  assert.equal(parseOrder({...sample,partial:true},day).items[0].活动价,null);
  assert.equal(parseOrder({...sample,phase:'income_detail'},day).items[0].活动价,59.9);
});
test('structured and text fields from the same item combine and a structured spec fragment supplies no extra row',()=>{
  const text=['#1','成犬粮','货号：000123','规格1.8千克/袋 鸡肉味'].join('\n');
  const items=[{'商品名称':'成犬粮','货号':'000123','原价':55},
    {'商品名称':'规格1.8千克/袋 鸡肉味','UPC':'000456','数量':1,'活动价':50}];
  assert.deepEqual(parseOrder({sequence:'1',text,items},day).items,[{'商品名称':'成犬粮','数量':1,'原价':55,
    '货号':'000123','规格':'1.8千克/袋 鸡肉味',UPC:'000456','活动价':50}]);
});
test('three fragments in the Dec 1 checkpoint combine by name while service text supplies only its item fields',()=>{
  for(const badge of ['7天无理由','支持7天无理由退货','7天无理由退货（一次性包装拆封不支持)','【七天无理由退换货】','放心购']){
    const name='室内成猫粮 2kg/袋 (2千克/袋)';
    const text=[name,'货号000123','规格2千克/袋','UPC000456',badge,'¥156','x1','¥156'].join('\n');
    const items=[{商品名称:name,规格:'UPC000456',货号:'规格2千克/袋',UPC:badge},
      {商品名称:name,规格:'2千克/袋',货号:'000123',UPC:'000456'},
      {商品名称:badge,数量:1,原价:156,活动价:156}];
    const expected=[{商品名称:name,数量:1,原价:156,货号:'000123',规格:'2千克/袋',UPC:'000456',活动价:156}];
    assert.deepEqual(parseOrder({sequence:'1',items},day).items,expected);
    const samples=[{sequence:'1',text},{sequence:'1',text,items},{sequence:'1',text,items,detail:'订单收入明细\n'+name+'\n活动价156'}];
    assert.deepEqual(mergeOrderSamples(samples,day,'1').items,expected);
    assert.deepEqual(parseOrder({sequence:'1',items:[{商品名称:badge,数量:1}]},day).items,[]);
  }
});
test('distinct product names sharing an identifier remain separate and service fragments follow their own item',()=>{
  const items=[{商品名称:'放心购猫粮',货号:'001',规格:'大袋'},
    {商品名称:'7天无理由',数量:1,原价:50},{商品名称:'猫砂\n支持7天无理由退货',货号:'001'},
    {商品名称:'7天无理由退货（一次性包装拆封不支持）',数量:2,原价:20}];
  const rows=parseOrder({sequence:'1',items},day).items;
  assert.deepEqual(rows.map(x=>[x.商品名称,x.数量,x.原价]),[['放心购猫粮',1,50],['猫砂',2,20]]);
});
test('order navigation is explicit and relative dates respect store timezone',()=>{
  assert.equal(taskPage({kind:'agent.collect_orders'}),ORDER_PAGE);
  assert.equal(relativeDay(day,new Date('2026-11-26T15:50:00Z')),'今日');
  assert.equal(relativeDay(day,new Date('2026-11-26T16:01:00Z')),'昨日');
  assert.throws(()=>relativeDay('2026-11-25',new Date('2026-11-26T16:01:00Z')),/ORDER_DATE_CHANGED/);
});
function fixture(fail){
  const calls=[];
  const session={job:{expected_store_id:'store-a',orders:{target_date:day,timezone:'Asia/Shanghai'}},headerIdentity:async()=>{calls.push('identity');}};
  const page={ready:async()=>calls.push('ready'),scan:async(date,status,detail)=>{
    calls.push([date,status,detail]);if(fail?.date===date&&fail?.status===status)throw Error(fail.code);
    return detail?[parseOrder({...source,text:source.text.replaceAll(day,date).replace('3802405400968131000',date===day?'3802405400968131000':'3802405400968131001')},date)]:status==='已取消'&&date===day?[{sequence:'6'}]:[];
  }};return {session,page,calls};
}
test('only today is scanned, followed by today cancelled orders, with a valid receipt',async()=>{
  const f=fixture(),r=await collectOrders(f.session,{page:f.page,now});
  assert.deepEqual(f.calls.filter(Array.isArray),[[day,'已完成',true],[day,'已取消',false]]);
  assert.deepEqual(r.collection.metrics.days[0].orders.map(o=>o.fields['订单序号']),['3']);assert.deepEqual(r.collection.metrics.days[0].cancelled_sequences,[]);assert.equal(r.collection.metrics.days.length,1);
  const checked=spawnSync('python3',['-c',"import json,sys;from datetime import datetime;from backend.app.collection import validate_snapshot,validate_identity_evidence;r=json.load(sys.stdin);now=datetime.fromisoformat(r['collection']['collected_at']);validate_snapshot(r['collection'],'orders','store-a',now=now);validate_identity_evidence(r['identity_evidence'],'store-a','orders',now=now)"],{input:JSON.stringify(r),encoding:'utf8'});
  assert.equal(checked.status,0,checked.stderr);
});
test('failed cancellation scan produces no replacement and never visits yesterday',async()=>{
  const f=fixture({date:day,status:'已取消',code:'ORDER_LIST_INCOMPLETE'});
  await assert.rejects(collectOrders(f.session,{page:f.page,now}),/ORDER_LIST_INCOMPLETE/);
  assert.deepEqual(f.calls.filter(Array.isArray),[[day,'已完成',true],[day,'已取消',false]]);
});
test('store mismatch and incomplete all-order scan fail the whole receipt',async()=>{
  const f=fixture({date:day,status:'已完成',code:'STORE_MISMATCH'});
  await assert.rejects(collectOrders(f.session,{page:f.page,now}),/STORE_MISMATCH/);
  f.page.scan=async()=>{throw Error('ORDER_LIST_INCOMPLETE');};await assert.rejects(collectOrders(f.session,{page:f.page,now}),/ORDER_LIST_INCOMPLETE/);
});
test('crossing midnight or starting an old queued task stops instead of reading yesterday',async()=>{
  const f=fixture(),later=()=>new Date('2026-11-27T00:00:01+08:00');
  await assert.rejects(collectOrders(f.session,{page:f.page,now:later}),/ORDER_DATE_CHANGED/);assert.equal(f.calls.length,0);
  let at=now();const scan=f.page.scan;f.page.scan=async(...args)=>{const result=await scan(...args);at=later();return result;};
  await assert.rejects(collectOrders(f.session,{page:f.page,now:()=>at}),/ORDER_DATE_CHANGED/);
  assert.deepEqual(f.calls.filter(Array.isArray),[[day,'已完成',true]]);
});
function scanPage({missingDetail=false,closeFails=false}={}){
  const events=[];let time=Date.parse(day+'T10:00:00+08:00'),current=0,open=false;
  const session={job:{orders:{timezone:'Asia/Shanghai'}},deadline:time+100000,active:async()=>{},check:async()=>{},headerIdentity:async()=>{}};
  const page=new OrderPage(session,{now:()=>time,pause:async ms=>{time+=ms;}});page.frame={};
  page.select=async()=> '今日';
  page.call=async(action,args={})=>{
    events.push([action,args.sequence]);
    if(action==='list')return {loading:false,date:'今日',status:'全部',cards:[{sequence:String(2-current)}],end:current===1,total:2};
    if(action==='revealAddress')return {addressRequested:true};
    if(action==='expand')return {noIncome:false};
    if(action==='cardState')return {expanded:true,addressPending:false};
    if(action==='card')return {...source,ready:true,sequence:String(2-current),text:source.text.replace('3802405400968131000','380240540096813100'+current),expanded:true,addressPending:false};
    if(action==='openDetail'){open=true;return {clicked:true};}
    if(action==='detail')return {open,ready:!missingDetail,text:source.detail,values:{}};
    if(action==='closeDetail'){if(!closeFails)open=false;return {clicked:true};}
    if(action==='dialog')return {open};
    if(action==='advance'){assert.equal(open,false,'must close income detail before scrolling');current++;return {moved:true};}
  };
  return {page,events};
}
test('each income popup must be closed before the next page',async()=>{
  const f=scanPage();const orders=await f.page.scan(day,'全部',true);assert.equal(orders.length,2);
  assert.ok(f.events.findIndex(e=>e[0]==='closeDetail')<f.events.findIndex(e=>e[0]==='advance'));
  const close=scanPage({closeFails:true});await assert.rejects(close.page.scan(day,'全部',true),/DIALOG_CLOSE_FAILED/);
  assert.ok(!close.events.some(e=>e[0]==='advance'));
});
test('each order is expanded and captured before its matching income popup, closed before scrolling',async()=>{
  const f=scanPage();await f.page.scan(day,'全部',true);
  const firstAdvance=f.events.findIndex(e=>e[0]==='advance');
  const actions=f.events.slice(0,firstAdvance).map(e=>e[0]);
  assert.ok(actions.slice(actions.indexOf('expand')+1,actions.indexOf('openDetail')).includes('card'));
  assert.ok(actions.indexOf('card')<actions.indexOf('openDetail'));
  assert.ok(actions.indexOf('openDetail')<actions.indexOf('detail'));
  assert.ok(actions.indexOf('detail')<actions.indexOf('closeDetail'));
  assert.ok(actions.indexOf('closeDetail')<firstAdvance);
});
test('page initialization waits 40 seconds once and starts with usable controls even while loading remains true',async()=>{
  let now=0;const reloads=[];
  const s={deadline:200000,active:async()=>{},check:async()=>{},headerIdentity:async()=>{},frames:async()=>[{id:'order',url:ORDER_PAGE}],
    send:async(method)=>{assert.equal(method,'Page.reload');reloads.push(now);},evaluate:async(frame,fn,args)=>args.action==='describe'?{ready:true,loading:true,cards:[],empty:false}:{dismissed:false}};
  const p=new OrderPage(s,{now:()=>now,pause:async ms=>{now+=ms;}});
  await p.ready();assert.equal(p.frame.id,'order');assert.deepEqual(reloads,[]);assert.equal(now,40000);
});
function readyPage({frames=[{id:'order',url:ORDER_PAGE}],describe=()=>({ready:true,loading:false,cards:[],empty:false}),identity=async()=>{}}={}){
  let time=Date.parse(day+'T10:00:00+08:00');const evaluated=[];
  const session={deadline:time+200000,job:{orders:{timezone:'Asia/Shanghai'}},active:async()=>{},check:async()=>{},headerIdentity:identity,frames:async()=>frames,
    frameVisible:async f=>!f.hidden,send:async()=>{},evaluate:async(frame,fn,args)=>{
      if(args.action!=='describe')return {dismissed:false};
      evaluated.push(frame.id);return describe(frame);
    }};
  return {page:new OrderPage(session,{now:()=>time,pause:async ms=>{time+=ms;}}),evaluated};
}
test('ready filters allow selecting today before a default view has orders',async()=>{
  const {page}=readyPage();await page.ready();assert.equal(page.frame.id,'order');
  page.select=async()=> '今日';page.call=async()=>({ready:true,loading:false,cards:[],empty:false,date:'今日',status:'全部'});
  // Initialization success must not turn an unrecognized list into an empty replacement.
  await assert.rejects(page.scan(day,'全部',true),/ORDER_LIST_UNRECOGNIZED/);
});
test('order frame discovery tolerates a failed shell and uses visible platform subframes',async()=>{
  const frames=[{id:'shell',url:ORDER_PAGE},{id:'hidden',url:'https://s3plus.vip.sankuai.com/order/history',hidden:true},
    {id:'foreign',url:'https://example.com/orders'},{id:'orders',url:'https://s3plus.vip.sankuai.com/order/history'}];
  const {page,evaluated}=readyPage({frames,describe:frame=>{if(frame.id==='shell')throw Error('DESKTOP_PAGE_SCRIPT_FAILED');return {ready:true,loading:false};}});
  await page.ready();assert.equal(page.frame.id,'orders');assert.deepEqual(evaluated,['shell','orders']);
  for(const url of ['https://meituan.com.evil.example/orders','https://evilmeituan.com/orders','http://s3plus.vip.sankuai.com/orders','about:blank'])assert.equal(orderDocument(url),false);
});
test('failure reports distinguish missing filters, missing frames and store identity failure',async()=>{
  for(const [options,code] of [
    [{describe:()=>({ready:false,dateFilter:true,loading:false})},'ORDER_FILTER_UNAVAILABLE'],
    [{frames:[]},'ORDER_FRAME_UNAVAILABLE'],
    [{identity:async()=>{throw Object.assign(Error('PAGE_STORE_ID_MISSING'),{stage:'identity'});}},'PAGE_STORE_ID_MISSING']
  ]){
    const {page}=readyPage(options);
    await assert.rejects(page.ready(),e=>e.message===code);
  }
  const {page}=readyPage({identity:async()=>{throw Error('STORE_MISMATCH');}});
  await assert.rejects(page.ready(),/STORE_MISMATCH/);assert.equal(page.frame,null);
});
test('a bounded list read keeps its phase error instead of claiming page load failure',async()=>{
  const {page}=readyPage();page.limit=0;
  await assert.rejects(page.wait(()=>page.bounded(async()=>true),'ORDER_LIST_INCOMPLETE'),/ORDER_LIST_INCOMPLETE/);
});
test('cancelled orders without income keep amounts missing until cancellation list verifies them',()=>{
  const o=parseOrder({...source,text:source.text.replace('商家预计收入：22.55','已取消'),detail:''},day);
  assert.equal(o.fields['商家预计收入（扣除运费）'],null);assert.equal(o.fields['运费实付'],null);
});
function scrollingPage({batches=[['3'],['3','2'],['3','2','1']],delay=5000,status='全部',loadingAtEnd=false}={}){
  let time=Date.parse(day+'T10:00:00+08:00'),index=0,due=null,open=false;const events=[];
  const start=time;
  const session={job:{orders:{timezone:'Asia/Shanghai'}},deadline:time+300000,
    active:async()=>{},check:async()=>{},headerIdentity:async()=>{session.stage='identity';}};
  const page=new OrderPage(session,{now:()=>time,pause:async ms=>{time+=ms;}});page.frame={};page.select=async()=> '今日';
  page.call=async(action,args={})=>{
    events.push([action,args.sequence]);
    if(action==='list'){
      if(due!=null&&time>=due){index++;due=null;}
      return {date:'今日',status,cards:batches[index].map(sequence=>({sequence})),end:false,total:null,page:null,atBottom:true,
        loading:loadingAtEnd&&index===batches.length-1&&events.some(e=>e[0]==='advance')};
    }
    if(action==='advance'){
      assert.equal(open,false);if(index<batches.length-1&&due==null)due=time+delay;
      return {kind:'scroll',moved:false,atBottom:true};
    }
    if(action==='revealAddress')return {addressRequested:false};
    if(action==='expand')return {noIncome:false};
    if(action==='cardState')return {expanded:true,addressPending:false};
    if(action==='card')return {...source,ready:true,sequence:args.sequence,expanded:true,addressPending:false,
      text:source.text.replace('3802405400968131000','38024054009681310'+args.sequence.padStart(2,'0'))};
    if(action==='openDetail'){open=true;return {clicked:true};}
    if(action==='detail')return {open,ready:true,text:source.detail,values:{}};
    if(action==='closeDetail'){open=false;return {clicked:true};}
    if(action==='dialog')return {open};
    if(action==='dismissOutside')return {clicked:false};
    throw Error('unexpected '+action);
  };
  return {page,events,elapsed:()=>time-start,session};
}
test('descending lazy list waits for delayed batches, closes dialogs and completes at #1 without pagination',async()=>{
  const f=scrollingPage();const result=await f.page.scan(day,'全部',true);
  assert.deepEqual(result.map(o=>o.fields['订单序号']),['3','2','1']);
  assert.equal(f.events.filter(e=>e[0]==='expand').length,3);
  assert.equal(f.events.filter(e=>e[0]==='closeDetail').length,3);
  assert.ok(f.elapsed()>=10000);
});
test('a missing order between the first number and #1 fails rather than replacing a partial day',async()=>{
  const f=scrollingPage({batches:[['3'],['3','1']]});
  await assert.rejects(f.page.scan(day,'全部',true),e=>e.message==='ORDER_SEQUENCE_GAP'&&e.stage==='metrics');
});
test('cancelled list can end above #1 after waiting at the actual bottom',async()=>{
  const f=scrollingPage({batches:[['5'],['5','3']],status:'已取消'});
  const result=await f.page.scan(day,'已取消',false);
  assert.deepEqual(result.map(o=>o.sequence),['5','3']);assert.ok(f.elapsed()>=45000);
});

test('completed list counts unreceived reservations during traversal but skips their details',async()=>{
  for(const batch of [['9','8','6'],['8']]){
    const f=scrollingPage({status:'已完成',batches:[batch]});
    const original=f.page.call;
    f.page.call=async(action,args)=>{
      if(args?.sequence==='8'){
        assert.equal(action,'revealAddress');
        assert.equal(args.filter,'已完成');
        return {reserved:true};
      }
      const result=await original(action,args);
      return action==='list'?{...result,end:true,total:batch.length}:result;
    };
    const orders=await f.page.scan(day,'已完成',true);
    assert.deepEqual(orders.map(order=>order.fields['订单序号']),batch.filter(id=>id!=='8'));
  }
});
test('a dynamic cancelled list is collected at the bottom despite a permanent loading marker',async()=>{
  const f=scrollingPage({batches:[['5']],status:'已取消',loadingAtEnd:true});
  const result=await f.page.scan(day,'已取消',false);assert.deepEqual(result.map(o=>o.sequence),['5']);
});
test('an initially empty all-orders list is refreshed and waited once before retrying collection',async()=>{
  let time=Date.parse(day+'T10:00:00+08:00'),reads=0,reloads=0;
  const s={job:{orders:{timezone:'Asia/Shanghai'}},deadline:time+200000,active:async()=>{},check:async()=>{},headerIdentity:async()=>{}};
  const page=new OrderPage(s,{now:()=>time,pause:async ms=>{time+=ms;}});page.select=async()=> '今日';
  page.reloadAndWait=async()=>{reloads++;};
  page.call=async action=>{
    if(action!=='list')throw Error('unexpected '+action);
    reads++;
    return reloads===0?{date:'今日',status:'全部',cards:[],empty:true,end:true,total:0}:
      {date:'今日',status:'全部',cards:[{sequence:'1'}],empty:false,end:true,total:1,page:1};
  };
  const result=await page.scan(day,'全部',false);
  assert.equal(reloads,1);assert.deepEqual(result.map(o=>o.sequence),['1']);
});
test('new cards arriving during detail reading are collected before terminal checks',async()=>{
  const f=scrollingPage({batches:[['3']]});const original=f.page.call;let listed=0;
  f.page.call=async(action,args)=>{
    const result=await original(action,args);
    if(action==='list'&&++listed>1)return {...result,cards:['3','2','1'].map(sequence=>({sequence})),end:true,total:3};
    return result;
  };
  const orders=await f.page.scan(day,'全部',true);assert.equal(orders.length,3);
});
test('filter errors carry page stage after successful store identity verification',async()=>{
  const f=scrollingPage();await f.page.check();assert.equal(f.session.stage,'page');
  f.session.evaluate=async()=>({error:'ORDER_FILTER_UNAVAILABLE'});
  await assert.rejects(OrderPage.prototype.call.call(f.page,'filter'),e=>e.message==='ORDER_FILTER_UNAVAILABLE'&&e.stage==='page');
});

test('initial list waits for filtered results before spending the page reload retry',async()=>{
  const f=scrollingPage({batches:[['1']]});const original=f.page.call;let reloads=0;
  f.page.reloadAndWait=async()=>{reloads++;};
  f.page.call=async(action,args)=>{
    const result=await original(action,args);
    if(action==='list'&&f.elapsed()<2000)return {...result,cards:[],empty:false};
    return result;
  };
  const orders=await f.page.scan(day,'全部',true);
  assert.equal(orders.length,1);assert.equal(reloads,0);assert.ok(f.elapsed()>=2000);
});
test('a confirmed empty cancellation list does not refresh away from its filter',async()=>{
  const f=scrollingPage({status:'已取消'});let reloads=0;
  f.page.reloadAndWait=async()=>{reloads++;};
  f.page.call=async()=>({date:'今日',status:'已取消',cards:[],empty:true,end:true,total:0});
  assert.deepEqual(await f.page.scan(day,'已取消',false),[]);assert.equal(reloads,0);
});
test('a transient empty cancellation view waits for arriving orders',async()=>{
  const f=scrollingPage({batches:[['5']],status:'已取消'});const original=f.page.call;
  f.page.reloadAndWait=async()=>{throw Error('unexpected reload');};
  f.page.call=async(action,args)=>{
    const result=await original(action,args);
    if(action==='list'&&f.elapsed()<750)return {...result,cards:[],empty:true,end:true,total:0};
    return {...result,end:true,total:1};
  };
  assert.deepEqual((await f.page.scan(day,'已取消',false)).map(c=>c.sequence),['5']);
});
test('stalled scrolling, count mismatch and repeated pages report distinct failures',async()=>{
  const stalled=scrollingPage({batches:[['3']]});
  await assert.rejects(stalled.page.scan(day,'全部',false),/ORDER_LIST_STALLED/);
  assert.ok(stalled.elapsed()>=40000);
  const mismatch=scrollingPage({batches:[['1']]});const original=mismatch.page.call;
  mismatch.page.call=async(action,args)=>({...await original(action,args),total:2});
  await assert.rejects(mismatch.page.scan(day,'全部',false),e=>e.message==='ORDER_COUNT_MISMATCH'&&e.stage==='metrics');
  const repeated=scrollingPage({batches:[['3']]});let current=1;
  repeated.page.call=async action=>action==='advance'?(current++,{moved:true,kind:'page'}):
    {date:'今日',status:'全部',cards:[{sequence:'3'}],page:current,end:current===2,total:2};
  await assert.rejects(repeated.page.scan(day,'全部',false),e=>e.message==='ORDER_PAGE_REPEATED'&&e.stage==='metrics');
});
test('orders cancelled after the completed scan are excluded from the successful receipt',async()=>{
  const f=fixture();const original=f.page.scan;
  f.page.scan=async(date,status,details)=>status==='已取消'?[{sequence:'3'},{sequence:'9'}]:original(date,status,details);
  const result=await collectOrders(f.session,{page:f.page,now});
  assert.deepEqual(result.collection.metrics.days[0].orders,[]);
  assert.deepEqual(result.collection.metrics.days[0].cancelled_sequences,[]);
});

test('an end marker above #1 cannot complete a nonempty daily order scan',async()=>{
  const f=scrollingPage({batches:[['3','2']]});
  const original=f.page.call;
  f.page.call=async(action,args)=>({...await original(action,args),end:true,total:2});
  await assert.rejects(f.page.scan(day,'全部',false),/ORDER_SEQUENCE_GAP/);
});

test('a click without a popup reports the opening step and never advances to another order',async()=>{
  const f=scanPage(),original=f.page.call,targets=[];
  f.page.call=async(action,args)=>{
    if(action==='openDetail'){targets.push(args.value||'text');return {clicked:true};}
    return original(action,args);
  };
  await assert.rejects(f.page.scan(day,'全部',true),/ORDER_INCOME_DIALOG_NOT_OPEN/);
  assert.deepEqual(targets,['text','arrow']);
  assert.ok(!f.events.some(([action])=>action==='advance'));
});

test('a missing #8 popup retains the #9 field coverage in the local failure diagnostic',async()=>{
  const {page}=scrollingPage({batches:[['9','8']]});
  const original=page.call,probe={titles:1,activeTitles:1,panels:0};
  page.call=async(action,args)=>{
    if(args?.sequence==='8'&&action==='detail')return {open:false,ready:false,probe};
    return original(action,args);
  };
  await assert.rejects(page.scan(day,'全部',true),error=>{
    assert.equal(error.message,'ORDER_INCOME_DIALOG_NOT_OPEN');
    const d=error.orderDiagnostic;
    assert.equal(d.sequence,'8');assert.equal(d.completed,1);assert.deepEqual(d.probe,probe);
    assert.equal(d.previous.sequence,'9');assert.equal(d.previous.itemCount,source.items.length);
    assert.ok(d.previous.missingFields.includes('商品券'));
    assert.ok(d.previous.missingItemFields.includes('规格'));
    return true;
  });
});

test('outside click exposes the same #8 entry before one successful re-read',async()=>{
  const {page}=scanPage(),original=page.call,events=[];
  let recovered=false;
  page.call=async(action,args)=>{
    assert.equal(args.sequence,'8');
    if(action==='detail'&&!recovered)return {open:false};
    if(action==='dismissOutside'){events.push('outside');return {clicked:true};}
    if(action==='dialog'&&!recovered)return {open:false};
    if(action==='incomeEntryReady'){recovered=true;events.push('clear');return {ready:true};}
    if(action==='openDetail')events.push(args.value||'text');
    return original(action,args);
  };
  await page.readOrder(day,'8',{onSample:s=>events.push(s.phase)});
  assert.deepEqual(events,['expanded','text','arrow','outside','clear','text','income_detail']);
});

test('a matching income dialog hosted by a visible sibling frame is read and closed there',async()=>{
  const {page}=scanPage(),original=page.call,frames=[];
  page.frame={id:'list',url:ORDER_PAGE};
  const popup={id:'popup',url:ORDER_PAGE};
  page.s.frames=async()=>[page.frame,popup];page.s.frameVisible=async()=>true;
  page.call=async(action,args,frame=page.frame)=>{
    if(action==='detail'&&frame===page.frame)return {open:false};
    if(['detail','closeDetail','dialog'].includes(action))frames.push(frame.id);
    return original(action,args);
  };
  await page.readOrder(day,'8');
  assert.ok(frames.length>=3);
  assert.ok(frames.every(id=>id==='popup'));
});

test('after #6 closes, wait through an empty list and stale #6 until the next known number appears',async()=>{
  for(const delay of [0,4750,5000,Infinity]){
    const f=scrollingPage({status:'已完成',batches:[['6','4']]});
    const original=f.page.call,starts=[];
    let firstPoll=null;
    f.page.call=async(action,args)=>{
      if(action==='revealAddress')starts.push([args.sequence,f.elapsed()]);
      const state=await original(action,args);
      if(action!=='list')return state;
      if(args?.value==='afterClose'){
        firstPoll??=f.elapsed();
        const elapsed=f.elapsed()-firstPoll;
        if(elapsed<delay){
          if(elapsed<1000)return {...state,date:null,status:null,cards:[],empty:true,end:true,total:0};
          return {...state,cards:[{sequence:'6'}],end:true,total:1};
        }
      }
      return {...state,end:true,total:2};
    };
    if(Number.isFinite(delay)){
      const orders=await f.page.scan(day,'已完成',true);
      assert.deepEqual(orders.map(o=>o.fields['订单序号']),['6','4']);
      assert.deepEqual(starts.map(([sequence])=>sequence),['6','4']);
      assert.equal(starts[1][1]-firstPoll,delay);
    }else{
      await assert.rejects(f.page.scan(day,'已完成',true),error=>{
        assert.equal(error.message,'ORDER_NEXT_ORDER_TIMEOUT');
        assert.deepEqual(error.orderDiagnostic,{afterSequence:'6',completed:1});
        return true;
      });
      assert.equal(f.elapsed()-firstPoll,5000);
      assert.deepEqual(starts.map(([sequence])=>sequence),['6']);
    }
  }
});

test('a slow page change keeps one page click and waits for the cards to catch up',async()=>{
  const f=scrollingPage({status:'已完成',batches:[['6']]});
  const original=f.page.call;
  let changed=null,clicks=0;
  f.page.call=async(action,args)=>{
    if(action==='advance'){clicks++;changed=f.elapsed();return {moved:true,kind:'page'};}
    const result=await original(action,args);
    if(action!=='list')return result;
    const ready=changed!=null&&f.elapsed()-changed>=4000;
    return {...result,page:changed==null?1:2,total:2,hasNextPage:changed==null,
      cards:[{sequence:ready?'3':'6'}],end:changed!=null};
  };
  const orders=await f.page.scan(day,'已完成',true);
  assert.deepEqual(orders.map(o=>o.fields['订单序号']),['6','3']);
  assert.equal(clicks,1);
});

test('a calculating fallback still requires a confirmed close',async()=>{
  const f=scanPage({missingDetail:true,closeFails:true});
  await assert.rejects(f.page.scan(day,'全部',true),error=>{
    assert.equal(error.message,'ORDER_DIALOG_CLOSE_FAILED');
    return true;
  });
  assert.ok(!f.events.some(([action])=>action==='advance'));
});

test('an open #6 gets five seconds for fees, then closes and continues to #5',async()=>{
  for(const [availableAt,blank] of [[5000,false],[Infinity,false],[Infinity,true]]){
    const f=scrollingPage({status:'已完成',batches:[['6','5']]});
    const original=f.page.call;
    let openedAt,closedAt;
    f.page.call=async(action,args)=>{
      const state=await original(action,args);
      if(action==='list')return {...state,end:true,total:2};
      if(action==='card')return {...state,detail:''};
      if(args?.sequence!=='6')return state;
      if(action==='openDetail')openedAt=f.elapsed();
      if(action==='closeDetail')closedAt=f.elapsed();
      const elapsed=f.elapsed()-openedAt;
      if(action==='detail'&&elapsed<availableAt){
        if(blank)return {open:true,ready:false,text:'',values:{}};
        return {open:true,busy:elapsed%500===0,ready:false,text:'加载中 '+elapsed,values:{},positions:[[0,100,100+elapsed]]};
      }
      return state;
    };
    const [six,five]=await f.page.scan(day,'已完成',true);
    assert.equal(six.fields['订单序号'],'6');
    assert.equal(six.fields['商家预计收入'],22.55);
    assert.equal(six.items[0]['货号'],'000123');
    assert.equal(six.fields['运费实付'],availableAt===Infinity?'计算中':7.11);
    assert.equal(closedAt-openedAt,availableAt===Infinity?5000:6000);
    assert.equal(five.fields['订单序号'],'5');
    assert.equal(five.fields['运费实付'],7.11);
    assert.deepEqual(f.events.filter(([action])=>action==='closeDetail').map(([,id])=>id),['6','5']);
  }
});

test('a next-page button mounted after scrolling to the footer still receives one click',async()=>{
  const f=scrollingPage({status:'已完成',batches:[['4']]});
  const original=f.page.call,advances=[];
  let scrolledAt=null,clickedAt=null;
  f.page.call=async(action,args)=>{
    if(action==='advance'){
      if(scrolledAt===null){scrolledAt=f.elapsed();advances.push('scroll');return {kind:'scroll',moved:true};}
      clickedAt=f.elapsed();advances.push('page');return {kind:'page',moved:true};
    }
    const result=await original(action,args);
    if(action!=='list')return result;
    const footer=scrolledAt!==null&&f.elapsed()-scrolledAt>=750;
    const ready=clickedAt!==null&&f.elapsed()-clickedAt>=4750;
    return {...result,page:ready?2:1,total:2,hasNextPage:footer&&clickedAt===null,
      cards:[{sequence:ready?'2':'4'}],end:ready};
  };
  const orders=await f.page.scan(day,'已完成',true);
  assert.deepEqual(orders.map(order=>order.fields['订单序号']),['4','2']);
  assert.deepEqual(advances,['scroll','page']);
});


test('a failed #2 keeps the finished #3 and fees already read from the #2 dialog',async()=>{
  const {page}=scrollingPage({batches:[['3','2','1']]});
  const saved=new Map(),original=page.call;
  page.s.saveOrderProgress=async data=>{saved.set(data.order.fields['订单序号'],structuredClone(data));};
  let chunks=0;
  page.call=async(action,args)=>{
    if(action==='prepareOrder')return {text:'#'+args.sequence};
    if(action==='card')return {...await original(action,args),detail:''};
    if(action==='detail'&&args.sequence==='2'&&args.value){
      if(++chunks===1)return {open:true,ready:true,text:'佣金：1.75',values:{佣金:1.75},atBottom:false};
      return {open:false};
    }
    return original(action,args);
  };
  await assert.rejects(page.scan(day,'全部',true),/ORDER_INCOME_DIALOG_LOST/);
  assert.deepEqual([...saved.keys()],['3','2']);
  assert.equal(saved.get('3').phase,'complete');
  const failure=saved.get('2');
  assert.equal(failure.phase,'income_read');
  assert.equal(failure.error_code,'ORDER_INCOME_DIALOG_LOST');
  assert.equal(failure.order.fields['佣金'],1.75);
  assert.equal(failure.order.items[0]['货号'],'000123');
});

test('a click followed by an inaccessible reopen reports recovery failure',async()=>{
  const {page}=scanPage(),original=page.call;
  page.call=async(action,args)=>{
    if(action==='detail'||action==='dialog')return {open:false};
    if(action==='dismissOutside')return {clicked:true};
    if(action==='incomeEntryReady')return {ready:false};
    return original(action,args);
  };
  await assert.rejects(page.readOrder(day,'2'),/ORDER_INCOME_REOPEN_FAILED/);
});

test('an old income panel in the list frame cannot hide the matching #2 popup in a sibling frame',async()=>{
  const {page}=scanPage(),original=page.call;
  page.frame={id:'list',url:ORDER_PAGE};
  const popup={id:'income',url:ORDER_PAGE};
  page.s.frames=async()=>[page.frame,popup];page.s.frameVisible=async()=>true;
  page.call=async(action,args,frame=page.frame)=>{
    if(action==='detail'&&frame===page.frame)throw Error('ORDER_INCOME_DIALOG_MISMATCH');
    return original(action,args);
  };
  const result=await page.readOrder(day,'2');
  assert.equal(result.fields['运费实付'],7.11);
  assert.equal(page.incomeFrame,popup);
});


test('delivered reservation freight survives popup merges and uses the actual numeric amount',()=>{
  for(const [heading,fee,expected] of [
    ['订单已送达','运费实付¥7.61',7.61],['订单已经送达','运费实付：\n￥\n0.00',0]
  ]){
    const timeline=expected===0?[fee,'09:30 已送达']:['09:30 已送达',fee];
    const card={sequence:'8',text:['#8 预 用户已收货',heading,...timeline,'商家预计收入：22.55'].join('\n')};
    const popup={sequence:'8',phase:'income_detail',detail:'运费实付：99\n佣金：2.10'};
    const result=mergeOrderSamples([card,popup],day,'8');
    assert.equal(result.fields['运费实付'],expected);
    assert.equal(result.fields['送达时间'],'09:30');
    assert.equal(result.fields['佣金'],2.10);
    assert.equal(result.fields['商家预计收入（扣除运费）'],expected?14.94:22.55);
  }
});
for(const fare of ['¥7.61(含小费￥0.5)',null])test('after #8 reopen failure continue to #7 with card freight '+fare,async()=>{
  const {page,session}=scrollingPage({status:'已完成',batches:[['8','7']]});
  const original=page.call,saved=new Map(),opens=[];
  const eight={sequence:'8',text:['#8','预','门店配送','用户已收货','订单已送达','查看骑手详情',
    '18:10 已送达','配送服务',fare&&'运费实付',fare,'商家预计收入：129.71'].filter(Boolean).join('\n'),items:source.items};
  session.saveOrderProgress=async entry=>saved.set(entry.order.fields['订单序号'],entry);
  page.call=async(action,args={})=>{
    if(action==='prepareOrder')return args.sequence==='8'?eight:{text:'#7'};
    if(action==='list')return {...await original(action,args),end:true,total:2};
    if(action==='openDetail')opens.push(args.sequence);
    if(args.sequence==='8'){
      if(action==='card')return {...eight,ready:true};
      if(action==='detail')return {open:false,probe:{sequences:['16','15','14','13','12','11','10','9']}};
      if(action==='dismissOutside')return {clicked:true};
      if(action==='incomeEntryReady')return {ready:false};
    }
    return original(action,args);
  };
  const orders=await page.scan(day,'已完成',true);
  assert.deepEqual(orders.map(order=>order.fields['订单序号']),['8','7']);
  assert.equal(orders[0].fields['送达时间'],'18:10');
  assert.equal(orders[0].fields['运费实付'],fare?7.61:null);
  assert.equal(orders[0].fields['商家预计收入（扣除运费）'],fare?122.10:null);
  assert.equal(orders[0].fields['佣金'],null);
  assert.equal(orders[0].items.length,2);
  assert.equal(saved.get('8').error_code,'ORDER_INCOME_REOPEN_FAILED');
  assert.equal(saved.get('7').phase,'complete');
  assert.equal(orders[1].fields['运费实付'],7.11);
  assert.ok(opens.includes('8')&&opens.includes('7'));
});


test('the merchant freight row retains 7.61 including the 0.5 tip across all input layouts',()=>{
  const label='运费实付¥7.61(含小费￥0.5)';
  for(const sample of [
    {text:'#8\n商家预计收入：129.71\n'+label},
    {text:'#8\n运费实付\n¥7.61(含小费￥0.5)'},
    {values:{运费实付:'¥7.61(含小费￥0.5)'}},
    {detail:label},
    {deliveryFeeText:'运费实付\n¥7.61\n（含小费￥0.5）'}
  ]){
    const result=parseOrder({...sample,sequence:'8'},day);
    assert.equal(result.fields['运费实付'],7.61);
  }
  assert.equal(parseOrder({sequence:'8',text:'运费实付(含小费￥0.5)'},day).fields['运费实付'],null);
});
