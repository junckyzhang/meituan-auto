import test from 'node:test';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {parsePart,snapshot} from '../chrome-extension/policy.mjs';

const body=(values={})=>({code:0,data:[{groupId:'total',indicators:Object.entries({poi_view_uv:100,poi_enter_uv:20,poi_ord_uv:0,...values}).map(([index,value])=>({index,value}))}]});
test('traffic accepts numeric counters and exact numeric strings, retaining zero and percent units',()=>{
  const parsed=parsePart('funnel',body({poi_view_uv:'1,234',poi_enter_uv:' 20 ',poi_ord_uv:'0',poi_view_enter_rate:'1.62%',poi_enter_ord_rate:'--'}));
  assert.equal(parsed.poi_view_uv,1234);assert.equal(parsed.poi_enter_uv,20);assert.equal(parsed.poi_ord_uv,0);
  assert.equal(parsed.poi_view_enter_rate,1.62);assert.equal(parsed.poi_enter_ord_rate,null);
  const record=snapshot('traffic','test',parsed,new Set(['funnel']));
  const checked=spawnSync('python3',['-c','import json,sys; from backend.app.collection import validate_snapshot; validate_snapshot(json.load(sys.stdin),"traffic","test")'],
    {input:JSON.stringify(record),encoding:'utf8',cwd:new URL('..',import.meta.url)});
  assert.equal(checked.status,0,checked.stderr);
});
test('missing core counts never become zero and invalid amounts are not coerced',()=>{
  for(const value of [null,undefined,'','--','—'])assert.throws(()=>parsePart('funnel',body({poi_ord_uv:value})),/TRAFFIC_METRIC_MISSING/);
  for(const value of [true,{},[],NaN,-1,'1,23','1万','1abc','10%',1.5,'1.5','-1','Infinity','1e5'])
    assert.throws(()=>parsePart('funnel',body({poi_ord_uv:value})),/TRAFFIC_METRIC_INVALID/,String(value));
});
test('only one complete total group is accepted and errors contain no merchant data',()=>{
  assert.throws(()=>parsePart('funnel',{data:[{groupId:'paid',indicators:[]}]}),/TRAFFIC_TOTAL_MISSING/);
  const b=body();b.data.push(b.data[0]);assert.throws(()=>parsePart('funnel',b),/TRAFFIC_TOTAL_AMBIGUOUS/);
  const duplicate=body();duplicate.data[0].indicators.push({index:'poi_ord_uv',value:1});
  assert.throws(()=>parsePart('funnel',duplicate),/TRAFFIC_METRIC_AMBIGUOUS/);
  const invalid=body({poi_ord_uv:'secret-merchant-value'});invalid.url='https://private.example';
  assert.throws(()=>parsePart('funnel',invalid),e=>{
    assert.equal(e.stage,'metrics');assert.equal(e.metricDiagnostic.fields.poi_ord_uv,'string');
    assert.doesNotMatch(JSON.stringify(e),/secret|private/);return e.message==='TRAFFIC_METRIC_INVALID';
  });
  assert.throws(()=>parsePart('funnel',{code:500,message:'private',data:[]}),/TRAFFIC_API_REJECTED/);
  assert.throws(()=>parsePart('funnel',{data:{}}),/TRAFFIC_RESPONSE_FORMAT_INVALID/);
});
