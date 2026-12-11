import {storeDetailIds} from './store-details.mjs';
import {STORE_DETAILS} from './policy.mjs';
import {collectOrders} from './orders.mjs';
import {collectProducts} from './products.mjs';
import {executePromotion} from './promotion-write.mjs';
import {promotionDOM} from './promotion-dom.mjs';
import {merchant,TRAFFIC,responsePart,parsePart,snapshot,loginPage,promoPage,promoShellUrl,promoDocument} from './policy.mjs';
import {promotionEntryStore} from './promotion-entry.mjs';
import {pageRouteError} from './route-error.mjs';
import {promoEntry,promoLinks} from './dom.mjs';
import {pageIdentityRegion} from './identity-region.mjs';
import {collectReady} from './collection-ready.mjs';

const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
export class DesktopSession{
  constructor(tabId,job,active,saveRegion=async()=>{}){this.tabId=tabId;this.job=job;this.active=active;this.saveRegion=saveRegion;this.region=job.identity_region||null;this.deadline=Date.now()+job.duration_seconds*1000;this.sessions=new Set();this.pending=new Set();this.attached=false;this.stopped=false;this.network=null;this.setupError=null;this.stage='profile';this.promotionEntry=promotionEntryStore(globalThis.chrome||{},job.expected_store_id,tabId);}
  source(sessionId){return sessionId?{tabId:this.tabId,sessionId}:{tabId:this.tabId};}
  async check(){
    if(this.stopped||Date.now()>this.deadline)throw Error('DESKTOP_OPERATION_TIMEOUT');
    if(this.setupError)throw this.setupError;
    const tab=await chrome.tabs.get(this.tabId);
    if(loginPage(tab.url))throw Error('LOGIN_REQUIRED');
    if(tab.incognito||!merchant(tab.url))throw Error('DESKTOP_PAGE_CHANGED');
  }
  async send(method,params={},sessionId){await this.check();return chrome.debugger.sendCommand(this.source(sessionId),method,params);}
  track(promise){this.pending.add(promise);promise.catch(e=>{this.setupError=e;}).finally(()=>this.pending.delete(promise));}
  async attach(){
    await this.check();
    this.onEvent=(source,method,params)=>{
      if(source.tabId!==this.tabId||this.stopped)return;
      if(method==='Target.attachedToTarget'&&params.targetInfo.type==='iframe'){
        this.sessions.add(params.sessionId);
        this.track((async()=>{await this.send('Page.enable',{},params.sessionId);await this.send('Network.enable',{},params.sessionId);await this.send('Network.setCacheDisabled',{cacheDisabled:true},params.sessionId);await this.send('Target.setAutoAttach',{autoAttach:true,waitForDebuggerOnStart:false,flatten:true},params.sessionId);})());
      }
      if(method==='Target.detachedFromTarget')this.sessions.delete(params.sessionId);
      if(this.network)this.network(source,method,params);
    };
    this.onDetach=source=>{if(source.tabId===this.tabId)this.stopped=true;};
    chrome.debugger.onEvent.addListener(this.onEvent);chrome.debugger.onDetach.addListener(this.onDetach);
    try{await chrome.debugger.attach({tabId:this.tabId},'1.3');this.attached=true;}
    catch{throw Error('DESKTOP_DEBUGGER_UNAVAILABLE');}
    await this.send('Page.enable');await this.send('Network.enable');
    await this.send('Network.setCacheDisabled',{cacheDisabled:true});
    await this.send('Target.setAutoAttach',{autoAttach:true,waitForDebuggerOnStart:false,flatten:true});
  }
  async frames(includePromo=false,includeRouteErrors=false,includeAll=false){
    const root=(await this.send('Page.getFrameTree')).frameTree;
    const entries=new Map();
    const add=(tree,sessionId,parentId)=>{
      if(!tree)return;
      const previous=entries.get(tree.frame.id);
      entries.set(tree.frame.id,{...previous,...tree.frame,
        parentId:tree.frame.parentId||parentId||previous?.parentId,sessionId});
      for(const child of tree.childFrames||[])add(child,sessionId,tree.frame.id);
    };
    add(root);
    for(const sessionId of this.sessions){try{add((await this.send('Page.getFrameTree',{},sessionId)).frameTree,sessionId);}catch{/* a navigated child may already be detached */}}
    return [...entries.values()].filter(f=>includeAll||merchant(f.url)||(includePromo&&promoDocument(f.url))||
      (includeRouteErrors&&/^https:\/\/s3plus\.vip\.sankuai\.com\//.test(f.url)));
  }
  async frameVisible(frame){
    const frames=await this.frames(true,false,true);let current=frame;
    while(current.parentId){
      const parent=frames.find(f=>f.id===current.parentId);
      if(!parent)return false;
      try{
        const owner=await this.send('DOM.getFrameOwner',{frameId:current.id},parent.sessionId);
        const {model}=await this.send('DOM.getBoxModel',{backendNodeId:owner.backendNodeId},parent.sessionId);
        if(!model||model.width<=0||model.height<=0)return false;
        const {object}=await this.send('DOM.resolveNode',{backendNodeId:owner.backendNodeId},parent.sessionId);
        try{
          const shown=await this.send('Runtime.callFunctionOn',{objectId:object.objectId,returnByValue:true,
            functionDeclaration:'function(){ const s=getComputedStyle(this); return s.visibility!=="hidden" && s.visibility!=="collapse" && s.display!=="none"; }'},parent.sessionId);
          if(shown.result?.value!==true)return false;
        }finally{await this.send('Runtime.releaseObject',{objectId:object.objectId},parent.sessionId).catch(()=>{});}
      }catch{await this.check();return false;}
      current=parent;
    }
    return true;
  }
  async assertPageRoute(){
    for(const frame of await this.frames(false,true)){
      if(await this.evaluate(frame,pageRouteError)==='MERCHANT_ROUTE_NOT_FOUND'){
        const error=Error('MERCHANT_ROUTE_NOT_FOUND');error.stage='page';throw error;
      }
    }
  }
  async evaluate(frame,fn,arg){
    const {executionContextId}=await this.send('Page.createIsolatedWorld',{frameId:frame.id,worldName:'meituan-workbench'},frame.sessionId);
    const expression=`(${fn.toString()})(${JSON.stringify(arg??null)})`;
    const result=await this.send('Runtime.evaluate',{expression,contextId:executionContextId,returnByValue:true,awaitPromise:true},frame.sessionId);
    if(result.exceptionDetails){
      const error=Error(fn===pageIdentityRegion?'PAGE_STORE_READ_FAILED':'DESKTOP_PAGE_SCRIPT_FAILED');
      error.stage=fn===pageIdentityRegion?'identity':this.stage;
      throw error;
    }
    return result.result?.value;
  }
  async headerIdentity(wait=true){
    if(this.job.kind.startsWith('agent.collect_')){
      await this.check();
      await this.assertPageRoute();
      return this.job.expected_store_id;
    }
    this.stage='identity';
    const until=Math.min(this.deadline,Date.now()+(wait?10000:0));
    do{
      await this.check();
      await this.assertPageRoute();
      const frame=(await this.send('Page.getFrameTree')).frameTree.frame;
      if(!merchant(frame.url))throw Error('DESKTOP_PAGE_CHANGED');
      const locating=!this.region;
      const result=await this.evaluate(frame,pageIdentityRegion,locating?
        {action:'locate',expected:this.job.expected_store_id,silent:true}:{action:'read',rule:this.region});
      const ids=result?.ids||[];
      const diagnostic={expected_store_id:this.job.expected_store_id,part:'header',candidates:ids.slice(0,16).map(value=>({source:'page_header',field:'store_id',value}))};
      const fail=code=>{const error=Error(code);error.stage='identity';error.identityDiagnostic=diagnostic;throw error;};
      if(result?.changed)fail('PAGE_STORE_CHANGED');
      if(result?.error){
        if(result.error==='PAGE_STORE_REGION_INVALID'&&!locating){
          // A page change can move the store header. Rediscover automatically;
          // a previously observed store switch above still stops this task.
          this.region=null;await this.evaluate(frame,pageIdentityRegion,{action:'dispose'});continue;
        }
        if(['PAGE_STORE_REGION_NOT_FOUND','PAGE_STORE_REGION_INVALID'].includes(result.error)&&Date.now()<until){await sleep(200);continue;}
        fail(result.error);
      }
      if(ids.length>1)fail('PAGE_STORE_ID_AMBIGUOUS');
      if(ids.length===1){
        if(ids[0]!==this.job.expected_store_id)fail('STORE_MISMATCH');
        if(locating){
          if(!result.rule)fail('PAGE_STORE_REGION_INVALID');
          this.region=result.rule;await this.saveRegion(result.rule);
          // Start observing this position immediately after first-time discovery.
          continue;
        }
        return ids[0];
      }
      if(Date.now()>=until)fail('PAGE_STORE_ID_MISSING');
      await sleep(200);
    }while(true);
  }
  async verifyStoreDetails(){
    this.stage='identity';
    const until=Math.min(this.deadline,Date.now()+30000);
    do {
      await this.check();
      if((await chrome.tabs.get(this.tabId)).url!==STORE_DETAILS)throw Error('DESKTOP_PAGE_CHANGED');
      const ids=new Set();
      for(const frame of await this.frames()){
        if(frame.parentId && !await this.frameVisible(frame))continue;
        // Extract inside the frame so only matching identifiers leave the page.
        const values=await this.evaluate(frame,storeDetailIds);
        for(const id of values)ids.add(id);
      }
      if(ids.size>1)throw Error('PAGE_STORE_ID_AMBIGUOUS');
      if(ids.size===1){
        const [observed]=ids;
        await this.active();
        if((await chrome.tabs.get(this.tabId)).url!==STORE_DETAILS)throw Error('DESKTOP_PAGE_CHANGED');
        return {source_directory:this.job.source_directory,observed_store_id:observed,
          identity_evidence:{method:'store_details',observed_store_id:observed,observed_at:new Date().toISOString(),parts:[]}};
      }
      await sleep(250);
    }while(Date.now()<until);
    throw Error('PAGE_STORE_ID_MISSING');
  }
  async reload(){
    const previous=(await this.send('Page.getFrameTree')).frameTree.frame.loaderId;
    await this.send('Page.reload',{ignoreCache:true});
    const until=Math.min(this.deadline,Date.now()+30000);
    do{
      await this.check();
      try{
        const frame=(await this.send('Page.getFrameTree')).frameTree.frame;
        if(frame.loaderId!==previous&&await this.evaluate(frame,()=>!!document.body))return;
      }catch{await this.check();}
      await sleep(200);
    }while(Date.now()<until);
    throw Error('DESKTOP_PAGE_LOAD_TIMEOUT');
  }
  async navigate(url){
    await this.check();
    if(!merchant(url))throw Error('DESKTOP_PAGE_CHANGED');
    await chrome.tabs.update(this.tabId,{url});
    // Do not wait for every image/ad/long-lived request to finish.
    const until=Math.min(this.deadline,Date.now()+30000);
    do{await this.check();const tab=await chrome.tabs.get(this.tabId);
      if(tab.url===url){try{const frames=await this.frames(),main=frames.find(f=>!f.parentId);if(main&&await this.evaluate(main,()=>!!document.body))return;}catch{}}
      await sleep(250);
    }while(Date.now()<until);
    throw Error('DESKTOP_PAGE_LOAD_TIMEOUT');
  }
  async collect(dataset){
    const observed=await this.headerIdentity();
    this.stage='response';
    const wanted=dataset==='traffic'?['funnel']:['today','plans','orient'];
    const requests=new Map(),parts=new Set(),metrics={},reads=new Set(),failed=new Set();let error=null,lastTrafficError=null;
    const fail=(record,e)=>{
      // The page can issue preliminary/segmented funnels before its total data.
      // Keep waiting for one complete total response; never combine partial ones.
      if(record.part==='funnel'&&['TRAFFIC_TOTAL_MISSING','TRAFFIC_METRIC_MISSING'].includes(e.message)){
        lastTrafficError=e;return;
      }
      // Optional pricing/targeting failures must not discard valid spending.
      // Identity, authentication and stale-response failures remain fatal.
      if(['plans','orient'].includes(record.part)&&['MERCHANT_HTTP_ERROR','MERCHANT_RESPONSE_INVALID'].includes(e.message))failed.add(record.part);
      else error=e;
    };
    const read=async(source,requestId,record)=>{
      let stage='response';
      try{
        if([401,403].includes(record.status))throw Error('LOGIN_REQUIRED');
        if(record.status!==200)throw Error('MERCHANT_HTTP_ERROR');
        const bodyResult=await this.send('Network.getResponseBody',{requestId},source.sessionId);
        if(bodyResult.body.length>2000000)throw Error('MERCHANT_RESPONSE_INVALID');
        let body;
        try{body=JSON.parse(bodyResult.base64Encoded?new TextDecoder().decode(Uint8Array.from(atob(bodyResult.body),c=>c.charCodeAt(0))):bodyResult.body);}
        catch{throw Error('MERCHANT_RESPONSE_INVALID');}
        if([401,403,'401','403'].includes(body?.code))throw Error('LOGIN_REQUIRED');
        stage='identity';this.stage=stage;
        await this.headerIdentity();
        stage='metrics';this.stage=stage;
        if(!parts.has(record.part)){Object.assign(metrics,parsePart(record.part,body));parts.add(record.part);}
      }catch(e){e.stage=e.stage||stage;fail(record,e);}
    };
    const onNetwork=(source,method,p)=>{
      const key=(source.sessionId||'main')+':'+p.requestId;
      if(method==='Network.requestWillBeSent'){
        const part=responsePart(p.request.url);
        if(!wanted.includes(part)){requests.delete(key);return;}
        if(requests.size>100){error=Error('MERCHANT_RESPONSE_INVALID');return;}
        requests.set(key,{part,url:p.request.url});
      }
      const record=requests.get(key);if(!record)return;
      if(method==='Network.requestServedFromCache'){requests.delete(key);error=Error('RESPONSE_IDENTITY_STALE');return;}
      if(method==='Network.responseReceived'){
        if(p.response.fromDiskCache||p.response.fromServiceWorker||p.response.fromPrefetchCache){requests.delete(key);error=Error('RESPONSE_IDENTITY_STALE');return;}
        if(responsePart(p.response.url)!==record.part){error=Error('MERCHANT_RESPONSE_INVALID');return;}
        record.url=p.response.url;record.status=p.response.status;
      }
      if(method==='Network.loadingFinished'){
        requests.delete(key);const pending=read(source,p.requestId,record);reads.add(pending);pending.finally(()=>reads.delete(pending));
      }
      if(method==='Network.loadingFailed'){requests.delete(key);fail(record,Error('MERCHANT_HTTP_ERROR'));}
    };
    try{
      if(dataset==='traffic'){
        if((await chrome.tabs.get(this.tabId)).url!==TRAFFIC)await this.navigate(TRAFFIC);
      }
      else await this.openPromo(false);
      await this.headerIdentity();
      // A hash navigation can show cached SPA counters. Only accept responses
      // from a fresh reload, for both manual and scheduled commands.
      this.network=onNetwork;
      await this.reload();
      const until=Math.min(this.deadline-35000,Date.now()+60000);
      const tabAfter=Date.now()+1000;let tabSelected=false;
      while(Date.now()<until&&!error&&!wanted.every(k=>parts.has(k)||failed.has(k))){
        await this.headerIdentity();
        // A restored promotion page can open on another tab after refresh.
        // Activate only its unique exposure/entry tab, once, with listeners live.
        if(dataset==='promo'&&!tabSelected&&Date.now()>=tabAfter&&(!parts.has('today')||!parts.has('plans'))){
          const frames=(await this.frames(true)).filter(f=>f.parentId&&promoPage(f.url));
          if(frames.length>1)throw Error('PROMO_ENTRY_AMBIGUOUS');
          if(frames.length===1){
            const selected=await this.evaluate(frames[0],promotionDOM,{action:'tab',field:'base_bid'});
            tabSelected=selected?.ok===true;
          }
        }
        await sleep(200);
      }
    }finally{this.network=null;await Promise.all([...reads]);}
    if(error)throw error;
    if(!parts.has(dataset==='traffic'?'funnel':'today')){if(lastTrafficError)throw lastTrafficError;this.stage='response';throw Error('COLLECTION_TIMEOUT');}
    await this.headerIdentity();
    this.stage='metrics';
    const collection=snapshot(dataset,observed,metrics,parts);
    return {collection,identity_evidence:{method:'profile_binding',observed_store_id:observed,observed_at:collection.collected_at,parts:collection.parts}};
  }
  async openPromo(refresh=true){
    this.stage='page';
    const tab=await chrome.tabs.get(this.tabId);
    if(promoPage(tab.url)){await this.promotionEntry.save(tab.url);if(refresh)await this.reload();return;}
    const bound=await this.promotionEntry.load(tab.url);
    if(bound){await this.headerIdentity();this.stage='page';await this.navigate(bound);await this.headerIdentity();await this.promotionEntry.save(bound);return;}
    const frames=await this.frames(true);
    // A shell can retain a hidden promotion iframe after changing views.
    // Resolve its route and navigate the main tab, instead of reloading traffic.
    const embedded=new Set(frames.filter(frame=>promoPage(frame.url)).map(frame=>promoShellUrl(frame.url,tab.url)).filter(Boolean));
    if(embedded.size>1)throw Error('PROMO_ENTRY_AMBIGUOUS');
    if(embedded.size===1){await this.headerIdentity();this.stage='page';await this.navigate([...embedded][0]);await this.headerIdentity();return;}
    const enter=async()=>{
      const current=(await chrome.tabs.get(this.tabId)).url,targets=new Set(),textMatches=[];
      for(const frame of await this.frames()){
        const urls=await this.evaluate(frame,promoLinks);
        if(!Array.isArray(urls)||urls.length>16)throw Error('PROMO_ENTRY_AMBIGUOUS');
        for(const url of urls){const target=promoShellUrl(url,current);if(target)targets.add(target);}
        const count=await this.evaluate(frame,promoEntry,false);
        if(count>1)textMatches.push(frame,frame);else if(count===1)textMatches.push(frame);
      }
      if(targets.size>1)throw Error('PROMO_ENTRY_AMBIGUOUS');
      if(targets.size===1){await this.headerIdentity();this.stage='page';await this.navigate([...targets][0]);return true;}
      if(textMatches.length>1)throw Error('PROMO_ENTRY_AMBIGUOUS');
      if(textMatches.length===1){
        await this.headerIdentity();this.stage='page';
        if(await this.evaluate(textMatches[0],promoEntry,true)!==1)throw Error('PROMO_ENTRY_UNAVAILABLE');
        return true;
      }
      return false;
    };
    if(await enter())return;
    // Wait for the current shell's menu; never guess an obsolete home route.
    const until=Math.min(this.deadline-35000,Date.now()+8000);
    do{await this.assertPageRoute();if(await enter())return;if(Date.now()>=until)break;await sleep(250);}while(true);
    throw Error('PROMO_ENTRY_UNAVAILABLE');
  }
  async capturePromotionEntry(){
    // Called only after the selected page's displayed store ID was verified.
    const current=(await chrome.tabs.get(this.tabId)).url;
    if(promoPage(current)){await this.promotionEntry.save(current);return;}
    // Background frames in the traffic shell must not replace a verified binding.
    if(await this.promotionEntry.load(current))return;
    const candidates=new Set();
    for(const frame of await this.frames(true)){
      if(promoPage(frame.url)){const url=promoShellUrl(frame.url,current);if(url)candidates.add(url);}
      if(!merchant(frame.url))continue;
      const links=await this.evaluate(frame,promoLinks);
      if(!Array.isArray(links)||links.length>16)continue;
      for(const link of links){const url=promoShellUrl(link,current);if(url)candidates.add(url);}
    }
    // Ambiguous links cannot replace a previously bound target.
    if(candidates.size===1)await this.promotionEntry.save([...candidates][0]);
  }
  async collectKeepingPromo(dataset){
    await this.headerIdentity();
    await this.capturePromotionEntry();
    // Finish and commit traffic independently. The following promotion task
    // installs response listeners, then navigates straight to the bound URL.
    const result=await (dataset==='products'?collectProducts(this):this.collect(dataset));
    if(dataset==='promo')await this.capturePromotionEntry();
    return result;
  }
  async run(){
    let pulse;
    try{
      await this.attach();
      pulse=setInterval(()=>{this.active().catch(()=>{this.stopped=true;});},3000);
      this.stage='page';
      const tab=await chrome.tabs.get(this.tabId);
      await chrome.windows.update(tab.windowId,{focused:true});await chrome.tabs.update(this.tabId,{active:true});
      if(this.job.kind==='login')return {source_directory:this.job.source_directory};
      if(this.job.kind==='verify'){await this.reload();return await this.verifyStoreDetails();}
      if(this.job.kind==='agent.collect_orders'){
        const result=await collectOrders(this);
        return {...result,source_directory:this.job.source_directory,observed_store_id:result.identity_evidence.observed_store_id};
      }
      if(this.job.automatic_navigation&&['agent.collect_traffic','agent.collect_promo'].includes(this.job.kind)){
        const {collection,identity_evidence}=await collectReady(this,this.job.kind.slice('agent.collect_'.length));
        // Route caching is optional; a cache failure must not discard collected data.
        let cacheTimer;
        try{await Promise.race([this.capturePromotionEntry(),new Promise(resolve=>{cacheTimer=setTimeout(resolve,3000);})]);}
        catch{/* The next task can rediscover the store's promotion entry. */}
        finally{clearTimeout(cacheTimer);}
        return {source_directory:this.job.source_directory,observed_store_id:identity_evidence.observed_store_id,collection,identity_evidence};
      }
      // Start from the requested document, even if a previous SPA route failed.
      // Collection below installs listeners before its own fresh sample reload.
      if(this.job.automatic_navigation)await this.reload();
      this.stage='identity';
      const frame=(await this.send('Page.getFrameTree')).frameTree.frame;
      if(!this.job.kind.startsWith('agent.collect_'))await this.evaluate(frame,pageIdentityRegion,{action:'dispose'});
      if(['agent.promotion_write','agent.promotion_read'].includes(this.job.kind))return await executePromotion(this);
      if(!this.job.kind.startsWith('agent.collect_')){
        const observed=await this.headerIdentity();
        await this.active();await this.check();
        await this.headerIdentity(false);
        await this.capturePromotionEntry();
        return {source_directory:this.job.source_directory,observed_store_id:observed,
          identity_evidence:{method:'page_header',observed_store_id:observed,observed_at:new Date().toISOString().replace(/Z$/,'+00:00'),parts:[]}};
      }
      const dataset=this.job.kind.slice('agent.collect_'.length);
      const {collection,identity_evidence}=await this.collectKeepingPromo(dataset);
      const result={source_directory:this.job.source_directory,
        observed_store_id:identity_evidence.observed_store_id,identity_evidence};
      if(this.job.kind.startsWith('agent.collect_'))result.collection=collection;
      await this.active();await this.check();return result;
    }catch(error){
      if(['STORE_MISMATCH','PAGE_STORE_CHANGED','LOGIN_REQUIRED','MERCHANT_ROUTE_NOT_FOUND'].includes(error.message))await this.promotionEntry.clear().catch(()=>{});
      error.stage=error.stage||this.stage;throw error;
    }finally{
      clearInterval(pulse);await this.close();
    }
  }
  async close(){
      this.network=null;
      // Detach only. User tabs and windows stay open, including failure cases.
      if(this.attached){
        try{if(this.region&&!this.job.kind.startsWith('agent.collect_')){const frame=(await this.send('Page.getFrameTree')).frameTree.frame;await this.evaluate(frame,pageIdentityRegion,{action:'dispose'});}}catch{/* document may have navigated or detached */}
        for(const sessionId of [undefined,...this.sessions])await chrome.debugger.sendCommand(this.source(sessionId),'Network.setCacheDisabled',{cacheDisabled:false}).catch(()=>{});
      }
      if(this.onEvent)chrome.debugger.onEvent.removeListener(this.onEvent);
      if(this.onDetach)chrome.debugger.onDetach.removeListener(this.onDetach);
      if(this.attached)await chrome.debugger.detach({tabId:this.tabId}).catch(()=>{});
      this.stopped=true;
  }
}
