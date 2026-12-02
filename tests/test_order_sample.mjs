import test from 'node:test';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {OrderSample,SampleLease,sampleRows} from '../chrome-extension/order-sample-core.mjs';
import {sampleXLSX} from '../chrome-extension/order-sample-xlsx.mjs';
import {parseOrder,mergeOrderSamples,OrderPage} from '../chrome-extension/orders.mjs';
const day='2026-11-26',context={day,sequence:'3',storeId:'store-a',profile:'Profile 2'};
const card={sequence:'3',found:true,loading:false,phase:'card',text:'#3\n订单号：3802405400968131000',items:[{'商品名称':'测试商品','数量':2,'货号':'000123'}],values:{'顾客姓名':'测试顾客'},filters:{date:null,status:'全部'}};
const income={...card,phase:'expanded',values:{'商家预计收入':'22.55'},items:[]};
const detail={sequence:'3',found:true,loading:false,phase:'income_detail',text:'',detail:'#3订单收入明细\n运费实付：7.11',items:[],values:{'佣金':'1.4'}};
test('missing fields become null and missing goods keep a single export row',()=>{
  const result=parseOrder({sequence:'3'},day);
  for(const key of ['订单号','下单时间','商家预计收入','运费实付','商家预计收入（扣除运费）'])assert.equal(result.fields[key],null);
  assert.equal(result.items.length,0);assert.equal(sampleRows(result).length,1);assert.equal(sampleRows(result)[0].length,26);
  assert.throws(()=>parseOrder({},day),/ORDER_FIELDS_MISSING/);
});
test('manual stage snapshots merge one order, preserve prior fields and recalculate net income',()=>{
  const record=new OrderSample(context);
  record.add(card);assert.equal(record.add(card),false);record.add(income);record.add(detail);
  assert.equal(record.result.fields['商家预计收入（扣除运费）'],15.44);
  assert.equal(record.result.fields['顾客姓名'],'测试顾客');assert.equal(record.result.items[0]['货号'],'000123');
  assert.equal(record.result.fields['下单时间'],null);assert.equal(record.export().validity,'有效');
  assert.equal(sampleRows(record.result)[0][25],'有效');
  assert.equal(record.export().storeId,'store-a');assert.equal(record.export().profile,'Profile 2');
  assert.equal(record.export().samples.length,3);assert.equal(record.export().samples[0].data.filters.date,null);
});
test('manual capture ignores loading and rejects another order or explicit wrong date',()=>{
  const record=new OrderSample(context);assert.equal(record.add({...card,loading:true}),false);assert.equal(record.result,null);
  record.add(card);
  assert.throws(()=>record.add({...income,sequence:'4'}),/ORDER_DETAIL_UNAVAILABLE/);
  assert.throws(()=>record.add({...income,text:'订单号：3802405400968131001'}),/ORDER_DETAIL_UNAVAILABLE/);
  assert.throws(()=>record.add({...income,text:'下单时间：2026-11-25 11:30:00'}),/ORDER_DATE_CHANGED/);
  assert.equal(record.samples.length,1);
});
test('changed product identities never inherit another product fields by row index',()=>{
  const result=mergeOrderSamples([card,{...income,items:[{'商品名称':'另一个商品','数量':1}]}],day,'3');
  assert.deepEqual(result.items.map(row=>[row['商品名称'],row['货号']]),[['测试商品','000123'],['另一个商品',null]]);
});
test('single-order automation bypasses filters but opens, reads and closes the matching popup',async()=>{
  const events=[];let now=Date.parse(day+'T10:00:00+08:00'),open=false,expanded=false;
  const s={deadline:now+60000,active:async()=>{},check:async()=>{},headerIdentity:async()=>{}};
  const page=new OrderPage(s,{now:()=>now,pause:async ms=>{now+=ms;}});
  page.call=async(action)=>{
    events.push(action);
    if(action==='revealAddress')return {addressRequested:false};
    if(action==='cardState')return {expanded};
    if(action==='card'){assert.equal(expanded,true);return {...income,ready:true,items:card.items,values:{...card.values,...income.values}};}
    if(action==='expand'){expanded=true;return {addressRequested:false};}
    if(action==='openDetail'){open=true;return {clicked:true};}
    if(action==='detail')return {open,ready:true,text:detail.detail,values:detail.values};
    if(action==='closeDetail'){open=false;return {clicked:true};}
    if(action==='dialog')return {open};
    throw Error('unexpected '+action);
  };
  const result=await page.readOrder(day,'3');assert.equal(result.fields['商家预计收入（扣除运费）'],15.44);
  assert.equal(result.fields['顾客姓名'],'测试顾客');assert.equal(result.items.length,1);
  assert.equal(open,false);assert.ok(events.includes('openDetail'));assert.ok(events.includes('closeDetail'));assert.ok(!events.includes('filter'));
});
test('Excel sample is a real readable workbook with nulls, long IDs and leading zeroes',()=>{
  const result=mergeOrderSamples([card,income,detail],day,'3');result.items[0]['商品名称']='=1+1';
  const bytes=sampleXLSX(result);
  const check=spawnSync('venv/bin/python',['-c',`import sys,base64,io
from openpyxl import load_workbook
w=load_workbook(io.BytesIO(base64.b64decode(sys.stdin.read())))
s=w.active
assert s.max_column==26 and s.max_row==2
assert s['F2'].value=='3802405400968131000' and s['F2'].data_type=='s'
assert s['V2'].value=='000123'
assert s['C2'].value=='null'
assert s['S2'].value=='=1+1' and s['S2'].data_type=='s'
assert s['M2'].value==15.44
assert s['Z2'].value=='有效'
w.close()
`],{input:Buffer.from(bytes).toString('base64'),encoding:'utf8'});
  assert.equal(check.status,0,check.stderr);
});
test('demonstration lease blocks other recorders, expires and requires the correct owner',async()=>{
  let time=0,data={};const storage={get:async()=>structuredClone(data),set:async v=>{data={...data,...structuredClone(v)};},remove:async key=>{delete data[key];}};
  const guard=new SampleLease(storage,()=>time);assert.equal(await guard.current(),null);
  const first=await guard.change('acquire','page-1');
  await assert.rejects(guard.change('acquire','page-2'),/ORDER_SAMPLE_BUSY/);
  await assert.rejects(guard.change('release','page-2',first.id),/ORDER_SAMPLE_EXPIRED/);
  time=25000;await guard.change('renew','page-1',first.id);time=40000;assert.ok(await guard.current());
  time=56000;assert.equal(await guard.current(),null);
  const second=await guard.change('acquire','page-2');
  await assert.rejects(guard.change('renew','page-1',first.id),/ORDER_SAMPLE_EXPIRED/);
  await guard.change('release','page-2',second.id);assert.equal(await guard.current(),null);
});
