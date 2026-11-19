import test from 'node:test';
import assert from 'node:assert/strict';
import {browserWaitMilliseconds,waitBrowserCommand} from '../frontend/assets/browser-wait.mjs';
test('login waiting includes full queue and execution lease rather than stopping at 140 seconds',async()=>{
  assert.ok(browserWaitMilliseconds('login')>=210000);
  assert.ok(browserWaitMilliseconds('agent.collect_products')>=760000);
  let time=0;const phases=[];
  const result=await waitBrowserCommand({id:'login',kind:'login'},{now:()=>time,sleep:async ms=>{time+=ms;},onProgress:v=>phases.push(v),api:async()=>({status:time<110000?'queued':time<180000?'running':'succeeded'})});
  assert.equal(result.status,'succeeded');assert.equal(phases.length,2);
});
test('server failure is shown immediately and queue exhaustion names the connector',async()=>{
  await assert.rejects(waitBrowserCommand({id:'x',kind:'login'},{api:async()=>({status:'failed',error_code:'BROWSER_NOT_CLAIMED'}),errors:{BROWSER_NOT_CLAIMED:'连接程序未领取'}}),/连接程序未领取/);
  let time=0;
  await assert.rejects(waitBrowserCommand({id:'x',kind:'login'},{now:()=>time,sleep:async ms=>{time+=ms;},api:async()=>({status:'queued'})}),/一直未领取/);
});
