// Self-contained: executed in the selected merchant tab's isolated world.
export function pageIdentityRegion(options){
  const {action='read',rule,expected}=options||{};
  const key='__meituanWorkbenchIdentityRegionV1';
  if(action==='dispose'){window[key]?.observer?.disconnect();delete window[key];return;}
  const excluded='input,textarea,select,option,script,style,noscript,dialog,[role="dialog"],[role="listbox"],[role="option"],[role="menu"],[role="menuitem"],table,[role="table"],[role="grid"],[hidden],[aria-hidden="true"],[data-meituan-id-marker],.ant-dropdown,.el-dropdown-menu,.dropdown-menu,.popover';
  const visible=node=>{
    if(!node||node.closest(excluded)||!node.getClientRects().length)return false;
    if(node.checkVisibility&&!node.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}))return false;
    const view=node.ownerDocument.defaultView,style=view.getComputedStyle(node),box=node.getBoundingClientRect();
    if(style.visibility!=='visible'||style.display==='none'||Number(style.opacity)===0||box.width<=0||box.height<=0)return false;
    // Visibility is relative to the whole viewport, not an assumed header box.
    if(box.right<=0||box.bottom<=0||box.left>=view.innerWidth||box.top>=view.innerHeight)return false;
    return true;
  };
  const parseText=node=>{
    const text=(node.innerText||'').replace(/[\u200b-\u200d\ufeff]/g,'').trim();
    const labelled=text.match(/^(?:(?:门店|店铺|商家)\s*(?:ID|编号|账号)|ID|账号|账户)\s*[:：]?\s*([A-Za-z0-9_-]{1,128})$/i);
    return labelled?.[1]||(/^[A-Za-z0-9_-]{1,128}$/.test(text)?text:null);
  };
  const parse=node=>visible(node)?parseText(node):null;
  const path=node=>{
    const parts=[];
    while(node?.nodeType===1){
      const siblings=[...(node.parentNode?.children||[])].filter(other=>other.localName===node.localName);
      parts.unshift(node.localName+':nth-of-type('+(siblings.indexOf(node)+1)+')');node=node.parentNode;
    }
    return parts.join(' > ');
  };
  const resolve=value=>{
    if(value?.version!==1||value.origin!==location.origin||!Array.isArray(value.path)||!value.path.length||value.path.length>16)return null;
    let root=document,node;
    for(const [i,step] of value.path.entries()){
      if(typeof step.selector!=='string'||step.selector.length>4096)return null;
      let nodes;try{nodes=root.querySelectorAll(step.selector);}catch{return null;}
      if(nodes.length!==1||!visible(nodes[0]))return null;
      node=nodes[0];
      if(i===value.path.length-1)return step.kind==='element'?node:null;
      if(step.kind==='shadow')root=node.shadowRoot;
      else if(step.kind==='frame'){try{root=node.contentDocument;}catch{return null;}}
      else return null;
      if(!root)return null;
    }
    return null;
  };
  const mark=node=>{
    const doc=node.ownerDocument,old=doc.querySelector('[data-meituan-id-marker]');old?.remove();
    const box=node.getBoundingClientRect(),host=doc.createElement('div');
    host.setAttribute('data-meituan-id-marker','true');
    host.style.cssText=`position:fixed;left:${box.left-4}px;top:${box.top-4}px;width:${box.width+8}px;height:${box.height+8}px;border:2px solid #00a86b;box-sizing:border-box;pointer-events:none;z-index:2147483647`;
    const shadow=host.attachShadow({mode:'open'}),label=doc.createElement('span');
    label.textContent='门店 ID 采集区域';
    label.style.cssText='position:absolute;right:0;top:100%;white-space:nowrap;background:#007c50;color:white;padding:3px 7px;font:12px/1.5 sans-serif;border-radius:3px';
    shadow.append(label);doc.documentElement.append(host);
    // A temporary overlay never edits the merchant text or gets used as evidence.
    doc.defaultView.setTimeout(()=>host.remove(),12000);
    return {x:Math.round(box.x??box.left),y:Math.round(box.y??box.top),width:Math.round(box.width),height:Math.round(box.height)};
  };
  if(action==='locate'){
    if(typeof expected!=='string'||!/^[A-Za-z0-9_-]{1,128}$/.test(expected))return {ids:[],error:'STORE_ID_REQUIRED'};
    const candidates=[],matchingNodes=[];let inaccessibleFrames=0,overflow=false,scanned=0;
    const visit=(root,steps=[])=>{
      if(steps.length>=15){overflow=true;return;}
      for(const node of root.querySelectorAll('*')){
        if(++scanned>50000){overflow=true;return;}
        if(parseText(node)===expected)matchingNodes.push(node);
        if(!visible(node))continue;
        if(parse(node)===expected)candidates.push({node,path:[...steps,{kind:'element',selector:path(node)}]});
        if(node.shadowRoot)visit(node.shadowRoot,[...steps,{kind:'shadow',selector:path(node)}]);
        if(node.localName==='iframe'){
          let doc;try{doc=node.contentDocument;}catch{}
          if(doc?.documentElement)visit(doc,[...steps,{kind:'frame',selector:path(node)}]);else inaccessibleFrames++;
        }
      }
    };
    visit(document);
    // Nested wrappers containing the same text are one region; disjoint copies
    // remain ambiguous even when they happen to contain the requested value.
    const leaves=candidates.filter(candidate=>!matchingNodes.some(other=>other!==candidate.node&&candidate.node.contains(other)));
    if(overflow)return {ids:[],error:'PAGE_STORE_REGION_AMBIGUOUS'};
    if(leaves.length!==1)return {ids:leaves.length?[expected]:[],error:leaves.length?'PAGE_STORE_REGION_AMBIGUOUS':'PAGE_STORE_REGION_NOT_FOUND',inaccessible_frames:inaccessibleFrames};
    const candidate=leaves[0],saved={version:1,origin:location.origin,path:candidate.path};
    if(resolve(saved)!==candidate.node)return {ids:[],error:'PAGE_STORE_REGION_INVALID'};
    return {ids:[parse(candidate.node)],rule:saved,...(options.silent?{}:{rect:mark(candidate.node)}),changed:false};
  }
  const node=resolve(rule),id=parse(node);
  if(!node||!id)return {ids:[],changed:window[key]?.changed||false,error:'PAGE_STORE_REGION_INVALID'};
  let state=window[key];
  if(state&&state.initial!==id)state.changed=true;
  if(!state){
    state={initial:id,changed:false};
    state.observer=new MutationObserver(()=>{const current=parse(resolve(rule));if(current&&current!==state.initial)state.changed=true;});
    const roots=new Set([document.documentElement,node.getRootNode()]);
    for(const root of roots)state.observer.observe(root,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['class','style','hidden','aria-hidden']});
    window[key]=state;
  }
  if(action==='mark')mark(node);
  return {ids:[id],changed:state.changed};
}

export const regionStorageKey=storeId=>'store-id-region:'+storeId;
