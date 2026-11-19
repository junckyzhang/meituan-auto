import test from 'node:test';
import assert from 'node:assert/strict';
import {collectionGate,ensureAgentSession} from '../frontend/assets/agent-session.mjs';

function fixture(status='login_required'){
  return {member:{role:'admin'},physical_stores:[{id:'parent',archived:false}],
    channel_stores:[{id:'store',physical_store_id:'parent',cookie_id:'cookie',chrome_profile_id:'profile',external_store_id:'merchant',session_status:status}],
    agents:[{id:'agent',channel_store_id:'store',relation_version:1,lifecycle:'disabled'}]};
}

test('bound but unverified store can start verification instead of a dead disabled button',()=>{
  for(const status of ['login_required','identity_unverified','store_mismatch','state_saved']){
    const data=fixture(status);
    assert.deepEqual(collectionGate(data.channel_stores[0],data.physical_stores[0],'admin').blocked,false);
    assert.equal(collectionGate(data.channel_stores[0],data.physical_stores[0],'admin').verify,true);
  }
});

test('missing binding, merchant ID, scope, archival or write access still blocks',()=>{
  for(const change of [{cookie_id:null},{chrome_profile_id:null},{external_store_id:null},{archived:true}]){
    const data=fixture();Object.assign(data.channel_stores[0],change);
    assert.equal(collectionGate(data.channel_stores[0],data.physical_stores[0],'admin').blocked,true);
  }
  const data=fixture();
  assert.equal(collectionGate(data.channel_stores[0],data.physical_stores[0],'viewer').blocked,true);
  assert.equal(collectionGate(data.channel_stores[0],{archived:true},'admin').blocked,true);
  assert.equal(collectionGate(data.channel_stores[0],null,'admin').blocked,true);
});

test('reconnected login_required session verifies then rereads ready state',async()=>{
  const requests=[];let current=fixture();let completed=false;
  const api=async(path,method)=>{requests.push([path,method]);if(path==='/local/overview')return structuredClone(current);return {id:'verify'};};
  const result=await ensureAgentSession('agent',api,async command=>{assert.equal(command.id,'verify');current=fixture('ready');completed=true;});
  assert.equal(completed,true);assert.equal(result.channel.session_status,'ready');
  assert.deepEqual(requests.map(r=>r[0]),['/local/overview','/local/channels/store/browser/verify','/local/overview']);
});

test('already-ready latest server state does not queue redundant verification',async()=>{
  const result=await ensureAgentSession('agent',async path=>{assert.equal(path,'/local/overview');return fixture('ready');},()=>assert.fail('should not verify'));
  assert.equal(result.channel.session_status,'ready');
});

test('failed verification and missing rules stop before collection is possible',async()=>{
  for(const message of ['缺少门店识别规则','门店不符','连接程序离线']){
    await assert.rejects(ensureAgentSession('agent',async path=>path==='/local/overview'?fixture():{id:'verify'},async()=>{throw new Error(message);}),new RegExp(message));
  }
  await assert.rejects(ensureAgentSession('agent',async path=>path==='/local/overview'?fixture():{id:'verify'},async()=>{}),/未通过/);
});

test('binding changes during verification cannot launch another store or profile',async()=>{
  for(const change of [{cookie_id:'other'},{chrome_profile_id:'other'}]){
    let current=fixture();
    await assert.rejects(ensureAgentSession('agent',async path=>path==='/local/overview'?structuredClone(current):{id:'verify'},async()=>{
      current=fixture('ready');Object.assign(current.channel_stores[0],change);
    }),/绑定已变化/);
  }
  let current=fixture();
  await assert.rejects(ensureAgentSession('agent',async path=>path==='/local/overview'?structuredClone(current):{id:'verify'},async()=>{
    current=fixture('ready');current.agents[0].relation_version=2;
  }),/绑定已变化/);
});

test('desktop Profile reads skip the DOM verify loop even after old rule failure',async()=>{
  for(const status of ['login_required','identity_unverified','store_mismatch','ready']){
    const data=fixture(status);Object.assign(data.channel_stores[0],{platform:'meituan',source_directory:'Profile 2',verification_error:'IDENTITY_UNVERIFIED'});
    const requests=[];
    const result=await ensureAgentSession('agent',async path=>{requests.push(path);return data;},()=>assert.fail('must not queue old DOM verification'));
    assert.equal(result.gate.probe,true);assert.equal(result.gate.verify,false);
    assert.deepEqual(requests,['/local/overview']);
  }
});
test('desktop probe never skips binding, actual store ID or write scope checks',()=>{
  const data=fixture();const channel=data.channel_stores[0];Object.assign(channel,{platform:'meituan',source_directory:'Profile 2'});
  for(const changes of [{external_store_id:null},{cookie_id:null},{chrome_profile_id:null},{session_status:'revoked'},{archived:true}])
    assert.equal(collectionGate({...channel,...changes},data.physical_stores[0],'admin').blocked,true);
  assert.equal(collectionGate(channel,data.physical_stores[0],'viewer').blocked,true);
});
