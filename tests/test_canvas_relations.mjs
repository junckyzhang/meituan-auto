import test from 'node:test';
import assert from 'node:assert/strict';
import {connectionDraft,connectionChoices} from '../frontend/assets/canvas-relations.mjs';
import {buildGraph} from '../frontend/assets/canvas-model.mjs';

function fixture(){return {
  operators:[{id:'o1',name:'运营一',physical_store_ids:['p1']},{id:'o2',name:'运营二',physical_store_ids:[]}],
  physical_stores:[{id:'p1',name:'实体一',relation_version:2},{id:'p2',name:'实体二',relation_version:1}],
  channel_stores:[{id:'c1',name:'美团一',physical_store_id:'p1',platform:'meituan',relation_version:1},{id:'c2',name:'美团二',physical_store_id:'p2',platform:'meituan',relation_version:1}],
  agents:[{id:'a1',kind:'manager',channel_store_id:'c1',lifecycle:'disabled',current_version:1,relation_version:1}]
};}

test('both drag directions resolve to one authoritative parent/child request',()=>{
  const data=fixture();
  for(const [from,to] of [['operator:o2','physical:p1'],['physical:p2','channel:c1'],['channel:c2','agent:a1']]){
    const forward=connectionDraft(data,from,to),reverse=connectionDraft(data,to,from);
    assert.deepEqual(forward.request,reverse.request);
    assert.equal(forward.changed,true);assert.ok(forward.previous);assert.ok(forward.message.includes('更换'));
  }
});

test('new owner and duplicate existing edge are distinct and planning never mutates data',()=>{
  const data=fixture(),before=JSON.stringify(data);
  assert.equal(connectionDraft(data,'operator:o2','physical:p2').previous,null);
  assert.equal(connectionDraft(data,'operator:o1','physical:p1').changed,false);
  assert.deepEqual(connectionDraft(data,'operator:o2','physical:p1').request,
    {parent:'operator:o2',child:'physical:p1',expected_parent:'operator:o1',expected_version:2});
  assert.equal(JSON.stringify(data),before);
});

test('self, cross-level, archived, missing and legacy ambiguous owners are rejected',()=>{
  const data=fixture();
  for(const pair of [['physical:p1','physical:p1'],['operator:o1','agent:a1'],['channel:c1','channel:c2'],['missing:x','agent:a1']])assert.throws(()=>connectionDraft(data,...pair));
  data.physical_stores[1].archived=true;
  assert.throws(()=>connectionDraft(data,'physical:p2','channel:c1'));
  data.operators[1].physical_store_ids=['p1'];
  assert.throws(()=>connectionDraft(data,'operator:o2','physical:p1'),/多个负责人/);
});

test('after a server ownership change the graph removes the old edge and shows exactly one new edge',()=>{
  const data=fixture(),layout={positions:{},collapsed:[]};
  data.channel_stores[0].physical_store_id='p2';
  data.agents[0].channel_store_id='c2';
  data.operators[0].physical_store_ids=[];data.operators[1].physical_store_ids=['p1'];
  const graph=buildGraph(data,layout);
  for(const [child,parent] of [['physical:p1','operator:o2'],['channel:c1','physical:p2'],['agent:a1','channel:c2']]){
    assert.deepEqual(graph.edges.filter(e=>e.to===child),[{from:parent,to:child}]);
  }
});

test('picker includes offscreen nodes but omits descendants of archived stores',()=>{
  const data=fixture();assert.equal(connectionChoices(data,'agent').parents.length,2);
  data.physical_stores[0].archived=true;
  const choices=connectionChoices(data,'agent');
  assert.deepEqual(choices.parents,[['channel:c2','美团二']]);assert.deepEqual(choices.children,[]);
});
