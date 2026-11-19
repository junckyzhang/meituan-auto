import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {pageIdentityRegion} from '../chrome-extension/identity-region.mjs';
import {DesktopSession} from '../chrome-extension/session.mjs';

// A document tree fixture exercises the actual injected function, including
// selector traversal, iframe/shadow roots and marker DOM. Layout is synthetic.
function fixture(){
  const observers=new Set(),timers=[];
  class Root{
    constructor(){this.children=[];}
    append(...nodes){for(const node of nodes){node.parentNode=this;this.children.push(node);}}
    querySelectorAll(selector){
      const all=[];const walk=root=>{for(const node of root.children){all.push(node);walk(node);}};walk(this);
      if(selector==='*')return all;
      if(selector==='[data-meituan-id-marker]')return all.filter(n=>n.attributes.has('data-meituan-id-marker'));
      const steps=selector.split(' > ');
      const matches=(node,step)=>{
        const match=step.match(/^([\w-]+):nth-of-type\((\d+)\)$/);
        return !!match&&node.localName===match[1]&&node.parentNode.children.filter(n=>n.localName===match[1]).indexOf(node)===Number(match[2])-1;
      };
      return all.filter(node=>{let current=node;for(let i=steps.length-1;i>=0;i--){if(!current?.localName||!matches(current,steps[i]))return false;current=current.parentNode;}return true;});
    }
    querySelector(selector){return this.querySelectorAll(selector)[0]||null;}
  }
  class Element extends Root{
    constructor(doc,tag,text=''){super();this.nodeType=1;this.ownerDocument=doc;this.localName=tag;this._text=text;this.attributes=new Map();this.style={};this.box={left:320,top:240,width:110,height:24};}
    get innerText(){return this._text+this.children.map(n=>n.innerText).join('');}
    set innerText(value){this._text=value;this.children=[];}
    set textContent(value){this.innerText=value;}
    get textContent(){return this.innerText;}
    getClientRects(){return this.hidden?[]:[this.box];}
    getBoundingClientRect(){return {...this.box,x:this.box.left,y:this.box.top,right:this.box.left+this.box.width,bottom:this.box.top+this.box.height};}
    checkVisibility(){for(let node=this;node;node=node.parentNode)if(node.hidden||node.transparent)return false;return true;}
    closest(){for(let node=this;node?.localName;node=node.parentNode)if(node.excluded||node.hidden||node.attributes.has('data-meituan-id-marker')||['input','table','dialog','script','style'].includes(node.localName))return node;return null;}
    contains(other){for(let node=other;node;node=node.parentNode)if(node===this)return true;return false;}
    setAttribute(name,value){this.attributes.set(name,value);}
    attachShadow(){this.shadowRoot=new Root();return this.shadowRoot;}
    getRootNode(){let node=this;while(node.parentNode)node=node.parentNode;return node;}
    remove(){if(this.parentNode)this.parentNode.children=this.parentNode.children.filter(n=>n!==this);this.parentNode=null;}
  }
  const makeDocument=()=>{
    const doc=new Root();doc.defaultView={innerWidth:1200,innerHeight:800,getComputedStyle:node=>({visibility:'visible',display:'block',opacity:node.transparent?'0':'1'}),setTimeout:fn=>timers.push(fn)};
    doc.createElement=tag=>new Element(doc,tag);
    doc.documentElement=new Element(doc,'html');doc.append(doc.documentElement);
    doc.body=new Element(doc,'body');doc.documentElement.append(doc.body);
    return doc;
  };
  const doc=makeDocument(),context=vm.createContext({document:doc,window:{},location:{origin:'https://shangoue.meituan.com'},
    MutationObserver:class{constructor(fn){this.fn=fn;}observe(){observers.add(this.fn);}disconnect(){observers.delete(this.fn);}}
  });
  const add=(tag,text,parent=doc.body)=>{const node=new Element(parent.ownerDocument||doc,tag,text);parent.append(node);return node;};
  const evaluate=expression=>JSON.parse(JSON.stringify(vm.runInContext(expression,context)??null));
  return {doc,add,makeDocument,timers,evaluate,mutate:()=>{for(const fn of observers)fn();},
    run:options=>evaluate(`(${pageIdentityRegion.toString()})(${JSON.stringify(options??null)})`)};
}

test('locates a visible ID outside the old coordinates and unsupported element tags, then marks its actual box',()=>{
  const f=fixture(),header=f.add('header',''),wrapper=f.add('section','',header),node=f.add('code','mt179070g',wrapper);
  const result=f.run({action:'locate',expected:'mt179070g'});
  assert.deepEqual(result.ids,['mt179070g']);assert.equal(result.error,undefined);
  assert.deepEqual(result.rect,{x:320,y:240,width:110,height:24});
  assert.equal(JSON.stringify(result.rule).includes('mt179070g'),false);
  assert.match(result.rule.path[0].selector,/code:nth-of-type/);
  const marker=f.doc.querySelector('[data-meituan-id-marker]');assert.ok(marker);
  assert.equal(marker.shadowRoot.children[0].textContent,'门店 ID 采集区域');
  assert.equal(node.innerText,'mt179070g');
  assert.deepEqual(f.run({rule:result.rule}),{ids:['mt179070g'],changed:false});
  f.timers[0]();assert.equal(f.doc.querySelector('[data-meituan-id-marker]'),null);
});
test('automatic location reads identity without adding a confirmation marker',()=>{
  const f=fixture();f.add('span','门店 ID：mt179070g');
  const result=f.run({action:'locate',expected:'mt179070g',silent:true});
  assert.deepEqual(result.ids,['mt179070g']);assert.ok(result.rule);
  assert.equal(f.doc.querySelector('[data-meituan-id-marker]'),null);
});
test('hidden IDs and list/table copies are excluded; disjoint visible duplicates cannot be chosen',()=>{
  const f=fixture();f.add('span','mt179070g').hidden=true;
  f.add('span','mt179070g',f.add('table',''));
  const menu=f.add('div','');menu.excluded=true;f.add('span','mt179070g',menu);
  assert.equal(f.run({action:'locate',expected:'mt179070g'}).error,'PAGE_STORE_REGION_NOT_FOUND');
  f.add('span','mt179070g');assert.ok(f.run({action:'locate',expected:'mt179070g'}).rule);
  f.add('span','mt179070g');assert.equal(f.run({action:'locate',expected:'mt179070g'}).error,'PAGE_STORE_REGION_AMBIGUOUS');
});
test('marked region reads its new actual value and never searches elsewhere for the old expected ID',()=>{
  const f=fixture(),node=f.add('span','门店 ID：mt179070g');
  const {rule}=f.run({action:'locate',expected:'mt179070g'});f.run({rule});
  node.innerText='门店 ID：mt-other';f.add('aside','mt179070g');f.mutate();
  assert.deepEqual(f.run({rule}),{ids:['mt-other'],changed:true});
  node.innerText='门店 ID：mt179070g';f.mutate();assert.equal(f.run({rule}).changed,true);
});
test('lost/hidden regions and other origins fail without falling back to expected-text search',()=>{
  const f=fixture(),node=f.add('code','mt179070g');const {rule}=f.run({action:'locate',expected:'mt179070g'});
  node.hidden=true;f.add('span','mt179070g');
  assert.equal(f.run({rule}).error,'PAGE_STORE_REGION_INVALID');
  node.remove();assert.equal(f.run({rule}).error,'PAGE_STORE_REGION_INVALID');
  assert.equal(f.run({rule:{...rule,origin:'https://example.com'}}).error,'PAGE_STORE_REGION_INVALID');
});
test('same-origin iframe and open shadow DOM retain the full region path',()=>{
  const f=fixture(),frame=f.add('iframe','');frame.contentDocument=f.makeDocument();
  const shadowHost=frame.contentDocument.createElement('div');frame.contentDocument.body.append(shadowHost);
  const shadow=shadowHost.attachShadow(),node=frame.contentDocument.createElement('code');node.innerText='mt179070g';shadow.append(node);
  const result=f.run({action:'locate',expected:'mt179070g'});
  assert.deepEqual(result.rule.path.map(p=>p.kind),['frame','shadow','element']);
  assert.deepEqual(f.run({rule:result.rule}).ids,['mt179070g']);
  frame.hidden=true;assert.equal(f.run({rule:result.rule}).error,'PAGE_STORE_REGION_INVALID');
});
test('inaccessible frames do not generate fabricated selectors or a successful match',()=>{
  const f=fixture();f.add('iframe','');
  const result=f.run({action:'locate',expected:'mt179070g'});
  assert.equal(result.error,'PAGE_STORE_REGION_NOT_FOUND');assert.equal(result.inaccessible_frames,1);assert.equal(result.rule,undefined);
});
test('real CDP expression handles null options without script exceptions',async()=>{
  const f=fixture(),session=new DesktopSession(7,{duration_seconds:60},async()=>{});
  session.send=async(method,params)=>method==='Page.createIsolatedWorld'?{executionContextId:1}:{result:{value:f.evaluate(params.expression)}};
  const result=await session.evaluate({id:'main'},pageIdentityRegion);
  assert.equal(result.error,'PAGE_STORE_REGION_INVALID');
});
test('empty, substring-only or conflicting content does not become a region',()=>{
  const f=fixture();f.add('span','历史门店 mt179070g 数据');
  assert.equal(f.run({action:'locate',expected:'mt179070g'}).error,'PAGE_STORE_REGION_NOT_FOUND');
  assert.equal(f.run({action:'locate',expected:''}).error,'STORE_ID_REQUIRED');
});
test('offscreen duplicates do not get mistaken for the visible account region',()=>{
  const f=fixture();f.add('code','mt179070g').box.top=1200;
  assert.equal(f.run({action:'locate',expected:'mt179070g'}).error,'PAGE_STORE_REGION_NOT_FOUND');
  f.add('span','mt179070g');assert.ok(f.run({action:'locate',expected:'mt179070g'}).rule);
});
