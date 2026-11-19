import test from 'node:test';
import assert from 'node:assert/strict';
import {chromeChoices,chromeLoginPayload,chromeSelectionLabel,watchChromeChoices} from '../frontend/assets/chrome-profiles.mjs';

test('existing named Chrome profiles are selectable without leaking paths or mixing hosts',()=>{
  const choices=chromeChoices({hosts:[{id:'host-a',online:true,name:'Mac'},{id:'host-b',online:false}],
    profiles:[{id:'bound',name:'重庆001',source_directory:'Profile 2',host_id:'host-a'}],
    existing_profiles:[{host_id:'host-a',directory:'Profile 3',name:'重庆002'},{host_id:'host-b',directory:'Profile 2',name:'Offline'}]},'bound');
  assert.equal(choices.length,3);
  assert.match(choices[0][1],/重庆001.*Profile 2.*当前绑定/);
  assert.deepEqual(chromeLoginPayload(choices[1][0],'ignored'),{host_id:'host-a',source_directory:'Profile 3'});
  assert.deepEqual(chromeLoginPayload(choices[0][0],'ignored'),{profile_id:'bound'});
  assert.deepEqual(chromeLoginPayload(choices[2][0],'new name'),{host_id:'host-a',profile_name:'new name'});
});

test('older host responses still allow managed profiles and offline hosts supply no choices',()=>{
  assert.equal(chromeChoices({hosts:[{id:'a',online:true}],profiles:[]}).length,1);
  assert.deepEqual(chromeChoices({hosts:[{id:'a',online:false}],profiles:[]}),[]);
});

test('opening an existing profile requires an explicit choice even with an old binding',()=>{
  const choices=chromeChoices({hosts:[{id:'mac',online:true}],
    profiles:[{id:'old',host_id:'mac',name:'重庆九龙坡001店'}],
    existing_profiles:[{host_id:'mac',directory:'Profile 2',name:'重庆001'}]},'old');
  assert.throws(()=>chromeLoginPayload('','ignored'),/选择/);
  assert.throws(()=>chromeSelectionLabel(choices,''),/选择/);
  const selection='existing:mac:Profile 2';
  assert.match(chromeSelectionLabel(choices,selection),/重庆001.*Profile 2/);
  assert.deepEqual(chromeLoginPayload(selection,'重庆九龙坡001店'),{host_id:'mac',source_directory:'Profile 2'});
});

test('every discovered account remains visible while another stores binding is unavailable',()=>{
  const choices=chromeChoices({hosts:[{id:'mac',online:true}],profiles:[],existing_profiles:[
    {host_id:'mac',directory:'Default',name:'juncky'},
    {host_id:'mac',directory:'Profile 1',name:'1'},
    {host_id:'mac',directory:'Profile 2',name:'重庆001',unavailable_reason:'PROFILE_ALREADY_BOUND'},
    {host_id:'mac',directory:'Profile 3',name:'002店'}]});
  assert.equal(choices.length,5);
  assert.match(choices[2][1],/重庆001.*已绑定其他门店/);assert.equal(choices[2][2],true);
  assert.throws(()=>chromeSelectionLabel(choices,choices[2][0]),/已绑定其他门店/);
  assert.match(chromeSelectionLabel(choices,choices[3][0]),/002店/);
});
test('occupied profile explains the store while an inactive reservation stays selectable',()=>{
  const choices=chromeChoices({hosts:[{id:'mac',online:true}],profiles:[],existing_profiles:[
    {host_id:'mac',directory:'Profile 3',name:'002店',unavailable_reason:'PROFILE_ALREADY_BOUND',bound_store_name:'美团二号店'},
    {host_id:'mac',directory:'Profile 4',name:'003店',unavailable_reason:null}]});
  assert.match(choices[0][1],/已绑定：美团二号店/);assert.equal(choices[0][2],true);
  assert.equal(choices[1][2],false);assert.match(chromeSelectionLabel(choices,choices[1][0]),/003店/);
});

test('open picker refreshes newly discovered accounts and ignores an in-flight response after closing',async()=>{
  let resolve,open=true,calls=0;const applied=[],errors=[];
  const watch=watchChromeChoices({interval:60000,load:()=>{calls++;return new Promise(r=>resolve=r);},
    isOpen:()=>open,apply:options=>applied.push(options),onError:error=>errors.push(error)});
  try{
    const refresh=watch.refresh();await watch.refresh();assert.equal(calls,1);
    resolve({existing_profiles:[{directory:'Profile 4',name:'新店'}]});await refresh;
    assert.equal(applied[0].existing_profiles[0].name,'新店');
    const pending=watch.refresh();open=false;resolve({existing_profiles:[]});await pending;
    assert.equal(applied.length,1);assert.equal(errors.length,0);
  }finally{watch.stop();}
});
test('refresh failure preserves choices and a stopped picker never updates another dialog',async()=>{
  let fail=true;const applied=[],errors=[];
  const watch=watchChromeChoices({interval:60000,load:async()=>{if(fail)throw Error('offline');return {};},
    isOpen:()=>true,apply:options=>applied.push(options),onError:error=>errors.push(error.message)});
  await watch.refresh();assert.deepEqual(errors,['offline']);assert.equal(applied.length,0);
  fail=false;await watch.refresh();assert.equal(applied.length,1);
  watch.stop();await watch.refresh();assert.equal(applied.length,1);
});
