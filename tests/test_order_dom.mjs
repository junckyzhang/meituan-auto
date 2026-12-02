import test from 'node:test';
import assert from 'node:assert/strict';
import {OrderPage,parseOrder} from '../chrome-extension/orders.mjs';
import {orderDOM} from '../chrome-extension/order-dom.mjs';

// A small DOM fixture supports the selectors used by the adapter; invoking the
// serialized function also detects accidentally captured module dependencies.
class Element{
  constructor(tag,content='',attrs={},children=[]){this.tagName=tag;this.content=content;this.attrs=attrs;this.children=[];this.hidden=false;this.disabled=!!attrs.disabled;this.scrollTop=0;this.scrollHeight=this.clientHeight=100;for(const c of children)this.append(c);}
  append(node){node.parentElement=this;this.children.push(node);}
  get innerText(){return [this.content,...this.children.filter(c=>!c.hidden).map(c=>c.innerText)].filter(Boolean).join('\n');}
  get textContent(){return this.innerText;}
  get className(){return this.attrs.class||'';}
  get nextElementSibling(){const c=this.parentElement?.children||[];return c[c.indexOf(this)+1]||null;}
  getAttribute(key){return this.attrs[key]??null;}
  contains(n){return this===n||this.children.some(c=>c.contains(n));}
  getClientRects(){return this.hidden?[]:[{}];}
  getBoundingClientRect(){return this.box||{left:0,top:0,right:300,bottom:100};}
  scrollIntoView(){}
  click(){for(let n=this;n;n=n.parentElement)n.onclick?.();}
  matches(selector){
    return selector.split(',').some(sel=>{
      const pieces=sel.trim().split(/\s+(?![^\[]*\])/);const last=pieces.pop();
      if(pieces.length){let p=this.parentElement;while(p&&!p.matches(pieces.join(' ')))p=p.parentElement;if(!p)return false;}
      const tag=last.match(/^[\w-]+/)?.[0];if(tag&&tag!==this.tagName)return false;
      for(const m of last.matchAll(/\[([\w-]+)(?:(\*=|=)["']?([^\]"']+)["']?)?\]/g)){
        const v=this.getAttribute(m[1]);if(v==null)return false;if(m[2]==='='&&String(v)!==m[3])return false;if(m[2]==='*='&&!String(v).includes(m[3]))return false;
      }
      return !last.includes(':checked')||!!this.attrs.checked;
    });
  }
  closest(s){for(let n=this;n;n=n.parentElement)if(n.matches(s))return n;return null;}
  querySelectorAll(s){const all=this.children.flatMap(c=>[c,...c.querySelectorAll('*')]);return s==='*'?all:all.filter(c=>c.matches(s));}
  querySelector(s){return this.querySelectorAll(s)[0]||null;}
}
const e=(...args)=>new Element(...args);
const pair=(label,value)=>e('div','',{},[e('span',label),e('span',value)]);
function fixture(){
  const date=e('button','',{},[e('span','下单时间：'),e('span','今日')]);
  const status=e('button','',{},[e('span','订单状态：'),e('span','全部')]);
  const headers=['商品名称','数量','原价','货号','规格','UPC','活动价'];
  const goods=e('table','',{},[e('thead','',{},[e('tr','',{},headers.map(h=>e('th',h)))]),e('tbody','',{},[
    e('tr','',{},['测试商品','2','12.50','000123','一袋','000456','10.50'].map(v=>e('td',v)))])]);
  const address=e('button','点击查看'),expand=e('button','展开'),detail=e('span','点这看明细'),arrow=e('button','>');
  const fee=e('div','',{},[e('span','费用有疑问？'),detail,arrow]);fee.hidden=true;
  const card=e('article','',{'data-order-id':'3802405400968131000'},[e('span','#3'),pair('订单号','3802405400968131000'),
    pair('下单时间','2026-11-26 10:06:00'),pair('顾客姓名','测试顾客'),e('div','',{},[e('span','顾客地址'),address]),
    e('div','',{},[e('span','商家预计收入***'),expand]),fee,goods]);
  const close=e('button','×');
  const dialog=e('div','',{role:'dialog',class:'income-modal'},[e('div','',{},[e('span','#3 订单收入明细'),close]),pair('商家预计收入','22.55'),pair('运费实付','7.11'),pair('佣金','1.40')]);dialog.hidden=true;
  const pager=e('div','共 1 条',{class:'pagination'},[e('li','1',{class:'active'}),e('button','下一页',{class:'next',disabled:true})]);
  const body=e('body','',{},[date,status,card,pager,dialog]);
  globalThis.document=body;document.body=body;
  globalThis.getComputedStyle=n=>({display:n.hidden?'none':'block',visibility:'visible',overflowY:'visible',...n.style});
  globalThis.window={scrollY:0,innerWidth:1200,innerHeight:1000,scrollBy(){}};
  address.onclick=()=>{address.content='已查看';};expand.onclick=()=>{fee.hidden=false;};detail.onclick=arrow.onclick=()=>{dialog.hidden=false;};close.onclick=()=>{dialog.hidden=true;};
  return {body,card,date,status,pager,dialog,fee};
}
const run=arg=>(0,eval)('('+orderDOM.toString()+')')(arg);
test('serialized DOM adapter reads toolbar, order rows and string product IDs',()=>{
  fixture();const d=run({action:'describe'});assert.equal(d.ready,true);assert.equal(d.date,'今日');assert.equal(d.status,'全部');assert.equal(d.first,true);assert.equal(d.end,true);assert.equal(d.total,1);
  assert.deepEqual(d.cards,[{sequence:'3'}]);
  const card=run({action:'card',sequence:'3'});assert.equal(card.values['顾客姓名'],'测试顾客');assert.equal(card.items[0]['货号'],'000123');assert.equal(card.items[0]['活动价'],'10.50');
});
test('a nested spec wrapper within one product retains all five item fields in the collected row',()=>{
  const f=fixture();
  f.card.children=f.card.children.filter(n=>n.tagName!=='table');
  f.card.append(e('div','',{class:'goods-item'},[
    e('span','成犬粮',{class:'goods-name'}),e('span','货号000123'),
    e('div','',{class:'goods-item-spec'},[e('span','规格1.8千克/袋 鸡肉味',{class:'spec'})]),
    e('span','UPC000456'),e('span','×1',{class:'quantity'}),
    e('del','￥55'),e('span','￥50',{class:'activity-price'})]));
  const card=run({action:'card',sequence:'3'});
  assert.equal(card.items.length,1);
  assert.deepEqual(parseOrder({...card,sequence:'3'},'2026-11-26').items,[
    {'商品名称':'成犬粮','数量':1,'原价':55,'货号':'000123','规格':'1.8千克/袋 鸡肉味',UPC:'000456','活动价':50}]);
});
test('address and income expand, fee text opens matching detail, close precedes any scrolling',()=>{
  fixture();assert.equal(run({action:'revealAddress',sequence:'3'}).addressRequested,true);
  run({action:'expand',sequence:'3'});
  assert.equal(run({action:'card',sequence:'3'}).expanded,true);
  assert.equal(run({action:'card',sequence:'3'}).addressPending,false);
  assert.equal(run({action:'openDetail',sequence:'3'}).clicked,true);
  const detail=run({action:'detail',sequence:'3'});assert.equal(detail.ready,true);assert.equal(detail.values['运费实付'],'7.11');
  assert.equal(run({action:'advance'}).error,'ORDER_DIALOG_CLOSE_FAILED');
  assert.equal(run({action:'detail',sequence:'4'}).error,'ORDER_INCOME_DIALOG_MISMATCH');
  assert.equal(run({action:'closeDetail',sequence:'3'}).clicked,true);assert.equal(run({action:'dialog'}).open,false);
});
test('combined item-count and expected-income caption still locates its expand control',()=>{
  const f=fixture();
  f.card.children.find(n=>n.innerText.includes('商家预计收入')).children[0].content='3件商品，商家预计收入￥55.26';
  assert.notEqual(run({action:'expand',sequence:'3'}).noIncome,true);
  assert.equal(run({action:'card',sequence:'3'}).expanded,true);
  assert.equal(run({action:'card',sequence:'3'}).items.length,1);
});
test('missing pagination is not silently accepted as all orders collected',()=>{
  const f=fixture();f.pager.hidden=true;const d=run({action:'list'});assert.equal(d.end,false);assert.equal(d.total,null);
});
test('select cancelled and yesterday uses filter toolbar, not repeated order time labels',()=>{
  const f=fixture();
  const cancel=e('li','已取消'),yesterday=e('li','昨日');const menu=e('div','',{class:'dropdown'},[cancel,yesterday]);menu.hidden=true;f.body.append(menu);
  f.status.onclick=()=>{menu.hidden=false;};f.date.onclick=()=>{menu.hidden=false;};
  cancel.onclick=()=>{f.status.children[1].content='已取消';menu.hidden=true;};yesterday.onclick=()=>{f.date.children[1].content='昨日';menu.hidden=true;};
  assert.equal(run({action:'filter',filter:'status',value:'已取消'}).opened,true);
  assert.equal(run({action:'choose',filter:'status',value:'已取消'}).selected,true);assert.equal(run({action:'describe'}).status,'已取消');
  assert.equal(run({action:'filter',filter:'date',value:'昨日'}).opened,true);
  assert.equal(run({action:'choose',filter:'date',value:'昨日'}).selected,true);assert.equal(run({action:'describe'}).date,'昨日');
});
test('persistent loading wrappers do not hide loaded orders but active indicators do',()=>{
  const f=fixture();f.card.attrs.class='loading-wrapper';
  assert.equal(run({action:'describe'}).loading,false);
  const overlay=e('div','',{class:'el-loading-mask'});f.body.append(overlay);
  assert.equal(run({action:'describe'}).loading,true);
  overlay.hidden=true;assert.equal(run({action:'describe'}).loading,false);
  const busy=e('div','',{'aria-busy':'true'});f.body.append(busy);
  assert.equal(run({action:'describe'}).loading,true);
  busy.attrs['aria-busy']='false';assert.equal(run({action:'describe'}).loading,false);
  const spinner=e('i','',{class:'spinner'});f.body.append(spinner);
  assert.equal(run({action:'describe'}).loading,true);
  spinner.hidden=true;assert.equal(run({action:'describe'}).loading,false);
});
test('toolbar readiness is separate from having orders in the default filter',()=>{
  const f=fixture();f.card.hidden=true;f.pager.hidden=true;
  const d=run({action:'describe'});assert.equal(d.ready,true);assert.equal(d.empty,false);assert.equal(d.end,false);assert.deepEqual(d.cards,[]);
});
test('explicit empty order captions support cancellation list variants without treating other text as empty',()=>{
  for(const caption of ['暂无相关订单','暂无符合条件的订单','暂无符合筛选条件的订单！','没有找到相关订单','没有符合筛选条件的订单']){
    const f=fixture();f.card.hidden=true;f.pager.hidden=true;f.body.append(e('div',caption));
    assert.equal(run({action:'list'}).empty,true,caption);
    f.card.hidden=false;assert.equal(run({action:'list'}).empty,false,caption);
  }
  const f=fixture();f.card.hidden=true;f.pager.hidden=true;f.body.append(e('div','订单加载中'));
  assert.equal(run({action:'list'}).empty,false);
});
test('combined sequence/status headers are found alongside standalone sequence labels',()=>{
  const f=fixture();const other=e('article','',{},[e('strong','订单#4已完成'),pair('订单编号','3802405400968131001'),
    pair('下单时间','2026-11-26 11:00:00'),e('span','商家预计收入'),e('span','顾客地址')]);
  f.body.append(other);
  assert.deepEqual(run({action:'list'}).cards,[{sequence:'3'},{sequence:'4'}]);
});
test('an unrelated empty widget never ends a nonempty order list',()=>{
  const f=fixture();f.pager.hidden=true;f.body.append(e('div','暂无数据'));
  const d=run({action:'list'});assert.equal(d.empty,false);assert.equal(d.end,false);
  // A visible order marker with no order module is not an empty list either.
  f.card.children=f.card.children.slice(0,1);
  const unknown=run({action:'list'});assert.equal(unknown.cards.length,0);assert.equal(unknown.empty,false);
});
test('hash headers locate collapsed order modules without long IDs or time labels',()=>{
  const f=fixture();f.pager.hidden=true;
  f.card.children.splice(1,2);
  f.card.children[0].content='';f.card.children[0].append(e('b','#'));f.card.children[0].append(e('b','3'));
  const one=e('article','',{},[e('strong','#1'),e('div','顾客地址'),e('div','商家预计收入')]);
  f.body.append(one);
  assert.deepEqual(run({action:'list'}).cards,[{sequence:'3'},{sequence:'1'}]);
  assert.equal(run({action:'revealAddress',sequence:'3'}).addressRequested,true);
  run({action:'expand',sequence:'3'});
  assert.equal(run({action:'card',sequence:'3'}).expanded,true);
  const text=run({action:'card',sequence:'3'}).text;
  assert.ok(!text.includes('#1'));assert.ok(!text.includes('订单状态'));
});
test('separate filter label and sibling input support selected-value readback',()=>{
  const f=fixture();f.date.hidden=true;f.status.hidden=true;
  const input=e('input');input.value='今天';
  const date=e('div','',{},[e('span','下单时间',{class:'filter-label'}),input]);
  const status=e('div','',{},[e('span','订单状态',{class:'filter-label'}),e('button','全部')]);
  const choice=e('li','已取消');const menu=e('div','',{role:'listbox'},[choice]);menu.hidden=true;
  status.children[1].onclick=()=>{menu.hidden=false;};choice.onclick=()=>{status.children[1].content='已取消';menu.hidden=true;};
  f.body.append(date);f.body.append(status);f.body.append(menu);
  assert.equal(run({action:'describe'}).date,'今日');
  assert.equal(run({action:'filter',filter:'status',value:'已取消'}).opened,true);
  assert.equal(run({action:'choose',filter:'status',value:'已取消'}).selected,true);
  assert.equal(run({action:'describe'}).status,'已取消');
});
test('inline date/status tabs select within their own controls',()=>{
  const f=fixture();f.date.hidden=true;f.status.hidden=true;
  const today=e('button','今日',{'aria-selected':'false'}),yesterday=e('button','昨日',{'aria-selected':'true'});
  const all=e('button','全部',{'aria-selected':'true'}),cancelled=e('button','已取消',{'aria-selected':'false'});
  f.body.append(e('div','',{role:'tablist'},[today,yesterday]));f.body.append(e('div','',{role:'tablist'},[all,cancelled]));
  today.onclick=()=>{today.attrs['aria-selected']='true';yesterday.attrs['aria-selected']='false';};
  cancelled.onclick=()=>{cancelled.attrs['aria-selected']='true';all.attrs['aria-selected']='false';};
  assert.equal(run({action:'filter',filter:'date',value:'今日'}).selected,true);
  assert.equal(run({action:'filter',filter:'status',value:'已取消'}).selected,true);
  const d=run({action:'describe'});assert.equal(d.date,'今日');assert.equal(d.status,'已取消');
});
test('scrolling restarts at top and accounts for scrollIntoView triggering lazy loading',()=>{
  const f=fixture();f.pager.hidden=true;
  const root=e('div');root.scrollTop=400;root.scrollHeight=1000;root.clientHeight=200;
  f.body.children=f.body.children.filter(c=>c!==f.card);root.append(f.card);f.body.append(root);
  const style=globalThis.getComputedStyle;
  globalThis.getComputedStyle=n=>({...style(n),overflowY:n===root?'auto':'visible'});
  assert.equal(run({action:'describe'}).first,false);
  run({action:'first'});assert.equal(root.scrollTop,0);assert.equal(run({action:'describe'}).first,true);
  f.card.scrollIntoView=()=>{root.scrollTop=800;};
  const moved=run({action:'advance'});assert.equal(moved.kind,'scroll');assert.equal(moved.moved,true);assert.equal(moved.atBottom,true);
  // Already at the bottom is a load-wait state, not a failed scroll command.
  assert.equal(run({action:'advance'}).kind,'scroll');
});
test('native select uses displayed labels and dispatches changes before readback',()=>{
  const f=fixture();f.status.hidden=true;
  const all=e('option','全部'),cancelled=e('option','已取消');all.value='0';cancelled.value='9';
  const select=e('select','',{},[all,cancelled]);select.options=[all,cancelled];select.value='0';
  Object.defineProperty(select,'selectedOptions',{get:()=>select.options.filter(n=>n.value===select.value)});
  const events=[];select.dispatchEvent=event=>events.push(event.type);
  f.body.append(e('div','',{},[e('span','订单状态'),select]));
  assert.equal(run({action:'describe'}).status,'全部');
  assert.equal(run({action:'filter',filter:'status',value:'已取消'}).selected,true);
  assert.equal(select.value,'9');assert.deepEqual(events,['input','change']);
  assert.equal(run({action:'describe'}).status,'已取消');
});
test('hidden native status radios provide selected-value readback before order scanning',()=>{
  const f=fixture();f.status.hidden=true;
  const makeOption=(text,checked)=>e('label','',{},[e('input','',{type:'radio',checked}),e('span',text,{class:'custom-radio-label'})]);
  const all=makeOption('全部',true),cancelled=makeOption('已取消',false);
  const root=e('div','',{},[e('span','订单状态'),e('div','',{class:'roo-radio-group'},[all,cancelled])]);
  f.body.append(root);
  assert.equal(run({action:'describe'}).status,'全部');
  cancelled.children[1].onclick=()=>{all.children[0].attrs.checked=false;cancelled.children[0].attrs.checked=true;};
  assert.equal(run({action:'filter',filter:'status',value:'已取消'}).selected,true);
  assert.equal(run({action:'describe'}).status,'已取消');
  const sample=run({action:'sample',sequence:'3'});
  assert.ok(sample.filters.statusControl.some(n=>n.tag.toLowerCase()==='input'&&n.checked===true));
});
test('manual sample captures one card and its matching dialog plus filter evidence without clicking',()=>{
  const f=fixture();const before=run({action:'sample',sequence:'3'});
  assert.equal(before.found,true);assert.equal(before.phase,'card');assert.equal(before.filters.date,'今日');
  assert.ok(before.filters.dateControl.length);assert.equal(f.dialog.hidden,true);assert.equal(f.fee.hidden,true);
  run({action:'expand',sequence:'3'});run({action:'openDetail',sequence:'3'});
  const after=run({action:'sample',sequence:'3'});assert.equal(after.phase,'income_detail');assert.equal(after.values['运费实付'],'7.11');
  assert.equal(run({action:'sample',sequence:'4'}).error,'ORDER_DETAIL_UNAVAILABLE');
});

test('completed radio must be selected before addressing an order, even with a completion milestone on its card',()=>{
  const f=fixture();f.status.hidden=true;
  const all=e('input','',{type:'radio',checked:true}),done=e('input','',{type:'radio'});
  const doneText=e('span','已完成');
  f.body.append(e('div','',{},[e('span','订单状态'),e('label','',{},[all,e('span','全部')]),e('label','',{},[done,doneText])]));
  f.card.append(e('span','订单完成'));
  assert.equal(run({action:'revealAddress',filter:'已完成',sequence:'3'}).error,'ORDER_FILTER_UNCONFIRMED');
  assert.match(f.card.innerText,/点击查看/);
  doneText.onclick=()=>{all.attrs.checked=false;done.attrs.checked=true;};
  assert.equal(run({action:'filter',filter:'status',value:'已完成'}).selected,true);
  assert.equal(run({action:'describe'}).status,'已完成');
  assert.equal(run({action:'revealAddress',filter:'已完成',sequence:'3'}).addressRequested,true);
});

test('a reservation badge without a receipt status skips details; unrelated text does not count as a badge',()=>{
  for(const place of ['sequence','orderId','icon']){
    const f=fixture();f.card.children[0].content='#8';
    if(place==='sequence')f.card.children[0].content='#8预';
    if(place==='orderId')f.card.children[1].append(e('span','预'));
    if(place==='icon'){
      const icon=e('img','',{alt:'预'});
      f.card.children.splice(1,0,icon);icon.parentElement=f.card;
    }
    f.card.append(e('span','顾客备注：用户已收货'));
    assert.deepEqual(run({action:'revealAddress',sequence:'8'}),{reserved:true});
    assert.match(f.card.innerText,/点击查看/);assert.equal(f.fee.hidden,true);
  }
  const f=fixture();f.card.children[0].content='#3 预计送达';f.card.append(e('span','预'));
  assert.equal(run({action:'revealAddress',sequence:'3'}).addressRequested,true);
});
test('completed scan collects a received reservation with its actual time, goods and income',async()=>{
  for(const header of ['#1预 用户已收货','#1\n预\n用户已收货','#1 用户已收货','订单编号：3802405400968131000 预 用户已收货']){
    const f=fixture();
    f.status.children[1].content='已完成';
    f.card.children[0].content=header.startsWith('#')?header:'#1预';
    if(header.startsWith('订单编号'))f.card.children[1].content=header;
    f.card.children[0].append(e('span','10:00 前送达\n订单已送达\n09:30 已送达'));
    f.card.children[0].append(e('div','',{},[e('span','运费实付'),e('span','¥7.61')]));
    f.card.append(e('div','查看骑手详情\n09:10 已取货'));
    f.dialog.children[0].children[0].content='#1 订单收入明细';
    let time=Date.parse('2026-11-26T12:00:00+08:00');
    const session={deadline:time+120000,job:{orders:{timezone:'Asia/Shanghai'}},
      active:async()=>{},check:async()=>{},headerIdentity:async()=>{},evaluate:async(frame,fn,args)=>run(args)};
    const page=new OrderPage(session,{now:()=>time,pause:async ms=>{time+=ms;}});
    page.frame={};page.select=async()=>'今日';
    const [order]=await page.scan('2026-11-26','已完成',true);
    assert.equal(order.fields['订单序号'],'1');
    assert.equal(order.fields['送达时间'],'09:30');
    assert.equal(order.items[0]['货号'],'000123');
    assert.equal(order.fields['运费实付'],7.61);
    assert.equal(order.fields['佣金'],1.4);
    assert.equal(f.dialog.hidden,true);
  }
});

test('a loaded income dialog may omit freight without waiting forever',()=>{
  const f=fixture();f.dialog.children=f.dialog.children.filter(n=>!n.innerText.includes('运费实付'));
  run({action:'expand',sequence:'3'});run({action:'openDetail',sequence:'3'});
  const d=run({action:'detail',sequence:'3'});assert.equal(d.ready,true);assert.equal(d.values['运费实付'],undefined);
});
test('income dialog title alone is not treated as completed second-round data',()=>{
  const f=fixture();f.dialog.children=f.dialog.children.filter(n=>n.innerText.includes('订单收入明细'));
  run({action:'expand',sequence:'3'});run({action:'openDetail',sequence:'3'});
  assert.equal(run({action:'detail',sequence:'3'}).ready,false);
});
test('income detail arrow is found when the hint and arrow use separate nested wrappers',()=>{
  const f=fixture();const fee=f.card.children.find(n=>n.innerText.includes('点这看明细'));
  fee.children=[e('div','',{},[fee.children[1]]),e('div','',{},[e('span','>')])];
  fee.children.forEach(n=>n.parentElement=fee);
  fee.children[0].children[0].onclick=null;
  fee.children[1].onclick=()=>{f.dialog.hidden=false;};
  run({action:'expand',sequence:'3'});
  assert.equal(run({action:'openDetail',sequence:'3'}).clicked,true);
  assert.equal(run({action:'dialog'}).open,false);
  assert.equal(run({action:'openDetail',sequence:'3',value:'arrow'}).clicked,true);
  assert.equal(run({action:'dialog'}).open,true);
});

test('one order waits for the address rerender and reads the fee body beside the modal header',async()=>{
  const f=fixture(),events=[];
  const addressRow=f.card.children.find(n=>n.innerText.includes('顾客地址'));
  const summary=f.card.children.find(n=>n.innerText.includes('商家预计收入'));
  const address=addressRow.children[1],expand=summary.children[1],feeText=f.fee.children[1];
  const header=f.dialog.children[0],content=f.dialog.children.slice(1);
  let time=0,addressDue,feesDue;
  delete f.dialog.attrs.role;
  f.dialog.attrs.class='panel';header.attrs.class='modal-header';
  const footer=e('button','关闭');f.dialog.append(footer);
  footer.onclick=()=>assert.fail('should close with the X beside the title');
  address.onclick=()=>{events.push('address');addressDue=time+500;};
  expand.onclick=()=>{
    assert.equal(address.content,'已查看');
    events.push('expand');f.fee.hidden=false;
  };
  feeText.onclick=()=>{
    events.push('text');f.dialog.hidden=false;feesDue=time+3000;
    content.forEach(node=>node.hidden=true);
  };
  f.fee.children[2].onclick=()=>assert.fail('must not click the arrow while the fee body is loading');
  header.children[1].onclick=()=>{events.push('close');f.dialog.hidden=true;};
  const session={deadline:30000,active:async()=>{},check:async()=>{},headerIdentity:async()=>{},
    evaluate:async(frame,fn,args)=>run(args)};
  const page=new OrderPage(session,{now:()=>time,pause:async ms=>{
    time+=ms;
    if(time>=addressDue)address.content='已查看';
    if(time>=feesDue)content.forEach(node=>node.hidden=false);
  }});page.frame={};
  const order=await page.readOrder('2026-11-26','3',{onSample:sample=>{
    events.push(sample.phase);
    if(sample.phase==='expanded')assert.equal(sample.items[0]['货号'],'000123');
    else assert.equal(sample.values['运费实付'],'7.11');
  }});
  assert.deepEqual(events,['address','expand','expanded','text','income_detail','close']);
  assert.equal(order.fields['运费实付'],7.11);assert.equal(order.items.length,1);assert.equal(f.dialog.hidden,true);
});

test('a broken fee link cannot close another order or click an unrelated nearby arrow',()=>{
  const f=fixture();run({action:'expand',sequence:'3'});
  f.fee.children.pop();
  const other=e('button','>');other.onclick=()=>assert.fail('outside fee row');
  f.card.append(e('div','骑手信息',{},[other]));
  assert.equal(run({action:'openDetail',sequence:'3',value:'arrow'}).clicked,false);
  f.dialog.hidden=false;
  assert.equal(run({action:'closeDetail',sequence:'4'}).error,'ORDER_INCOME_DIALOG_MISMATCH');
  assert.equal(f.dialog.hidden,false);
});

test('income scroll starts at the top, keeps virtual rows and waits for a growing footer before closing',async()=>{
  const f=fixture(),header=f.dialog.children[0],body=e('div');
  f.dialog.children=[header];f.dialog.append(body);
  body.style={overflowY:'auto'};body.scrollHeight=260;
  const visited=[];
  let now=0,offset=0,appendAt=Infinity;
  Object.defineProperty(body,'scrollTop',{get:()=>offset,set:requested=>{
    offset=Math.min(requested,body.scrollHeight-body.clientHeight);visited.push(offset);
    body.children=[];
    if(offset===0)body.append(pair('商家预计收入','22.55'));
    else if(offset<=80)body.append(pair('佣金','1.40'));
    else if(offset<=160)body.append(pair('运费实付','7.11'));
    else body.append(e('div','新客活动\n新客立减\n减2元'));
    if(offset===160&&body.scrollHeight===260)appendAt=now+750;
  }});
  body.scrollTop=80;
  f.body.style={overflowY:'auto'};f.body.scrollHeight=900;f.body.scrollTop=300;
  const session={deadline:30000,active:async()=>{},check:async()=>{},headerIdentity:async()=>{},
    evaluate:async(frame,fn,args)=>run(args)};
  const page=new OrderPage(session,{now:()=>now,pause:async ms=>{
    now+=ms;if(now>=appendAt)body.scrollHeight=340;
  }});page.frame={};
  const order=await page.readOrder('2026-11-26','3');
  assert.deepEqual(visited,[80,0,80,160,240]);
  assert.equal(order.fields['佣金'],1.4);assert.equal(order.fields['商家预计收入'],22.55);
  assert.equal(order.fields['运费实付'],7.11);assert.equal(order.fields['新客活动'],'减2元');
  assert.equal(f.body.scrollTop,300);assert.equal(f.dialog.hidden,true);
});

test('a stalled income scroll preserves read fees and marks missing detail as calculating',async()=>{
  const f=fixture();f.dialog.scrollHeight=450;f.dialog.style={overflowY:'auto'};
  Object.defineProperty(f.dialog,'scrollTop',{get:()=>0,set:()=>{}});
  let now=0;
  const session={deadline:30000,active:async()=>{},check:async()=>{},headerIdentity:async()=>{},
    evaluate:async(frame,fn,args)=>run(args)};
  const page=new OrderPage(session,{now:()=>now,pause:async ms=>{now+=ms;}});page.frame={};
  const phases=[];
  const order=await page.readOrder('2026-11-26','3',{onSample:s=>phases.push(s.phase)});
  assert.equal(order.fields['运费实付'],7.11);
  assert.equal(order.fields['商品券'],'计算中');
  assert.deepEqual(phases,['expanded','income_detail']);assert.equal(f.dialog.hidden,true);
});

test('retained income dialogs do not hide a later active dialog or block scrolling',()=>{
  const cases=[
    f=>{f.dialog.attrs['aria-hidden']='true';},
    f=>{f.dialog.attrs.inert='';},
    f=>{f.dialog.attrs['data-state']='closed';},
    f=>{f.dialog.style={opacity:'0'};},
    f=>{f.dialog.box={left:1200,top:10,right:1580,bottom:540};},
    f=>{f.dialog.box={left:200,top:200,right:200,bottom:200};}
  ];
  for(const dismiss of cases){
    const f=fixture();f.dialog.hidden=false;
    // The portal's visible wrapper still includes its dismissed child's text.
    const portal=e('div');f.body.children.pop();portal.append(f.dialog);f.body.append(portal);
    dismiss(f);
    assert.equal(run({action:'dialog'}).open,false);
    assert.equal(run({action:'closeDetail',sequence:'3'}).closed,true);
    assert.equal(run({action:'advance'}).kind,'scroll');
    const current=e('div','',{role:'dialog'},[e('span','#2 订单收入明细'),e('button','×'),pair('运费实付','9')]);
    portal.append(current);
    assert.equal(run({action:'detail',sequence:'2'}).values['运费实付'],'9');
    assert.equal(run({action:'advance'}).error,'ORDER_DIALOG_CLOSE_FAILED');
  }
});

test('income title left on a card does not count as an open popup',()=>{
  const f=fixture();
  f.card.append(e('span','#3 订单收入明细'));
  assert.equal(run({action:'dialog'}).open,false);
  assert.equal(run({action:'advance'}).kind,'scroll');
});

test('outside dismissal skips a page control and clicks the backdrop after the X fails',async()=>{
  const f=fixture(),mask=e('div','',{class:'drawer-backdrop'}),events=[];
  f.body.append(mask);
  const button=e('button','操作');button.onclick=()=>assert.fail('page action clicked');
  document.elementFromPoint=x=>x===4?button:mask;
  f.dialog.children[0].children[1].onclick=()=>events.push('x');
  mask.onclick=()=>{events.push('outside');f.dialog.hidden=true;};
  let now=0;
  const session={deadline:30000,active:async()=>{},check:async()=>{},headerIdentity:async()=>{},
    evaluate:async(frame,fn,args)=>run(args)};
  const page=new OrderPage(session,{now:()=>now,pause:async ms=>{now+=ms;}});page.frame={};
  await page.readOrder('2026-11-26','3',{onSample:s=>events.push(s.phase)});
  assert.deepEqual(events,['expanded','income_detail','x','outside']);
  assert.equal(run({action:'dialog'}).open,false);
});

test('a fixed income panel painted outside its scrolling ancestor can be read and closed',()=>{
  const f=fixture();f.dialog.hidden=false;
  const scroller=e('div');scroller.style={overflowY:'auto'};
  scroller.box={left:0,right:400,top:600,bottom:800};
  f.body.children.pop();scroller.append(f.dialog);f.body.append(scroller);
  document.elementFromPoint=()=>f.dialog.children[0].children[0];
  assert.equal(run({action:'detail',sequence:'3'}).values['运费实付'],'7.11');
  assert.equal(run({action:'closeDetail',sequence:'3'}).clicked,true);
  assert.equal(run({action:'dialog'}).open,false);
});

test('a self-closing dialog may lose its X before the panel disappears',async()=>{
  const f=fixture(),close=f.dialog.children[0].children[1];
  let time=0,closingAt=null,polls=0;
  const page=new OrderPage({deadline:30000,active:async()=>{},check:async()=>{},headerIdentity:async()=>{},
    evaluate:async(frame,fn,args)=>{
      if(args.action==='closeDetail')polls++;
      return run(args);
    }},{now:()=>time,pause:async ms=>{
      time+=ms;
      if(closingAt!==null&&time>=closingAt)f.dialog.hidden=true;
    }});
  page.frame={};
  const order=await page.readOrder('2026-11-26','3',{onSample:sample=>{
    if(sample.phase==='income_detail'){close.hidden=true;closingAt=time+500;}
  }});
  assert.ok(polls>1);assert.equal(f.dialog.hidden,true);
  assert.equal(order.fields['运费实付'],7.11);
});

test('scan waits for the closing animation, scrolls and finishes the next order at #1',async()=>{
  const f=fixture(),events=[];
  const marker=f.card.children[0],heading=f.dialog.children[0].children[0],close=f.dialog.children[0].children[1];
  marker.content='#2';heading.content='#2 订单收入明细';f.pager.hidden=true;
  let time=Date.parse('2026-11-26T10:00:00+08:00'),closingAt=null;
  const session={deadline:time+60000,job:{orders:{timezone:'Asia/Shanghai'}},
    active:async()=>{},check:async()=>{},headerIdentity:async()=>{},evaluate:async(frame,fn,args)=>run(args)};
  const page=new OrderPage(session,{now:()=>time,pause:async ms=>{
    time+=ms;
    if(closingAt!==null&&time>=closingAt){f.dialog.style={opacity:'0'};closingAt=null;}
  }});
  page.frame={};page.select=async()=>'今日';
  f.fee.children[1].onclick=()=>{
    events.push('open '+marker.content);f.dialog.style={opacity:'1'};f.dialog.hidden=false;
  };
  close.onclick=()=>{events.push('close '+marker.content);closingAt=time+500;};
  f.card.scrollIntoView=({block})=>{
    if(block!=='end')return;
    assert.equal(f.dialog.style.opacity,'0');events.push('scroll');
    marker.content='#1';heading.content='#1 订单收入明细';f.fee.hidden=true;
  };
  const orders=await page.scan('2026-11-26','全部',true);
  assert.deepEqual(orders.map(o=>o.fields['订单序号']),['2','1']);
  assert.deepEqual(events,['open #2','close #2','scroll','open #1','close #1']);
});

test('closure is scoped to the current order and recovery brings its fee link back into view',()=>{
  const f=fixture(),link=f.fee.children[1];
  run({action:'expand',sequence:'3'});
  f.dialog.hidden=false;
  assert.equal(run({action:'dialog',sequence:'6'}).open,false);
  assert.equal(run({action:'list',value:'afterClose'}).blocked,true);
  assert.equal(run({action:'advance',value:'afterClose'}).blocked,true);
  assert.equal(run({action:'incomeEntryReady',sequence:'3'}).ready,false);
  f.dialog.hidden=true;
  link.box={left:10,right:150,top:1200,bottom:1240};
  document.elementFromPoint=()=>link;
  link.scrollIntoView=()=>{link.box={left:10,right:150,top:40,bottom:80};};
  assert.equal(run({action:'dialog',sequence:'3'}).open,false);
  assert.equal(run({action:'incomeEntryReady',sequence:'3'}).ready,true);
});

test('a calculating income dialog for #6 closes immediately and the next order keeps its actual fees',async()=>{
  for(const heading of ['#6 订单收入明细','订单收入明细','']){
    const f=fixture(),events=[];
    const marker=f.card.children[0],title=f.dialog.children[0].children[0],feeRows=f.dialog.children.slice(1);
    const message=e('div','订单收入明细数据正在计算中，请稍后查看。');
    marker.content='#6';title.content=heading;f.pager.hidden=true;
    f.status.children[1].content='已完成';
    f.fee.children[1].onclick=()=>{
      const pending=marker.content==='#6';
      events.push('open '+marker.content);f.dialog.hidden=false;
      f.dialog.attrs['aria-busy']=String(pending);
      feeRows.forEach(n=>n.hidden=pending);
      message.hidden=!pending;
    };
    f.dialog.append(message);
    f.dialog.children[0].children[1].onclick=()=>{events.push('close '+marker.content);f.dialog.hidden=true;};
    f.card.scrollIntoView=({block})=>{
      if(block!=='end')return;
      assert.equal(f.dialog.hidden,true);
      events.push('scroll');marker.content='#1';title.content='#1 订单收入明细';f.fee.hidden=true;
    };
    let now=Date.parse('2026-11-26T10:00:00+08:00');
    const page=new OrderPage({deadline:now+60000,job:{orders:{timezone:'Asia/Shanghai'}},
      active:async()=>{},check:async()=>{},headerIdentity:async()=>{},evaluate:async(frame,fn,args)=>run(args)},
      {now:()=>now,pause:async ms=>{now+=ms;}});
    page.frame={};page.select=async()=>'今日';
    const [pending,settled]=await page.scan('2026-11-26','已完成',true);
    assert.deepEqual(events,['open #6','close #6','scroll','open #1','close #1']);
    assert.equal(pending.fields['订单序号'],'6');
    assert.equal(pending.fields['订单号'],'3802405400968131000');
    for(const field of ['运费实付','佣金','商家预计收入（扣除运费）','新客活动'])assert.equal(pending.fields[field],'计算中');
    assert.equal(pending.items[0]['货号'],'000123');assert.equal(pending.items[0]['活动价'],10.5);
    assert.equal(settled.fields['运费实付'],7.11);
  }
});

test('calculating text belongs to the current visible income dialog',()=>{
  const f=fixture();
  f.card.append(e('span','正在计算中'));f.dialog.hidden=false;
  assert.equal(run({action:'detail',sequence:'3'}).ready,true);
  const message=e('div','计算中',{ 'aria-hidden':'true' });f.dialog.append(message);
  assert.equal(run({action:'detail',sequence:'3'}).calculating,undefined);
  delete message.attrs['aria-hidden'];
  assert.equal(run({action:'detail',sequence:'4',clickedEntry:true}).error,'ORDER_INCOME_DIALOG_MISMATCH');
  assert.equal(run({action:'detail',sequence:'3'}).calculating,true);
  f.dialog.children[0].children[0].content='订单收入明细';
  assert.equal(run({action:'openDetail',sequence:'3'}).error,'ORDER_INCOME_DIALOG_MISMATCH');
});

test('a footer chevron beside plain page numbers is clicked once after #4, including when its fee link is missing',async()=>{
  for(const missing of [false,true]){
    const f=fixture(),[marker]=f.card.children,title=f.dialog.children[0].children[0];
    marker.content='#4';title.content='#4 订单收入明细';
    f.status.children[1].content='已完成';
    f.pager.attrs={};f.pager.content='';f.pager.children=[];
    const first=e('span','1',{'aria-current':'page'}),second=e('span','2');
    const next=e('div','',{},[e('span','＞')]);
    for(const n of [first,second,next])f.pager.append(n);
    f.body.append(e('div','没有更多订单'));
    let now=Date.parse('2026-11-26T10:00:00+08:00'),due=null,clicks=0;
    next.onclick=()=>{
      assert.equal(f.dialog.hidden,true);
      assert.equal(marker.content,'#4');
      clicks++;due=now+750;
      delete first.attrs['aria-current'];second.attrs['aria-current']='page';
      next.attrs.class='is-disabled';
    };
    if(missing){
      f.fee.children[1].content='';f.card.append(e('span','1件商品收起'));
    }
    const page=new OrderPage({deadline:now+60000,job:{orders:{timezone:'Asia/Shanghai'}},
      active:async()=>{},check:async()=>{},headerIdentity:async()=>{},evaluate:async(frame,fn,args)=>run(args)},
      {now:()=>now,pause:async ms=>{
        now+=ms;
        if(due!==null&&now>=due){
          due=null;marker.content='#3';title.content='#3 订单收入明细';f.fee.hidden=false;
          f.fee.children[1].content='点这看明细';
        }
      }});
    page.frame={};page.select=async()=>'今日';
    assert.equal(run({action:'list'}).hasNextPage,true);
    const orders=await page.scan('2026-11-26','已完成',true);
    assert.deepEqual(orders.map(order=>order.fields['订单序号']),['4','3']);
    assert.equal(orders[0].fields['运费实付'],missing?'计算中':7.11);
    assert.equal(orders[1].fields['运费实付'],7.11);
    assert.equal(clicks,1);
    assert.equal(run({action:'list'}).hasNextPage,false);
  }
});

test('a numbered pager with an unlabelled SVG next button respects its disabled state',()=>{
  const f=fixture(),next=f.pager.children[1];
  next.attrs={};next.disabled=false;next.content='';next.append(e('svg'));
  let clicks=0;next.onclick=()=>clicks++;
  assert.equal(run({action:'list'}).end,false);
  assert.deepEqual(run({action:'advance'}),{moved:true,kind:'page'});
  assert.equal(clicks,1);
  next.disabled=true;
  assert.equal(run({action:'list'}).end,true);
  assert.equal(run({action:'advance'}).kind,'scroll');
  assert.equal(clicks,1);
});


test('after clicking, an unnumbered income dialog yields its fees and tolerates a concealed duplicate link',async()=>{
  const f=fixture();f.dialog.children[0].children[0].content='订单收入明细';
  f.fee.append(e('span','点这看明细',{'aria-hidden':'true'}));
  let now=0;
  const page=new OrderPage({deadline:30000,active:async()=>{},check:async()=>{},
    headerIdentity:async()=>{},evaluate:async(frame,fn,args)=>run(args)},
    {now:()=>now,pause:async ms=>{now+=ms;}});
  page.frame={};
  const result=await page.readOrder('2026-11-26','3');
  assert.equal(result.fields['运费实付'],7.11);
  assert.equal(f.dialog.hidden,true);
});

test('the clicked foreground income dialog is read with retained #4 and #3 panels behind it',async()=>{
  const f=fixture(),title=f.dialog.children[0].children[0];
  f.card.children[0].content='#2';
  title.content='订单收入明细';
  const retained=['4','3'].map(id=>e('div','',{role:'dialog'},[
    e('span','#'+id+' 订单收入明细'),e('button','×'),pair('运费实付','99')]));
  for(const node of retained){node.hidden=true;f.body.append(node);}
  const link=f.fee.children[1],open=link.onclick;
  link.onclick=()=>{open();for(const node of retained)node.hidden=false;};
  document.elementFromPoint=()=>f.dialog.hidden?link:title;
  let now=0;
  const page=new OrderPage({deadline:30000,active:async()=>{},check:async()=>{},
    headerIdentity:async()=>{},evaluate:async(frame,fn,args)=>run(args)},
    {now:()=>now,pause:async ms=>{now+=ms;}});
  page.frame={};
  const order=await page.readOrder('2026-11-26','2');
  assert.equal(order.fields['运费实付'],7.11);
  assert.equal(f.dialog.hidden,true);
  assert.equal(run({action:'advance'}).kind,'scroll');
});


test('received reservation reads freight from an accessible sibling price after the rider and delivery time',async()=>{
  const f=fixture();f.status.children[1].content='已完成';
  const header=f.card.children[0];
  header.content='#8预';header.append(e('span','美团配送'));header.append(e('img','',{alt:'用户已收货'}));
  header.append(e('div','订单已送达'));header.append(e('span','查看骑手详情'));
  header.append(e('div','18:10 已送达'));
  header.append(e('div','',{},[e('span','运费实付'),e('span','',{title:'¥7.61(含小费￥0.5)'})]));
  f.dialog.children[0].children[0].content='#8 订单收入明细';
  let now=Date.parse('2026-11-26T19:00:00+08:00');
  const checks=[];
  const page=new OrderPage({deadline:now+60000,job:{orders:{timezone:'Asia/Shanghai'}},active:async()=>{},
    check:async()=>{},headerIdentity:async()=>{},evaluate:async(frame,fn,arg)=>run(arg),
    saveOrderProgress:async progress=>checks.push(progress)},
    {now:()=>now,pause:async ms=>{now+=ms;}});
  page.frame={};page.select=async()=>'今日';
  const [order]=await page.scan('2026-11-26','已完成',true);
  assert.equal(order.fields['运费实付'],7.61);
  assert.equal(order.fields['送达时间'],'18:10');
  assert.ok(checks.length>2);
  assert.ok(checks.every(check=>check.order.fields['运费实付']===7.61));
});

test('reservation #8-1130 opens once, reads its own income, closes and continues to #7',async()=>{
  const f=fixture(),marker=f.card.children[0],heading=f.dialog.children[0].children[0];
  f.status.children[1].content='已完成';f.pager.hidden=true;
  marker.content='#8 预 用户已收货';heading.content='#8-1130 订单收入明细';
  f.dialog.children[2].children[1].content='7.61';
  const calls=[];
  f.fee.children[1].onclick=()=>{calls.push('open '+marker.content.slice(0,2));f.dialog.hidden=false;};
  heading.parentElement.children[1].onclick=()=>{calls.push('close');f.dialog.hidden=true;};
  f.card.scrollIntoView=({block})=>{
    if(block!=='end'||marker.content==='#7')return;
    assert.equal(f.dialog.hidden,true);
    marker.content='#7';heading.content='#7 订单收入明细';f.fee.hidden=true;
    f.dialog.children[2].children[1].content='3.25';
    f.pager.hidden=false;
    f.pager.content='共 2 条';
  };
  let now=Date.parse('2026-11-26T19:00:00+08:00');
  const page=new OrderPage({deadline:now+120000,job:{orders:{timezone:'Asia/Shanghai'}},active:async()=>{},check:async()=>{},
    headerIdentity:async()=>{},evaluate:async(frame,fn,arg)=>run(arg)},
    {now:()=>now,pause:async ms=>{now+=ms;}});
  page.frame={};page.select=async()=>'今日';
  const orders=await page.scan('2026-11-26','已完成',true);
  assert.deepEqual(orders.map(o=>[o.fields['订单序号'],o.fields['运费实付'],o.fields['佣金']]),[['8',7.61,1.4],['7',3.25,1.4]]);
  assert.deepEqual(calls,['open #8','close','open #7','close']);
});

test('income header keyword accepts extra text, split titles and unrelated numbers in the fee body',()=>{
  for(const parts of [['预订单 #8-1130 · 本店订单收入明细（已结算）'],['#8-1130','配送订单收入明细（本单）'],['本次订单收入明细（已结算）']]){
    const f=fixture(),title=f.dialog.children[0].children[0];
    title.content='';for(const part of parts)title.append(e('span',part));
    f.dialog.append(e('span','商品 #99'));f.dialog.hidden=false;
    const detail=run({action:'detail',sequence:'8',clickedEntry:true});
    assert.equal(detail.open,true);
    assert.equal(detail.values['佣金'],'1.40');
    if(parts[0].includes('#8')){
      assert.equal(run({action:'detail',sequence:'9',clickedEntry:true}).error,'ORDER_INCOME_DIALOG_MISMATCH');
      assert.equal(run({action:'sample',sequence:'8'}).phase,'income_detail');
    }
    assert.equal(run({action:'closeDetail',sequence:'8',clickedEntry:true}).clicked,true);
    assert.equal(f.dialog.hidden,true);
  }
});


test('a body reference to order income does not open a dialog with a different header',()=>{
  const f=fixture(),header=f.dialog.children[0];header.tagName='header';
  header.children[0].content='结算说明';
  f.dialog.append(e('p','查看订单收入明细了解更多'));f.dialog.hidden=false;
  assert.equal(run({action:'detail',sequence:'3',clickedEntry:true}).open,false);
});
