import test from 'node:test';
import assert from 'node:assert/strict';
import {promotionEntryStore,promotionEntryKey} from '../chrome-extension/promotion-entry.mjs';
const url='https://shangoue.meituan.com/#https://waimaieapp.meituan.com/ad/v1/rpc?bsid=temporary#/subapp/isomor_sg_onestop/pages/onestop/index';
const traffic='https://shangoue.meituan.com/#/seller/business-traffic-analysis/BusinessTrafficAnalysisPC';
function storage(){const data={};return {data,api:{storage:{local:{set:()=>assert.fail('credentials must not persist')},session:{get:async k=>({[k]:data[k]}),set:async v=>Object.assign(data,v),remove:async k=>delete data[k]}}}};}
test('entry survives task instances but is isolated by store and tab',async()=>{
  const {data,api}=storage();await promotionEntryStore(api,'store-a',7).save(url);
  assert.equal(await promotionEntryStore(api,'store-a',7).load(traffic),url);
  assert.equal(await promotionEntryStore(api,'store-b',7).load(traffic),null);
  assert.equal(await promotionEntryStore(api,'store-a',8).load(traffic),null);
  await promotionEntryStore(api,'store-a',7).clear();assert.equal(Object.keys(data).length,0);
});
test('expired entries, invalid URLs and untrusted current pages cannot be used',async()=>{
  const {data,api}=storage(),entry=promotionEntryStore(api,'store-a',7),key=promotionEntryKey('store-a',7);
  await entry.save(url);data[key].at-=5*60*60*1000;assert.equal(await entry.load(traffic),null);
  await entry.save(url);assert.equal(await entry.load('https://example.com'),null);
  data[key].url=url.replace('waimaieapp.meituan.com','evil.test');assert.equal(await entry.load(traffic),null);
});
