import {merchant,promoDocument} from './policy.mjs';

// Only dismiss visible platform overlays; never submit a business/login dialog.
export function dismissOverlayDOM({until=Date.now()+1000}={}){
  const visible=node=>{
    if(!node||!node.getClientRects().length)return false;
    for(let current=node;current;current=current.parentElement){
      const style=getComputedStyle(current);
      if(style.display==='none'||style.visibility==='hidden'||style.visibility==='collapse')return false;
    }
    return true;
  };
  const caption=node=>(node.textContent||'').replace(/\s/g,'');
  const popup=node=>node.getAttribute('role')==='dialog'||node.getAttribute('aria-modal')==='true'||
    /modal|popup|dialog|overlay|popover|guide|float|advert/i.test(node.getAttribute('class')||'')||
    ['fixed','absolute'].includes(getComputedStyle(node).position);
  const protectedDialog=node=>[...node.querySelectorAll('input,textarea,select,[contenteditable="true"]')].some(visible)||
    /每次进店出价|修改出价|调整出价|设置出价|修改预算|设置预算|调整预算|保存设置|验证码|扫码登录|账号登录|支付密码/.test(node.textContent||'');
  const allowed=/^(我知道了|知道了|暂不体验|不用|暂不使用|不体验|关闭|[xX×✕✖])$/;
  const nodes=[...document.querySelectorAll('button,[role="button"],a,span,div,i,svg')].filter(visible);
  const matches=nodes.filter(node=>allowed.test(caption(node))||
    /^(关闭|关闭弹窗|关闭广告|close)$/i.test(node.getAttribute('aria-label')||node.getAttribute('title')||'')||
    /(?:^|[\s_-])(?:close|dismiss)(?:$|[\s_-])/i.test(node.getAttribute('class')||''));
  for(const node of matches.filter(parent=>!matches.some(child=>child!==parent&&parent.contains(child)))){
    if(Date.now()>=until)return {dismissed:false};
    let container=node.parentElement,blocked=false;
    for(let current=node;current&&current!==document.body;current=current.parentElement){
      if(current.disabled||current.getAttribute('aria-disabled')==='true'||/(?:^|[\s_-])disabled(?:$|[\s_-])/i.test(current.getAttribute('class')||''))blocked=true;
      if(popup(current)&&protectedDialog(current))blocked=true;
    }
    if(blocked)continue;
    while(container&&container!==document.body&&!popup(container))container=container.parentElement;
    if(!container||container===document.body||protectedDialog(container))continue;
    const rect=node.getBoundingClientRect();
    const hit=document.elementFromPoint(rect.left+rect.width/2,rect.top+rect.height/2);
    if(!hit||!(hit===node||node.contains(hit)||hit.contains(node)))continue;
    node.click();return {dismissed:true}; // Rescan after the overlay actually disappears.
  }
  return {dismissed:false};
}

export async function dismissCollectionOverlay(session,{active=()=>true,until=Date.now()+1000}={}){
  for(const frame of await session.frames(true)){
    if(!active())return false;
    if(!merchant(frame.url)&&!promoDocument(frame.url))continue;
    if(session.frameVisible&&!await session.frameVisible(frame))continue;
    await session.check();
    if(!active())return false;
    try{
      const result=await session.evaluate(frame,dismissOverlayDOM,{until});
      if(result?.dismissed)return true;
    }catch(error){
      await session.check();
      if(['STORE_MISMATCH','LOGIN_REQUIRED','DESKTOP_PAGE_CHANGED','DESKTOP_OPERATION_TIMEOUT'].includes(error.message))throw error;
      // A frame may disappear during loading; the next collection poll rescans.
    }
  }
  return false;
}
