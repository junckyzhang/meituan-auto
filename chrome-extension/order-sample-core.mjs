import {mergeOrderSamples,ORDER_HEADERS,ITEM_HEADERS} from './orders.mjs';

// Samples stay in the recorder page's memory. Export is explicit and never
// posts a single-order sample as a replacement for the store's entire day.
export class OrderSample{
  constructor({day,sequence,storeId,profile}){
    if(!/^\d{4}-\d{2}-\d{2}$/.test(day)||!/^\d{1,10}$/.test(sequence)||!storeId)throw Error('ORDER_SAMPLE_INPUT_REQUIRED');
    this.context={day,sequence,storeId,profile};this.samples=[];this.result=null;this.events=[];
  }
  add(sample,at=new Date().toISOString()){
    if(sample.error)throw Error(sample.error);
    if(!sample.found||sample.loading)return false;
    if(String(sample.sequence)!==this.context.sequence)throw Error('ORDER_DETAIL_UNAVAILABLE');
    const last=this.samples.at(-1);
    if(last&&JSON.stringify(last.data)===JSON.stringify(sample))return false;
    const next=[...this.samples,{at,data:sample}];
    if(next.length>120||JSON.stringify(next).length>4000000)throw Error('ORDER_SAMPLE_LIMIT');
    const result=mergeOrderSamples(next.map(s=>s.data),this.context.day,this.context.sequence);
    this.samples=next;this.result=result;return true;
  }
  export(){return {format:'meituan-order-sample-v1',...this.context,samples:this.samples,result:this.result,events:this.events,validity:'有效'};}
}
export const SAMPLE_HEADERS=[...ORDER_HEADERS,...ITEM_HEADERS,'订单有效性'];
export function sampleRows(order){
  if(!order)return [];
  return (order.items.length?order.items:[{}]).map(item=>SAMPLE_HEADERS.map(key=>key==='订单有效性'?'有效':({...order.fields,...item})[key]??null));
}
export class SampleLease{
  constructor(storage,now=Date.now){this.storage=storage;this.now=now;this.queue=Promise.resolve();}
  run(fn){const result=this.queue.then(fn);this.queue=result.catch(()=>{});return result;}
  current(){return this.run(async()=>{const {orderSampleLease}=await this.storage.get('orderSampleLease');return orderSampleLease?.until>this.now()?orderSampleLease:null;});}
  change(action,owner,id){return this.run(async()=>{
    const {orderSampleLease:stored}=await this.storage.get('orderSampleLease');
    const current=stored?.until>this.now()?stored:null;
    if(action==='acquire'){
      if(current)throw Error('ORDER_SAMPLE_BUSY');
      const lease={owner,id:crypto.randomUUID(),until:this.now()+30000};await this.storage.set({orderSampleLease:lease});return lease;
    }
    if(!current||current.owner!==owner||current.id!==id)throw Error('ORDER_SAMPLE_EXPIRED');
    if(action==='release'){await this.storage.remove('orderSampleLease');return {released:true};}
    if(action!=='renew')throw Error('ORDER_SAMPLE_EXPIRED');
    const renewed={...current,until:this.now()+30000};await this.storage.set({orderSampleLease:renewed});return renewed;
  });}
}
