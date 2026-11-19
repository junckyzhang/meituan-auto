// Runs in a promotion document (shell or iframe), scoped by visible field labels.
export function promotionDOM({action,field,target}){
  const visible=n=>!!n&&n.getClientRects().length>0&&getComputedStyle(n).visibility!=='hidden'&&getComputedStyle(n).display!=='none';
  const unique=items=>[...new Set(items)];
  const label=field==='base_bid'?'推广出价':field==='daily_budget'?'每日预算':null;
  if(!label)throw Error('INVALID_PROMOTION_ACTION');
  const leaves=(root,text)=>[...root.querySelectorAll('*')].filter(n=>visible(n)&&!n.children.length&&n.textContent.trim()===text);
  const money=text=>{
    const match=String(text).replace(/[\s,]/g,'').match(/^(?:¥|￥)?(\d+(?:\.\d{1,2})?)(?:元(?:\/天)?)?[>›❯＞]?$/);
    return match&&Number(match[1])>0?Number(match[1]):null;
  };
  const normalized=n=>n.textContent.replace(/\s/g,'');
  const labelled=(n,text)=>normalized(n)===text||normalized(n).startsWith(text)&&money(normalized(n).slice(text.length).replace(/^[:：]/,''))!==null;
  const labels=(root,text)=>[...root.querySelectorAll('*')].filter(n=>visible(n)&&labelled(n,text)&&
    ![...n.querySelectorAll('*')].some(child=>visible(child)&&labelled(child,text)));
  const arrowControls=node=>{
    const arrows=[...node.querySelectorAll('button,[role="button"],a,i,svg,span,div')].filter(n=>visible(n)&&
      (/^[>›❯＞]$/.test(n.textContent.trim())||/arrow.*right|right.*arrow|chevron.*right/i.test(n.getAttribute('class')||'')));
    return arrows.filter(n=>!arrows.some(other=>other!==n&&other.contains(n)));
  };
  const rows=()=>{
    const result=[];
    for(const node of labels(document,label)){
      let parent=node,fallback=null;
      for(let i=0;i<6&&parent;i++,parent=parent.parentElement){
        if(parent===document.body)break;
        // Do not escape into a card containing both settings or an editor.
        if(labels(parent,field==='base_bid'?'每日预算':'推广出价').length||[...parent.querySelectorAll('input')].some(visible))break;
        const controls=[...parent.querySelectorAll('.daily-budget-right-new')].filter(visible);
        const value=money(normalized(parent).replace(label,'').replace(/^[:：]/,''));
        if(value!==null){
          const arrows=arrowControls(parent);
          fallback={node:parent,control:controls.length===1?controls[0]:arrows.length===1?arrows[0]:null,value};
          if(fallback.control||arrows.length>1)break;
        }
      }
      if(fallback&&!result.some(row=>row.node===fallback.node))result.push(fallback);
    }
    return result;
  };
  const saveNodes=root=>[...root.querySelectorAll('button,[role="button"],input[type="submit"]')].filter(n=>visible(n)&&
    /^(保存|确定|确认|确认修改|确定修改|保存设置)$/.test((n.textContent||n.value||'').trim()));
  const dialogSelector='[role="dialog"],[aria-modal="true"],.isomor-popup,.roo-modal,.roo-dialog,.isomor-popup-content,.roo-popup,.roo-modal-content,.ant-modal-content,.el-dialog';
  const titles=field==='base_bid'?[label,'修改出价','设置出价','调整出价']:[label,'修改预算','设置预算','调整预算'];
  const dialogs=()=>{
    let nodes=unique([...document.querySelectorAll(dialogSelector)].filter(n=>visible(n)&&
      titles.some(title=>n.textContent.includes(title))&&[...n.querySelectorAll('input')].some(visible)));
    // Keep the footer with the editor when content and save are siblings.
    const withSave=nodes.filter(n=>saveNodes(n).length);if(withSave.length)nodes=withSave;
    return nodes.filter(n=>!nodes.some(child=>child!==n&&n.contains(child)));
  };
  if(action==='probe')return {rows:rows().length,dialogs:dialogs().length,tab:leaves(document,'曝光进店').length};
  if(action==='tab'){
    const nodes=leaves(document,'曝光进店');
    if(nodes.length!==1)return {error:'PROMOTION_TAB_UNAVAILABLE'};
    nodes[0].click();return {ok:true};
  }
  if(action==='read'||action==='open'){
    const candidates=rows();
    if(candidates.length!==1)return {error:candidates.length?'PROMOTION_ENTRY_AMBIGUOUS':'PROMOTION_FIELD_NOT_FOUND'};
    const row=candidates[0];
    if(action==='open'){
      let control=row.control;
      if(!control){
        const top=arrowControls(row.node);
        if(top.length!==1)return {error:'PROMOTION_EDIT_UNAVAILABLE'};
        control=top[0];
      }
      control.click();
    }
    return {value:row.value};
  }
  const candidates=dialogs();
  if(action==='closed')return {closed:candidates.length===0};
  if(candidates.length!==1)return {error:candidates.length?'PROMOTION_DIALOG_AMBIGUOUS':'PROMOTION_DIALOG_NOT_FOUND'};
  const dialog=candidates[0],inputs=[...dialog.querySelectorAll('input')].filter(n=>visible(n)&&!n.disabled&&
    !['hidden','button','submit','reset','checkbox','radio'].includes(n.type));
  if(inputs.length!==1)return {error:'PROMOTION_INPUT_AMBIGUOUS'};
  const input=inputs[0],value=money(input.value);
  if(value===null)return {error:'PROMOTION_AMOUNT_INVALID'};
  if(action==='editor')return {value};
  if(action==='set'){
    if(!Number.isFinite(target)||target<=0||target>1000000)return {error:'PROMOTION_AMOUNT_INVALID'};
    const direction=target>value?'side-r':'side-l';
    const buttons=[...dialog.querySelectorAll('[class*="isomor-stepper-plus-'+direction+'"]')]
      .filter(n=>visible(n)&&!n.className.includes('wrapper')&&!n.disabled&&!n.className.includes('disabled'));
    // Editable amount fields accept direct entry. Only readonly legacy editors
    // use their stepper controls.
    if(input.readOnly){
      if(buttons.length!==1)return {error:'PROMOTION_STEPPER_UNAVAILABLE'};
      buttons[0].click();return {stepped:true,value};
    }
    const min=Number(input.min),max=Number(input.max);
    if(input.min&&target<min||input.max&&target>max)return {error:'PROMOTION_AMOUNT_OUT_OF_RANGE'};
    input.focus?.();
    const setter=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;
    setter.call(input,target.toFixed(2));input.dispatchEvent(new Event('input',{bubbles:true}));input.dispatchEvent(new Event('change',{bubbles:true}));input.blur();
    return {set:true};
  }
  if(action==='save'){
    if(Math.abs(value-target)>.001)return {error:'PROMOTION_INPUT_MISMATCH'};
    const buttons=saveNodes(dialog).filter(n=>!n.disabled&&n.getAttribute('aria-disabled')!=='true');
    if(buttons.length!==1)return {error:'PROMOTION_SAVE_AMBIGUOUS'};
    buttons[0].click();return {submitted:true};
  }
  return {error:'INVALID_PROMOTION_ACTION'};
}
