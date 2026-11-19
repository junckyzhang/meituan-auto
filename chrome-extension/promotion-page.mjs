import {merchant,promoDocument} from './policy.mjs';
import {promotionDOM} from './promotion-dom.mjs';

// URL establishes a trusted document; visible field content selects the page.
// An empty shell, hidden old iframe or iframe whose route changed cannot win
// merely by having the first matching URL.
export async function promotionPage(session,field,{editor=false,tab=false,tabSelections=new Set()}={}){
  const matches=[],tabs=[];
  for(const frame of await session.frames(true)){
    if(!merchant(frame.url)&&!promoDocument(frame.url))continue;
    if(session.frameVisible&&!await session.frameVisible(frame))continue;
    let probe;
    try{probe=await session.evaluate(frame,promotionDOM,{action:'probe',field});}
    catch(error){
      await session.check();
      if(['STORE_MISMATCH','LOGIN_REQUIRED','DESKTOP_PAGE_CHANGED','DESKTOP_OPERATION_TIMEOUT'].includes(error.message))throw error;
      continue; // A document can detach during SPA loading; rescan on the next poll.
    }
    const count=editor?probe?.dialogs:probe?.rows;
    if(count>1)throw Error(editor?'PROMOTION_DIALOG_AMBIGUOUS':'PROMOTION_ENTRY_AMBIGUOUS');
    if(count===1)matches.push(frame);
    if(probe?.tab===1)tabs.push(frame);
    else if(probe?.tab>1&&tab)throw Error('PROMOTION_ENTRY_AMBIGUOUS');
  }
  if(matches.length>1)throw Error('PROMOTION_ENTRY_AMBIGUOUS');
  if(matches.length===1)return matches[0];
  if(tab){
    if(tabs.length>1)throw Error('PROMOTION_ENTRY_AMBIGUOUS');
    if(tabs.length===1){
      const key=tabs[0].id+':'+(tabs[0].loaderId||'');
      if(tabSelections.has(key))return null;
      await session.headerIdentity();
      const selected=await session.evaluate(tabs[0],promotionDOM,{action:'tab',field});
      if(selected?.ok)tabSelections.add(key);
      if(selected?.error&&selected.error.includes('AMBIGUOUS'))throw Error(selected.error);
    }
  }
  return null;
}
