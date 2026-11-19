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
  const waitFor=async(action,predicate,key=field)=>{
    const until=Math.min(session.deadline-10000,Date.now()+30000);let value;
    do{value=await call(action,key);if(predicate(value))return value;
      if(value?.error&&/AMBIGUOUS|MISMATCH/.test(value.error))throw Error(value.error);
      await sleep(250);
    }while(Date.now()<until);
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
    await sleep(100);
    const current=await call('editor');if(current?.error)throw Error(current.error);
    if(same(current.value,target))break;
    if(!Number.isFinite(current.value)||Math.abs(current.value-target)>=Math.abs(last-target))throw Error('PROMOTION_INPUT_MISMATCH');
    last=current.value;
  }
  if(!same((await call('editor')).value,target))throw Error('PROMOTION_INPUT_MISMATCH');
  // A one-use server permit revalidates binding, policy and lease immediately before save.
  await session.active();await session.headerIdentity();await session.authorizeWrite();
  try{
    const saved=await call('save');if(!saved?.submitted)throw Error(saved?.error||'PROMOTION_SAVE_FAILED');
    await waitFor('closed',v=>v?.closed===true);
    await session.reload();tabSelections.clear();await session.headerIdentity();
    const result=await waitFor('read',v=>same(v?.value,target));
    return await finish({field,before,after:result.value,target});
  }catch{throw Error('PROMOTION_RESULT_UNKNOWN');}
}
