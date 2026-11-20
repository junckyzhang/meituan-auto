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
  const saveNodes=root=>{
    const matches=[...root.querySelectorAll('button,[role="button"],input[type="submit"],a,div,span')].filter(n=>visible(n)&&
      /^(保存|确定|确认|确认修改|确定修改|保存设置)$/.test((n.textContent||n.value||'').replace(/\s/g,'')));
    // Click the innermost label; its click bubbles to the actual control,
    // without accidentally selecting a surrounding footer with identical text.
    return matches.filter(n=>!matches.some(child=>child!==n&&n.contains(child)));
  };
  const enabled=n=>{
    for(let current=n;current&&current!==document.body;current=current.parentElement){
      if(current.disabled||current.getAttribute('aria-disabled')==='true'||
        /(?:^|[\s_-])disabled(?:$|[\s_-])/i.test(current.getAttribute('class')||''))return false;
    }
    return true;
  };
  const stepButtons=(root,direction)=>{
    const side=direction>0?'side-r':'side-l';
    const symbol=direction>0?/^[+＋]$/:/^[-−－﹣–]$/;
    const description=direction>0?/^(增加|加价|加|increase|plus)$/i:/^(减少|降价|减|decrease|minus)$/i;
    const matches=[...root.querySelectorAll('button,[role="button"],a,i,svg,span,div')].filter(n=>visible(n)&&
      (symbol.test(n.textContent.trim())||description.test(n.getAttribute('aria-label')||n.getAttribute('title')||'')||
       (n.getAttribute('class')||'').includes('isomor-stepper-plus-'+side)));
    return matches.filter(n=>!matches.some(child=>child!==n&&n.contains(child)));
  };
  const amounts=root=>{
    const inputs=[...root.querySelectorAll('input')].filter(n=>visible(n)&&
      !['hidden','button','submit','reset','checkbox','radio'].includes(n.type));
    // Prefer the displayed amount input, including readonly/disabled steppers.
    if(inputs.length)return inputs.map(node=>({node,value:money(node.value)}));
    return [...root.querySelectorAll('*')].filter(n=>visible(n)&&!n.children.length&&money(n.textContent)!==null)
      .map(node=>({node,value:money(node.textContent)}));
  };
  const steppers=root=>{
    const found=[];
    for(const minus of stepButtons(root,-1)){
      let node=minus.parentElement;
      for(let depth=0;node&&depth<6;depth++,node=node.parentElement){
        const left=stepButtons(node,-1),right=stepButtons(node,1),values=amounts(node);
        if(left.length===1&&right.length===1&&values.length){
          if(!found.some(item=>item.node===node))found.push({node,left:left[0],right:right[0],values});
          break;
        }
        if(node===root)break;
      }
    }
    return found;
  };
  const dialogSelector='[role="dialog"],[aria-modal="true"],.isomor-popup,.roo-modal,.roo-dialog,.isomor-popup-content,.roo-popup,.roo-modal-content,.ant-modal-content,.el-dialog';
  const titles=field==='base_bid'?[label,'每次进店出价','修改出价','设置出价','调整出价']:[label,'修改预算','设置预算','调整预算'];
  const dialogs=(requireInput=true)=>{
    let nodes=unique([...document.querySelectorAll(dialogSelector)].filter(n=>visible(n)&&
      titles.some(title=>n.textContent.includes(title))&&(!requireInput||[...n.querySelectorAll('input')].some(visible)||field==='base_bid'&&steppers(n).length>0)));
    if(!nodes.length&&field==='base_bid'){
      // Some platform popups are custom divs with no role/class or editable input.
      // Require the field title, a paired +/- amount control and its save action.
      for(const title of titles){
        for(const leaf of leaves(document,title)){
          let node=leaf.parentElement;
          for(let depth=0;node&&node!==document.body&&depth<8;depth++,node=node.parentElement){
            if(saveNodes(node).length&&steppers(node).length&&!labels(node,'每日预算').length){nodes.push(node);break;}
          }
        }
      }
      nodes=unique(nodes);
    }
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
  const candidates=dialogs(!['closed','close'].includes(action));
  if(action==='closed')return {closed:candidates.length===0};
  if(action==='close'){
    if(candidates.length===0)return {closed:true};
    if(candidates.length!==1)return {error:'PROMOTION_DIALOG_AMBIGUOUS'};
    const controls=[...candidates[0].querySelectorAll('button,[role="button"],a,i,svg,span,div')].filter(n=>visible(n)&&enabled(n)&&
      (/^(关闭|关闭弹窗|关闭浮窗|close)$/i.test(n.getAttribute('aria-label')||n.getAttribute('title')||'')||
       /^(关闭|×|✕)$/.test(n.textContent.trim())||
       /(?:^|[\s_-])(?:close|dismiss)(?:$|[\s_-])/i.test(n.getAttribute('class')||'')));
    const buttons=controls.filter(n=>!controls.some(parent=>parent!==n&&parent.contains(n)));
    if(buttons.length!==1)return {error:'PROMOTION_CLOSE_UNAVAILABLE'};
    buttons[0].click();return {closing:true};
  }
  if(candidates.length!==1)return {error:candidates.length?'PROMOTION_DIALOG_AMBIGUOUS':'PROMOTION_DIALOG_NOT_FOUND'};
  const dialog=candidates[0];
  const controls=field==='base_bid'?steppers(dialog):[];
  if(controls.length>1)return {error:'PROMOTION_INPUT_AMBIGUOUS'};
  const values=field==='daily_budget'?[...dialog.querySelectorAll('input')].filter(n=>visible(n)&&!n.disabled&&
    !['hidden','button','submit','reset','checkbox','radio'].includes(n.type)).map(node=>({node,value:money(node.value)})):
    controls.length?controls[0].values:amounts(dialog);
  if(values.length!==1)return {error:'PROMOTION_INPUT_AMBIGUOUS'};
  const {node:input,value}=values[0];
  if(value===null)return {error:'PROMOTION_AMOUNT_INVALID'};
  if(action==='editor')return {value};
  if(action==='set'){
    if(!Number.isFinite(target)||target<=0||target>1000000)return {error:'PROMOTION_AMOUNT_INVALID'};
    if(Math.abs(value-target)<.001)return {unchanged:true,value};
    if(field==='base_bid'&&target<.5)return {error:'PROMOTION_AMOUNT_OUT_OF_RANGE'};
    // Bid fields are controlled by the platform stepper even when the DOM input
    // lacks readonly. Never bypass the +/- controls by assigning its value.
    if(field==='base_bid'||input.readOnly){
      const buttons=controls.length?[target>value?controls[0].right:controls[0].left]:stepButtons(dialog,target>value?1:-1);
      if(buttons.length!==1)return {error:'PROMOTION_STEPPER_UNAVAILABLE'};
      if(!enabled(buttons[0]))return {error:'PROMOTION_AMOUNT_OUT_OF_RANGE'};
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
    const buttons=saveNodes(dialog).filter(enabled);
    if(buttons.length!==1)return {error:'PROMOTION_SAVE_AMBIGUOUS'};
    buttons[0].click();return {submitted:true};
  }
  return {error:'INVALID_PROMOTION_ACTION'};
}
