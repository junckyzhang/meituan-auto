import {DesktopSession} from './session.mjs';
import {orderDOM} from './order-dom.mjs';
import {OrderPage,orderDocument} from './orders.mjs';
import {OrderSample,SAMPLE_HEADERS,sampleRows} from './order-sample-core.mjs';
import {sampleXLSX} from './order-sample-xlsx.mjs';
import {merchant} from './policy.mjs';
import {regionStorageKey} from './identity-region.mjs';

const $=id=>document.getElementById(id);
const messages={ORDER_SAMPLE_BUSY:'本 Chrome 正在执行任务或已有演示窗口，请等当前任务结束后再开始。',
  ORDER_FILTER_UNCONFIRMED:'请在订单页面选择“已完成”，再开始单笔自动采集。',
  ORDER_SAMPLE_INPUT_REQUIRED:'请选择美团页面，并填写门店 ID 和 # 后的数字。',ORDER_SAMPLE_EXPIRED:'演示连接已结束，请重新开始。',
  ORDER_SAMPLE_LIMIT:'记录已达到上限，请结束并导出。',ORDER_FRAME_UNAVAILABLE:'未找到该订单。请把订单模块滚动到页面中，确认 # 编号。',
  ORDER_CARD_UNAVAILABLE:'当前订单卡片未找到',
  ORDER_ADDRESS_UNAVAILABLE:'第一轮采集前，顾客地址未展开',
  ORDER_INCOME_EXPAND_FAILED:'第一轮采集前，商品及预计收入未展开完成',
  ORDER_INCOME_DIALOG_LOST:'已打开本单收入明细，读取过程中弹窗消失',
  ORDER_INCOME_REOPEN_FAILED:'首次已点击，恢复时未能重新打开本单收入明细',
  ORDER_CHECKPOINT_FAILED:'本单采集进度未能写入工作台',
  ORDER_INCOME_LINK_UNAVAILABLE:'第二轮采集时，未找到可点击的“点这看明细”',
  ORDER_INCOME_DIALOG_NOT_OPEN:'已点击“点这看明细”，收入明细浮层未打开',
  ORDER_INCOME_DIALOG_MISMATCH:'收入明细浮层序号与当前订单不一致',
  ORDER_INCOME_CONTENT_UNAVAILABLE:'收入明细浮层已打开，费用正文未加载完成',
  ORDER_DETAIL_UNAVAILABLE:'该订单模块或匹配的收入明细未能读取。请保持同一个订单，不要切换门店或日期。',
  ORDER_DATE_CHANGED:'订单日期不是今日，或任务跨日，请重新选择今日订单。',STORE_MISMATCH:'页面门店与填写的门店 ID 不一致。',
  PAGE_STORE_REGION_NOT_FOUND:'页面未找到填写的门店 ID，请核对门店并展开页头门店信息。',
  DESKTOP_DEBUGGER_UNAVAILABLE:'无法连接此页面。请关闭该页开发者工具，并等待其他采集任务结束。'};
let session=null,lease=null,sample=null,pollTimer=null,heartbeat=null,pending=null,mode=null,stopping=false;
const today=()=>new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
const showError=e=>{$('status').textContent=(messages[e.message]||'采集步骤未完成')+' · '+e.message;};
async function message(action){
  const result=await chrome.runtime.sendMessage({type:'order-sample:'+action,id:lease?.id});
  if(result?.error)throw Error(result.error);if(!result?.lease)throw Error('ORDER_SAMPLE_EXPIRED');return result.lease;
}
function buttons(){
  $('inputs').disabled=!!session||stopping;$('start').disabled=$('auto').disabled=!!session||stopping;
  $('stop').disabled=!session||mode==='auto'||stopping;
  $('xlsx').disabled=!sample?.result;$('json').disabled=!sample;
}
function render(){
  buttons();const preview=$('preview');preview.replaceChildren();
  if(!sample)return;
  const phase={card:'订单卡片',expanded:'收入展开',income_detail:'收入明细弹窗',card_after:'展开后订单卡片',automatic:'自动采集'};
  $('stages').textContent=sample.samples.map(s=>new Date(s.at).toLocaleTimeString('zh-CN')+' '+(phase[s.data.phase]||s.data.phase)).join('\n');
  const rows=sampleRows(sample.result);if(!rows.length)return;
  const table=document.createElement('table'),head=document.createElement('tr');
  for(const label of ['字段',...rows.map((_,i)=>'商品行 '+(i+1))]){const cell=document.createElement('th');cell.textContent=label;head.append(cell);}table.append(head);
  SAMPLE_HEADERS.forEach((label,index)=>{
    const tr=document.createElement('tr'),th=document.createElement('th');th.textContent=label;tr.append(th);
    rows.forEach(row=>{const td=document.createElement('td');td.textContent=row[index]==null?'null':String(row[index]);if(row[index]==null)td.className='null';tr.append(td);});table.append(tr);
  });preview.append(table);
}
async function active(){
  if(!session||!lease||Date.now()>=lease.until)throw Error('ORDER_SAMPLE_EXPIRED');
  if(sample.context.day!==today())throw Error('ORDER_DATE_CHANGED');
}
async function locate(action='sample'){
  await active();await session.check();await session.headerIdentity(false);session.stage='page';
  const matches=[];
  for(const frame of await session.frames(false,false,true)){
    if(!orderDocument(frame.url)||!await session.frameVisible(frame))continue;
    let data;
    try{data=await session.evaluate(frame,orderDOM,{action,sequence:sample.context.sequence});}
    catch(e){if(['DESKTOP_PAGE_SCRIPT_FAILED'].includes(e.message))continue;throw e;}
    if(data?.error)throw Error(data.error);
    if(data?.found&&!data.loading)matches.push({frame,data});
  }
  if(matches.length!==1)throw Error('ORDER_FRAME_UNAVAILABLE');
  return matches[0];
}
async function capture(){
  const {frame,data}=await locate();
  if(sample.add(data))render();return frame;
}
function tick(){
  if(pending||!session||stopping)return;
  pending=capture().then(()=>{$('status').textContent='正在记录 #'+sample.context.sequence+'。请逐步展开地址、收入和收入明细，每步停留至少 2 秒。';})
    .catch(e=>{
      sample.events.push({at:new Date().toISOString(),error:e.message});showError(e);
      if(!['ORDER_FRAME_UNAVAILABLE','DESKTOP_PAGE_SCRIPT_FAILED'].includes(e.message))setTimeout(()=>void stop(false),0);
    }).finally(()=>{pending=null;});
}
async function stop(finalCapture=true){
  if(stopping)return;stopping=true;clearInterval(pollTimer);clearInterval(heartbeat);buttons();
  try{
    if(pending)await pending;
    if(finalCapture&&session)await capture();
  }catch(e){showError(e);}
  finally{
    const old=session;session=null;
    if(old)await old.close();
    if(lease)await message('release').catch(()=>{});lease=null;mode=null;stopping=false;render();
  }
}
async function begin(automatic){
  if(session||stopping)return;
  try{
    const tabId=Number($('tab').value),storeId=$('store').value.trim(),sequence=$('sequence').value.trim().replace(/^[#＃]/,'');
    if(!tabId)throw Error('ORDER_SAMPLE_INPUT_REQUIRED');
    const tab=await chrome.tabs.get(tabId);if(tab.incognito||!merchant(tab.url))throw Error('DESKTOP_PAGE_CHANGED');
    const {connection}=await chrome.storage.local.get('connection');
    const next=new OrderSample({day:today(),sequence,storeId,profile:connection?.source_directory||null});
    lease=await message('acquire');sample=next;mode=automatic?'auto':'manual';
    const key=regionStorageKey(storeId),saved=await chrome.storage.local.get(key);
    session=new DesktopSession(tabId,{expected_store_id:storeId,duration_seconds:900,identity_region:saved[key],orders:{timezone:'Asia/Shanghai'}},active);
    buttons();$('status').textContent='正在连接所选订单页面…';
    heartbeat=setInterval(()=>{
      const id=lease?.id;
      message('renew').then(value=>{if(session&&lease?.id===id)lease=value;}).catch(e=>{if(session){showError(e);void stop(false);}});
    },5000);
    await session.attach();const frame=automatic?(await locate('locateCard')).frame:await capture();
    await chrome.windows.update(tab.windowId,{focused:true});await chrome.tabs.update(tabId,{active:true});
    if(automatic){
      const page=new OrderPage(session);page.frame=frame;
      sample.result=await page.readOrder(sample.context.day,sequence,{status:'已完成',onSample:raw=>{sample.add({...raw,found:true,loading:false});render();}});
      if(!sample.result){
        $('status').textContent='此预约单尚未显示“用户已收货”，已跳过。';
        await stop(false);return;
      }
      sample.events.push({at:new Date().toISOString(),automatic:'completed'});
      $('status').textContent='单笔自动采集完成。已完成可用展开步骤，缺失字段为 null；可查看各阶段记录并下载表格。';
      render();await stop(false);
    }else{
      $('status').textContent='已开始记录。请在美团页面操作同一个订单，每个展开阶段停留至少 2 秒，最后返回此窗口结束记录。';
      pollTimer=setInterval(tick,1000);
    }
  }catch(e){
    if(sample)sample.events.push({at:new Date().toISOString(),error:e.message});showError(e);await stop(false);
  }
}
function download(data,type,extension){
  const url=URL.createObjectURL(new Blob([data],{type})),link=document.createElement('a');
  link.href=url;link.download='order-sample_'+sample.context.day+'_'+sample.context.storeId.replace(/[^\w-]/g,'_')+'_'+sample.context.sequence+'.'+extension;link.click();setTimeout(()=>URL.revokeObjectURL(url),5000);
}
$('start').addEventListener('click',()=>void begin(false));$('auto').addEventListener('click',()=>void begin(true));
$('stop').addEventListener('click',async()=>{await stop();$('status').textContent='记录已结束。可下载单笔订单表和演示记录，检查字段与各步骤。';});
$('xlsx').addEventListener('click',()=>download(sampleXLSX(sample.result),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','xlsx'));
$('json').addEventListener('click',()=>download(JSON.stringify(sample.export(),null,2),'application/json','json'));
window.addEventListener('pagehide',()=>{if(session?.attached)void chrome.debugger.detach({tabId:session.tabId}).catch(()=>{});if(lease)void message('release').catch(()=>{});});
async function init(){
  const {lastRegionStoreId,connection}=await chrome.storage.local.get(['lastRegionStoreId','connection']);
  $('store').value=lastRegionStoreId||'';$('day').value=today();$('profile').textContent='扩展 '+chrome.runtime.getManifest().version+' · '+(connection?.name||'当前 Chrome 资料');
  const selected=Number(new URLSearchParams(location.search).get('tab'));
  for(const tab of await chrome.tabs.query({})){
    if(tab.incognito||!merchant(tab.url))continue;
    const option=document.createElement('option');option.value=tab.id;option.textContent=tab.title||'美团门店页面';option.selected=tab.id===selected;$('tab').append(option);
  }
}void init().catch(showError);
