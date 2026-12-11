import test from 'node:test';
import assert from 'node:assert/strict';
import {buildGraph,fitViewport,zoomAt,visibleInViewport,agentLabels,revealNode} from '../frontend/assets/canvas-model.mjs';

function fixture(count=2){
  const data={operators:[],physical_stores:[],channel_stores:[],agents:[]};
  for(let i=0;i<count;i++){
    const id=`store-${i}`;
    data.physical_stores.push({id,name:`门店 ${i}`,address:'上海',archived:false});
    for(const platform of ['meituan','taobao_flash','jd_instant']){
      const channel=`${id}-${platform}`;
      data.channel_stores.push({id:channel,physical_store_id:id,platform,name:channel,cookie_id:i?'session':null,session_status:i?'ready':'login_required'});
      for(const kind of Object.keys(agentLabels))data.agents.push({id:`${channel}-${kind}`,channel_store_id:channel,kind,label:agentLabels[kind],current_version:1,lifecycle:'disabled'});
    }
  }
  for(let i=0;i<Math.min(count,10);i++)data.operators.push({id:`operator-${i}`,name:`运营 ${i}`,physical_store_ids:data.physical_stores.filter((_,index)=>index%10===i).map(s=>s.id)});
  return data;
}
const layout=()=>({positions:{},collapsed:[],viewport:{x:50,y:50,zoom:.8}});

test('restored channel and paused agents reappear at their original positions and are centered',()=>{
  const data=fixture(2),channel=data.channel_stores[0],saved=layout();
  channel.archived=true;channel.cookie_id='original-session';
  const key='channel:'+channel.id;
  saved.positions[key]={x:-8000,y:9000};
  saved.collapsed=['physical:'+channel.physical_store_id];
  const agents=data.agents.filter(a=>a.channel_store_id===channel.id);
  agents.forEach(a=>a.lifecycle='paused');
  assert.equal(revealNode(data,saved,key,1200,800),null);
  channel.archived=false;
  const revealed=revealNode(data,saved,key,1200,800);
  assert.ok(revealed);
  assert.equal(revealed.target.item.cookie_id,'original-session');
  assert.deepEqual({x:revealed.target.x,y:revealed.target.y},saved.positions[key]);
  assert.ok(visibleInViewport(revealed.target,revealed.layout.viewport,1200,800,0));
  assert.ok(agents.every(a=>revealed.graph.nodes.some(n=>n.id==='agent:'+a.id)));
  assert.ok(!revealed.layout.collapsed.includes('physical:'+channel.physical_store_id));
});

test('50 stores retain 150 independent channels and 1050 agents with correct edges',()=>{
  const data=fixture(50),before=JSON.stringify(data),graph=buildGraph(data,layout());
  assert.equal(graph.nodes.length,1260);
  assert.equal(graph.edges.length,1250);
  const nodes=new Map(graph.nodes.map(n=>[n.id,n]));
  for(const edge of graph.edges){
    const from=nodes.get(edge.from),to=nodes.get(edge.to);
    if(to.kind==='agent')assert.equal(to.item.channel_store_id,from.item.id);
    if(to.kind==='channel')assert.equal(to.item.physical_store_id,from.item.id);
    if(to.kind==='physical')assert.ok(from.item.physical_store_ids.includes(to.item.id));
  }
  assert.equal(JSON.stringify(data),before);
});

test('collapsed overview bounds visible hierarchy; searching expands without altering saved layout',()=>{
  const data=fixture(50),saved=layout();saved.collapsed=data.physical_stores.map(s=>'physical:'+s.id);
  const before=JSON.stringify(saved);
  assert.equal(buildGraph(data,saved).nodes.length,60);
  const graph=buildGraph(data,saved,{query:'门店 49'});
  assert.equal(graph.totalStores,1);assert.equal(graph.nodes.filter(n=>n.kind==='agent').length,21);
  assert.equal(JSON.stringify(saved),before);
});

test('filters combine operator scope, store, platform and login state',()=>{
  const data=fixture();
  let graph=buildGraph(data,layout(),{operator:'operator-0',platform:'meituan',attention:true});
  assert.equal(graph.totalStores,1);
  assert.equal(graph.nodes.filter(n=>n.kind==='channel').length,1);
  assert.equal(graph.nodes.filter(n=>n.kind==='agent').length,7);
  graph=buildGraph(data,layout(),{store:'store-1',attention:true});
  assert.equal(graph.nodes.length,0);
  assert.equal(buildGraph(data,layout(),{query:'没有此店'}).nodes.length,0);
});

test('saved positions do not change ownership and survive filtering',()=>{
  const data=fixture(),saved=layout(),id='channel:store-0-meituan';
  saved.positions[id]={x:-600,y:700};
  for(const filters of [{},{platform:'meituan'},{store:'store-0'}]){
    const graph=buildGraph(data,saved,filters),node=graph.nodes.find(n=>n.id===id);
    assert.deepEqual([node.x,node.y],[-600,700]);
    assert.ok(graph.edges.some(e=>e.from==='physical:store-0'&&e.to===id));
  }
});

test('archived parent removes descendants from active graph',()=>{
  const data=fixture();data.physical_stores[0].archived=true;
  const graph=buildGraph(data,layout());
  assert.equal(graph.totalStores,1);
  assert.ok(graph.nodes.every(n=>!n.id.includes('store-0')));
});

test('zoom preserves the world coordinate under the pointer and clamps limits',()=>{
  const v={x:-240,y:100,zoom:.8},point={x:300,y:250};
  const next=zoomAt(v,1.6,point);
  assert.equal((point.x-v.x)/v.zoom,(point.x-next.x)/next.zoom);
  assert.equal((point.y-v.y)/v.zoom,(point.y-next.y)/next.zoom);
  assert.equal(zoomAt(v,100,point).zoom,2);assert.equal(zoomAt(v,.001,point).zoom,.12);
});

test('fit and viewport culling handle negative positions and empty graphs',()=>{
  const nodes=[{x:-300,y:-100,width:260,height:182},{x:400,y:300,width:260,height:182}];
  const v=fitViewport(nodes,1200,800);
  assert.ok(nodes.every(n=>visibleInViewport(n,v,1200,800,0)));
  assert.equal(visibleInViewport({x:100000,y:100000,width:260,height:182},v,1200,800),false);
  assert.ok(Number.isFinite(fitViewport([],0,0).zoom));
});

test('new channel in a collapsed late store is revealed without expanding every store or moving cards',()=>{
  const data=fixture(50),saved=layout();
  saved.collapsed=data.physical_stores.map(s=>'physical:'+s.id);
  saved.viewport={x:90000,y:-70000,zoom:.12};
  saved.positions['physical:store-1']={x:-400,y:800};
  data.channel_stores.push({id:'new-channel',physical_store_id:'store-49',name:'新增渠道店',platform:'meituan'});
  const before=JSON.stringify({data,saved});
  assert.equal(buildGraph(data,saved).nodes.some(n=>n.id==='channel:new-channel'),false);
  const revealed=revealNode(data,saved,'channel:new-channel',1000,600);
  assert.ok(revealed);
  assert.equal(revealed.layout.collapsed.length,49);
  assert.ok(!revealed.layout.collapsed.includes('physical:store-49'));
  assert.ok(revealed.graph.edges.some(e=>e.from==='physical:store-49'&&e.to==='channel:new-channel'));
  assert.ok(visibleInViewport(revealed.target,revealed.layout.viewport,1000,600,0));
  assert.equal(revealed.target.x*revealed.layout.viewport.zoom+revealed.layout.viewport.x+revealed.target.width*revealed.layout.viewport.zoom/2,500);
  assert.deepEqual(revealed.layout.positions,saved.positions);
  assert.equal(JSON.stringify({data,saved}),before);
  // The persisted camera and expansion keep the card visible on the next mount.
  const reloaded=buildGraph(data,JSON.parse(JSON.stringify(revealed.layout)));
  assert.ok(visibleInViewport(reloaded.nodes.find(n=>n.id==='channel:new-channel'),revealed.layout.viewport,1000,600,0));
});

test('reveal also expands an agent parent and respects existing dragged positions',()=>{
  const data=fixture(),saved=layout();saved.collapsed=['physical:store-0','physical:store-1'];
  const id='agent:store-1-jd_instant-manager';saved.positions[id]={x:-12000,y:35000};
  const revealed=revealNode(data,saved,id,375,480);
  assert.deepEqual([revealed.target.x,revealed.target.y],[-12000,35000]);
  assert.deepEqual(revealed.layout.collapsed,['physical:store-0']);
  assert.ok(visibleInViewport(revealed.target,revealed.layout.viewport,375,480,0));
});

test('reveal does not manufacture missing or archived nodes',()=>{
  const data=fixture(),saved=layout();
  assert.equal(revealNode(data,saved,'channel:missing',1000,600),null);
  data.physical_stores[0].archived=true;
  assert.equal(revealNode(data,saved,'channel:store-0-meituan',1000,600),null);
});

test('new agents stay near a moved channel and avoid a hidden card in the preferred slot',()=>{
  const data=fixture(), saved=layout(), agent=data.agents[0], id='agent:'+agent.id;
  const channel='channel:'+agent.channel_store_id;
  saved.positions[channel]={x:8500,y:-7000};
  saved.positions['agent:'+data.agents.at(-1).id]={x:8790,y:-7000};
  saved.collapsed=['physical:store-1'];
  const result=revealNode(data,saved,id,900,600,true);
  assert.deepEqual(result.layout.positions[id],{x:8500,y:-6788});
  assert.ok(!saved.positions[id]);
  for(const node of buildGraph(data,{...result.layout,collapsed:[]}).nodes){
    if(node.id===id)continue;
    assert.ok(Math.abs(node.x-result.target.x)>=290 || Math.abs(node.y-result.target.y)>=212);
  }
  assert.ok(visibleInViewport(result.target,result.layout.viewport,900,600,0));
  assert.deepEqual(revealNode(data,result.layout,id,900,600,true).layout.positions,result.layout.positions);
});
