import {dismissOverlayDOM} from './dismiss-overlays.mjs';
import {orderDOM} from './order-dom.mjs';

export const ORDER_PAGE='https://shangoue.meituan.com/#/page/orderbusiness#/order/history';
// Orders may be hosted in a platform subframe, not on the shell's hostname.
// Frames still come exclusively from the selected, identity-checked store tab.
export function orderDocument(url){
  try{const u=new URL(url);return u.protocol==='https:'&&/(?:^|\.)(?:meituan|sankuai)\.com$/.test(u.hostname);}
  catch{return false;}
}
export const ORDER_HEADERS=['日期','订单序号','下单时间','顾客姓名','顾客标签','订单号','运费实付','配送距离（公里）','送达时间','佣金','商家预计收入','顾客实际支付','商家预计收入（扣除运费）','打包费','门店活动','美团红包','商品券','新客活动'];
export const ITEM_HEADERS=['商品名称','数量','原价','货号','规格','UPC','活动价'];
const moneyKeys=new Set(['运费实付','配送距离（公里）','佣金','商家预计收入','顾客实际支付','打包费','数量','原价','活动价']);
export function amount(value){
  if(value==null||String(value).trim()==='')return null;
  const text=String(value).replace(/[,，￥¥\s]/g,'').replace(/(?:元|公里|km)$/i,'');
  return /^[+-]?\d+(?:\.\d+)?$/.test(text)?Number(text):null;
}
const escape=value=>value.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
export function labeled(text,label,aliases=[]){
  for(const key of [label,...aliases]){
    const pattern=new RegExp('(?:^|\\n)\\s*'+escape(key)+'[：:\\s]*([^\\n]+)','m');
    const found=text.match(pattern);if(found)return found[1].trim();
  }
  return null;
}
const cleanLines=text=>String(text||'').replace(/\r/g,'').split('\n').map(s=>s.trim()).filter(Boolean);
const normalizeDelivery=value=>String(value??'').normalize('NFKC').replace(/[\u200b-\u200d\ufeff]/g,'');
const deliveredHeading=/订单\s*已\s*(?:经\s*)?送达/;
function receivedCard(text){
  return normalizeDelivery(text).split('\n').some(line=>!line.includes('备注')&&/用户\s*已\s*收货/.test(line));
}
function freightAmount(value){
  // A displayed tip is already included in 运费实付.
  const main=normalizeDelivery(value).trim().replace(/^运\s*费\s*实\s*付\s*:?\s*/,'')
    .replace(/\s*\(\s*含小费\s*[:¥]?\s*\d+(?:\.\d+)?\s*元?\s*\)\s*$/,'');
  return amount(main);
}
function deliveryFreight({text='',deliveryFeeText=''}){
  const card=normalizeDelivery(text);
  const fee=/运\s*费\s*实\s*付\s*:?\s*/;
  const matchingAmount=section=>{
    const amounts=new Set();
    for(const tail of section.split(fee).slice(1)){
      const match=tail.match(/^\s*¥?\s*(\d+(?:\s*\.\s*\d{1,2})?)(?!\d|\s*\.\s*\d|,\d)/);
      if(match)amounts.add(Number(match[1].replace(/\s/g,'')));
    }
    return amounts.size===1?[...amounts][0]:null;
  };
  const row=matchingAmount(normalizeDelivery(deliveryFeeText));
  if(row!==null)return row;
  const timeline=card.split(deliveredHeading)[1];
  if(timeline){
    const area=timeline.split(/(?:顾客|用户|订单|商家)备注|点这看明细|商家预计收入|商品名称|\d+件商品/)[0];
    const feeInTimeline=matchingAmount(area);
    if(feeInTimeline!==null)return feeInTimeline;
  }
  // In some cards the fee has its own row, separate from the status heading.
  const rows=cleanLines(card).filter(line=>/^运\s*费\s*实\s*付/.test(line));
  return matchingAmount(rows.join('\n'));
}
function pageFields(text,detail,day){
  const lines=cleanLines(text),popup=cleanLines(detail),all=lines.join('\n'),values={};
  const stamp=all.match(/(?:^|\n)(\d{1,2})[-/](\d{1,2})\s+(\d{1,2}:\d{2})(?::\d{2})?\s*下单/);
  if(stamp)values['下单时间']=`${day.slice(0,4)}-${stamp[1].padStart(2,'0')}-${stamp[2].padStart(2,'0')} ${stamp[3]}`;
  const marker=lines.findIndex(s=>/^#\s*\d+/.test(s));
  const customerArea=lines.slice(marker<0?0:marker+1,marker<0?18:marker+22);
  const nameIndex=customerArea.findIndex(s=>/^.{1,8}(?:女士|先生|小姐)$/.test(s));
  if(nameIndex>=0){values['顾客姓名']=customerArea[nameIndex];const tag=customerArea.slice(nameIndex+1).find(s=>/^(?:门店新客|新客|老客|回头客|会员|普通顾客)$/.test(s));if(tag)values['顾客标签']=tag;}
  const addressIndex=lines.findIndex(s=>/^顾客地址/.test(s));
  if(addressIndex>=0){for(const s of lines.slice(addressIndex,addressIndex+4)){const m=s.match(/(\d+(?:\.\d+)?)\s*km\b/i);if(m){values['配送距离（公里）']=m[1];break;}}}
  const timeline=normalizeDelivery(all).split(deliveredHeading)[1];
  if(timeline!==undefined){
    const section=timeline.split(/(?:顾客|用户|订单|商家)备注|顾客地址|点这看明细|商家预计收入|\d+件商品/)[0];
    const delivered=section.match(/\b((?:[01]?\d|2[0-3]):[0-5]\d)\s*已送达/);
    if(delivered)values['送达时间']=delivered[1];
  }else{
    const rider=lines.findIndex(s=>s.includes('查看骑手详情'));
    if(rider>=0){const m=lines.slice(rider+1,rider+3).join(' ').match(/\b(\d{1,2}:\d{2})\b/);if(m)values['送达时间']=m[1];}
  }
  const feeLabels=[['门店活动',/门店活动/,/店铺满减/],['美团红包',/红包/,/美团红包/],['新客活动',/新客活动/,/新客立减/]];
  for(const [key,category,kind] of feeLabels){
    let i=popup.findIndex((s,index)=>category.test(s)&&kind.test(s));
    if(i<0)i=popup.findIndex((s,index)=>category.test(s)&&kind.test(popup[index+1]||''));
    if(i<0)continue;
    const amountText=/(?:满\s*\d+(?:\.\d+)?\s*元\s*减\s*\d+(?:\.\d+)?\s*元|(?:减|件)\s*\d+(?:\.\d+)?\s*元)/;
    const inline=popup.slice(i,Math.min(i+3,popup.length)).join(' ').match(amountText);
    values[key]=inline?.[0]||popup.slice(i+1).find(s=>amountText.test(s.trim()))||null;
  }
  return values;
}
const itemLabel=/^(商品名称|规格|货号|UPC|数量|原价|活动价|现价)\s*[:：]?\s*(.*)$/i;
const itemQuantity=/^[x×]\s*(\d+(?:\.\d+)?)$/i;
const itemPrice=/^[¥￥]\s*([\d,]+(?:\.\d+)?)/;
// Service badges and category captions are metadata, even inside a name cell.
function isItemBadge(line){
  const caption=String(line??'').normalize('NFKC').replace(/\s+/g,'').replace(/^[【\[]|[】\]]$/g,'');
  return /^(?:(?:支持|不支持|可享)?(?:7|七)天无理由(?:退换货|退货|退换)?(?:\([^)]*\))?|放心购|洗护美容|猫狗日用)$/.test(caption);
}
const orderSection=/^(?:商家预计收入|运费实付|顾客实际支付|顾客地址|订单编号|订单收入明细|费用有疑问|打包费)/;

// Labels and their values can occupy separate nodes (and thus separate lines).
function itemTokens(text){
  const lines=cleanLines(text).filter(line=>!isItemBadge(line)),tokens=[];
  for(let i=0;i<lines.length;i++){
    const line=lines[i],match=line.match(itemLabel);
    if(!match){tokens.push({line});continue;}
    let value=match[2];
    if(!value&&lines[i+1]&&!itemLabel.test(lines[i+1])&&!orderSection.test(lines[i+1]))value=lines[++i];
    const key=/^upc$/i.test(match[1])?'UPC':match[1]==='现价'?'活动价':match[1];
    tokens.push({key,value});
  }
  return tokens;
}
function textGoods(text){
  const tokens=itemTokens(text),rows=[];
  let row=null;
  for(let i=0;i<tokens.length;i++){
    const {line,key,value}=tokens[i];
    if(line&&orderSection.test(line)){row=null;continue;}
    const next=tokens[i+1];
    // Only a name starts a row. Several identifiers and a spec can follow it.
    const nextIsField=next?.value&&next.key!=='商品名称';
    const nextIsUnitPrice=itemPrice.test(next?.line)&&itemQuantity.test(tokens[i+2]?.line);
    let name=null;
    if(key==='商品名称'&&!isItemBadge(value)&&!itemPrice.test(value)&&!itemQuantity.test(value)&&!itemLabel.test(value))name=value;
    else if(line&&(nextIsField||nextIsUnitPrice)&&!/^(?:[#＃]|\d+件商品|\d+$)/.test(line)
      &&!itemPrice.test(line)&&!itemQuantity.test(line))name=line;
    if(name){
      row={'商品名称':name};rows.push(row);
    }else if(row){
      if(key&&key!=='商品名称'&&value)row[key]=key==='数量'?value.replace(/^[x×]\s*/i,''):value;
      else if(line&&itemQuantity.test(line))row['数量']=line.match(itemQuantity)[1];
      else if(line&&itemPrice.test(line))row['原价']??=line.match(itemPrice)[1];
    }
  }
  return rows;
}
function productNameMatch(line,rows){
  const normalize=value=>String(value??'').normalize('NFKC').toLocaleLowerCase().replace(/[\s\p{P}\p{S}]/gu,'');
  const caption=normalize(line);
  if(!caption)return null;
  const matches=rows.map(row=>{
    const name=normalize(row['商品名称']);
    if(!name)return {row,score:0};
    if(caption.includes(name)||name.includes(caption))return {row,score:Math.min(caption.length,name.length)};
    let common=0;
    while(common<caption.length&&common<name.length&&caption[common]===name[common])common++;
    return {row,score:common>=4?common:0};
  }).filter(item=>item.score).sort((a,b)=>b.score-a.score);
  return matches.length&&(!matches[1]||matches[0].score>matches[1].score)?matches[0].row:null;
}
function applyActivityPrices(rows,detail,calculating,confirmed){
  if(!detail)return;
  const lines=cleanLines(detail).map(line=>line.normalize('NFKC'));
  const pricePattern=/(?:现价|活动价)\s*[:：]?\s*[¥￥]?\s*([\d,]+(?:\.\d+)?)/;
  let candidates=[];
  for(let index=0;index<lines.length;index++){
    const line=lines[index];
    const namedLine=line.match(itemLabel);
    const caption=namedLine?.[1]==='商品名称'?namedLine[2]:line;
    const name=productNameMatch(caption,rows);
    if(name)candidates=[name];
    const idMatch=line.match(/^(货号|UPC)\s*[:：]?\s*(\S+)$/i);
    if(idMatch){
      const key=idMatch[1].toUpperCase()==='UPC'?'UPC':'货号';
      const identified=rows.filter(row=>row[key]===idMatch[2]);
      if(identified.length)candidates=identified;
    }
    let price=line.match(pricePattern);
    if(!price&&/^现价\s*[:：]?$/.test(line)){
      const amountLine=lines[index+1]?.match(/^[¥￥]?\s*([\d,]+(?:\.\d+)?)(?:\s*元)?$/);
      if(amountLine)price=amountLine;
    }
    if(price&&candidates.length===1)candidates[0]['活动价']=amount(price[1]);
  }
  const complete=!calculating&&(confirmed||lines.length>1&&/(?:门店活动|美团红包|新客活动|商品名称|货号|UPC|现价|活动价|优惠)/i.test(detail));
  if(complete)for(const row of rows)row['活动价']??=row['原价'];
}
// A name is unique within its order. Repeated reads fill or update fields, including quantity.
function mergeItems(prior,current){
  const byName=new Map();
  for(const row of [...prior,...current]){
    const name=row['商品名称'];
    if(!name)continue;
    const item=byName.get(name)??{...row};
    for(const key of ITEM_HEADERS)if(row[key]!=null)item[key]=row[key];
    byName.set(name,item);
  }
  return [...byName.values()];
}
function normalizeItem(item){
  const row=Object.fromEntries(ITEM_HEADERS.map(key=>[key,moneyKeys.has(key)?amount(item[key]):String(item[key]??'').trim()||null]));
  if(row['数量']!=null&&row['数量']<=0)row['数量']=null;
  // Flattened card columns sometimes contain the next field's label and value.
  const labeledFields={};
  for(const key of ['货号','UPC','规格']){
    const value=row[key];
    if(!value)continue;
    const label=value.match(itemLabel);
    if(isItemBadge(value))row[key]=null;
    else if(label){
      const field=label[1].toUpperCase()==='UPC'?'UPC':label[1];
      row[key]=null;
      if(label[2]&&['货号','UPC','规格'].includes(field)&&!isItemBadge(label[2]))labeledFields[field]=label[2];
    }
  }
  for(const [key,value] of Object.entries(labeledFields))row[key]??=value;
  if(row['商品名称'])row['商品名称']=row['商品名称'].replace(/\s+/g,' ');
  return row;
}
function structuredGoods(items,cardRows){
  const rows=[];
  let owner=null;
  for(const item of items){
    // A DOM name cell can include separate service and specification lines.
    const fields={...item};
    const names=[];
    for(const line of cleanLines(item['商品名称'])){
      if(isItemBadge(line))continue;
      const label=line.match(itemLabel);
      if(label){
        if(label[1]==='商品名称'){if(label[2]&&!isItemBadge(label[2]))names.push(label[2]);}
        else if(label[2])fields[/^upc$/i.test(label[1])?'UPC':label[1]==='现价'?'活动价':label[1]]??=label[2];
      }else if(!itemPrice.test(line)&&!itemQuantity.test(line)&&!orderSection.test(line))names.push(line);
    }
    if(names.length)owner=names.join(' ');
    fields['商品名称']=owner??(cardRows.length===1?cardRows[0]['商品名称']:null);
    if(fields['商品名称'])rows.push(normalizeItem(fields));
  }
  return rows;
}
export function parseOrder(sample,day){
  const {text='',detail='',items=[],values={},sequence,calculating=false,partial=false}=sample;
  const combined=(text+'\n'+detail).replace(/\r/g,'');
  const inferred=pageFields(text,detail,day);
  inferred['运费实付']=deliveryFreight(sample);
  const fields=Object.fromEntries(ORDER_HEADERS.map(k=>[k,null]));
  for(const key of ORDER_HEADERS){
    // Explicit card layouts take precedence over generic label/value matches.
    const v=inferred[key]??values[key]??labeled(detail||'',key)??labeled(text||'',key);
    fields[key]=key==='运费实付'?freightAmount(v):moneyKeys.has(key)?amount(v):v;
  }
  fields['日期']=day;
  fields['订单序号']=String(sequence||combined.match(/(?:^|\s)[#＃]\s*(\d{1,10})(?!\d)/)?.[1]||'');
  const orderId=String(values['订单号']||combined.match(/订单(?:编号|号码|号)\s*[：:]?\s*(\d{8,40})(?!\d)/)?.[1]||'');
  fields['订单号']=/^\d{8,40}$/.test(orderId)?orderId:null;
  const time=inferred['下单时间']||values['下单时间']||labeled(combined,'下单时间');
  const stamp=String(time||'').match(/(?:(\d{4}[-/]\d{1,2}[-/]\d{1,2})\s*)?(\d{1,2}:\d{2}(?::\d{2})?)/);
  fields['下单时间']=null;
  if(stamp){
    const date=stamp[1]?stamp[1].replace(/\//g,'-').split('-').map((v,i)=>i? v.padStart(2,'0'):v).join('-'):day;
    fields['下单时间']=date+' '+stamp[2];
    if(date!==day)throw Error('ORDER_DATE_CHANGED');
  }
  if(!/^\d{1,10}$/.test(fields['订单序号']))throw Error('ORDER_FIELDS_MISSING');
  fields['商家预计收入（扣除运费）']=fields['商家预计收入']==null||fields['运费实付']==null?null:Math.round((fields['商家预计收入']-fields['运费实付'])*100)/100;
  if(!Array.isArray(items))throw Error('ORDER_FIELDS_MISSING');
  const cardRows=mergeItems([],textGoods(text).map(normalizeItem));
  const goods=mergeItems(cardRows,structuredGoods(items,cardRows));
  applyActivityPrices(goods,detail,calculating||partial,sample.phase==='income_detail');
  return {fields,items:goods};
}
export function mergeOrderSamples(samples,day,sequence){
  let merged=parseOrder({sequence},day),cardFreight=null;
  for(const sample of samples){
    if(String(sample.sequence)!==String(sequence))throw Error('ORDER_DETAIL_UNAVAILABLE');
    const next=parseOrder(sample,day);
    cardFreight=deliveryFreight(sample)??cardFreight;
    if(merged.fields['订单号']&&next.fields['订单号']&&merged.fields['订单号']!==next.fields['订单号'])throw Error('ORDER_DETAIL_UNAVAILABLE');
    for(const [key,value] of Object.entries(next.fields))if(value!=null&&value!=='')merged.fields[key]=value;
    merged.items=mergeItems(merged.items,next.items);
  }
  if(cardFreight!==null)merged.fields['运费实付']=cardFreight;
  const income=merged.fields['商家预计收入'],freight=merged.fields['运费实付'];
  merged.fields['商家预计收入（扣除运费）']=income==null||freight==null?null:Math.round((income-freight)*100)/100;
  if(samples.findLast(sample=>sample.phase==='income_detail')?.calculating){
    for(const key of ['运费实付','佣金','商家预计收入','顾客实际支付','商家预计收入（扣除运费）','打包费','门店活动','美团红包','商品券','新客活动']){
      merged.fields[key]??='计算中';
    }
    for(const item of merged.items)item['活动价']??='计算中';
  }
  return merged;
}
export function relativeDay(target,now=new Date(),zone='Asia/Shanghai'){
  const parts=new Intl.DateTimeFormat('en-CA',{timeZone:zone,year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(now);
  const p=Object.fromEntries(parts.map(p=>[p.type,p.value]));const today=`${p.year}-${p.month}-${p.day}`;
  const yesterday=new Date(Date.parse(today+'T12:00:00Z')-86400000).toISOString().slice(0,10);
  if(target===today)return '今日';if(target===yesterday)return '昨日';throw Error('ORDER_DATE_CHANGED');
}
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const incomplete=code=>Object.assign(Error(code),{stage:'metrics'});
const fatal=new Set(['STORE_MISMATCH','PAGE_STORE_CHANGED','PAGE_STORE_ID_AMBIGUOUS','LOGIN_REQUIRED','DESKTOP_PAGE_CHANGED','DESKTOP_DEBUGGER_UNAVAILABLE','DESKTOP_OPERATION_TIMEOUT']);
// An adapter keeps orchestration testable without a merchant session. Every
// click stays inside the selected bound tab/frame and is followed by readback.
export class OrderPage{
  constructor(session,{now=Date.now,pause=sleep}={}){this.s=session;this.now=now;this.pause=pause;this.frame=null;this.limit=session.deadline-3000;}
  async bounded(work){
    const remaining=this.limit-this.now(),code=this.waitCode||'ORDER_PAGE_NOT_READY';
    if(remaining<=0)throw Error(code);
    let timer;
    try{return await Promise.race([work(),new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error(code)),remaining);})]);}
    finally{clearTimeout(timer);}
  }
  async check(){await this.bounded(()=>this.s.active());await this.bounded(()=>this.s.check());await this.bounded(()=>this.s.headerIdentity(false));this.s.stage='page';}
  async call(action,args={},frame=this.frame){
    if(!frame)throw Error('ORDER_PAGE_NOT_READY');
    const result=await this.bounded(()=>this.s.evaluate(frame,orderDOM,{action,...args}));
    if(result?.error)throw Object.assign(Error(result.error),{stage:'page'});return result;
  }
  async wait(fn,code,ms=10000){
    const end=Math.min(this.s.deadline-3000,this.now()+ms);
    const prior=this.limit,priorCode=this.waitCode;this.limit=Math.min(prior,end);this.waitCode=code;
    try{
      while(this.now()<end){await this.check();const r=await fn();if(r)return r;await this.pause(250);}
      throw Error(code);
    }finally{this.limit=prior;this.waitCode=priorCode;}
  }
  async discoverFrame(){
    await this.bounded(()=>this.s.active());await this.bounded(()=>this.s.check());
    await this.bounded(()=>this.s.headerIdentity(false));this.s.stage='page';
    const frames=await this.bounded(()=>this.s.frames(false,false,true));let cause='ORDER_FRAME_UNAVAILABLE',frameError;
    for(const frame of frames){
      if(!orderDocument(frame.url))continue;
      try{
        if(this.s.frameVisible&&!await this.bounded(()=>this.s.frameVisible(frame)))continue;
        await this.bounded(()=>this.s.evaluate(frame,dismissOverlayDOM,{until:this.now()+1000}));
        const state=await this.bounded(()=>this.s.evaluate(frame,orderDOM,{action:'describe'}));
        // A dynamic loading indicator may remain visible after usable controls
        // and order cards have appeared. The fixed settle time is authoritative.
        if(state?.ready){this.frame=frame;this.limit=this.s.deadline-3000;return state;}
        if(state&&(state.dateFilter||state.statusFilter||state.cards?.length))cause='ORDER_FILTER_UNAVAILABLE';
        else if(cause==='ORDER_FRAME_UNAVAILABLE')cause='ORDER_PAGE_NOT_READY';
      }catch(e){
        if(fatal.has(e.message))throw e;
        frameError=e;
      }
    }
    const error=Error(frameError&&cause!=='ORDER_FILTER_UNAVAILABLE'?frameError.message:cause);
    error.stage=frameError?.stage||'page';
    if(frameError?.identityDiagnostic)error.identityDiagnostic=frameError.identityDiagnostic;
    throw error;
  }
  async ready(){
    // The automation tab has already navigated to the order route. Let the
    // live list settle for 40 seconds before reading it; do not pre-refresh.
    await this.pause(40000);
    try{await this.discoverFrame();}
    catch(e){
      if(!['ORDER_PAGE_NOT_READY','ORDER_FRAME_UNAVAILABLE','ORDER_FILTER_UNAVAILABLE'].includes(e.message))throw e;
      // No readable list after the first fixed wait: retry the page once.
      this.emptyPageRetried=true;
      await this.reloadAndWait();
    }
  }
  async reloadAndWait(){
    await this.bounded(()=>this.s.send('Page.reload',{ignoreCache:true}));
    await this.pause(40000);
    await this.discoverFrame();
  }
  async select(day,status){
    const label=relativeDay(day,new Date(this.now()),this.s.job.orders.timezone);
    if(label!=='今日')throw Error('ORDER_DATE_CHANGED');
    // Each selection resets pagination. Verify the actual filter readback, not
    // merely successful click dispatch or an empty intermediate DOM.
    for(const [filter,value] of [['date',label],['status',status]]){
      await this.check();
      let r=await this.call('filter',{filter,value});
      if(r.opened){
        r=await this.wait(async()=>{
          try{return await this.call('choose',{filter,value});}
          catch(e){if(e.message!=='ORDER_FILTER_UNAVAILABLE')throw e;return null;}
        },'ORDER_FILTER_UNAVAILABLE');
      }
      if(!r.selected)throw Error('ORDER_FILTER_UNAVAILABLE');
      await this.pause(500);
      await this.wait(async()=>{const state=await this.call('describe');return state.ready&&state[filter]===value;},'ORDER_FILTER_UNCONFIRMED',40000);
    }
    await this.call('first');await this.pause(400);
    await this.wait(async()=>{const state=await this.call('describe');return state.ready&&state.date===label&&state.status===status&&state.first;},'ORDER_FILTER_UNCONFIRMED');
    return label;
  }
  async findIncome(sequence,clickedEntry){
    let mismatch=false;
    const inspect=async(frame,fromClick)=>{
      try{
        const state=await this.call('detail',{sequence,clickedEntry:fromClick},frame);
        if(frame===this.frame&&state.probe)this.incomeProbe=state.probe;
        if(state.open){this.incomeFrame=frame;return state;}
      }catch(error){
        if(error.message!=='ORDER_INCOME_DIALOG_MISMATCH')throw error;
        mismatch=true;
      }
    };
    const state=await inspect(this.incomeFrame,clickedEntry&&this.incomeFrame===this.frame);
    if(state)return state;
    if(this.s.frames){
      const frames=await this.bounded(()=>this.s.frames(false,false,true));
      for(const frame of frames){
        if(frame.id===this.incomeFrame.id||!orderDocument(frame.url)||!await this.bounded(()=>this.s.frameVisible(frame)))continue;
        const other=await inspect(frame,false);
        if(other)return other;
      }
    }
    return {open:false,mismatch};
  }
  async readIncome(sequence,{lastOnPage=false,reopening=false,onFees}={}){
    const entryError=reopening?'ORDER_INCOME_REOPEN_FAILED':'ORDER_INCOME_LINK_UNAVAILABLE';
    let trigger,resetNeeded=reopening,opened;
    try{
      trigger=await this.wait(async()=>{
        if(reopening){
          const late=await this.findIncome(sequence,true);
          if(late.open){opened=late;return {open:true};}
          if(late.mismatch)return null;
          if(resetNeeded){
            const reset=await this.call('dismissOutside',{sequence},this.incomeFrame);
            if(!reset?.clicked)throw Error('ORDER_INCOME_DIALOG_NOT_OPEN');
            resetNeeded=false;
          }
          if(!(await this.call('incomeEntryReady',{sequence})).ready)return null;
        }
        const entry=await this.call('openDetail',{sequence,lastOnPage});
        return entry.open||entry.clicked?entry:null;
      },entryError,5000);
    }catch(error){
      if(reopening&&error.message==='ORDER_INCOME_LINK_UNAVAILABLE')throw Error(entryError);
      if(error.message!=='ORDER_INCOME_LINK_UNAVAILABLE'||!lastOnPage)throw error;
      await this.check();
      const boundary=await this.call('pageBoundary',{sequence});
      if(boundary.confirmed)return {calculating:true};
      throw error;
    }
    let arrowTried=false;
    const fallbackAt=this.now()+2000;
    let mismatch=false;
    try{
      opened??=await this.wait(async()=>{
        const state=await this.findIncome(sequence,!!trigger.clicked);
        if(state.open)return state;
        mismatch=state.mismatch;
        if(mismatch)return null;
        if(!arrowTried&&this.now()>=fallbackAt){
          arrowTried=true;
          try{await this.call('openDetail',{sequence,value:'arrow'});}
          catch(error){if(error.message!=='ORDER_INCOME_LINK_UNAVAILABLE')throw error;}
        }
        return null;
      },'ORDER_INCOME_DIALOG_NOT_OPEN');
    }catch(error){
      if(mismatch&&error.message==='ORDER_INCOME_DIALOG_NOT_OPEN')throw Error('ORDER_INCOME_DIALOG_MISMATCH');
      throw error;
    }
    this.unnumberedIncome=!!opened.unnumbered;
    if(opened.calculating)return {calculating:true};
    if(onFees)await onFees(opened.ready?opened:{});
    return this.readIncomeBody(sequence,onFees,opened);
  }
  async readIncomeBody(sequence,onFees,opened){
    const chunks=opened.ready&&opened.text?[opened.text]:[],values={...opened.values};
    const loadWindow=5000;
    let deadline=this.now()+loadWindow, furthestOffset=0;
    let start=true,hasFees=false,lastState='',settledSince=null;
    while(true){
      await this.check();
      const part=await this.call('detail',{sequence,clickedEntry:this.unnumberedIncome,value:start?'start':'next'},this.incomeFrame);
      if(!part.open)throw Error('ORDER_INCOME_DIALOG_LOST');
      if(part.calculating)return {text:chunks.join('\n'),values,calculating:true};
      start=false;
      if(!part.busy&&!part.repositioned&&(part.ready||hasFees)){
        // Only actual fee content or forward reading progress earns more time.
        // A spinner changing its text or height must not restart the wait.
        const offset=(part.positions||[]).reduce((sum,[top])=>sum+top,0);
        if(!hasFees||offset>furthestOffset)deadline=this.now()+loadWindow;
        furthestOffset=Math.max(furthestOffset,offset);
        hasFees=true;
        const changed=part.text&&part.text!==chunks.at(-1)||
          Object.entries(part.values||{}).some(([key,value])=>values[key]!==value);
        if(part.text&&part.text!==chunks.at(-1)){
          if(chunks.length&&part.text.startsWith(chunks.at(-1)))chunks.pop();
          chunks.push(part.text);
        }
        Object.assign(values,part.values);
        if(changed&&onFees){
          const beforeSave=this.now();
          await onFees({text:chunks.join('\n'),values});
          deadline+=this.now()-beforeSave;
        }
      }
      const signature=JSON.stringify([part.positions,part.text,part.busy]);
      if(signature!==lastState){lastState=signature;settledSince=null;}
      if(hasFees&&!part.busy&&!part.repositioned&&part.atBottom!==false){
        settledSince??=this.now();
        if(this.now()-settledSince>=1000)return {text:chunks.join('\n'),values};
      }else settledSince=null;
      const remaining=deadline-this.now();
      if(remaining<=0)return {text:chunks.join('\n'),values,calculating:true};
      await this.pause(Math.min(250,remaining));
    }
  }
  async closeIncome(sequence){
    const target={sequence,clickedEntry:!!this.unnumberedIncome};
    let clicked=false,outsideTried=false;
    const outsideAt=this.now()+1000;
    await this.wait(async()=>{
      if(clicked&&!(await this.call('dialog',target,this.incomeFrame)).open)return true;
      if(!outsideTried&&this.now()>=outsideAt){
        outsideTried=true;
        const outside=await this.call('dismissOutside',target,this.incomeFrame);
        if(outside?.clicked){clicked=true;return false;}
      }
      if(!clicked){
        const close=await this.call('closeDetail',target,this.incomeFrame);
        if(close.closed)return true;
        clicked=!!close.clicked;
      }
      return false;
    },'ORDER_DIALOG_CLOSE_FAILED');
  }
  async readOrder(day,sequence,{onSample=()=>{},status,lastOnPage=false}={}){
    this.incomeFrame=this.frame;
    this.unnumberedIncome=false;
    const samples=[];
    let progress=null,phase='card',revision=0,detailError=null;
    const checkpoint=async(nextPhase,order,errorCode=null)=>{
      progress=order;phase=nextPhase;
      await this.s.saveOrderProgress({order,phase,revision:++revision,error_code:errorCode});
    };
    const track=this.s.saveOrderProgress;
    const save=async sample=>{samples.push(sample);await onSample(sample);};
    try{
      await this.check();
      if(track){
        const initial=await this.call('prepareOrder',{sequence,filter:status});
        if(initial.reserved)return null;
        samples.push({...initial,sequence,phase:'card'});
        await checkpoint('card',mergeOrderSamples(samples,day,sequence));
      }
      const address=await this.call('revealAddress',{sequence,filter:status});
      if(address.reserved)return null;
      if(address.orderId)samples.push({sequence,values:{'订单号':address.orderId}});
      if(address.addressRequested){
        await this.wait(async()=>!(await this.call('cardState',{sequence})).addressPending,'ORDER_ADDRESS_UNAVAILABLE');
      }
      const {noIncome}=await this.call('expand',{sequence});
      const first=await this.wait(async()=>{
        const card=await this.call('card',{sequence,value:noIncome?'cancelled':'expanded'});
        return card.ready?card:null;
      },'ORDER_INCOME_EXPAND_FAILED');
      await save({...first,sequence,phase:'expanded'});
      if(track)await checkpoint('expanded',mergeOrderSamples(samples,day,sequence));
      if(!noIncome){
        const onFees=track?async detail=>{
          const partial={sequence,text:first.text,items:first.items,detail:detail.text,values:detail.values,partial:true};
          const order=mergeOrderSamples([...samples,partial],day,sequence);
          if(phase!=='income_read'||JSON.stringify(order)!==JSON.stringify(progress))await checkpoint('income_read',order);
        }:undefined;
        try{
          let detail;
          try{detail=await this.readIncome(sequence,{lastOnPage,onFees});}
          catch(error){
            if(error.message!=='ORDER_INCOME_DIALOG_NOT_OPEN')throw error;
            await this.check();
            try{detail=await this.readIncome(sequence,{lastOnPage,reopening:true,onFees});}
            catch(retryError){
              if(retryError.message==='ORDER_INCOME_DIALOG_NOT_OPEN'){
                await this.call('dismissOutside',{sequence},this.incomeFrame);
              }
              throw retryError;
            }
          }
          await save({sequence,text:first.text,items:first.items,detail:detail.text,values:detail.values,calculating:detail.calculating,phase:'income_detail'});
          if(track)await checkpoint('income_detail',mergeOrderSamples(samples,day,sequence));
        }catch(error){
          try{await this.closeIncome(sequence);}
          catch(cleanup){
            if(fatal.has(cleanup.message))throw cleanup;
            error.cleanupCode=cleanup.message;
            throw error;
          }
          const missingEntry=['ORDER_INCOME_LINK_UNAVAILABLE','ORDER_INCOME_DIALOG_NOT_OPEN','ORDER_INCOME_REOPEN_FAILED'].includes(error.message);
          const delivered=address.received||samples.some(sample=>sample.received||receivedCard(sample.text)||deliveredHeading.test(sample.text));
          if(!missingEntry||!delivered)throw error;
          detailError=error.message;
        }
        if(!detailError)await this.closeIncome(sequence);
      }
      await this.check();
      const result=mergeOrderSamples(samples,day,sequence);
      if(track)await checkpoint(detailError?'expanded':'complete',result,detailError);
      return result;
    }catch(error){
      if(progress&&!error.checkpointFailure&&error.message!=='ORDER_CHECKPOINT_FAILED'){
        try{await checkpoint(phase,progress,error.message);}
        catch{error.checkpointFailed=true;}
      }
      throw error;
    }
  }
  async scan(day,status,readDetails){
    try{return await this.scanOnce(day,status,readDetails,!this.emptyPageRetried);}
    catch(e){
      if(!e.emptyInitialOrders)throw e;
      this.emptyPageRetried=true;
      await this.reloadAndWait();
      return this.scanOnce(day,status,readDetails,false);
    }
  }
  async readList(label,status){
    let emptySince=null;
    return this.wait(async()=>{
      const state=await this.call('list');
      if(state.date!==label||state.status!==status)throw Error('ORDER_FILTER_UNCONFIRMED');
      if(state.cards?.length)return state;
      // Selecting a filter can briefly clear the list or show the empty state.
      // Confirm an empty result for a full load interval before replacing data.
      if(state.empty&&(state.total==null||state.total===0)){
        emptySince??=this.now();
        if(this.now()-emptySince>=40000)return state;
      }else emptySince=null;
      return null;
    },'ORDER_LIST_UNRECOGNIZED',41000);
  }
  async listAfterOrder({day,label,status,previous,seen,remaining}){
    const started=this.now();
    let deadline=started+5000;
    const priorLimit=this.limit,priorCode=this.waitCode;
    const code='ORDER_NEXT_ORDER_TIMEOUT';
    let moved=null,total=previous.total,end=deadline;
    this.waitCode=code;
    try{
      while(true){
        // Include the poll at the deadline and bound each browser operation.
        this.limit=Math.min(priorLimit,end+1);
        await this.check();
        if(relativeDay(day,new Date(this.now()),this.s.job.orders.timezone)!==label)throw Error('ORDER_DATE_CHANGED');
        const list=await this.call('list',{value:'afterClose'});
        if((list.date&&list.date!==label)||(list.status&&list.status!==status))throw Error('ORDER_FILTER_UNCONFIRMED');
        const readable=list.date===label&&list.status===status&&list.cards?.length;
        const pageChanged=previous.page!=null&&list.page!=null&&list.page!==previous.page;
        const repeated=readable&&pageChanged&&list.cards.some(card=>seen.has(card.sequence));
        if(readable&&!repeated){
          if(list.total!=null)total=Math.max(total??0,list.total);
          for(const {sequence} of list.cards)if(!seen.has(sequence))remaining.add(sequence);
          if(remaining.size){
            const expected=[...remaining].reduce((a,b)=>Number(a)>Number(b)?a:b);
            if(list.cards.some(card=>card.sequence===expected))return {...list,total};
          }else if(moved?.kind!=='page'&&!list.hasNextPage&&(seen.has('1')||list.end&&!previous.hasNextPage)){
            if(total==null||total<=seen.size)return {...list,total,end:true};
          }
          // Dispatch a page click only once, even if the old cards linger.
          const canAdvance=remaining.size?!list.hasNextPage:list.hasNextPage||(!list.end&&!seen.has('1'));
          const footerAppeared=moved?.kind==='scroll'&&list.hasNextPage&&!remaining.size;
          if((!moved||footerAppeared)&&!pageChanged&&canAdvance&&(footerAppeared||this.now()<deadline)){
            const advance=await this.call('advance',{value:remaining.size?'scrollOnly':'afterClose'});
            if(advance.moved||advance.kind==='scroll')moved=advance;
            if(advance.moved&&advance.kind==='page')deadline=this.now()+5000;
          }
        }
        // Filtered orders can end above #1 without an explicit end marker.
        // Keep the existing quiet-bottom proof only when no next card is known.
        const quietBottom=readable&&!repeated&&status!=='全部'&&!remaining.size&&!list.hasNextPage&&
          !previous.hasNextPage&&moved?.kind==='scroll'&&list.atBottom&&(total==null||total===seen.size);
        end=quietBottom?started+40000:deadline;
        const left=end-this.now();
        if(left<=0){
          if(repeated)throw incomplete('ORDER_PAGE_REPEATED');
          if(quietBottom)return {...list,total,end:true};
          throw Error(code);
        }
        await this.pause(Math.min(250,left));
      }
    }finally{this.limit=priorLimit;this.waitCode=priorCode;}
  }
  async scanOnce(day,status,readDetails,retryEmpty){
    const label=await this.select(day,status),found=new Map(),seen=new Set();let pages=0,lastReadPage=null;
    while(pages++<1000){
      await this.check();
      if(relativeDay(day,new Date(this.now()),this.s.job.orders.timezone)!==label)throw Error('ORDER_DATE_CHANGED');
      let state;
      try{state=await this.readList(label,status);}
      catch(error){
        if(error.message==='ORDER_LIST_UNRECOGNIZED'&&pages===1)error.emptyInitialOrders=retryEmpty;
        throw error;
      }
      if(status==='全部'&&!seen.size&&!state.cards?.length&&retryEmpty){const error=Error('ORDER_LIST_UNRECOGNIZED');error.emptyInitialOrders=true;throw error;}
      if(state.date!==label||state.status!==status)throw Error('ORDER_FILTER_UNCONFIRMED');
      if(state.page!=null&&lastReadPage!=null&&state.page!==lastReadPage&&state.cards.some(c=>seen.has(c.sequence))){
        throw incomplete('ORDER_PAGE_REPEATED');
      }
      lastReadPage=state.page??null;
      let after=state;
      const remaining=new Set();
      while(true){
        const pending=after.cards.filter(card=>!seen.has(card.sequence));
        if(!pending.length)break;
        if(readDetails){
          // Virtual lists may replace the remaining cards while a detail is open.
          for(const card of pending)remaining.add(card.sequence);
          const [next]=pending.sort((a,b)=>Number(b.sequence)-Number(a.sequence));
          this.incomeProbe=null;
          try{
            const order=await this.readOrder(day,next.sequence,{status,lastOnPage:remaining.size===1});
            seen.add(next.sequence);
            remaining.delete(next.sequence);
            if(order)found.set(next.sequence,order);
          }catch(error){
            const last=[...found.values()].at(-1);
            error.orderDiagnostic={sequence:next.sequence,completed:found.size,probe:this.incomeProbe,
              ...(error.cleanupCode?{cleanupCode:error.cleanupCode}:{}),
              ...(error.checkpointFailed?{checkpointFailed:true}:{}),
              previous:last?{
                sequence:last.fields['订单序号'],itemCount:last.items.length,
                missingFields:ORDER_HEADERS.filter(key=>last.fields[key]==null),
                missingItemFields:ITEM_HEADERS.filter(key=>last.items.some(item=>item[key]==null))
              }:null};
            throw error;
          }
          try{
            const previous=after;
            after=await this.listAfterOrder({day,label,status,previous,seen,remaining});
            if(after.page!=null&&after.page!==previous.page&&++pages>1000)throw Error('ORDER_PAGINATION_LIMIT');
          }catch(error){
            error.orderDiagnostic={afterSequence:next.sequence,completed:found.size};
            throw error;
          }
          continue;
        }
        for(const card of pending){seen.add(card.sequence);found.set(card.sequence,card);}
        after=await this.call('list');
        if(after.date!==label||after.status!==status)throw Error('ORDER_FILTER_UNCONFIRMED');
      }
      if(status==='全部'&&seen.has('1')){
        const maximum=Math.max(...[...seen].map(Number));
        // The daily list descends to #1. A skipped number must not become a
        // successful whole-day replacement, including in a virtualized list.
        if(seen.size!==maximum)throw incomplete('ORDER_SEQUENCE_GAP');
        if(after.total!=null&&seen.size!==after.total)throw incomplete('ORDER_COUNT_MISMATCH');
        return [...found.values()];
      }
      // Both a count (when shown) and a terminal page/end marker must agree.
      if(after.end){
        if(status==='全部'&&seen.size&&!seen.has('1'))throw incomplete('ORDER_SEQUENCE_GAP');
        if(after.total!=null&&seen.size!==after.total)throw incomplete('ORDER_COUNT_MISMATCH');
        return [...found.values()];
      }
      const moved=await this.call('advance');if(!moved.moved&&moved.kind!=='scroll')throw Error('ORDER_LIST_STALLED');
      await this.pause(600);
      if(moved.kind==='page'||moved.kind==='scroll'){
        try{
          await this.wait(async()=>{
            const v=await this.call('list');
            if(v.date!==label||v.status!==status)throw Error('ORDER_FILTER_UNCONFIRMED');
            return v.end||v.cards.some(c=>!seen.has(c.sequence))||(moved.kind==='scroll'&&v.hasNextPage);
          },'ORDER_LIST_STALLED',40000);
        }catch(e){
          if(e.message!=='ORDER_LIST_STALLED'||status==='全部'||moved.kind!=='scroll')throw e;
          const v=await this.call('list');
          // Filtered orders are sparse and need not include #1. At the actual
          // scroll bottom, a full quiet load interval is the fallback end proof.
          if(v.date===label&&v.status===status&&!v.hasNextPage&&v.atBottom&&
             !v.cards.some(c=>!seen.has(c.sequence))&&(v.total==null||v.total===seen.size))return [...found.values()];
          throw e;
        }
      }
    }
    throw Error('ORDER_PAGINATION_LIMIT');
  }
}
export async function collectOrders(session,{page=new OrderPage(session),now=()=>new Date()}={}){
  const config=session.job.orders;
  if(!config||!/^\d{4}-\d{2}-\d{2}$/.test(config.target_date)||!config.timezone)throw Error('ORDER_DATE_CHANGED');
  const checkDate=()=>{if(relativeDay(config.target_date,now(),config.timezone)!=='今日')throw Error('ORDER_DATE_CHANGED');};
  checkDate();await page.ready();checkDate();
  const date=config.target_date;
  const completed=await page.scan(date,'已完成',true);checkDate();
  const cancelled=await page.scan(date,'已取消',false);checkDate();
  const cancelledIds=new Set(cancelled.map(c=>c.sequence));
  const orders=completed.filter(order=>!cancelledIds.has(order.fields['订单序号']));
  const days=[{date,orders,cancelled_sequences:[],all_complete:true,cancelled_complete:true}];
  await session.headerIdentity(false);checkDate();
  const at=now().toISOString().replace(/Z$/,'+00:00');
  const collection={dataset:'orders',observed_store_id:session.job.expected_store_id,collected_at:at,parts:['orders'],
    metrics:{target_date:config.target_date,days,errors:[]}};
  // Leave receipt envelopes room within the bridge's 16 MB limit.
  if(new TextEncoder().encode(JSON.stringify(collection)).length>14000000)throw Error('ORDER_RESPONSE_TOO_LARGE');
  return {collection,identity_evidence:{method:'profile_binding',observed_store_id:session.job.expected_store_id,observed_at:at,parts:['orders']}};
}
