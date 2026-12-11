import {HOME,TRAFFIC,STORE_DETAILS,merchant,loginPage,promoPage,promoShellUrl} from './policy.mjs';
import {ORDER_PAGE} from './orders.mjs';
import {PRODUCT_PAGE} from './products.mjs';
import {promotionEntryStore} from './promotion-entry.mjs';
const pageError=code=>Object.assign(Error(code),{stage:'page'});

// A session-scoped task tab belongs to one bound store. It is independent of the
// foreground tab and is recreated automatically when closed or Chrome restarts.
export const automationTabKey=job=>'automation-tab:'+encodeURIComponent(job.source_directory)+':'+encodeURIComponent(job.expected_store_id);
export const DEFAULT_PROMO=HOME+'#https://waimaieapp.meituan.com/ad/v1/rpc?appType=3&acctType=200#/subapp/isomor_sg_onestop/pages/onestop/index';
export function taskPage(job){
  if(['agent.collect_promo','agent.promotion_read','agent.promotion_write'].includes(job.kind)){
    const url=job.promotion_url||DEFAULT_PROMO;
    if(!promoPage(url))throw pageError('PROMO_ROUTE_INVALID');
    return promoShellUrl(url,HOME);
  }
  if(job.kind==='agent.collect_orders')return ORDER_PAGE;
  if(job.kind==='agent.collect_products')return PRODUCT_PAGE;
  return ['login','verify'].includes(job.kind)?STORE_DETAILS:TRAFFIC;
}
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
export async function prepareAutomationTab(api,job,active=async()=>{}){
  const storage=api.storage.session,key=automationTabKey(job);
  const saved=(await storage.get(key))[key];let tab;
  if(Number.isInteger(saved))try{tab=await api.tabs.get(saved);}catch{/* closed: create below */}
  let target=taskPage(job);
  if(tab?.incognito)tab=null;
  if(tab&&promoPage(target)){
    // Reuse a fresh automatically captured route in preference to bootstrap
    // session parameters. This route is never included in receipts or logs.
    target=await promotionEntryStore(api,job.expected_store_id,tab.id).load(TRAFFIC)||target;
  }
  await active();
  if(!tab)tab=await api.tabs.create({url:target,active:true});
  else if(tab.url!==target)tab=await api.tabs.update(tab.id,{url:target,active:true});
  await storage.set({[key]:tab.id});
  const until=Date.now()+30000;
  do{
    await active();tab=await api.tabs.get(tab.id);
    if(tab.incognito)throw pageError('DESKTOP_PAGE_CHANGED');
    if(loginPage(tab.url))throw pageError('LOGIN_REQUIRED');
    if(tab.url===target&&merchant(tab.url))return tab;
    await sleep(100);
  }while(Date.now()<until);
  throw pageError('DESKTOP_PAGE_LOAD_TIMEOUT');
}
