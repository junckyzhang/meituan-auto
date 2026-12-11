import {parseTraffic} from './traffic.mjs';
export const BASE='http://127.0.0.1:18765';
export const HOME='https://shangoue.meituan.com/';
export const STORE_DETAILS='https://shangoue.meituan.com/#/page/sellercenter/commonWrapper?tabId=20&menuId=800005';
export const TRAFFIC='https://shangoue.meituan.com/#/seller/business-traffic-analysis/BusinessTrafficAnalysisPC';
export const HOSTS=['shangoue.meituan.com','waimaie.meituan.com','e.meituan.com'];
export function merchant(url){try{const u=new URL(url);return u.protocol==='https:'&&HOSTS.includes(u.hostname)&&!/(login|passport)/i.test(u.href);}catch{return false;}}
export function loginPage(url){try{const u=new URL(url);return u.protocol==='https:'&&(HOSTS.includes(u.hostname)||u.hostname==='passport.meituan.com')&&/login|passport/i.test(u.href);}catch{return false;}}
export function promoPage(url){
  try{
    let u=new URL(url);
    const trusted=value=>value.protocol==='https:'&&!value.username&&!value.password&&!value.port;
    if(!trusted(u))return false;
    if(HOSTS.includes(u.hostname)){
      if(u.pathname!=='/')return false;
      let nested=u.hash.slice(1);
      if(/^https%3a%2f%2f/i.test(nested))nested=decodeURIComponent(nested);
      u=new URL(nested);
    }
    if(!trusted(u)||u.hostname!=='waimaieapp.meituan.com'||u.pathname!=='/ad/v1/rpc')return false;
    const route=new URL(u.hash.slice(1),'https://route.invalid');
    return route.origin==='https://route.invalid'&&route.pathname.replace(/\/$/,'')==='/subapp/isomor_sg_onestop/pages/onestop/index';
  }catch{return false;}
}
export function promoShellUrl(url,current){
  if(!promoPage(url)||!merchant(current))return null;
  const target=new URL(url);
  // Keep the merchant shell and its displayed store ID around a live inner URL.
  return HOSTS.includes(target.hostname)?target.href:new URL(current).origin+'/#'+target.href;
}
// The embedded document can lose the shell's hash during redirect/loading.
// This only admits documents for DOM inspection; a matching visible settings
// card is still required before any promotion action.
export function promoDocument(url){
  if(promoPage(url))return true;
  try{
    const u=new URL(url);
    return u.protocol==='https:'&&u.hostname==='waimaieapp.meituan.com'&&!u.username&&!u.password&&!u.port&&
      /^\/(ad|subapp)\//.test(u.pathname)&&!/login|passport/i.test(u.pathname);
  }catch{return false;}
}
export function pairingNonce(url){try{const u=new URL(url);return u.origin===BASE&&u.pathname==='/connect'&&/^[\w-]{40,64}$/.test(u.hash.slice(1))?u.hash.slice(1):null;}catch{return null;}}
export const PATHS={funnel:'/bizdataAnalysis/flowAnalysisV2/funnelChart',today:'/ad/v3/statistics/shangou_onestop/today/info',plans:'/ad/v4/plan/shangou_onestop/r/list',orient:'/bff/ad/poi/v2/shangou_onestop/orient/query'};
export function responsePart(url){try{const u=new URL(url);if(u.protocol!=='https:'||!['shangoue.meituan.com','waimaie.meituan.com','waimaieapp.meituan.com'].includes(u.hostname))return null;return Object.keys(PATHS).find(k=>u.pathname.replace(/\/$/,'').endsWith(PATHS[k]))||null;}catch{return null;}}
export const number=v=>typeof v==='number'&&Number.isFinite(v)&&v>=0&&v<=1e15;
const round=v=>Math.round((v+Number.EPSILON)*100)/100;
export function parsePart(part,body){
  if(part==='funnel')return parseTraffic(body);
  if(!body||![undefined,0,'0',200,'200'].includes(body.code))throw Error('MERCHANT_RESPONSE_INVALID');
  const d=body.data,r={};
  if(!d||typeof d!=='object'||Array.isArray(d))throw Error('MERCHANT_RESPONSE_INVALID');
  if(part==='today')return {ad_cost:d.cost,ad_show:d.showCount,ad_click:d.clickCount,ad_click_rate:d.clickRate??null};
  if(part==='plans'){
    if(!Array.isArray(d.planAndUnitList)||!d.commonInfo)throw Error('MERCHANT_RESPONSE_INVALID');
    const bid=d.planAndUnitList[0]?.bidInfos?.[0]?.bid;
    if(number(bid))r.ad_bid=round(bid/100);
    const {minBid:low,maxBid:high,productOrientMaxBid:extra}=d.commonInfo;
    if([low,high,extra].every(number))r.ad_final_bid_range=`${round(low/100)}-${round((high+extra)/100)}`;
  }
  if(part==='orient'){
    if(!Array.isArray(d.orient))throw Error('MERCHANT_RESPONSE_INVALID');
    let product=0,other=0;
    for(const e of d.orient){const prices=(e.data||[]).map(x=>x.price??0);if(!prices.every(number))throw Error('MERCHANT_RESPONSE_INVALID');const max=Math.max(0,...prices);
      if(['customProducts','seasonalGoods'].includes(e.orientName))product=Math.max(product,max);
      if(['highConsumeLevel','orderBusyTime','keyword','category','consumeLevel','search'].includes(e.orientName))other+=max;
    }r.ad_orient_product=round(product/100);r.ad_orient_other=round(other/100);
  }return r;
}
export function snapshot(dataset,expected,metrics,parts){
  const required=dataset==='traffic'?['poi_view_uv','poi_enter_uv','poi_ord_uv']:['ad_cost','ad_show','ad_click'];
  if(!required.every(k=>number(metrics[k])))throw Error('MERCHANT_RESPONSE_INVALID');
  if(dataset==='promo'&&metrics.ad_click>0)metrics.ad_cost_per_click=round(metrics.ad_cost/metrics.ad_click);
  // Host connector still supports Python 3.9, whose fromisoformat rejects Z.
  return {dataset,observed_store_id:expected,collected_at:new Date().toISOString().replace(/Z$/,'+00:00'),metrics,parts:[...parts].sort()};
}
