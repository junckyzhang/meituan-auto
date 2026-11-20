import {promotionDOM} from './promotion-dom.mjs';
import {promotionPage} from './promotion-page.mjs';
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const same=(a,b)=>Number.isFinite(a)&&Number.isFinite(b)&&Math.abs(a-b)<.001;

export async function executePromotion(session){
  const readOnly=session.job.kind==='agent.promotion_read',payload=session.job.promotion||{};
  if(!readOnly&&(!['base_bid','daily_budget'].includes(payload.field)||!Number.isFinite(payload.target)||payload.target<=0||payload.target>1000000))throw Error('INVALID_PROMOTION_ACTION');
  await session.headerIdentity();await session.capturePromotionEntry();
  await session.openPromo(false);await session.reload();await session.headerIdentity();
  session.stage='page';
  const field=payload.field||'base_bid';
  const tabSelections=new Set();
  const call=async(action,key=field,target=payload.target)=>{
    await session.active();await session.check();await session.headerIdentity();
    session.stage='page';
    const editor=['editor','set','save'].includes(action);
    const frame=await promotionPage(session,key,{editor,tab:action==='read',tabSelections});
    if(!frame)return {error:editor?'PROMOTION_DIALOG_NOT_FOUND':'PROMOTION_FRAME_NOT_FOUND'};
    return session.evaluate(frame,promotionDOM,{action,field:key,target});
  };
  const waitFor=async(action,predicate,key=field,timeout=30000,optional=false)=>{
    const until=Math.min(session.deadline-10000,Date.now()+timeout);let value;
    do{value=await call(action,key);if(predicate(value))return value;
      if(value?.error&&/AMBIGUOUS|MISMATCH/.test(value.error))throw Error(value.error);
      await sleep(250);
    }while(Date.now()<until);
    if(optional&&!value?.error)return null;
    throw Error(value?.error||'PROMOTION_READBACK_TIMEOUT');
  };
  const initial=await waitFor('read',v=>Number.isFinite(v?.value));
  if(!Number.isFinite(initial?.value))throw Error(initial?.error||'PROMOTION_AMOUNT_INVALID');
  const observed=session.job.expected_store_id;
  const finish=async result=>{
    await session.headerIdentity(false);
    const at=new Date().toISOString().replace(/Z$/,'+00:00');
    return {source_directory:session.job.source_directory,observed_store_id:observed,
      identity_evidence:{method:'page_header',observed_store_id:observed,observed_at:at,parts:[]},
      promotion_result:{...result,verified_at:at}};
  };
  if(readOnly){
    const budget=await waitFor('read',v=>Number.isFinite(v?.value),'daily_budget');
    return finish({base_bid:initial.value,daily_budget:budget.value});
  }
  const before=initial.value,target=payload.target;
  if(same(before,target))return finish({field,before,after:before,target});
  if(payload.expected_before!=null&&!same(before,payload.expected_before))throw Error('PROMOTION_VALUE_CHANGED');
  const opened=await call('open');if(opened?.error)throw Error(opened.error);
  if(!same(opened?.value,before))throw Error('PROMOTION_VALUE_CHANGED');
  const editor=await waitFor('editor',v=>Number.isFinite(v?.value));
  if(!same(editor.value,before))throw Error('PROMOTION_VALUE_CHANGED');
  let last=before;
  for(let attempt=0;attempt<200;attempt++){
    if(same((await call('editor')).value,target))break;
    const change=await call('set');if(change?.error)throw Error(change.error);
    // Wait for each click's rendered amount before issuing another click.
    // Platform steppers can update asynchronously; do not double-click stale UI.
    const changedUntil=Math.min(session.deadline-10000,Date.now()+5000);let current;
    do{
      await sleep(100);current=await call('editor');
      if(current?.error)throw Error(current.error);
      if(Number.isFinite(current?.value)&&!same(current.value,last))break;
    }while(Date.now()<changedUntil);
    if(same(current?.value,target))break;
    if(!Number.isFinite(current?.value)||same(current.value,last))throw Error('PROMOTION_INPUT_MISMATCH');
    // Wrong direction or an unattainable step size must never be saved.
    if((target-last)*(current.value-last)<=0||(target-last)*(target-current.value)<0)throw Error('PROMOTION_AMOUNT_OUT_OF_RANGE');
    last=current.value;
  }
  if(!same((await call('editor')).value,target))throw Error('PROMOTION_INPUT_MISMATCH');
  // A one-use server permit revalidates binding, policy and lease immediately before save.
  await session.active();await session.headerIdentity();await session.authorizeWrite();
  try{
    const saved=await call('save');if(!saved?.submitted)throw Error(saved?.error||'PROMOTION_SAVE_FAILED');
    // Give Save Settings time to dismiss the popup. If it stays open, a fresh
    // readback decides whether saving worked; never click save a second time.
    await waitFor('closed',v=>v?.closed===true,field,5000,true);
    await session.reload();tabSelections.clear();await session.headerIdentity();
    const result=await waitFor('read',v=>same(v?.value,target));
    // Close only after the persisted amount has been verified after reload.
    if((await call('closed'))?.closed!==true){
      const closed=await call('close');
      if(!closed?.closed&&!closed?.closing)throw Error(closed?.error||'PROMOTION_CLOSE_UNAVAILABLE');
      await waitFor('closed',v=>v?.closed===true);
    }
    return await finish({field,before,after:result.value,target});
  }catch{throw Error('PROMOTION_RESULT_UNKNOWN');}
}
