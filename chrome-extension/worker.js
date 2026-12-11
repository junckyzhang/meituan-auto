import {BASE,pairingNonce} from './policy.mjs';
import {DesktopSession} from './session.mjs';
import {prepareAutomationTab} from './automation-tab.mjs';
import {regionStorageKey} from './identity-region.mjs';
import {SampleLease} from './order-sample-core.mjs';

let running=false,executing=false,pairing=false,timer=null;
let sampleStarting=false;
const sampleLease=new SampleLease(chrome.storage.session||chrome.storage.local);
chrome.runtime.onMessage.addListener((message,sender,reply)=>{
  if(!message?.type?.startsWith('order-sample:'))return;
  if(sender.id!==chrome.runtime.id||sender.url?.split('?')[0]!==chrome.runtime.getURL('order-sample.html')){reply({error:'ORDER_SAMPLE_EXPIRED'});return;}
  const action=message.type.slice('order-sample:'.length);
  if(action==='acquire'&&(running||executing||sampleStarting)){reply({error:'ORDER_SAMPLE_BUSY'});return;}
  if(action==='acquire')sampleStarting=true;
  sampleLease.change(action,sender.documentId||sender.url,message.id).then(lease=>reply({lease}),error=>reply({error:error.message})).finally(()=>{if(action==='acquire')sampleStarting=false;});
  return true;
});
async function post(path,data,token){
  const response=await fetch(BASE+path,{method:'POST',headers:{'Content-Type':'application/json',...(token?{Authorization:'Bearer '+token}:{})},body:JSON.stringify({...data,protocol:3}),signal:AbortSignal.timeout(path==='/order-progress'?15000:5000)});
  if(!response.ok){
    if(path==='/order-progress'){
      const reason=(await response.json().catch(()=>({}))).error;
      const code=reason==='BRIDGE_REQUEST_REJECTED'?'ORDER_PROGRESS_BRIDGE_REJECTED':
        typeof reason==='string'&&/^[A-Z_]{1,64}$/.test(reason)?reason:'ORDER_CHECKPOINT_FAILED';
      throw Object.assign(Error(code),{permanent:response.status<500});
    }
    throw Error('DESKTOP_BRIDGE_DISCONNECTED');
  }
  return response.json();
}
async function pair(tab){
  const nonce=pairingNonce(tab.url);if(!nonce||tab.incognito||pairing||running)return;
  pairing=true;
  try{
    const connection=await post('/pair',{nonce});
    await chrome.storage.local.set({connection});
    // This is the one-time localhost pairing tab, never a merchant page.
    if(pairingNonce((await chrome.tabs.get(tab.id)).url)===nonce)await chrome.tabs.remove(tab.id);
    chrome.action.setBadgeText({text:'已连'});void poll();
  }catch{chrome.action.setBadgeText({text:'重试'});}
  finally{pairing=false;}
}
async function poll(){
  if(running||sampleStarting)return;
  clearTimeout(timer);running=true;
  try{
    if(await sampleLease.current())return;
    const {connection}=await chrome.storage.local.get('connection');if(!connection)return;
    const job=await post('/poll',{supports_promotion_write:true,supports_auto_navigation:true,supports_orders:true},connection.token);if(!job)return;
    executing=true;
    let result;
    let orderDiagnostic,localProgress;
    if(job.kind?.startsWith('agent.collect_')){
      const {collectionSteps={}}=await chrome.storage.local.get('collectionSteps');
      await chrome.storage.local.set({collectionSteps:{...collectionSteps,[job.kind]:{kind:job.kind,state:'running',at:new Date().toISOString(),storeId:job.expected_store_id}}});
    }
    try{
      if(job.protocol!==3||job.automatic_navigation!==true)throw Error('BROWSER_WORKER_UPDATE_REQUIRED');
      if(job.source_directory!==connection.source_directory)throw Error('SOURCE_PROFILE_ACK_MISMATCH');
      if(!['login','verify','agent.inspect','agent.collect_traffic','agent.collect_promo','agent.collect_products','agent.collect_orders','agent.promotion_write','agent.promotion_read'].includes(job.kind))throw Error('CAPABILITY_UNAVAILABLE');
      if(!['login','verify'].includes(job.kind)&&(!job.expected_store_id||typeof job.expected_store_id!=='string'))throw Error('STORE_ID_REQUIRED');
      const active=async()=>{const status=await post('/active',{id:job.id},connection.token);if(!status.active)throw Error('DESKTOP_OPERATION_TIMEOUT');};
      const tab=await prepareAutomationTab(chrome,job,active);
      const key=regionStorageKey(job.expected_store_id),saved=await chrome.storage.local.get(key);
      const session=new DesktopSession(tab.id,{...job,automatic_navigation:true,identity_region:saved[key]},active,
        rule=>chrome.storage.local.set({[key]:rule,lastRegionStoreId:job.expected_store_id}));
      session.authorizeWrite=async()=>{const permit=await post('/authorize-write',{id:job.id},connection.token);if(!permit.permitted)throw Error('PROMOTION_WRITE_DENIED');};
      if(job.kind==='agent.collect_orders'){
        session.saveOrderProgress=async progress=>{
          for(let attempt=0;attempt<3;attempt++){
            try{
              const receipt=await post('/order-progress',{id:job.id,observed_store_id:job.expected_store_id,...progress},connection.token);
              if(receipt?.saved===true)return;
              if(receipt?.saved===false&&typeof receipt.local_file==='string'&&receipt.local_file.endsWith('.xlsx')){
                const folder=receipt.local_file.slice(0,receipt.local_file.lastIndexOf('/'));
                if(localProgress?.folder!==folder||localProgress.cause!==receipt.cause){
                  localProgress={folder,cause:receipt.cause};
                  const {collectionSteps={}}=await chrome.storage.local.get('collectionSteps');
                  await chrome.storage.local.set({collectionSteps:{...collectionSteps,[job.kind]:{...collectionSteps[job.kind],localProgress}}});
                }
                return;
              }
              throw Error('ORDER_CHECKPOINT_FAILED');
            }catch(error){
              if(error.permanent||attempt===2){
                const code=/^[A-Z_]{1,64}$/.test(error.message)?error.message:'ORDER_CHECKPOINT_FAILED';
                throw Object.assign(Error(code),{stage:'response',checkpointFailure:true});
              }
              await new Promise(resolve=>setTimeout(resolve,300));
            }
          }
        };
      }
      result=await session.run();
    }catch(e){result={error_code:/^[A-Z_]{1,64}$/.test(e.message)?e.message:'DESKTOP_OPERATION_FAILED',error_stage:e.stage||'profile',...(e.identityDiagnostic?{identity_diagnostic:e.identityDiagnostic}:{}),...(e.collectionFailure?{collection_failure:e.collectionFailure}:{})};
      // Keep the parser's fixed field/type diagnostic only in the local popup.
      if(e.metricDiagnostic)result.local_metric_diagnostic=e.metricDiagnostic;
      orderDiagnostic=e.orderDiagnostic;
    }
    if(job.kind?.startsWith('agent.collect_')){
      const metrics=result.collection?.metrics||{};
      const {collectionSteps={}}=await chrome.storage.local.get('collectionSteps');
      const summary={kind:job.kind,at:new Date().toISOString(),
        ...(orderDiagnostic?{order_diagnostic:orderDiagnostic}:{}),...(localProgress?{localProgress}:{}),
        error_code:result.error_code||null,stage:result.error_stage||null,parts:result.collection?.parts||[],
        metric_diagnostic:result.local_metric_diagnostic||null,collection_failure:result.collection_failure||null,
        ...(job.kind==='agent.collect_promo'?{cost:metrics.ad_cost??null,show:metrics.ad_show??null,click:metrics.ad_click??null}:{})};
      await chrome.storage.local.set({lastCollection:summary,collectionSteps:{...collectionSteps,[job.kind]:{...summary,state:result.error_code?'failed':'read',storeId:job.expected_store_id}}});
    }
    delete result.local_metric_diagnostic;
    // Retry only the receipt; never replay merchant interaction after loss.
    for(let attempt=0;attempt<3;attempt++){try{await post('/complete',{id:job.id,result},connection.token);break;}catch{await new Promise(r=>setTimeout(r,300));}}
  }catch{chrome.action.setBadgeText({text:'离线'});}
  finally{executing=false;running=false;timer=setTimeout(poll,1000);}
}
chrome.tabs.onUpdated.addListener((id,change,tab)=>{if(change.url||change.status==='complete')void pair(tab);});
chrome.alarms.onAlarm.addListener(()=>void poll());
async function start(){if(chrome.storage.session)await chrome.storage.session.setAccessLevel({accessLevel:'TRUSTED_CONTEXTS'});await chrome.storage.local.setAccessLevel({accessLevel:'TRUSTED_CONTEXTS'});await chrome.alarms.create('desktop-poll',{periodInMinutes:.5});for(const tab of await chrome.tabs.query({}))await pair(tab);void poll();}
void start();
