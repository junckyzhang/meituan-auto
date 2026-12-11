// Product collection reuses the selected merchant tab and its observed list request.
export const PRODUCT_PAGE='https://shangoue.meituan.com/#/reuse/sc/product/page/list/product/list';
export const PRODUCT_PATH='/reuse/sc/product/retail/r/searchListPageNew';
export function productURL(value){try{const u=new URL(value);return u.protocol==='https:'&&u.hostname==='shangoue.meituan.com'&&!u.port&&!u.username&&!u.password&&u.pathname===PRODUCT_PATH;}catch{return false;}}
export function productPage(body){
  if(!body||![undefined,0,'0',200,'200'].includes(body.code))throw Error('MERCHANT_RESPONSE_INVALID');
  const d=body.data;
  if(!d||!Array.isArray(d.productList)||!Number.isInteger(d.totalCount)||d.totalCount<0||d.totalCount>10000||!Number.isInteger(d.pageSize)||d.pageSize<=0)throw Error('MERCHANT_RESPONSE_INVALID');
  const products=d.productList.map(item=>{
    if(item.id==null||typeof item.name!=='string'||!item.name||item.name.length>500)throw Error('MERCHANT_RESPONSE_INVALID');
    const number=v=>typeof v==='number'&&Number.isFinite(v)&&v>=0;
    const stocks=(item.wmProductSkus||[]).map(s=>s.stock).filter(number);
    return {sku_id:String(item.id),name:item.name,month_sale:number(item.sellCount)?item.sellCount:null,stock:stocks.length?stocks.reduce((a,b)=>a+b,0):null};
  });
  return {products,total:d.totalCount,pageSize:d.pageSize,pageNum:d.pageNum};
}
export function pageBody(original,page){
  if(typeof original!=='string'||original.length>100000||!Number.isInteger(page)||page<1)throw Error('MERCHANT_RESPONSE_INVALID');
  const params=new URLSearchParams(original);params.set('pageNum',String(page));return params.toString();
}
async function fetchPage({url,body}){
  const u=new URL(url);
  if(u.origin!==location.origin||u.pathname!=='/reuse/sc/product/retail/r/searchListPageNew')throw Error('PRODUCT_SOURCE_INVALID');
  const response=await fetch(u.href,{method:'POST',credentials:'include',headers:{'Content-Type':'application/x-www-form-urlencoded'},body,signal:AbortSignal.timeout(15000)});
  if(!response.ok)throw Error('MERCHANT_HTTP_ERROR');return response.json();
}
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
export async function collectProducts(session){
  const observed=await session.headerIdentity();
  const requests=new Map(),reads=new Set();let first=null,error=null;
  const onNetwork=(source,method,p)=>{
    const key=(source.sessionId||'main')+':'+p.requestId;
    if(method==='Network.requestWillBeSent'&&productURL(p.request.url)&&p.request.method==='POST'){
      if(requests.size>100){error=Error('MERCHANT_RESPONSE_INVALID');return;}
      requests.set(key,{url:p.request.url,body:p.request.postData,frameId:p.frameId});
    }
    const record=requests.get(key);if(!record)return;
    if(method==='Network.responseReceived'){
      record.status=p.response.status;
      if(!productURL(p.response.url)||p.response.fromDiskCache||p.response.fromServiceWorker)error=Error('RESPONSE_IDENTITY_STALE');
    }
    if(method==='Network.loadingFinished'){
      requests.delete(key);
      const promise=(async()=>{
        if(first)return;
        if(record.status!==200)throw Error('MERCHANT_HTTP_ERROR');
        const body=await session.send('Network.getResponseBody',{requestId:p.requestId},source.sessionId);
        if(body.body.length>3000000)throw Error('MERCHANT_RESPONSE_INVALID');
        const parsed=JSON.parse(body.base64Encoded?new TextDecoder().decode(Uint8Array.from(atob(body.body),c=>c.charCodeAt(0))):body.body);
        await session.headerIdentity();
        const page=productPage(parsed);
        const requested=new URLSearchParams(record.body||'').get('pageNum');
        if(requested&&requested!=='1'||page.pageNum!=null&&Number(page.pageNum)!==1)throw Error('PRODUCT_FIRST_PAGE_REQUIRED');
        first={...record,...page};
      })().catch(e=>{error=e;});reads.add(promise);promise.finally(()=>reads.delete(promise));
    }
  };
  try{
    if((await chrome.tabs.get(session.tabId)).url!==PRODUCT_PAGE)await session.navigate(PRODUCT_PAGE);
    await session.headerIdentity();
    session.network=onNetwork;
    await session.reload();
    const until=Math.min(session.deadline-30000,Date.now()+60000);
    while(!first&&!error&&Date.now()<until){await session.headerIdentity();await sleep(250);}
  }finally{session.network=null;await Promise.all([...reads]);}
  if(error)throw error;if(!first)throw Error('COLLECTION_TIMEOUT');
  const expected=Math.max(1,Math.ceil(first.total/first.pageSize));
  if(expected>200)throw Error('PRODUCT_PAGE_LIMIT');
  const map=new Map(first.products.map(p=>[p.sku_id,p]));let pages=1;
  for(let page=2;page<=expected;page++){
    await session.active();await session.headerIdentity();
    const frame=(await session.frames()).find(f=>f.id===first.frameId);
    if(!frame)throw Error('PRODUCT_SOURCE_INVALID');
    const data=productPage(await session.evaluate(frame,fetchPage,{url:first.url,body:pageBody(first.body,page)}));
    await session.headerIdentity();
    if(data.total!==first.total||data.pageSize!==first.pageSize||data.pageNum!=null&&Number(data.pageNum)!==page)throw Error('PRODUCT_PAGINATION_CHANGED');
    if(!data.products.length)throw Error('PRODUCT_PAGINATION_INCOMPLETE');
    for(const product of data.products){if(map.has(product.sku_id))throw Error('PRODUCT_PAGINATION_CHANGED');map.set(product.sku_id,product);}
    pages++;
  }
  await session.headerIdentity();
  if(map.size!==first.total)throw Error('PRODUCT_PAGINATION_INCOMPLETE');
  const at=new Date().toISOString().replace(/Z$/,'+00:00');
  return {collection:{dataset:'products',observed_store_id:observed,collected_at:at,parts:['products'],
    metrics:{products:[...map.values()],total:first.total,pages,expected_pages:expected}},
    identity_evidence:{method:'profile_binding',observed_store_id:observed,observed_at:at,parts:['products']}};
}
