export const CARD_WIDTH = 260;
export const CARD_HEIGHT = 182;
export const platformLabels = {meituan: '美团闪购', taobao_flash: '淘宝闪购', jd_instant: '京东秒送'};
export const agentLabels = {manager:'AI 店长', analyst:'AI 分析师', bidder:'AI 投手', customer_service:'AI 客服', buyer:'AI 采购', merchandiser:'AI 商品运营', store_operator:'AI 门店运营'};
export const keyOf = (kind, id) => `${kind}:${id}`;
export const clamp = (value, low, high) => Math.max(low, Math.min(high, value));

export function buildGraph(data, layout, filters={}) {
  const query = (filters.query || '').trim().toLocaleLowerCase();
  const collapsed = new Set(layout.collapsed);
  const channelMap = new Map(data.channel_stores.map(c=>[c.id,c]));
  const storeMap = new Map(data.physical_stores.map(s=>[s.id,s]));
  let stores = data.physical_stores.filter(s=>!s.archived);
  if (filters.operator) {
    const operator = data.operators.find(o=>o.id===filters.operator);
    stores = stores.filter(s=>operator?.physical_store_ids.includes(s.id));
  }
  if(filters.store) stores=stores.filter(s=>s.id===filters.store);
  const eligibleChannels = c=>!c.archived && (!filters.platform || c.platform===filters.platform)
    && (!filters.attention || !c.cookie_id || c.session_status!=='ready');
  if(filters.platform || filters.attention) stores=stores.filter(s=>data.channel_stores.some(c=>c.physical_store_id===s.id&&eligibleChannels(c)));
  const matches = new Set();
  const searchable = (text)=>String(text||'').toLocaleLowerCase().includes(query);
  if(query) {
    for(const s of stores) if(searchable(s.name+' '+s.address))matches.add(keyOf('physical',s.id));
    for(const c of data.channel_stores) if(eligibleChannels(c)&&searchable(c.name+' '+c.external_store_id+' '+platformLabels[c.platform]))matches.add(keyOf('channel',c.id));
    for(const a of data.agents) if(searchable((a.label||agentLabels[a.kind])+' '+channelMap.get(a.channel_store_id)?.name))matches.add(keyOf('agent',a.id));
    for(const o of data.operators) if(searchable(o.name))matches.add(keyOf('operator',o.id));
    stores=stores.filter(s=>matches.has(keyOf('physical',s.id))
      ||data.channel_stores.some(c=>c.physical_store_id===s.id&&eligibleChannels(c)&&(matches.has(keyOf('channel',c.id))||data.agents.some(a=>a.channel_store_id===c.id&&matches.has(keyOf('agent',a.id)))))
      ||data.operators.some(o=>o.physical_store_ids.includes(s.id)&&matches.has(keyOf('operator',o.id))));
  }
  const nodes=[], edges=[];
  let y=30;
  function node(kind, item, x, top, extra={}) {
    const id=keyOf(kind,item.id), point=layout.positions[id]||{x,y:top};
    const n={id,kind,item,x:point.x,y:point.y,width:CARD_WIDTH,height:CARD_HEIGHT,matched:!!query&&matches.has(id),...extra};
    nodes.push(n);return n;
  }
  for(const store of stores) {
    const channels=data.channel_stores.filter(c=>c.physical_store_id===store.id&&eligibleChannels(c));
    // Search expands only matching families without changing saved collapse state.
    const expanded=!!query||!collapsed.has(keyOf('physical',store.id));
    const storeNode=node('physical',store,380,y,{expanded,channelCount:channels.length,
      agentCount:data.agents.filter(a=>channels.some(c=>c.id===a.channel_store_id)&&a.lifecycle!=='archived').length});
    let childY=y;
    if(expanded)for(const channel of channels){
      const agents=data.agents.filter(a=>a.channel_store_id===channel.id&&a.lifecycle!=='archived');
      const channelNode=node('channel',channel,750,childY,{physicalName:store.name,agentCount:agents.length});
      edges.push({from:storeNode.id,to:channelNode.id});
      for(let i=0;i<agents.length;i++) {
        const a=node('agent',agents[i],1120,childY+i*212,{channelName:channel.name,platform:channel.platform});
        edges.push({from:channelNode.id,to:a.id});
      }
      childY+=Math.max(1,agents.length)*212+30;
    }
    y+=Math.max(232,childY-y+40);
  }
  const visibleStores=new Set(stores.map(s=>s.id));
  let operatorY=30;
  for(const operator of data.operators) {
    const targets=operator.physical_store_ids.filter(id=>visibleStores.has(id));
    if(!targets.length && (query||filters.store||filters.operator||filters.platform||filters.attention||operator.physical_store_ids.length))continue;
    if(filters.operator&&operator.id!==filters.operator)continue;
    const n=node('operator',operator,20,operatorY,{storeCount:targets.length});operatorY+=222;
    for(const id of targets)edges.push({from:n.id,to:keyOf('physical',id)});
  }
  return {nodes,edges,totalStores:stores.length,storeMap};
}

export function bounds(nodes) {
  if(!nodes.length)return {x:0,y:0,width:900,height:500};
  const x=Math.min(...nodes.map(n=>n.x)), y=Math.min(...nodes.map(n=>n.y));
  return {x,y,width:Math.max(...nodes.map(n=>n.x+n.width))-x,height:Math.max(...nodes.map(n=>n.y+n.height))-y};
}

// Search adjacent card-sized slots first, then expand around the channel.
function nearbyAgentPosition(parent, occupied) {
  const gap = 30;
  for (let radius = 1; ; radius++) {
    const slots = [];
    for (let offset = -radius; offset <= radius; offset++) {
      slots.push([radius, offset], [-radius, offset]);
      if (Math.abs(offset) < radius) slots.push([offset, radius], [offset, -radius]);
    }
    slots.sort(([ax, ay], [bx, by]) =>
      (ax*ax + ay*ay) - (bx*bx + by*by) || bx - ax || by - ay);
    for (const [dx, dy] of slots) {
      const x = parent.x + dx * (CARD_WIDTH + gap);
      const y = parent.y + dy * (CARD_HEIGHT + gap);
      if (Math.abs(x) > 1000000 || Math.abs(y) > 1000000) continue;
      if (occupied.every(n => x + CARD_WIDTH + gap <= n.x || n.x + n.width + gap <= x ||
                              y + CARD_HEIGHT + gap <= n.y || n.y + n.height + gap <= y)) {
        return {x, y};
      }
    }
  }
}

// Reveal a business object by ID, including when its parent is collapsed or
// the saved camera points elsewhere. Never change ownership or node positions.
export function revealNode(data, layout, nodeId, width, height, placeNewAgent=false) {
  const agent=data.agents.find(a=>keyOf('agent',a.id)===nodeId);
  const channel=data.channel_stores.find(c=>keyOf('channel',c.id)===nodeId||c.id===agent?.channel_store_id);
  const storeId=channel?.physical_store_id;
  const next={...layout,collapsed:layout.collapsed.filter(key=>key!==keyOf('physical',storeId))};
  const graph=buildGraph(data,next);
  const target=graph.nodes.find(n=>n.id===nodeId);
  if(!target)return null;
  if (placeNewAgent && agent) {
    const parent = graph.nodes.find(n => n.id === keyOf('channel', channel.id));
    if (!next.positions[nodeId]) {
      const expanded = buildGraph(data, {...next, collapsed: []});
      const occupied = [...graph.nodes, ...expanded.nodes].filter(n => n.id !== nodeId);
      const point = nearbyAgentPosition(parent, occupied);
      next.positions = {...next.positions, [nodeId]: point};
      Object.assign(target, point);
    }
    next.viewport = fitViewport([parent, target], width, height);
    return {layout: next, graph, target};
  }
  // Fit only the target, not all 1,000+ nodes; keep it readable and centered.
  next.viewport=fitViewport([target],width,height);
  return {layout:next,graph,target};
}
export function fitViewport(nodes,width,height) {
  const b=bounds(nodes), zoom=clamp(Math.min((width-90)/b.width,(height-90)/b.height),0.12,1);
  return {x:(width-b.width*zoom)/2-b.x*zoom,y:(height-b.height*zoom)/2-b.y*zoom,zoom};
}
export function zoomAt(viewport, zoom, point) {
  zoom=clamp(zoom,0.12,2);
  const ratio=zoom/viewport.zoom;
  return {x:clamp(point.x-(point.x-viewport.x)*ratio,-1000000,1000000),
    y:clamp(point.y-(point.y-viewport.y)*ratio,-1000000,1000000),zoom};
}
export function visibleInViewport(node,viewport,width,height,margin=180) {
  const x=node.x*viewport.zoom+viewport.x,y=node.y*viewport.zoom+viewport.y;
  return x+node.width*viewport.zoom>=-margin&&y+node.height*viewport.zoom>=-margin&&x<=width+margin&&y<=height+margin;
}
