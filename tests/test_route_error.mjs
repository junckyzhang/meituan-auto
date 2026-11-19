import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {pageRouteError} from '../chrome-extension/route-error.mjs';
import {HOME} from '../chrome-extension/policy.mjs';
const failure=JSON.stringify({status:602,message:'路由信息未找到; URI：{domain=s3plus.vip.sankuai.com, path=/seller/home, body=private}',data:null});
const evaluate=(body,pres=[])=>vm.runInNewContext(`(${pageRouteError.toString()})()`,{document:{body:{innerText:body},querySelectorAll:()=>pres.map(innerText=>({innerText}))}});
test('plain JSON and Chrome JSON viewer return only a fixed route error code',()=>{
  assert.equal(evaluate(failure),'MERCHANT_ROUTE_NOT_FOUND');
  assert.equal(evaluate('Pretty-print\n'+failure,[failure]),'MERCHANT_ROUTE_NOT_FOUND');
});
test('normal merchant pages and unrelated errors are not misclassified',()=>{
  for(const text of ['', '门店 ID 602', '{loading', JSON.stringify({status:602,message:'其他错误'}),JSON.stringify({status:401,message:'路由信息未找到'}),failure+'x'.repeat(32768)])assert.equal(evaluate(text),null);
});
test('portal leaves the landing route to the platform',()=>assert.equal(HOME,'https://shangoue.meituan.com/'));
