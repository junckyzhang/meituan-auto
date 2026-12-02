import {responsePart,parsePart,snapshot} from './policy.mjs';
import {promotionPage} from './promotion-page.mjs';
import {dismissCollectionOverlay} from './dismiss-overlays.mjs';

const fatal=new Set(['LOGIN_REQUIRED','STORE_MISMATCH','PAGE_STORE_CHANGED','PAGE_STORE_ID_AMBIGUOUS',
  'DESKTOP_PAGE_CHANGED','DESKTOP_OPERATION_TIMEOUT','DESKTOP_DEBUGGER_UNAVAILABLE']);
const WAIT_SECONDS=[40,40,30],ATTEMPTS=WAIT_SECONDS.length;
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));

// Automatic navigation already selected this store's target page. Each attempt
// starts fresh and owns its response buffers; no late response crosses retries.
export async function collectReady(session,dataset,{now=Date.now,sleep=pause}={}){
  const wanted=dataset==='traffic'?['funnel']:['today','plans','orient'];
  const required=wanted[0];let last;
  for(let attempt=1;attempt<=ATTEMPTS;attempt++){
    const WAIT_MS=WAIT_SECONDS[attempt-1]*1000;
    const started=now(),until=Math.min(session.deadline-5000,started+WAIT_MS);
    let live=true,pageReady=false,identity=false,fatalError=null,lastError=null;
    const requests=new Map(),parts=new Set(),metrics={},reads=new Set(),tabs=new Set();
    // CDP can also stall. Bound each awaited call by the current attempt.
    const bounded=async (work,limit=until)=>{
      let timer;
      try{return await Promise.race([work,new Promise((_,reject)=>{
        timer=setTimeout(()=>reject(Error('DESKTOP_PAGE_LOAD_TIMEOUT')),Math.max(0,limit-now()));
      })]);}finally{clearTimeout(timer);}
    };
    const fail=e=>{if(!live)return;if(fatal.has(e.message))fatalError=e;else lastError=e;};
    const read=async(source,id,record)=>{
      try{
        if([401,403].includes(record.status))throw Error('LOGIN_REQUIRED');
        if(record.status!==200)throw Object.assign(Error('MERCHANT_HTTP_ERROR'),{stage:'response'});
        const value=await bounded(session.send('Network.getResponseBody',{requestId:id},source.sessionId));
        if(!live)return;
        if(typeof value.body!=='string'||value.body.length>2000000)throw Error('MERCHANT_RESPONSE_INVALID');
        let body;
        try{body=JSON.parse(value.base64Encoded?new TextDecoder().decode(Uint8Array.from(atob(value.body),c=>c.charCodeAt(0))):value.body);}
        catch{throw Error('MERCHANT_RESPONSE_INVALID');}
        if([401,403,'401','403'].includes(body?.code))throw Error('LOGIN_REQUIRED');
        const parsed=parsePart(record.part,body);
        // Validate all required counters before considering this response ready.
        if(record.part===required)snapshot(dataset,session.job.expected_store_id,parsed,new Set([required]));
        if(live&&!parts.has(record.part)){Object.assign(metrics,parsed);parts.add(record.part);}
      }catch(e){e.stage=e.stage||'response';fail(e);}
    };
    session.network=(source,method,p)=>{
      if(!live)return;
      const key=(source.sessionId||'main')+':'+p.requestId;
      if(method==='Network.requestWillBeSent'){
        const part=responsePart(p.request.url);
        if(!wanted.includes(part)){requests.delete(key);return;}
        if(requests.size>=100){fail(Error('MERCHANT_RESPONSE_INVALID'));return;}
        requests.set(key,{part});
      }
      const record=requests.get(key);if(!record)return;
      if(method==='Network.requestServedFromCache'){
        requests.delete(key);fail(Error('RESPONSE_IDENTITY_STALE'));return;
      }
      if(method==='Network.responseReceived'){
        if(p.response.fromDiskCache||p.response.fromServiceWorker||p.response.fromPrefetchCache){
          requests.delete(key);fail(Error('RESPONSE_IDENTITY_STALE'));return;
        }
        if(responsePart(p.response.url)!==record.part){requests.delete(key);fail(Error('MERCHANT_RESPONSE_INVALID'));return;}
        record.status=p.response.status;
      }
      if(method==='Network.loadingFinished'){
        requests.delete(key);const work=read(source,p.requestId,record);reads.add(work);work.finally(()=>reads.delete(work));
      }
      if(method==='Network.loadingFailed'){requests.delete(key);fail(Error('MERCHANT_HTTP_ERROR'));}
    };
    try{
      session.stage='page';
      try{await bounded(session.send('Page.reload',{ignoreCache:true}));}catch(e){fail(e);}
      while(now()<until){
        if(fatalError)throw fatalError;
        try{
          await bounded(session.active());await bounded(session.check());
          const frame=(await bounded(session.send('Page.getFrameTree'))).frameTree.frame;
          pageReady=await bounded(session.evaluate(frame,()=>!!document.body&&document.readyState!=='loading'))===true;
          if(pageReady){
            // Dismiss platform notices before header discovery: an overlay may
            // cover the store header as well as the promotion tab.
            const dismissed=await bounded(dismissCollectionOverlay(session,{
              active:()=>live&&now()<until,until:Date.now()+Math.max(0,until-now())}));
            if(dismissed){await sleep(Math.min(250,Math.max(0,until-now())));continue;}
            await bounded(session.headerIdentity(false));identity=true;
            if(dataset==='promo'&&!parts.has('today'))await bounded(promotionPage(session,'base_bid',{tab:true,tabSelections:tabs}));
            if(fatalError)throw fatalError;
            if(parts.has(required)&&wanted.every(part=>parts.has(part)))break;
          }
        }catch(e){identity=false;fail(e);if(fatalError)throw fatalError;}
        await sleep(Math.min(250,Math.max(0,until-now())));
      }
      if(fatalError)throw fatalError;
      if(pageReady&&identity&&parts.has(required)){
        // No missing source is replaced by a preceding task or attempt.
        await bounded(session.headerIdentity(false),Math.min(session.deadline,now()+5000));
        if(fatalError)throw fatalError;
        const collection=snapshot(dataset,session.job.expected_store_id,metrics,parts);
        return {collection,identity_evidence:{method:'page_header',observed_store_id:session.job.expected_store_id,
          observed_at:collection.collected_at,parts:collection.parts}};
      }
      last=lastError||Object.assign(Error(pageReady?(identity?'COLLECTION_TIMEOUT':'PAGE_STORE_ID_MISSING'):'DESKTOP_PAGE_LOAD_TIMEOUT'),
        {stage:pageReady?(identity?'response':'identity'):'page'});
    }catch(e){
      last=e;if(fatal.has(e.message))throw e;
    }finally{
      live=false;session.network=null;requests.clear();
      // Reads have deadlines and cannot mutate any later attempt's buffers.
      await Promise.allSettled([...reads]);
    }
    if(now()>=session.deadline-5000&&now()<started+WAIT_MS){
      throw Object.assign(Error('DESKTOP_OPERATION_TIMEOUT'),{stage:session.stage||'page'});
    }
    if(attempt===ATTEMPTS||now()>=session.deadline-5000){
      last.collectionFailure={attempts:attempt,wait_seconds:WAIT_SECONDS.slice(0,attempt),cause_code:/^[A-Z_]{1,64}$/.test(last.message)?last.message:'DESKTOP_PAGE_SCRIPT_FAILED'};
      last.stage=last.stage||session.stage||'response';throw last;
    }
  }
}
