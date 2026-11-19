import test from 'node:test';
import assert from 'node:assert/strict';
import {productPage,productURL,pageBody} from '../chrome-extension/products.mjs';
test('product parser preserves legacy SPU aggregation, zero and missing stock',()=>{
  const data=productPage({data:{totalCount:2,pageSize:50,pageNum:1,productList:[{id:1,name:'商品',sellCount:30,wmProductSkus:[{stock:3},{stock:2}]},{id:2,name:'无库存数据',sellCount:0,wmProductSkus:[]}]}});
  assert.deepEqual(data.products,[{sku_id:'1',name:'商品',month_sale:30,stock:5},{sku_id:'2',name:'无库存数据',month_sale:0,stock:null}]);
});
test('product pagination accepts only the known same-origin read endpoint and keeps observed request fields',()=>{
  const url='https://shangoue.meituan.com/reuse/sc/product/retail/r/searchListPageNew';
  assert.equal(productURL(url),true);assert.equal(productURL(url.replace('shangoue.meituan.com','evil.test')),false);
  assert.equal(productURL(url+'/other'),false);
  const body=new URLSearchParams(pageBody('pageNum=1&pageSize=50&filter=abc',2));
  assert.equal(body.get('pageNum'),'2');assert.equal(body.get('filter'),'abc');assert.equal(body.get('pageSize'),'50');
});
test('invalid count and malformed list fail instead of becoming a complete empty inventory',()=>{
  for(const data of [{productList:[],totalCount:null,pageSize:50},{productList:null,totalCount:0,pageSize:50},{productList:[{name:'missing-id'}],totalCount:1,pageSize:50}])assert.throws(()=>productPage({data}),/INVALID/);
});

import {collectProducts,PRODUCT_PAGE} from '../chrome-extension/products.mjs';
function productSession({duplicate=false,mismatch=false}={}){
  let checks=0;const calls=[];
  globalThis.chrome={tabs:{get:async()=>({url:PRODUCT_PAGE})}};
  const response=page=>({data:{pageNum:page,pageSize:1,totalCount:2,productList:[{id:page===2&&duplicate?1:page,name:'商品'+page,sellCount:30,wmProductSkus:[{stock:5}]}]}});
  const session={tabId:7,deadline:Date.now()+100000,active:async()=>{},
    headerIdentity:async()=>{checks++;if(mismatch&&checks>=4)throw Error('STORE_MISMATCH');return 'test';},
    frames:async()=>[{id:'products',url:'https://shangoue.meituan.com/reuse/sc/product/page/list/product/list'}],
    send:async()=>({body:JSON.stringify(response(1))}),
    evaluate:async(frame,fn,arg)=>{calls.push(arg);assert.equal(frame.id,'products');assert.equal(new URLSearchParams(arg.body).get('pageNum'),'2');return response(2);},
    reload:async()=>{const source={tabId:7};session.network(source,'Network.requestWillBeSent',{requestId:'p',frameId:'products',request:{url:'https://shangoue.meituan.com'+PRODUCT_PATH,method:'POST',postData:'pageNum=1&pageSize=1'}});session.network(source,'Network.responseReceived',{requestId:'p',response:{status:200,url:'https://shangoue.meituan.com'+PRODUCT_PATH}});session.network(source,'Network.loadingFinished',{requestId:'p'});}
  };
  return {session,calls};
}
import {PRODUCT_PATH} from '../chrome-extension/products.mjs';
test('full product collection pages through the bound frame and reports matching identity evidence',async()=>{
  const {session,calls}=productSession();const result=await collectProducts(session);
  assert.equal(result.collection.metrics.pages,2);assert.equal(result.collection.metrics.products.length,2);
  assert.deepEqual(result.identity_evidence.parts,['products']);assert.equal(result.identity_evidence.observed_store_id,'test');assert.equal(calls.length,1);
});
test('duplicate page products and identity changes cannot become successful inventory snapshots',async()=>{
  await assert.rejects(collectProducts(productSession({duplicate:true}).session),/PAGINATION_CHANGED/);
  await assert.rejects(collectProducts(productSession({mismatch:true}).session),/STORE_MISMATCH/);
});
