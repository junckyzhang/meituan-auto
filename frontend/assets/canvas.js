import {buildGraph,bounds,fitViewport,zoomAt,visibleInViewport,clamp,platformLabels,agentLabels,revealNode} from './canvas-model.mjs';
import {connectionDraft} from './canvas-relations.mjs';

const svgNS='http://www.w3.org/2000/svg';
const make=(tag,cls='',text='')=>{const n=document.createElement(tag);n.className=cls;n.textContent=text;return n;};
const svg=(tag)=>document.createElementNS(svgNS,tag);
const copy=value=>JSON.parse(JSON.stringify(value));

export async function mountCanvas(container,options) {
  const {data,api,actions,notify}=options;
  const saved=await api('/local/canvas/layout');
  let layout=copy(saved.layout),version=saved.version,graph,locked=false,disposed=false;
  let dirty=false,serial=0,timer=null,inflight=null,saveError=null,drag=null,frame=null;
  let connecting=null,relationBusy=false,relationTask=null;
  let revealedId=null;
  const history=[],future=[],filters={query:'',platform:'',operator:'',store:'',attention:false};
  const root=make('section','ops-canvas');
  const toolbar=make('div','canvas-toolbar');
  const search=make('input','canvas-search');search.placeholder='搜索人员、门店、Agent';search.setAttribute('aria-label','搜索画布节点');
  const platform=make('select');platform.setAttribute('aria-label','按渠道筛选');
  const operator=make('select');operator.setAttribute('aria-label','按运营人员筛选');
  const store=make('select');store.setAttribute('aria-label','聚焦实体门店');
  function fill(select,choices){for(const [value,text]of choices){const o=make('option','',text);o.value=value;select.append(o);}}
  fill(platform,[['','全部渠道'],...Object.entries(platformLabels)]);
  fill(operator,[['','全部运营人员'],...data.operators.map(o=>[o.id,o.name])]);
  fill(store,[['','全部实体门店'],...data.physical_stores.filter(s=>!s.archived).map(s=>[s.id,s.name])]);
  function button(text,fn,cls='canvas-button'){const n=make('button',cls,text);n.type='button';n.onclick=()=>Promise.resolve().then(fn).catch(e=>notify(e.message,true));return n;}
  const attention=button('待登录 / 待核验',()=>{filters.attention=!filters.attention;attention.classList.toggle('selected',filters.attention);filtered();});
  const status=make('span','canvas-save-status','布局已加载');
  const save=button('保存',()=>flush());
  toolbar.append(search,store,platform,operator,attention,status,save);
  if(actions.connect)toolbar.append(button('手动连线',()=>actions.chooseConnection(submitConnection)));
  const fullscreen = button('画布全屏', () => document.fullscreenElement === container
    ? document.exitFullscreen() : container.requestFullscreen());
  function syncFullscreen(){
    const active = document.fullscreenElement === container;
    fullscreen.textContent = active ? '退出全屏' : '画布全屏';
    fullscreen.setAttribute('aria-pressed', String(active));
  }
  syncFullscreen();
  document.addEventListener('fullscreenchange', syncFullscreen);
  toolbar.append(fullscreen);
  const stage=make('div','canvas-stage');stage.tabIndex=0;stage.setAttribute('aria-label','运营画布，拖动空白区域平移，滚轮缩放；拖动卡片标题调整布局');
  const world=make('div','canvas-world');const lines=svg('svg');lines.classList.add('canvas-edges');const cards=make('div','canvas-cards');world.append(lines,cards);stage.append(world);
  const empty=make('div','canvas-empty');empty.hidden=true;stage.append(empty);
  const summary=make('div','canvas-summary');stage.append(summary);
  const controls=make('div','canvas-controls');
  const zoomLabel=make('span','canvas-zoom','100%');
  const lock=button('锁定布局',()=>{locked=!locked;cancelWire();lock.textContent=locked?'解锁布局':'锁定布局';root.classList.toggle('layout-locked',locked);paint();});
  const undo=button('撤销',()=>restore(history,future));const redo=button('重做',()=>restore(future,history));
  controls.append(button('−',()=>zoom(1/1.2)),zoomLabel,button('＋',()=>zoom(1.2)),button('适应画布',()=>{checkpoint();layout.viewport=fitViewport(graph.nodes,stage.clientWidth,stage.clientHeight);changed();paint();}),
    button('自动排布',()=>{if(locked)return;checkpoint();for(const n of graph.nodes)delete layout.positions[n.id];rebuild(true);changed();}),
    button('收起门店',()=>{checkpoint();layout.collapsed=data.physical_stores.map(s=>'physical:'+s.id);rebuild(true);changed();}),lock,undo,redo);
  stage.append(controls);
  const minimap=svg('svg');minimap.classList.add('canvas-minimap');minimap.setAttribute('aria-label','画布小地图，点击定位');minimap.setAttribute('role','img');stage.append(minimap);
  const defaultHint=actions.connect?'拖动空白平移 · 滚轮缩放 · 拖动或依次点击卡片两侧圆点连线 · Esc 取消 · 连线改变实际归属':'拖动空白平移 · 滚轮缩放 · 连线表示业务归属，管理员可更改';
  const hint=make('div','canvas-hint',defaultHint);
  hint.setAttribute('role','status');
  root.append(toolbar,stage,hint);container.append(root);

  function checkpoint(){history.push(copy(layout));if(history.length>40)history.shift();future.length=0;updateHistory();}
  function updateHistory(){undo.disabled=!history.length;redo.disabled=!future.length;}
  function restore(from,to){if(!from.length)return;to.push(copy(layout));layout=from.pop();updateHistory();rebuild(false);changed();}
  function changed(){dirty=true;serial++;status.textContent='有未保存更改';status.classList.remove('save-error');clearTimeout(timer);timer=setTimeout(()=>flush().catch(()=>{}),800);}
  async function flush(){
    clearTimeout(timer);
    if(inflight){await inflight;if(dirty)return flush();return;}
    if(!dirty)return;
    if(saveError)throw saveError;
    const sent=serial,body={version,layout:copy(layout)};
    status.textContent='正在保存…';
    inflight=(async()=>{try{
      const result=await api('/local/canvas/layout','PUT',body);version=result.version;
      if(sent===serial)dirty=false;
      status.textContent=dirty?'有未保存更改':`已保存 · v${version}`;
    }catch(error){saveError=error;status.textContent='保存失败 · 请重试或重新加载';status.classList.add('save-error');notify(error.message,true);throw error;
    }finally{inflight=null;}})();
    await inflight;if(dirty)return flush();
  }
  save.onclick=()=>{saveError=null;flush().catch(()=>{});};
  const reload=button('重新加载布局',async()=>{
    if(dirty&&!confirm('放弃当前未保存的布局，读取服务器版本？'))return;
    if(inflight)try{await inflight;}catch{}
    clearTimeout(timer);const current=await api('/local/canvas/layout');layout=copy(current.layout);version=current.version;
    dirty=false;saveError=null;history.length=0;future.length=0;updateHistory();status.textContent='已重新加载';status.classList.remove('save-error');rebuild(false);
  });toolbar.append(reload);
  function zoom(factor,point={x:stage.clientWidth/2,y:stage.clientHeight/2}){
    layout.viewport=zoomAt(layout.viewport,layout.viewport.zoom*factor,point);changed();paint();
  }
  function rebuild(fit){graph=buildGraph(data,layout,filters);if(fit)layout.viewport=fitViewport(graph.nodes,stage.clientWidth,stage.clientHeight);paint();}
  function filtered(){cancelWire();rebuild(true);changed();}
  let searchTimer;
  search.addEventListener('input',()=>{clearTimeout(searchTimer);searchTimer=setTimeout(()=>{filters.query=search.value;filtered();},200);});
  platform.onchange=()=>{filters.platform=platform.value;filtered();};
  operator.onchange=()=>{filters.operator=operator.value;filtered();};
  store.onchange=()=>{filters.store=store.value;filtered();};
  function action(fn){return async()=>{await flush();await fn();};}
  async function submitConnection(from,to){
    if(relationBusy||disposed)return false;
    if(locked){notify('请先解锁布局再连线。',true);return false;}
    let draft;
    try{draft=connectionDraft(data,from,to);}catch(error){notify(error.message,true);return false;}
    if(!draft.changed){notify('这两个组件已经关联。');return true;}
    if(draft.previous&&!confirm(draft.message+(draft.child.kind==='channel'?' 渠道店的数据、会话和 Agent 保留，成员访问范围将按新的实体店判断。':'')))return false;
    relationBusy=true;cancelWire();hint.textContent='正在保存实际归属…';paint();
    relationTask=(async()=>{
      try{
        await flush();
        const {result,data:updated}=await actions.connect(draft);
        Object.assign(data,updated);
        rebuild(false);
        notify(result.changed?'关联已保存，原上级关系已替换。':'这两个组件已经关联。');
        return true;
      }catch(error){notify(error.message,true);return false;}
      finally{relationBusy=false;hint.textContent=defaultHint;paint();}
    })();
    try{return await relationTask;}finally{relationTask=null;}
  }
  function worldPoint(event){const rect=stage.getBoundingClientRect();return {x:(event.clientX-rect.left-layout.viewport.x)/layout.viewport.zoom,y:(event.clientY-rect.top-layout.viewport.y)/layout.viewport.zoom};}
  function cancelWire(){
    const pointerId=connecting?.pointerId;connecting=null;
    if(pointerId!=null&&stage.hasPointerCapture(pointerId))stage.releasePointerCapture(pointerId);
    hint.textContent=defaultHint;drawWire();root.classList.remove('connecting');
  }
  function drawWire(){
    lines.querySelector('.canvas-wire')?.remove();
    if(!connecting)return;
    const node=graph.nodes.find(n=>n.id===connecting.from);if(!node)return;
    const x=node.x+(connecting.side==='out'?node.width:0),y=node.y+90;
    const end=connecting.point||{x:x+80,y},dx=Math.max(50,Math.abs(end.x-x)/2)*(connecting.side==='out'?1:-1);
    const path=svg('path');path.classList.add('canvas-wire');path.setAttribute('d',`M ${x} ${y} C ${x+dx} ${y}, ${end.x-dx} ${end.y}, ${end.x} ${end.y}`);lines.append(path);
  }
  function startWire(event,node,side){
    if(event.button!==0||locked||relationBusy)return;
    event.preventDefault();event.stopPropagation();
    if(connecting){const from=connecting.from;cancelWire();void submitConnection(from,node.id);return;}
    connecting={from:node.id,side,pointerId:event.pointerId,startX:event.clientX,startY:event.clientY,moved:false,point:worldPoint(event)};
    stage.setPointerCapture(event.pointerId);root.classList.add('connecting');hint.textContent='拖到目标卡片，或松开后点击目标圆点；Esc 取消。';drawWire();
  }
  function port(node,side){
    const label=side==='in'?'连接上级':'连接下级';
    const p=make('button',`canvas-port port-${side}`);p.type='button';p.dataset.port=side;p.title=label;p.setAttribute('aria-label',`${node.item.name||node.item.label||agentLabels[node.item.kind]} · ${label}`);p.disabled=locked||relationBusy;
    p.onpointerdown=event=>startWire(event,node,side);
    // Native keyboard activation has detail=0; pointer gestures use pointerdown/up.
    p.onclick=event=>{event.stopPropagation();if(event.detail!==0||locked||relationBusy)return;if(connecting){const from=connecting.from;cancelWire();void submitConnection(from,node.id);}else{connecting={from:node.id,side,pointerId:null,point:null};hint.textContent='请选择另一个组件的连接圆点；Esc 取消。';drawWire();}};
    return p;
  }
  function card(node){
    const n=make('article',`canvas-node node-${node.kind}${node.matched||node.id===revealedId?' search-match':''}`);n.dataset.nodeId=node.id;
    n.style.left=node.x+'px';n.style.top=node.y+'px';
    const header=make('div','canvas-node-handle');header.tabIndex=0;header.setAttribute('aria-label','拖动 '+(node.item.name||node.item.label||agentLabels[node.item.kind]));
    const labels={operator:'运营人员',physical:'实体门店',channel:'渠道门店',agent:'专属 Agent'};
    header.append(make('span','',`⠿  ${labels[node.kind]}`),make('span','node-type-dot'));
    header.onpointerdown=e=>startDrag(e,node);
    header.onkeydown=e=>{const move={ArrowLeft:[-20,0],ArrowRight:[20,0],ArrowUp:[0,-20],ArrowDown:[0,20]}[e.key];if(!move||locked)return;e.preventDefault();checkpoint();layout.positions[node.id]={x:clamp(node.x+move[0],-1000000,1000000),y:clamp(node.y+move[1],-1000000,1000000)};rebuild(false);changed();};
    const body=make('div','canvas-node-body');
    const title=make('h3','',node.item.name||node.item.label||agentLabels[node.item.kind]);title.title=title.textContent;
    const footer=make('div','canvas-node-actions');body.append(title);
    if(node.kind==='operator'){
      body.append(make('p','',`负责 ${node.storeCount} 家实体门店`));
      footer.append(button('查看分工',action(()=>actions.operator(node.item)),'node-action'));
    }else if(node.kind==='physical'){
      body.append(make('p','',node.item.address||'地址未填写'),make('div','node-metrics',`${node.channelCount} 个渠道店  ·  ${node.agentCount} 个 Agent`));
      footer.append(button(node.expanded?'收起关联':'展开关联',()=>{checkpoint();const set=new Set(layout.collapsed);if(node.expanded)set.add(node.id);else set.delete(node.id);layout.collapsed=[...set];if(filters.query){search.value='';filters.query='';}rebuild(false);changed();},'node-action'));
      if(actions.editPhysical)footer.append(button('编辑名称',action(()=>actions.editPhysical(node.item)),'node-action'));
      if(actions.addChannel)footer.append(button('＋ 渠道',action(()=>actions.addChannel(node.item)),'node-action accent'));
    }else if(node.kind==='channel'){
      body.append(make('p','',`${platformLabels[node.item.platform]} · ${node.physicalName}`));
      const good=!!node.item.cookie_id&&node.item.session_status==='ready';
      const sessionLabels={ready:'已核验',login_required:'待登录',state_saved:'已保存 · 待核验',identity_unverified:'身份待核验',store_mismatch:'门店不符',revoked:'已解绑'};
      body.append(make('span',`node-status ${good?'ready':''}`,node.item.cookie_id?(sessionLabels[node.item.session_status]||'待核验'):'待绑定登录会话'));
      footer.append(button('管理门店',action(()=>actions.channel(node.item)),'node-action'));
      if(actions.login)footer.append(button('登录门店绑定',action(()=>actions.login(node.item)),'node-action accent'));
      if(actions.addAgent)footer.append(button('＋ Agent',action(()=>actions.addAgent(node.item.id)),'node-action accent'));
    }else{
      body.append(make('p','',node.channelName),make('span','node-status',`${node.item.collections?.length?'可单次采集':'待接入'} · 配置 v${node.item.current_version}`));
      footer.append(button('查看配置',action(()=>actions.agent(node.item)),'node-action'));
    }
    n.append(header,body,footer);
    if(actions.connect){if(node.kind!=='operator')n.append(port(node,'in'));if(node.kind!=='agent')n.append(port(node,'out'));}
    return n;
  }
  function paint(){if(disposed)return;if(frame)return;frame=requestAnimationFrame(()=>{frame=null;paintNow();});}
  function paintNow(){
    const v=layout.viewport,w=stage.clientWidth,h=stage.clientHeight;
    world.style.transform=`translate(${v.x}px,${v.y}px) scale(${v.zoom})`;
    stage.style.backgroundSize=`${26*v.zoom}px ${26*v.zoom}px`;
    stage.style.backgroundPosition=`${v.x}px ${v.y}px`;
    zoomLabel.textContent=Math.round(v.zoom*100)+'%';
    const candidates=graph.nodes.filter(n=>visibleInViewport(n,v,w,h));
    const center={x:(w/2-v.x)/v.zoom,y:(h/2-v.y)/v.zoom};
    // Bound rendered cards at low zoom; the minimap retains the full graph.
    candidates.sort((a,b)=>Number(b.id===revealedId)-Number(a.id===revealedId)||((a.x-center.x)**2+(a.y-center.y)**2)-((b.x-center.x)**2+(b.y-center.y)**2));
    const visible=candidates.slice(0,180),visibleIds=new Set(visible.map(n=>n.id));
    const focused=document.activeElement?.closest('.canvas-node-handle')?.closest('.canvas-node')?.dataset.nodeId;
    cards.replaceChildren(...visible.map(card));lines.replaceChildren();
    if(focused){const target=[...cards.children].find(n=>n.dataset.nodeId===focused);target?.querySelector('.canvas-node-handle').focus({preventScroll:true});}
    const nodes=new Map(graph.nodes.map(n=>[n.id,n]));
    for(const edge of graph.edges){if(!visibleIds.has(edge.from)&&!visibleIds.has(edge.to))continue;const a=nodes.get(edge.from),b=nodes.get(edge.to);if(!a||!b)continue;
      const path=svg('path'),x1=a.x+a.width,y1=a.y+90,x2=b.x,y2=b.y+90;const dx=Math.max(70,Math.abs(x2-x1)/2);
      path.setAttribute('d',`M ${x1} ${y1} C ${x1+dx} ${y1}, ${x2-dx} ${y2}, ${x2} ${y2}`);lines.append(path);
    }
    drawWire();
    summary.textContent=`${graph.totalStores} 家实体店 · ${graph.nodes.length} 个展开节点${candidates.length>180?' · 放大或筛选以查看更多节点':''}`;
    empty.hidden=graph.nodes.length>0;
    if(!empty.hidden){empty.replaceChildren(make('div','canvas-empty-icon','＋'),make('h3','',data.physical_stores.length?'没有匹配的节点':'从第一家门店开始'),make('p','',data.physical_stores.length?'调整搜索或筛选条件。':'在画布上建立人员、门店、渠道和 Agent 的关系。'));if(!data.physical_stores.length&&actions.addPhysical)empty.append(button('＋ 新增实体门店',action(actions.addPhysical),'primary'));}
    drawMinimap(nodes);
  }
  function drawMinimap(){const b=bounds(graph.nodes),pad=80;minimap.setAttribute('viewBox',`${b.x-pad} ${b.y-pad} ${b.width+2*pad} ${b.height+2*pad}`);minimap.replaceChildren();
    for(const node of graph.nodes){const rect=svg('rect');rect.setAttribute('x',node.x);rect.setAttribute('y',node.y);rect.setAttribute('width',node.width);rect.setAttribute('height',node.height);rect.setAttribute('class','map-'+node.kind);minimap.append(rect);}
    const rect=svg('rect'),v=layout.viewport;rect.setAttribute('x',-v.x/v.zoom);rect.setAttribute('y',-v.y/v.zoom);rect.setAttribute('width',stage.clientWidth/v.zoom);rect.setAttribute('height',stage.clientHeight/v.zoom);rect.classList.add('map-viewport');minimap.append(rect);
  }
  minimap.addEventListener('pointerdown',e=>{e.stopPropagation();const matrix=minimap.getScreenCTM();if(!matrix)return;const point=new DOMPoint(e.clientX,e.clientY).matrixTransform(matrix.inverse());layout.viewport.x=clamp(stage.clientWidth/2-point.x*layout.viewport.zoom,-1000000,1000000);layout.viewport.y=clamp(stage.clientHeight/2-point.y*layout.viewport.zoom,-1000000,1000000);changed();paint();});
  function startDrag(event,node=null){
    if(event.button!==0||(node&&locked))return;cancelWire();event.preventDefault();event.stopPropagation();stage.focus({preventScroll:true});checkpoint();
    drag={id:event.pointerId,startX:event.clientX,startY:event.clientY,node,origin:node?{x:node.x,y:node.y}:{x:layout.viewport.x,y:layout.viewport.y}};
    stage.setPointerCapture(event.pointerId);stage.classList.add('dragging');
  }
  stage.addEventListener('pointerdown',event=>{if(event.target.closest('button,input,select,.canvas-node,.canvas-controls,.canvas-minimap'))return;if(connecting){cancelWire();return;}startDrag(event);});
  stage.addEventListener('pointermove',event=>{if(connecting){connecting.point=worldPoint(event);if(Math.hypot(event.clientX-connecting.startX,event.clientY-connecting.startY)>5)connecting.moved=true;drawWire();return;}if(!drag||drag.id!==event.pointerId)return;const ratio=drag.node?layout.viewport.zoom:1;
    const point={x:clamp(drag.origin.x+(event.clientX-drag.startX)/ratio,-1000000,1000000),y:clamp(drag.origin.y+(event.clientY-drag.startY)/ratio,-1000000,1000000)};
    if(drag.node){layout.positions[drag.node.id]=point;Object.assign(drag.node,point);}else Object.assign(layout.viewport,point);paint();
  });
  function endDrag(event){if(!drag||drag.id!==event.pointerId)return;drag=null;stage.classList.remove('dragging');if(stage.hasPointerCapture(event.pointerId))stage.releasePointerCapture(event.pointerId);changed();}
  stage.addEventListener('pointerup',endDrag);stage.addEventListener('pointercancel',endDrag);
  stage.addEventListener('pointerup',event=>{
    if(!connecting||connecting.pointerId!==event.pointerId)return;
    const wire=connecting;connecting.pointerId=null;
    if(stage.hasPointerCapture(event.pointerId))stage.releasePointerCapture(event.pointerId);
    if(!wire.moved)return;
    const target=document.elementFromPoint(event.clientX,event.clientY)?.closest('.canvas-node');
    cancelWire();if(target)void submitConnection(wire.from,target.dataset.nodeId);
  });
  stage.addEventListener('pointercancel',()=>cancelWire());
  stage.addEventListener('lostpointercapture',event=>{if(connecting?.pointerId===event.pointerId)cancelWire();});
  stage.addEventListener('wheel',event=>{if(event.target.closest('.canvas-controls'))return;event.preventDefault();const rect=stage.getBoundingClientRect();zoom(Math.exp(-clamp(event.deltaY,-100,100)*.003),{x:event.clientX-rect.left,y:event.clientY-rect.top});},{passive:false});
  stage.addEventListener('keydown',event=>{if(event.key==='Escape'){cancelWire();return;}if(event.target.closest('button,input,select'))return;if((event.metaKey||event.ctrlKey)&&event.key.toLowerCase()==='z'){event.preventDefault();restore(event.shiftKey?future:history,event.shiftKey?history:future);}});
  const observer=new ResizeObserver(()=>paint());observer.observe(stage);
  const beforeUnload=event=>{if(dirty){event.preventDefault();event.returnValue='';}};window.addEventListener('beforeunload',beforeUnload);
  const revealed=options.revealId?revealNode(data,layout,options.revealId,stage.clientWidth,stage.clientHeight,options.revealId.startsWith('agent:')):null;
  if(revealed){layout=revealed.layout;revealedId=revealed.target.id;changed();}
  rebuild(false);updateHistory();
  return {revealedId,flush,async dispose({discard=false}={}){if(relationTask)await relationTask;cancelWire();clearTimeout(timer);if(discard){if(inflight)try{await inflight;}catch{}}else await flush();disposed=true;clearTimeout(timer);clearTimeout(searchTimer);if(frame)cancelAnimationFrame(frame);observer.disconnect();document.removeEventListener('fullscreenchange',syncFullscreen);window.removeEventListener('beforeunload',beforeUnload);root.remove();}};
}
