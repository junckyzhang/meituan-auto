import test from 'node:test';
import assert from 'node:assert/strict';
import {executePromotion} from '../chrome-extension/promotion-write.mjs';
import {promotionDOM} from '../chrome-extension/promotion-dom.mjs';
import {promotionPage} from '../chrome-extension/promotion-page.mjs';
import {DesktopSession} from '../chrome-extension/session.mjs';
import {promoDocument} from '../chrome-extension/policy.mjs';
import {spawnSync} from 'node:child_process';

const url='https://waimaieapp.meituan.com/ad/v1/rpc?bsid=test#/subapp/isomor_sg_onestop/pages/onestop/index';
function fixture({field='base_bid',before=1.7,target=1.8,expected=before,readOnly=false,failAt,deny=false}={}){
  const events=[];let value=before,editor=before;
  const session={job:{kind:readOnly?'agent.promotion_read':'agent.promotion_write',source_directory:'Profile 2',expected_store_id:'store',
    promotion:{field,target,expected_before:expected}},deadline:Date.now()+60000,
    active:async()=>{},check:async()=>{},headerIdentity:async()=>{events.push('identity');},capturePromotionEntry:async()=>{},
    openPromo:async()=>events.push('open-page'),reload:async()=>events.push('reload'),frames:async()=>[{id:'ad',parentId:'main',url}],
    authorizeWrite:async()=>{events.push('permit');if(deny)throw Error('PROMOTION_WRITE_DENIED');},
    evaluate:async(frame,fn,args)=>{
      assert.equal(fn,promotionDOM);events.push(args.action);
      if(args.action===failAt)throw Error('lost response');
      switch(args.action){
        case 'probe':return {rows:1,dialogs:1,tab:1};
        case 'read':return {value:args.field==='daily_budget'&&readOnly?100:value};
        case 'open':return {value};
        case 'editor':return {value:editor};
        case 'set':editor=target;return {set:true};
        case 'save':assert.ok(events.includes('permit'));value=editor;return {submitted:true};
        case 'closed':return {closed:true};
      }
    }};
  return {session,events};
}
test('bid and budget execute through editor, one permit, one save and fresh readback',async()=>{
  for(const field of ['base_bid','daily_budget']){
    const {session,events}=fixture({field});const result=await executePromotion(session);
    assert.deepEqual({...result.promotion_result,verified_at:null},{field,before:1.7,after:1.8,target:1.8,verified_at:null});
    assert.equal(events.filter(x=>x==='permit').length,1);assert.equal(events.filter(x=>x==='save').length,1);
    assert.equal(events.filter(x=>x==='reload').length,2);
    assert.ok(events.lastIndexOf('read')>events.lastIndexOf('reload'));
    assert.equal(result.identity_evidence.observed_store_id,'store');assert.deepEqual(result.identity_evidence.parts,[]);
    assert.match(result.promotion_result.verified_at,/\+00:00$/);
    assert.equal(result.identity_evidence.observed_at,result.promotion_result.verified_at);
  }
});
test('a delayed exposure tab after refresh is awaited before editing',async()=>{
  const {session,events}=fixture();const evaluate=session.evaluate;let tabs=0;
  session.evaluate=async(frame,fn,args)=>{
    if(args.action==='probe'&&tabs<2)return {rows:0,dialogs:0,tab:1};
    if(args.action==='read'&&tabs<2)return {error:'PROMOTION_FIELD_NOT_FOUND'};
    if(args.action==='tab'){tabs++;return tabs<2?{error:'PROMOTION_TAB_UNAVAILABLE'}:{ok:true};}
    return evaluate(frame,fn,args);
  };
  const result=await executePromotion(session);
  assert.equal(tabs,2);assert.equal(result.promotion_result.after,1.8);
  assert.equal(events.filter(x=>x==='save').length,1);
});
test('unchanged amount and read-only verification never request save permission',async()=>{
  for(const options of [{target:1.7},{readOnly:true}]){
    const {session,events}=fixture(options);const result=await executePromotion(session);
    assert.ok(!events.includes('permit'));assert.ok(!events.includes('save'));
    if(options.readOnly)assert.equal(result.promotion_result.daily_budget,100);
  }
});
test('real extension receipts pass Python connector identity and promotion validation',async()=>{
  for(const readOnly of [false,true]){
    const {session}=fixture({readOnly});const result=await executePromotion(session);
    const checked=spawnSync('python3',['-c',[
      'import json,sys',
      'from backend.app.collection import validate_identity_evidence',
      'from backend.app.promotion import validate_result',
      'r,p,read=json.load(sys.stdin)',
      "validate_identity_evidence(r['identity_evidence'],'store')",
      "validate_result(r['promotion_result'],p,read)"
    ].join('\n')],{input:JSON.stringify([result,session.job.promotion,readOnly]),encoding:'utf8',cwd:new URL('..',import.meta.url)});
    assert.equal(checked.status,0,checked.stderr);
  }
});
test('unexpected current amount and changed identity stop before opening or saving',async()=>{
  const {session,events}=fixture({expected:1.6});
  await assert.rejects(executePromotion(session),/PROMOTION_VALUE_CHANGED/);assert.ok(!events.includes('open'));
  const other=fixture();other.session.headerIdentity=async()=>{throw Error('STORE_MISMATCH');};
  await assert.rejects(executePromotion(other.session),/STORE_MISMATCH/);assert.ok(!other.events.includes('save'));
});
test('a rejected permit never clicks save and an ambiguous save is never retried',async()=>{
  const denied=fixture({deny:true});await assert.rejects(executePromotion(denied.session),/PROMOTION_WRITE_DENIED/);
  assert.ok(!denied.events.includes('save'));
  const lost=fixture({failAt:'save'});await assert.rejects(executePromotion(lost.session),/PROMOTION_RESULT_UNKNOWN/);
  assert.equal(lost.events.filter(x=>x==='save').length,1);
});
test('multiple live promotion frames cannot select a guessed edit target',async()=>{
  const {session,events}=fixture();session.frames=async()=>[{id:'a',parentId:'m',url},{id:'b',parentId:'m',url}];
  await assert.rejects(executePromotion(session),/PROMOTION_ENTRY_AMBIGUOUS/);assert.ok(!events.includes('save'));
});

// A small element tree exercises label traversal, scoping and controls together.
class Element{
  constructor(tag,text='',attrs={},children=[]){Object.assign(this,{tag,text,attrs,children,hidden:false});for(const child of children)child.parentElement=this;}
  get textContent(){return this.text+this.children.map(n=>n.textContent).join('');}
  get className(){return this.attrs.class||'';}
  getClientRects(){return this.hidden?[]:[{}];}
  getAttribute(name){return this.attrs[name]??null;}
  contains(node){return this.children.some(n=>n===node||n.contains(node));}
  querySelectorAll(selector){
    const match=(node,s)=>{
      if(s==='*')return true;
      if(s.startsWith('.'))return node.className.split(' ').includes(s.slice(1));
      const m=s.match(/^(\w+)?(?:\[([\w-]+)(\*)?="([^"]+)"\])?$/);
      return !!m&&(!m[1]||node.tag===m[1])&&(!m[2]||(m[3]?node.getAttribute(m[2])?.includes(m[4]):node.getAttribute(m[2])===m[4]));
    };
    const all=this.children.flatMap(n=>[n,...n.querySelectorAll('*')]);
    return all.filter(n=>selector.split(',').some(s=>match(n,s.trim())));
  }
  click(){this.onclick?.();}
}
function domFixture({field='base_bid',amount='1.70元',combined=false,duplicateRow=false,duplicateSave=false,wrongDialog=false,stepper=false,readonly=false,roleSave=false}={}){
  const clicked=[];
  globalThis.getComputedStyle=()=>({visibility:'visible',display:'block'});
  const label=field==='base_bid'?'推广出价':'每日预算';
  const input=Object.assign(new Element('input'),{value:amount.replace('>',''),type:'text',disabled:false,readOnly:readonly,min:'.1',max:'1000',dispatchEvent:()=>{},blur:()=>{}});
  globalThis.HTMLInputElement=function(){};
  Object.defineProperty(HTMLInputElement.prototype,'value',{set(value){this.value=value;}});
  const save=new Element(roleSave?'div':'button','保存',roleSave?{role:'button'}:{});save.onclick=()=>clicked.push('save');
  const plus=new Element('button','+',{class:'isomor-stepper-plus-side-r'});plus.onclick=()=>{clicked.push('plus');input.value='1.8';};
  const dialog=new Element('div',wrongDialog?'修改其他设置':'修改'+label,{role:'dialog'},[input,save,...(duplicateSave?[new Element('button','确认')]:[]),...(stepper?[plus]:[])]);
  function makeRow(rowLabel=label,rowAmount=amount){
    const arrow=new Element('i','>',{class:'arrow-right'});arrow.onclick=()=>clicked.push('open');
    return new Element('div','',{},combined?[new Element('span',rowLabel+rowAmount),arrow]:
      [new Element('span',rowLabel),new Element('span',rowAmount),arrow]);
  }
  const row=makeRow(),other=makeRow(field==='base_bid'?'每日预算':'推广出价',field==='base_bid'?'80':'0.5元');
  const body=new Element('body','',{},[row,other,dialog,...(duplicateRow?[makeRow()]:[])]);
  globalThis.document={body,querySelectorAll:selector=>body.querySelectorAll(selector)};
  return {clicked,input,dialog,row,other};
}
test('DOM edit targets the amount arrow and saves only the matching single popup input',()=>{
  const {clicked,input}=domFixture();
  assert.deepEqual(promotionDOM({action:'open',field:'base_bid'}),{value:1.7});assert.deepEqual(clicked,['open']);
  assert.deepEqual(promotionDOM({action:'set',field:'base_bid',target:1.8}),{set:true});assert.equal(input.value,'1.80');
  assert.deepEqual(promotionDOM({action:'save',field:'base_bid',target:1.8}),{submitted:true});assert.deepEqual(clicked,['open','save']);
});
test('DOM rejects ambiguous arrows/saves, wrong field popup and unaccepted input value',()=>{
  let f=domFixture({duplicateRow:true});assert.equal(promotionDOM({action:'open',field:'base_bid'}).error,'PROMOTION_ENTRY_AMBIGUOUS');assert.deepEqual(f.clicked,[]);
  f=domFixture({duplicateSave:true});assert.equal(promotionDOM({action:'save',field:'base_bid',target:1.7}).error,'PROMOTION_SAVE_AMBIGUOUS');assert.deepEqual(f.clicked,[]);
  f=domFixture({wrongDialog:true});assert.equal(promotionDOM({action:'save',field:'base_bid',target:1.7}).error,'PROMOTION_DIALOG_NOT_FOUND');
  f=domFixture();assert.equal(promotionDOM({action:'save',field:'base_bid',target:1.8}).error,'PROMOTION_INPUT_MISMATCH');assert.deepEqual(f.clicked,[]);
});

test('budget 80 and bid 0.5 rows accept unitless amounts and unit-suffixed popup input',()=>{
  for(const [field,amount,target] of [['daily_budget','80',100],['base_bid','0.5元',.6]]){
    const {clicked,input}=domFixture({field,amount,combined:true,stepper:true,roleSave:true});
    assert.deepEqual(promotionDOM({action:'probe',field}),{rows:1,dialogs:1,tab:0});
    assert.deepEqual(promotionDOM({action:'open',field}),{value:field==='base_bid'?.5:80});
    assert.deepEqual(promotionDOM({action:'editor',field}),{value:field==='base_bid'?.5:80});
    assert.deepEqual(promotionDOM({action:'set',field,target}),{set:true});
    assert.equal(input.value,target.toFixed(2));
    assert.deepEqual(promotionDOM({action:'save',field,target}),{submitted:true});
    assert.deepEqual(clicked,['open','save']); // Editable bid uses direct entry, not +/-.
  }
});
test('readonly legacy input retains stepper and a nested popup keeps its sibling save footer',()=>{
  let f=domFixture({stepper:true,readonly:true});
  assert.equal(promotionDOM({action:'set',field:'base_bid',target:1.8}).stepped,true);
  assert.deepEqual(f.clicked,['plus']);
  f=domFixture();
  const content=new Element('div','推广出价',{class:'isomor-popup-content'},[f.input]);
  const save=f.dialog.children[1];f.dialog.children=[content,save];content.parentElement=f.dialog;
  assert.deepEqual(promotionDOM({action:'save',field:'base_bid',target:1.7}),{submitted:true});
  assert.deepEqual(f.clicked,['save']);
});
test('probe chooses visible settings content in root, redirected or session-root documents',async()=>{
  for(const frame of [{id:'main',url:'https://shangoue.meituan.com/#'+url},
    {id:'child',url:'https://waimaieapp.meituan.com/ad/v1/rpc',sessionId:'oopif'},
    {id:'child',url:'https://waimaieapp.meituan.com/subapp/isomor_sg_onestop/pages/onestop/index',parentId:'main'}]){
    const {session,events}=fixture();session.frames=async()=>[frame];
    assert.equal((await executePromotion(session)).promotion_result.after,1.8);
    assert.equal(events.filter(x=>x==='save').length,1);
  }
  assert.equal(promoDocument('https://waimaieapp.meituan.com.evil.test/ad/v1/rpc'),false);
  assert.equal(promoDocument('http://waimaieapp.meituan.com/ad/v1/rpc'),false);
});
test('empty shells and hidden stale promotion documents do not hide the unique active settings',async()=>{
  const {session}=fixture();const evaluated=[];
  session.frames=async()=>[{id:'shell',url:'https://shangoue.meituan.com/#'+url},{id:'hidden',url},{id:'live',url}];
  session.frameVisible=async frame=>frame.id!=='hidden';
  session.evaluate=async(frame,fn,args)=>{evaluated.push(frame.id);return {rows:frame.id==='live'?1:0,dialogs:0,tab:0};};
  assert.equal((await promotionPage(session,'base_bid')).id,'live');
  assert.deepEqual(evaluated,['shell','live']);
});
test('page recognition recovers a detached document and clicks the exposure tab only once while loading',async()=>{
  const {session}=fixture();const selected=new Set();let clicks=0;
  session.frames=async()=>[{id:'gone',url},{id:'live',url,loaderId:'loader'}];
  session.evaluate=async(frame,fn,args)=>{
    if(frame.id==='gone')throw Error('DESKTOP_PAGE_SCRIPT_FAILED');
    if(args.action==='tab'){clicks++;return {ok:true};}
    return {rows:0,dialogs:0,tab:1};
  };
  for(let i=0;i<3;i++)assert.equal(await promotionPage(session,'base_bid',{tab:true,tabSelections:selected}),null);
  assert.equal(clicks,1);
});
test('cross-origin session frame roots retain the parent link and visibility is checked through the owner',async()=>{
  const session=new DesktopSession(7,{duration_seconds:60},async()=>{});
  session.sessions.add('oopif');const calls=[];
  session.check=async()=>{};
  session.send=async(method,params,sessionId)=>{
    calls.push([method,params,sessionId]);
    if(method==='Page.getFrameTree')return sessionId?{frameTree:{frame:{id:'ad',url,loaderId:'ad-loader'}}}:
      {frameTree:{frame:{id:'main',url:'https://shangoue.meituan.com/'},childFrames:[{frame:{id:'ad',url}}]}};
    if(method==='DOM.getFrameOwner')return {backendNodeId:5};
    if(method==='DOM.getBoxModel')return {model:{width:800,height:600}};
    if(method==='DOM.resolveNode')return {object:{objectId:'owner'}};
    if(method==='Runtime.callFunctionOn')return {result:{value:true}};
  };
  const frame=(await session.frames(true)).find(f=>f.id==='ad');
  assert.equal(frame.parentId,'main');assert.equal(frame.sessionId,'oopif');
  assert.equal(await session.frameVisible(frame),true);
  assert.ok(calls.some(([method,params,sessionId])=>method==='DOM.getFrameOwner'&&params.frameId==='ad'&&sessionId===undefined));
  const send=session.send;session.send=async(method,...args)=>method==='DOM.getBoxModel'?{model:{width:0,height:0}}:send(method,...args);
  assert.equal(await session.frameVisible(frame),false);
  session.send=async(method,...args)=>method==='Runtime.callFunctionOn'?{result:{value:false}}:send(method,...args);
  assert.equal(await session.frameVisible(frame),false);
});
