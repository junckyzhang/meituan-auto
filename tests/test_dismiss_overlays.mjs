import test from 'node:test';
import assert from 'node:assert/strict';
import {dismissOverlayDOM,dismissCollectionOverlay} from '../chrome-extension/dismiss-overlays.mjs';

class Node{
  constructor(tag,text='',attrs={},children=[]){Object.assign(this,{tag,text,attrs,children,hidden:false});for(const c of children)c.parentElement=this;}
  get textContent(){return this.text+this.children.map(c=>c.textContent).join('');}
  getAttribute(key){return this.attrs[key]??null;}
  contains(node){return this.children.some(c=>c===node||c.contains(node));}
  getClientRects(){return this.hidden?[]:[this.getBoundingClientRect()];}
  getBoundingClientRect(){return {left:0,top:0,width:40,height:20};}
  click(){this.onclick?.();this.parentElement?.click();}
  querySelectorAll(selector){
    const all=this.children.flatMap(c=>[c,...c.querySelectorAll('*')]);
    return all.filter(n=>selector.split(',').some(s=>s==='*'||s===n.tag||s==='[role="button"]'&&n.attrs.role==='button'||s==='[contenteditable="true"]'&&n.attrs.contenteditable==='true'));
  }
}
function fixture(text='我知道了',attrs={role:'dialog'},extra=[]){
  const button=new Node('button','',{},[new Node('span',text)]);
  const popup=new Node('div','平台活动',attrs,[button,...extra]);
  const body=new Node('body','',{},[popup]);let clicks=0;
  button.onclick=()=>{clicks++;popup.hidden=true;};
  globalThis.getComputedStyle=n=>({display:n.hidden?'none':'block',visibility:'visible',position:n.attrs.position||'static'});
  globalThis.document={body,querySelectorAll:s=>body.querySelectorAll(s),elementFromPoint:()=>button.children[0]};
  return {button,popup,body,clicks:()=>clicks};
}
for(const text of ['我知道了','暂不体验','不用','X','×']){
  test(`dismiss ${text} within a visible overlay once`,()=>{
    const f=fixture(text);
    assert.deepEqual(dismissOverlayDOM(),{dismissed:true});assert.equal(f.clicks(),1);
    assert.deepEqual(dismissOverlayDOM(),{dismissed:false});assert.equal(f.clicks(),1);
  });
}
test('icon-only close and custom floating advertisement are supported',()=>{
  const f=fixture('',{class:'advert-float'});
  f.button.attrs={'aria-label':'关闭广告'};document.elementFromPoint=()=>f.button;
  assert.deepEqual(dismissOverlayDOM(),{dismissed:true});assert.equal(f.clicks(),1);
  const g=fixture('X',{position:'fixed'});
  assert.deepEqual(dismissOverlayDOM(),{dismissed:true});assert.equal(g.clicks(),1);
});
test('ordinary page X, disabled buttons, hidden and covered overlays are not clicked',()=>{
  const ordinary=fixture('X',{});assert.equal(dismissOverlayDOM().dismissed,false);
  assert.equal(ordinary.clicks(),0);
  const disabled=fixture();disabled.button.disabled=true;assert.equal(dismissOverlayDOM().dismissed,false);
  const hidden=fixture();hidden.popup.hidden=true;assert.equal(dismissOverlayDOM().dismissed,false);
  fixture();document.elementFromPoint=()=>new Node('div','another popup');assert.equal(dismissOverlayDOM().dismissed,false);
});
test('does not close price/budget editors, authentication forms or click accept/purchase actions',()=>{
  for(const extra of [[new Node('input')],[new Node('span','每次进店出价 0.7元')],
    [new Node('span','修改预算')],[new Node('span','保存设置')],[new Node('span','扫码登录')]]){
    const f=fixture('X',{role:'dialog'},extra);
    assert.equal(dismissOverlayDOM().dismissed,false);assert.equal(f.clicks(),0);
  }
  for(const text of ['保存','确认','立即体验','立即购买','同意','取消订单','不用再提醒并开通']){
    const f=fixture(text);assert.equal(dismissOverlayDOM().dismissed,false);assert.equal(f.clicks(),0);
  }
});
test('expired attempt does not click an overlay',()=>{
  const f=fixture();assert.equal(dismissOverlayDOM({until:Date.now()-1}).dismissed,false);assert.equal(f.clicks(),0);
});
test('scan merchant shell and visible promotion iframe only, one dismissal per pass',async()=>{
  const visits=[];
  const session={frames:async()=>[
    {id:'shell',url:'https://shangoue.meituan.com/'},
    {id:'hidden',url:'https://waimaieapp.meituan.com/ad/v1/rpc'},
    {id:'foreign',url:'https://example.org/ad/v1/rpc'},
    {id:'promo',url:'https://waimaieapp.meituan.com/ad/v1/rpc'}],
    frameVisible:async f=>f.id!=='hidden',check:async()=>{},
    evaluate:async(f,fn)=>{assert.equal(fn,dismissOverlayDOM);visits.push(f.id);return {dismissed:f.id==='promo'};}};
  assert.equal(await dismissCollectionOverlay(session),true);
  assert.deepEqual(visits,['shell','promo']);
  visits.length=0;assert.equal(await dismissCollectionOverlay(session,{active:()=>false}),false);assert.deepEqual(visits,[]);
});
