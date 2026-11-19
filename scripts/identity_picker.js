// Runs only on the selected account's trusted merchant page during local setup.
({key, confirmSelection=false, expected=''}) => {
  if (window[key]) return;
  const state = window[key] = {selection:null, cancelled:false};
  const host = document.createElement('div');
  const shadow = host.attachShadow({mode:'open'});
  host.style.cssText = 'position:fixed;top:12px;right:12px;z-index:2147483647;max-width:380px';
  const panel = document.createElement('div');
  panel.style.cssText = 'background:#17233b;color:white;padding:16px;border-radius:10px;font:14px/1.6 sans-serif;box-shadow:0 4px 24px #0006';
  const label = document.createElement('div');
  const instruction = `门店识别配置：请点击主页中当前门店的 ID（工作台登记：${expected}）。不要选择切换列表或搜索结果。Esc 取消。`;
  label.textContent = instruction;
  panel.append(label);shadow.append(panel);document.documentElement.append(host);
  const actions=document.createElement('div');actions.hidden=true;panel.append(actions);
  const confirm=document.createElement('button'),retry=document.createElement('button');
  confirm.textContent='确认这是当前门店 ID';retry.textContent='重新点选';
  for(const button of [confirm,retry]){button.type='button';button.style.cssText='margin:12px 8px 0 0;padding:8px;cursor:pointer';actions.append(button);}
  let candidate=null;
  confirm.onclick=()=>{if(candidate){state.selection=candidate;cleanup();}};
  retry.onclick=()=>{candidate=null;actions.hidden=true;label.textContent=instruction;};
  function path(node) {
    const parts=[];
    while (node && node.nodeType===1) {
      const tag=node.localName;
      const siblings=node.parentElement ? [...node.parentElement.children].filter(n=>n.localName===tag) : [node];
      parts.unshift(tag+':nth-of-type('+(siblings.indexOf(node)+1)+')');
      node=node.parentElement;
    }
    return parts.join(' > ');
  }
  let highlighted=null, outline='';
  function clearHighlight() {
    if (highlighted) highlighted.style.outline=outline;
    highlighted=null;
  }
  function hover(event) {
    if (event.composedPath().includes(host)) return;
    clearHighlight();highlighted=event.target;outline=highlighted.style.outline;
    highlighted.style.outline='2px solid #ff7800';
  }
  function cleanup() {
    clearHighlight();host.remove();
    document.removeEventListener('click',click,true);
    document.removeEventListener('mouseover',hover,true);
    document.removeEventListener('keydown',keydown,true);
  }
  state.dispose=cleanup;
  function keydown(event) {
    if (event.key==='Escape') {event.preventDefault();state.cancelled=true;cleanup();}
  }
  function click(event) {
    if (event.composedPath().includes(host)) return;
    event.preventDefault();event.stopImmediatePropagation();
    candidate=null;actions.hidden=true;
    const node=event.target;
    if (!node.parentElement || ['html','body','input','textarea','select'].includes(node.localName)
        || node.closest('[role="listbox"],[role="option"],[role="menu"],[role="menuitem"],[role="dialog"],dialog')) {
      label.textContent='此区域不能用于核验。请点选主页中当前门店的 ID，不要选择列表、弹窗或输入框。';return;
    }
    const value=(node.innerText||'').trim();
    if (!value || value.length>180) {label.textContent='请选择门店 ID 本身或单独的“门店 ID：…”一行。';return;}
    const siblings=[...node.parentElement.children].filter(n=>n.localName===node.localName);
    // Structural selectors deliberately contain no expected ID or injected marker.
    const selection={scope_selector:path(node.parentElement),
      store_id_selector:':scope > '+node.localName+':nth-of-type('+(siblings.indexOf(node)+1)+')',text:value};
    if(confirmSelection){
      candidate=selection;actions.hidden=false;
      label.textContent=`已点选“${value}”。请确认它是主页当前门店的 ID，且不是切换列表、搜索结果或历史数据。`;
    }else{state.selection=selection;cleanup();}
  }
  document.addEventListener('click',click,true);
  document.addEventListener('mouseover',hover,true);
  document.addEventListener('keydown',keydown,true);
}
