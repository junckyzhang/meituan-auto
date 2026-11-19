import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {promoPage,promoShellUrl,HOME} from '../chrome-extension/policy.mjs';
import {promoLinks} from '../chrome-extension/dom.mjs';
const route='/subapp/isomor_sg_onestop/pages/onestop/index';
const inner='https://waimaieapp.meituan.com/ad/v1/rpc?&device_uuid=test&region_id=1&bsid=dynamic&appType=3&acctType=200&poiCount=1&brandId=2#'+route;
const outer='https://shangoue.meituan.com/#'+inner;
test('matches the new nested promotion route independently of current device or account parameters',()=>{
  for(const url of [inner,outer,outer.replace('dynamic','fresh'),outer+'?tab=overview','https://shangoue.meituan.com/#'+encodeURIComponent(inner)])assert.equal(promoPage(url),true,url);
  assert.equal(promoShellUrl(inner,HOME),outer);
  assert.equal(promoShellUrl(outer,HOME),outer);
});
test('rejects lookalike hosts, unrelated ad routes, redirects and credentials',()=>{
  for(const url of [HOME,outer.replace('shangoue.meituan.com','shangoue.meituan.com.evil.test'),inner.replace('waimaieapp.meituan.com','waimaieapp.meituan.com.evil.test'),inner.replace('/ad/v1/rpc','/other'),inner.replace(route,'/subapp/other'),inner.replace(route,'//evil.test'+route),inner.replace('https:','http:'),inner.replace('https://','https://user:password@'),outer.replace('/#','/unrelated#'),inner.replace('waimaieapp.meituan.com','waimaieapp.meituan.com:444'),inner.replace(route,route+'/write')]){
    assert.equal(promoPage(url),false,url);assert.equal(promoShellUrl(url,HOME),null);
  }
});
test('DOM link discovery reads current visible anchors and frames without clicking or persisting them',()=>{
  const nodes=[{localName:'a',href:outer},{localName:'iframe',src:inner},{localName:'a',href:outer},{localName:'a',href:outer+'hidden',hidden:true},{localName:'a',href:HOME}].map(node=>({...node,getClientRects:()=>node.hidden?[]:[{}]}));
  const context=vm.createContext({document:{querySelectorAll:()=>nodes},getComputedStyle:()=>({visibility:'visible'})});
  assert.deepEqual(JSON.parse(JSON.stringify(vm.runInContext(`(${promoLinks.toString()})()`,context))),[outer,inner]);
});
