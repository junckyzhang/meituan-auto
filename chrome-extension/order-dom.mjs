// Self-contained: DesktopSession serializes this function into an isolated world.
// No merchant API is guessed, and no React/Vue private state is modified.
export function orderDOM({action,filter,value,sequence,clickedEntry=false,lastOnPage=false}){
  const norm=v=>String(v||'').replace(/\s+/g,'').trim();
  const raw=n=>n?.innerText??n?.textContent??'';
  const visible=n=>{
    if(!n?.getClientRects?.().length)return false;
    for(let p=n;p;p=p.parentElement){const s=getComputedStyle(p);if(s.display==='none'||s.visibility==='hidden')return false;}
    return true;
  };
  const nodes=(root,selector='button,a,span,div,label,li,i,svg,p,strong,b,td,section,article,h1,h2,h3,h4,[role="button"],[role="option"],[role="tab"]')=>[...root.querySelectorAll(selector)].filter(visible);
  const leaves=(root,predicate,selector)=>{
    const all=nodes(root,selector).filter(predicate);
    return all.filter(p=>!all.some(c=>c!==p&&p.contains(c)));
  };
  const disabled=n=>n.disabled||n.getAttribute('aria-disabled')==='true'||/(?:^|[\s_-])disabled(?:$|[\s_-])/i.test(n.getAttribute('class')||'');
  const click=n=>{
    if(!n||disabled(n)||n.closest('[disabled],[aria-disabled="true"]'))return false;
    n.scrollIntoView({block:'nearest'});
    if(typeof n.click==='function')n.click();
    else n.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,view:window}));
    return true;
  };
  const seqs=n=>[...raw(n).matchAll(/(?:^|[^\d#＃])[#＃]\s*(\d{1,10})(?!\d)/g)].map(m=>m[1]);
  const legacyIncomeNumber=text=>text.match(/[#＃]\s*(\d{1,10})\s*(?:号\s*)?(?:订单\s*)?收入\s*明细/)?.[1]||
    text.match(/(?:订单\s*)?收入\s*明细\s*[（(]?\s*[#＃]\s*(\d{1,10})(?!\d)/)?.[1]||
    text.match(/(?:^|\s)(\d{1,10})\s*号\s*订单收入明细/)?.[1];
  const isIncomeTitle=n=>{
    const text=raw(n),caption=norm(text);
    return caption.includes('订单收入明细')||caption==='收入明细'||!!legacyIncomeNumber(text);
  };
  const incomeHeadings=new Map();
  const headingNumber=(title,scope)=>{
    // The daily sequence may be followed by a time (#8-1130), a badge, or a
    // sibling title span. Only the header identifies the order.
    for(let n=title;n&&n!==scope;n=n.parentElement){
      const text=raw(n);
      if(n!==title&&/运费实付|商家预计收入|顾客实际支付|佣金/.test(text))break;
      const id=seqs(n)[0]||legacyIncomeNumber(text);
      if(id)return id;
    }
    const prefix=raw(title.previousElementSibling).trim();
    return prefix.match(/^[#＃]\s*(\d{1,10})(?:\s*[-－]\s*\d{4})?$/)?.[1];
  };
  const calculatingText=text=>text.split(/\n/).some(line=>
    /^(?:(?:当前|本笔|该笔|该|本)?订单)?(?:收入|费用|收益|结算)?(?:明细)?(?:数据|金额)?[：:]?(?:正在)?计算中(?:[.。…，,！!].*|请稍[后候].*)?$/.test(norm(line)));
  const calculating=root=>norm(raw(root)).includes('计算中')&&
    (leaves(root,n=>calculatingText(raw(n)),'*').some(n=>!concealed(n))||
     Array.from(root.childNodes||[]).some(n=>n.nodeType===3&&calculatingText(n.textContent)));
  const feeContent=/(?:[￥¥]\s*[-+]?\d|(?:运费实付|商家预计收入|佣金|打包费|顾客实际支付|货号|UPC|现价|减)\s*[:：]?\s*[-+]?\d)/i;
  const closeControls=root=>leaves(root,n=>
    /^(?:x|×|✕|✖|关闭)$/i.test(norm(raw(n)))||
    /^(?:关闭|close)$/i.test(n.getAttribute('aria-label')||n.getAttribute('title')||'')||
    /close(?:$|[-_\s]|icon|btn|button)/i.test(n.getAttribute('class')||'')||
    /(?:^|[-_#])close$/i.test(n.getAttribute('href')||n.getAttribute('xlink:href')||''),'*');
  const panelSelector='dialog,[role="dialog"],[aria-modal="true"],[class*=modal],[class*=dialog],[class*=drawer],[class*=popup]';
  const dialogScope=title=>{
    // A modal header and its fee body may be siblings. The close button or
    // a class such as "modal-header" alone does not define the reading scope.
    const modal=title.closest('dialog,[role="dialog"],[aria-modal="true"]');
    if(modal)return modal;
    let scope=title.closest('[class*=modal],[class*=dialog],[class*=drawer],[class*=popup]');
    for(let n=title.parentElement;n&&n!==document.body;n=n.parentElement){
      const text=raw(n);
      if(/顾客地址|点这看明细|订单状态/.test(text)||new Set(seqs(n)).size>1)break;
      const hasFees=feeContent.test(text)||calculatingText(text),hasClose=closeControls(n).length>0;
      if(hasFees||hasClose)scope=n;
      if(hasClose&&hasFees)break;
    }
    return scope;
  };
  // Drawers may stay mounted after closing. Apply viewport and clipping
  // checks only to dialogs: offscreen order cards still belong to the list.
  const onScreen=node=>{
    const rect=node.getBoundingClientRect();
    let left=Math.max(0,rect.left),right=Math.min(window.innerWidth,rect.right);
    let top=Math.max(0,rect.top),bottom=Math.min(window.innerHeight,rect.bottom);
    for(let p=node.parentElement;p;p=p.parentElement){
      const style=getComputedStyle(p),clipX=/^(hidden|clip|auto|scroll)$/.test(style.overflowX);
      const clipY=/^(hidden|clip|auto|scroll)$/.test(style.overflowY);
      if(!clipX&&!clipY)continue;
      const bounds=p.getBoundingClientRect();
      if(clipX){left=Math.max(left,bounds.left);right=Math.min(right,bounds.right);}
      if(clipY){top=Math.max(top,bounds.top);bottom=Math.min(bottom,bounds.bottom);}
    }
    return left<right&&top<bottom;
  };
  const concealed=node=>{
    if(node.closest('[hidden],[aria-hidden="true"],[inert],[data-state="closed"]'))return true;
    for(let p=node;p;p=p.parentElement){
      const s=getComputedStyle(p);
      if(s.opacity==='0'||s.contentVisibility==='hidden'||s.visibility==='collapse')return true;
    }
    return false;
  };
  // Fixed descendants can paint outside a scrolling ancestor's bounds.
  // Chrome's hit test uses the painted layout, including transforms and clips.
  const hitCenter=node=>{
    const r=node.getBoundingClientRect(),left=Math.max(0,r.left),right=Math.min(window.innerWidth,r.right);
    const top=Math.max(0,r.top),bottom=Math.min(window.innerHeight,r.bottom);
    if(left>=right||top>=bottom)return false;
    return document.elementFromPoint?.((left+right)/2,(top+bottom)/2);
  };
  const painted=node=>{const hit=hitCenter(node);return !!hit&&node.contains(hit);};
  const probe={titles:0,activeTitles:0,panels:0,sequences:[]};
  let ambiguousIncome=false;
  const dialog=(matchingOnly=false)=>{
    // Find leaf titles before discarding hidden panels. A portal wrapper
    // can still include the dismissed child's title in its own innerText.
    const titles=leaves(document,isIncomeTitle,'*');
    probe.titles=titles.length;
    let other=null,visibleScope=null;
    const paintedScopes=new Set();
    for(const title of titles){
      if(concealed(title))continue;
      probe.activeTitles++;
      const scope=dialogScope(title);
      if(!scope)continue;
      const header=scope.querySelector('header,[class*=modal-header],[class*=dialog-header],[class*=drawer-header]');
      if(header&&visible(header)&&!header.contains(title)&&!title.contains(header))continue;
      const id=headingNumber(title,scope);
      if(id&&probe.sequences.length<20)probe.sequences.push(id);
      if(!id&&!title.closest(panelSelector)&&!closeControls(scope).length)continue;
      probe.panels++;
      const controls=closeControls(scope).filter(n=>!concealed(n));
      const foreground=painted(title)||controls.some(painted);
      const shown=foreground||
        ((getComputedStyle(scope).display==='contents'||onScreen(scope))&&
         (onScreen(title)||controls.some(onScreen)||leaves(scope,n=>feeContent.test(raw(n))||calculatingText(raw(n))).some(onScreen)));
      if(!shown)continue;
      // Some dismissed drawers retain layout and titles behind the order list.
      if(!foreground&&document.elementFromPoint){
        const hits=[title,...controls,scope].filter(onScreen).map(hitCenter);
        if(hits.length&&hits.every(hit=>hit&&!scope.contains(hit)&&[...cards().values()].some(card=>card.contains(hit))))continue;
      }
      if(foreground)paintedScopes.add(scope);
      incomeHeadings.set(scope,{title,id});
      if(sequence==null||id===String(sequence))return scope;
      if(visibleScope&&visibleScope!==scope)ambiguousIncome=true;
      visibleScope=scope;
      if(!matchingOnly||(!id&&clickedEntry))other=scope;
    }
    if(clickedEntry&&paintedScopes.size===1){
      const [front]=paintedScopes;
      if(!incomeHeadings.get(front)?.id){ambiguousIncome=false;return front;}
    }
    if(visibleScope||!norm(raw(document.body)).includes('计算中'))return other;
    // Some fee dialogs render just the calculation message, without a title.
    // Only the frame where the fee link was clicked may claim such a dialog.
    for(const panel of nodes(document,panelSelector)){
      if(concealed(panel)||!onScreen(panel)||!calculating(panel)||seqs(panel).length)continue;
      if(visibleScope?.contains(panel))continue;
      if(visibleScope)ambiguousIncome=true;
      visibleScope=panel;
    }
    return !matchingOnly||clickedEntry?visibleScope:null;
  };
  const loading=(root=document)=>nodes(root,'[aria-busy="true"],[role="progressbar"],[class*=loading],[class*=spinner],[class*=spin-spinning]').some(n=>{
    if(n.getAttribute('aria-busy')==='false')return false;
    if(n.getAttribute('aria-busy')==='true'||n.getAttribute('role')==='progressbar')return true;
    const classes=String(n.getAttribute('class')||'').split(/\s+/);
    // Loading wrappers often remain mounted around an already loaded list.
    // Only an active overlay, indicator or loading caption blocks collection.
    if(classes.some(c=>/(?:^|[-_])(?:loading[-_](?:mask|overlay)|spin-spinning)$/.test(c)))return true;
    if(/^(?:正在)?加载中[.。…]*$/.test(norm(raw(n))))return true;
    return !n.children.length&&classes.some(c=>/(?:^|[-_])(?:loading|spinner|loading[-_](?:icon|spinner))$/.test(c));
  });
  const orderMarkers=()=>leaves(document,n=>/[#＃]\s*\d{1,10}(?!\d)/.test(raw(n))&&raw(n).length<160)
    .filter(n=>!n.closest('[role="dialog"],[aria-modal="true"]')&&!/订单收入明细/.test(raw(n)));
  let cachedCards;
  const cards=()=>{
    if(cachedCards)return cachedCards;
    const map=new Map();
    // Some cards put the order number and status in a single header element.
    for(const marker of orderMarkers()){
      const sequence=seqs(marker)[0];if(!sequence)continue;
      let chosen=null;
      for(let n=marker;n&&n!==document.body;n=n.parentElement){
        const distinct=new Set(seqs(n));if(distinct.size>1)break;
        const text=raw(n);
        if(/订单状态/.test(text)&&/下单时间/.test(text)&&/今日|今天|昨日|昨天/.test(text))break;
        // The # header is the boundary. Collapsed cards need not yet expose
        // their long platform ID or a literal 下单时间 label.
        if(/商家预计收入|顾客地址|已取消/.test(text)||n.querySelector('table,[class*=goods],[class*=product]')){
          chosen=n;
          if(n.matches('article,[data-order-id],[class*=order-card],[class*=orderCard],[class*=order-item],[class*=orderItem]'))break;
        }
      }
      if(chosen)map.set(sequence,chosen);
    }
    cachedCards=map;return map;
  };
  const card=()=>cards().get(String(sequence));
  const fieldNames=['下单时间','顾客姓名','顾客标签','订单号','运费实付','配送距离（公里）','送达时间','佣金',
    '商家预计收入','顾客实际支付','打包费','门店活动','美团红包','商品券','新客活动'];
  const extract=(root,labels)=>{
    const data={};
    for(const label of labels){
      const marker=leaves(root,n=>norm(raw(n)).replace(/[：:]$/,'')===label)[0];
      if(!marker)continue;
      // Read the adjacent value, never the entire order or the next fee label.
      let n=marker;
      for(let i=0;n&&n!==root&&i<3;i++,n=n.parentElement){
        const next=n.nextElementSibling;
        if(next&&visible(next)&&raw(next).trim()&&!labels.includes(norm(raw(next)).replace(/[：:]$/,''))){data[label]=raw(next).trim();break;}
        const t=raw(n).trim();
        if(t.startsWith(label)&&t.length>label.length){data[label]=t.slice(label.length).replace(/^[：:\s]+/,'').trim();break;}
      }
    }
    return data;
  };
  const deliveryFeeText=root=>{
    // Prefer the smallest visible row that contains both the fee label and amount.
    // Some price components expose their amount through title/aria-label only.
    const label=/运费实付/;
    const labels=leaves(root,n=>label.test(norm(raw(n)))&&!concealed(n),'*');
    const values=new Set();
    for(const marker of labels){
      for(let row=marker;row&&row!==root;row=row.parentElement){
        const caption=raw(row);
        if(caption.length>180||/备注|件商品|商品名称|佣金|商家预计收入/.test(caption))break;
        const parts=[caption];
        for(const n of [row,...nodes(row,'[title],[aria-label],[alt]')]){
          if(!concealed(n))parts.push(n.getAttribute('aria-label'),n.getAttribute('title'),n.getAttribute('alt'));
        }
        const text=parts.filter(Boolean).join(' ').normalize('NFKC');
        if(/运\s*费\s*实\s*付\s*[:：]?\s*[¥￥]?\s*\d/.test(text)){values.add(text);break;}
      }
    }
    return [...values].join('\n');
  };
  const goods=root=>{
    const headers=['商品名称','数量','原价','货号','规格','UPC','活动价'];const out=[];
    // Native tables preserve repeated product lines instead of deduplicating SKU.
    for(const table of root.querySelectorAll('table')){
      const columns=[...table.querySelectorAll('thead th,thead td')].map(n=>norm(raw(n)));
      if(!columns.includes('商品名称')||!columns.includes('数量'))continue;
      for(const row of table.querySelectorAll('tbody tr')){
        const cells=[...row.querySelectorAll('td')];if(!cells.length)continue;
        const values=Object.fromEntries(headers.map(k=>[k,columns.includes(k)?raw(cells[columns.indexOf(k)]).trim():null]));
        if(Object.values(values).some(v=>v!=null&&v!==''))out.push(values);
      }
    }
    if(out.length)return out;
    const candidates=nodes(root,'[class*=goods-item],[class*=product-item],[class*=productItem],[class*=goodsItem],[data-sku-id],tr');
    const nameSelector='[class*=goods-name],[class*=product-name],[class*=productName],[class*=goodsName],[class*=goods-item-name],[class*=product-item-name]';
    const named=candidates.filter(row=>row.querySelector(nameSelector)||/(?:^|\n)\s*商品名称\s*[：:]?\s*(?:\n|$)/.test(raw(row)));
    // A nested price or spec wrapper can share the product container's class prefix.
    const containers=named.length?named:candidates;
    const rows=containers.filter(p=>!containers.some(c=>c!==p&&p.contains(c)));
    for(const row of rows){
      const fields=extract(row,headers),t=raw(row);
      const find=selector=>{const n=nodes(row,selector)[0];return n?raw(n).trim():null;};
      fields['商品名称']||=find(nameSelector);
      fields['数量']||=find('[class*=quantity],[class*=count],[class*=number]')?.replace(/^[x×]\s*/i,'')||t.match(/(?:数量\s*[：:]?|[×x])\s*(\d+(?:\.\d+)?)/i)?.[1]||null;
      fields['原价']||=find('del,s,[class*=original-price]');
      fields['活动价']||=find('[class*=sale-price],[class*=activity-price],[class*=actual-price]');
      fields['货号']||=t.match(/货号\s*[：:]?\s*([^\s]+)/)?.[1]||null;
      fields['UPC']||=t.match(/UPC\s*[：:]?\s*([^\s]+)/i)?.[1]||null;
      fields['规格']||=find('[class*=spec]');
      if(Object.values(fields).some(v=>v!=null&&v!==''))out.push(Object.fromEntries(headers.map(k=>[k,fields[k]??null])));
    }
    return out;
  };
  const aliasesFor=value=>value==='今日'?['今日','今天']:value==='昨日'?['昨日','昨天']:value==='全部'?['全部','全部订单']:[value];
  const filterRoot=kind=>{
    const label=kind==='date'?'下单时间':'订单状态';
    // The toolbar lives outside every order card (which repeats 下单时间).
    const allCards=[...cards().values()];
    const markers=leaves(document,n=>norm(raw(n)).startsWith(label)&&norm(raw(n)).length<50)
      .filter(n=>!allCards.some(c=>c.contains(n)));
    for(const marker of markers){
      for(let n=marker;n&&n!==document.body;n=n.parentElement){
        const t=norm(raw(n));if(t.length>500||allCards.some(c=>n.contains(c)))break;
        const other=kind==='date'?'订单状态':'下单时间';
        if(t.includes(other))break;
        if((kind==='date'?/今日|今天|昨日|昨天/:/全部|已完成|已取消/).test(t))return n;
        // A label itself may have a select/filter class; the real control can
        // be its sibling. Do not stop at the label before reaching that control.
        if(n.querySelector('input,select,[role="combobox"]'))return n;
      }
      if(marker.parentElement&&!allCards.some(c=>marker.parentElement.contains(c)))return marker.parentElement;
    }
    // Some versions render date/status as tabs without their label prefix.
    const choices=nodes(document,'[role="tablist"],[class*=tabs],[class*=filter],[class*=select]')
      .filter(n=>!allCards.some(c=>c.contains(n)||n.contains(c)))
      .filter(n=>kind==='date'?/今日|今天/.test(norm(raw(n)))&&/昨日|昨天/.test(norm(raw(n))):/全部/.test(norm(raw(n)))&&/已完成|已取消/.test(norm(raw(n))));
    const smallest=choices.filter(p=>!choices.some(c=>c!==p&&p.contains(c)));
    if(smallest.length===1)return smallest[0];
    return null;
  };
  const selected=kind=>{
    const root=filterRoot(kind);if(!root)return null;
    const text=norm(raw(root));
    const nodesSelected=nodes(root,'[aria-selected="true"],[aria-checked="true"],option:checked,[class*=selected],[class*=active]')
      .filter(n=>n.getAttribute('aria-selected')==='true'||n.getAttribute('aria-checked')==='true'||n.matches('option:checked')||/(?:^|[-_\s])(?:selected|active)(?:$|[-_\s])/.test(n.getAttribute('class')||''));
    const control=root.querySelector('select,input'),select=root.querySelector('select'),checked=root.querySelector('input:checked');
    const checkedLabel=checked?.closest('label')||checked?.parentElement;
    const selectedText=select?.selectedOptions?.length?norm(raw(select.selectedOptions[0])):
      checkedLabel?norm(raw(checkedLabel)):nodesSelected.length?norm(raw(nodesSelected[0])):control?.value?norm(control.value):text;
    // Never infer a selection from a toolbar that merely lists both choices.
    if(!nodesSelected.length&&!checked&&!control?.value&&(kind==='date'?/今日|今天/.test(text)&&/昨日|昨天/.test(text):/全部/.test(text)&&/已取消/.test(text)))return null;
    if(kind==='date'){if(/昨日|昨天/.test(selectedText))return '昨日';if(/今日|今天/.test(selectedText))return '今日';}
    else {
      const status=selectedText.replace(/^订单状态[：:]?/,'');
      return ['全部','已完成','已取消'].find(v=>aliasesFor(v).includes(status))||null;
    }
    return null;
  };
  const pagination=()=>{
    const pageNumber=n=>/^[1-9]\d*$/.test(norm(raw(n)));
    const named='nav,[role="navigation"],[class*=pagination],[class*=Pagination],[class*=pager],[class*=Pager]';
    const orderCards=[...cards().values()];
    const outsideOrders=n=>!orderCards.some(card=>card.contains(n)||n.contains(card))&&!n.closest(panelSelector);
    const right=n=>/^(?:下一页|下页|next|[>＞›❯»→])$/i.test(norm(raw(n)))||
      [n.getAttribute('aria-label'),n.getAttribute('title'),n.getAttribute('class'),n.getAttribute('href'),n.getAttribute('xlink:href')]
        .some(label=>label&&/下一页|(?:^|[-_ #])next(?:page)?(?:$|[-_ ])|(?:arrow|chevron|angle|caret)[-_]?right/i.test(label)&&!/jump|quick/i.test(label));
    const areas=nodes(document,named).filter(n=>outsideOrders(n)&&/\d/.test(raw(n)));
    let root=areas[0]||null,next=null;
    const inspect=(area,arrow)=>{
      if(!outsideOrders(area)||!leaves(area,pageNumber).length)return false;
      // The arrow may be a glyph inside a disabled list item or button.
      let control=arrow;
      for(let n=arrow;n&&n!==area;n=n.parentElement){
        if(n.matches('button,a,li,[role="button"]')||disabled(n))control=n;
      }
      root=area;next=control;return true;
    };
    for(const area of areas){
      const arrows=leaves(area,right,'*');
      if(arrows.length===1&&inspect(area,arrows[0]))break;
    }
    if(!next){
      // Unlabelled footer: require a right arrow immediately after the page
      // numbers. The previous sibling can wrap the whole row of numbers.
      const lastCard=orderCards.at(-1);
      const arrows=nodes(document,'span,i,button,a,li,div,svg,use,[role="button"]').filter(n=>
        outsideOrders(n)&&(!lastCard?.compareDocumentPosition||(lastCard.compareDocumentPosition(n)&4))&&right(n));
      for(const arrow of arrows){
        for(let n=arrow;n.parentElement&&n.parentElement!==document.body;n=n.parentElement){
          const area=n.parentElement;
          if(!outsideOrders(area)||(!right(n)&&norm(raw(n))))break;
          const siblings=[...area.children].filter(visible);
          const before=siblings[siblings.indexOf(n)-1];
          if(before&&(pageNumber(before)||leaves(before,pageNumber).length)&&inspect(area,arrow))break;
        }
        if(next)break;
      }
    }
    if(!next){
      // Some pagers draw ">" with an unlabelled SVG. Its button must be the
      // trailing sibling of a numbered page in a recognised pagination bar.
      for(const area of areas){
        const numbers=leaves(area,pageNumber);
        for(let n=numbers.at(-1);n&&n!==area;n=n.parentElement){
          const tail=n.nextElementSibling;
          if(tail&&!tail.nextElementSibling&&visible(tail)&&!norm(raw(tail))&&
             tail.matches('button,a,li,[role="button"]')&&
             !tail.getAttribute('title')&&!tail.getAttribute('aria-label')&&
             (tail.querySelector('svg,i')||getComputedStyle(tail).cursor==='pointer')&&inspect(area,tail))break;
        }
        if(next)break;
      }
    }
    const active=root&&nodes(root,'[aria-current="page"],[aria-selected="true"],[class*=active],[class*=current],[class*=selected]').find(pageNumber);
    const first=root&&leaves(root,n=>norm(raw(n))==='1')[0];
    let firstConfirmed=false;
    if(first&&!active){
      for(let n=first;n!==root;n=n.parentElement){
        const siblings=[...n.parentElement.children].filter(visible);
        const prev=siblings[siblings.indexOf(n)-1];
        if(prev&&disabled(prev)&&(/^[<＜‹❮«←]$/.test(norm(raw(prev)))||
          /prev|上一页/i.test([prev.getAttribute('class'),prev.getAttribute('aria-label'),prev.getAttribute('title')].join(' '))))firstConfirmed=true;
      }
    }
    const total=(root?raw(root):raw(document.body)).match(/共\s*(\d+)\s*(?:条|笔|个订单)/)?.[1];
    return {root,next,active:active?Number(norm(raw(active))):firstConfirmed?1:null,total:total==null?null:Number(total)};
  };
  const scrollRoot=()=>{
    const last=[...cards().values()].at(-1);
    for(let n=last?.parentElement;n;n=n.parentElement){
      if(n.scrollHeight>n.clientHeight+20&&/(auto|scroll)/.test(getComputedStyle(n).overflowY))return n;
    }
    return document.scrollingElement||document.documentElement||document.body;
  };
  const atBottom=()=>{const root=scrollRoot();return root.scrollHeight<=root.clientHeight+root.scrollTop+3;};
  const list=()=>{
    const found=cards(),p=pagination();const body=raw(document.body);
    const empty=!found.size&&!orderMarkers().length&&leaves(document,n=>/^(?:暂无(?:数据|(?:相关|符合(?:筛选)?条件的)?订单)|没有(?:(?:找到)?相关|符合(?:筛选)?条件的)?订单|无相关订单)[！!。]?$/.test(norm(raw(n)))).length>0;
    const bottom=/没有更多(?:订单|了)|已加载全部|全部加载完成/.test(body);
    // No visible "next" is not proof of completeness on infinite-scroll pages.
    const hasNextPage=!!p.next&&!disabled(p.next);
    const end=!hasNextPage&&(empty||bottom||!!p.next||(p.total!=null&&found.size===p.total));
    const dateFilter=!!filterRoot('date'),statusFilter=!!filterRoot('status');
    return {ready:!!found.size||(dateFilter&&statusFilter),dateFilter,statusFilter,date:selected('date'),status:selected('status'),loading:loading(),
      cards:[...found.keys()].map(sequence=>({sequence})),empty,end,total:p.total,page:p.active,
      hasNextPage,atBottom:atBottom(),first:p.active===1||(!p.root&&scrollRoot().scrollTop<=3)||p.total===0};
  };
  const feeHint=/^(?:费用有疑问[?？,，：:]*)?点这看明细[›>＞❯»]?$/;
  const feeLinks=root=>{
    const links=leaves(root,n=>!concealed(n)&&feeHint.test(norm(raw(n))),'*');
    if(links.length<2)return links;
    const clickable=links.filter(painted);
    return clickable.length?clickable:links;
  };
  const currentIncome=root=>{
    const heading=incomeHeadings.get(root);
    if(heading?.id)return heading.id===String(sequence);
    return clickedEntry&&!ambiguousIncome&&(!!heading||!seqs(root).length);
  };
  const closeDetail=()=>{
    const root=dialog();if(!root)return {closed:true};
    if(!currentIncome(root))return {error:'ORDER_INCOME_DIALOG_MISMATCH'};
    // Prefer the X beside the title when the footer also has a close button.
    const title=incomeHeadings.get(root)?.title||root;
    for(let area=title;area&&root.contains(area);area=area.parentElement){
      const controls=closeControls(area);
      if(controls.length===1&&click(controls[0]))return {clicked:true};
      if(controls.length)break;
    }
    return {closed:false};
  };
  if(action==='list'&&value==='afterClose'&&dialog())return {blocked:true};
  if(action==='describe'||action==='list')return list();
  if(action==='sample'){
    const root=card(),popup=dialog();
    const title=incomeHeadings.get(popup)?.id;
    if(popup&&title!==String(sequence))return {error:'ORDER_DETAIL_UNAVAILABLE'};
    const describeControl=kind=>{
      const control=filterRoot(kind);if(!control)return null;
      return [control,...nodes(control),...control.querySelectorAll('input,select')].slice(0,100).map(n=>({tag:n.tagName,role:n.getAttribute('role'),
        class:n.getAttribute('class'),selected:n.getAttribute('aria-selected'),checked:n.checked===true||n.matches('input:checked')||n.matches('option:checked'),
        text:raw(n).trim().slice(0,150),value:typeof n.value==='string'?n.value.slice(0,80):null}));
    };
    const pending=!!popup&&calculating(popup);
    return {sequence:String(sequence),found:!!root||!!popup,loading:!pending&&loading(),calculating:pending,
      phase:popup?'income_detail':root&&/费用有疑问|点这看明细/.test(raw(root))?'expanded':'card',
      deliveryFeeText:root?deliveryFeeText(root):'',text:root?raw(root):'',detail:popup&&!pending?raw(popup):'',items:root?goods(root):[],
      values:{...(root?extract(root,fieldNames):{}),...(popup&&!pending?extract(popup,fieldNames):{})},
      filters:{date:selected('date'),status:selected('status'),first:list().first,dateControl:describeControl('date'),statusControl:describeControl('status')}};
  }
  if(action==='dialog')return {open:!!dialog(sequence!=null)};
  if(action==='closeDetail')return closeDetail();
  if(action==='incomeEntryReady'){
    if(dialog())return {ready:false};
    const root=card();
    const hints=root?feeLinks(root):[];
    if(hints.length!==1)return {ready:false};
    hints[0].scrollIntoView({block:'nearest'});
    return {ready:painted(hints[0])};
  }
  if(action==='dismissOutside'){
    const panel=dialog();
    if(panel&&!currentIncome(panel))return {error:'ORDER_INCOME_DIALOG_MISMATCH'};
    // Hit-test bare background or the mask itself. Never activate a control
    // underneath it or scroll to a hidden element to manufacture a click.
    for(const x of [4,window.innerWidth-5,window.innerWidth/2]){
      for(const y of [window.innerHeight/2,4,window.innerHeight-5]){
        const hit=document.elementFromPoint?.(x,y);
        if(!hit||panel?.contains(hit)||hit.closest('button,a,input,select,textarea,[role="button"]'))continue;
        const mask=/(?:mask|backdrop)/i.test(hit.getAttribute('class')||'');
        const blank=hit.matches('div,main,section')&&!norm(raw(hit))&&
          !hit.closest('[onclick],[tabindex],label,form')&&getComputedStyle(hit).cursor!=='pointer';
        if(hit!==document.body&&hit!==document.documentElement&&!mask&&!(blank&&(panel||card()?.contains(hit))))continue;
        hit.click();
        return {clicked:true};
      }
    }
    return {clicked:false};
  }
  if(action==='filter'){
    if(selected(filter)===value)return {selected:true};
    const root=filterRoot(filter);if(!root)return {error:'ORDER_FILTER_UNAVAILABLE'};
    const native=root.querySelector('select');
    if(native){
      const options=[...native.options].filter(n=>aliasesFor(value).includes(norm(raw(n))));
      if(options.length!==1||disabled(native)||disabled(options[0]))return {error:'ORDER_FILTER_UNAVAILABLE'};
      native.value=options[0].value;native.dispatchEvent(new Event('input',{bubbles:true}));native.dispatchEvent(new Event('change',{bubbles:true}));
      return {selected:true};
    }
    const options=leaves(root,n=>aliasesFor(value).includes(norm(raw(n))));
    if(options.length===1&&!options[0].closest('[role="listbox"],[class*=dropdown]')&&click(options[0]))return {selected:true};
    const n=root.querySelector('[role="combobox"],input,select,button,[class*=select]')||root;
    return {opened:click(n)};
  }
  if(action==='choose'){
    const aliases=aliasesFor(value);
    const options=leaves(document,n=>aliases.includes(norm(raw(n))))
      .filter(n=>![...cards().values()].some(c=>c.contains(n)));
    // When a selected toolbar label repeats, prefer an option in a popup.
    const scoped=options.filter(n=>n.closest('[role="option"],[role="listbox"],[class*=dropdown],[class*=popover],[class*=picker],[class*=menu]'));
    const candidates=scoped.length?scoped:options.filter(n=>!filterRoot(filter)?.contains(n));
    return candidates.length===1&&click(candidates[0])?{selected:true}:{error:'ORDER_FILTER_UNAVAILABLE'};
  }
  if(action==='first'){
    const p=pagination();
    if(!p.root){const root=scrollRoot();root.scrollTop=0;window.scrollTo?.(0,0);return {moved:true};}
    if(p.active===1)return {moved:true};
    const first=leaves(p.root,n=>norm(raw(n))==='1');
    return first.length===1&&click(first[0])?{moved:true}:{error:'ORDER_FILTER_UNCONFIRMED'};
  }
  if(action==='advance'){
    if(dialog())return value?{blocked:true}:{error:'ORDER_DIALOG_CLOSE_FAILED'};
    const p=pagination();if(value!=='scrollOnly'&&p.next&&!disabled(p.next))return {moved:click(p.next),kind:'page'};
    const found=[...cards().values()];if(!found.length)return {moved:false};
    const root=scrollRoot(),before=root.scrollTop;
    found.at(-1).scrollIntoView({block:'end'});
    root.scrollTop=Math.min(root.scrollHeight-root.clientHeight,root.scrollTop+Math.max(300,root.clientHeight*.8));
    // scrollIntoView itself may trigger lazy loading even at the current bottom.
    return {moved:root.scrollTop!==before,kind:'scroll',atBottom:atBottom()};
  }
  const addressPending=root=>/顾客地址[：:]?点击查看/.test(norm(raw(root)));
  const expanded=root=>/点这看明细/.test(norm(raw(root)))||
    /件商品(?:[，,]商家预计收入[￥¥\d.*]*)?收起/.test(norm(raw(root)));
  if(action==='locateCard')return {found:!!card()};
  if(action==='card'||action==='cardState'){
    const root=card();if(!root)return {error:'ORDER_CARD_UNAVAILABLE'};
    const state={expanded:expanded(root),addressPending:addressPending(root),loading:loading(root)};
    if(action==='cardState')return state;
    if(value&&(state.loading||state.addressPending||(value==='expanded'&&!state.expanded)))return {ready:false};
    return {...state,ready:true,deliveryFeeText:deliveryFeeText(root),text:raw(root),values:extract(root,fieldNames),items:goods(root)};
  }
  if(action==='revealAddress'||action==='prepareOrder'){
    const root=card();if(!root)return {error:'ORDER_CARD_UNAVAILABLE'};
    if(filter&&selected('status')!==filter)return {error:'ORDER_FILTER_UNCONFIRMED'};
    const text=raw(root);
    // The reservation badge follows the daily number or the platform order ID.
    // Do not match unrelated card text such as 商家预计收入 or 预计送达.
    const numbered=/(?:[#＃]\s*\d{1,10}|订单(?:编号|号码|号)\s*[:：]?\s*\d{8,40})\s*$/;
    const hasBadge=leaves(root,n=>numbered.test(raw(n))).some(marker=>{
      for(let n=marker;n&&n!==root&&numbered.test(raw(n));n=n.parentElement){
        const badge=n.nextElementSibling;
        if(badge&&visible(badge)&&[raw(badge),badge.getAttribute('aria-label'),badge.getAttribute('title'),badge.getAttribute('alt')]
          .some(label=>/^(预|预约|预约单|预订单)$/.test(norm(label))))return true;
      }
      return false;
    });
    const received=leaves(root,n=>!concealed(n)&&[raw(n),n.getAttribute('aria-label'),n.getAttribute('title'),n.getAttribute('alt')]
      .some(label=>norm(label)==='用户已收货'),'*').length>0||/(?:[#＃]\s*\d{1,10}|订单(?:编号|号码|号)\s*[:：]?\s*\d{8,40})\s*(?:[【（(\[]?\s*预(?:约单?|订单)?\s*[】）)\]]?\s*)?用户已收货/.test(text);
    const reserved=hasBadge||/(?:[#＃]\s*\d{1,10}|订单(?:编号|号码|号)\s*[:：]?\s*\d{8,40})\s*[【（(\[]?\s*预(?:约单?|订单)?(?=$|[\s】）)\]，,·|｜]|已完成|已送达|\d{1,2}:)/.test(text);
    if(reserved&&!received)return {reserved:true};
    if(action==='prepareOrder')return {text,received,deliveryFeeText:deliveryFeeText(root),values:extract(root,fieldNames),items:goods(root)};
    root.scrollIntoView({block:'center'});
    // Only keep the order identity before opening the card.
    const orderId=raw(root).match(/订单(?:编号|号码|号)\s*[：:]?\s*(\d{8,40})(?!\d)/)?.[1];
    if(!addressPending(root))return {addressRequested:false,orderId,received};
    const rows=leaves(root,n=>addressPending(n));
    if(rows.length===1){
      const options=leaves(rows[0],n=>norm(raw(n))==='点击查看');
      if(options.length<=1&&click(options[0]||rows[0]))return {addressRequested:true,orderId,received};
    }
    return {error:'ORDER_ADDRESS_UNAVAILABLE'};
  }
  if(action==='expand'){
    const root=card();if(!root)return {error:'ORDER_CARD_UNAVAILABLE'};
    if(expanded(root))return {noIncome:false};
    const income=leaves(root,n=>norm(raw(n)).includes('商家预计收入'))[0];
    for(let area=income;area&&root.contains(area);area=area.parentElement){
      const options=leaves(area,n=>norm(raw(n))==='展开');
      if(options.length===1&&click(options[0]))return {noIncome:false};
    }
    if(!income&&/已取消/.test(raw(root)))return {noIncome:true};
    return {error:'ORDER_INCOME_EXPAND_FAILED'};
  }
  if(action==='openDetail'||action==='pageBoundary'){
    const popup=dialog();
    if(popup)return incomeHeadings.get(popup)?.id===String(sequence)?{open:true}:{error:'ORDER_INCOME_DIALOG_MISMATCH'};
    const root=card();if(!root)return {error:'ORDER_CARD_UNAVAILABLE'};
    const labels=feeLinks(root);
    if(action==='pageBoundary'){
      if(labels.length||[...cards().keys()].at(-1)!==String(sequence))return {confirmed:false};
      const pager=pagination();
      return {confirmed:!!pager.next&&!disabled(pager.next)};
    }
    if(!labels.length){
      if(lastOnPage)root.scrollIntoView({block:'end'});
      return {clicked:false};
    }
    if(labels.length>1)return {error:'ORDER_INCOME_LINK_UNAVAILABLE'};
    const label=labels[0];
    if(value!=='arrow'){
      const words=leaves(label,n=>norm(raw(n)).endsWith('明细'),'*');
      return {clicked:click(words.length===1?words[0]:label)};
    }
    // Older cards bind only the adjacent arrow. Stay strictly in the fee hint row.
    let row=label;
    while(row.parentElement!==root&&feeHint.test(norm(raw(row.parentElement))))row=row.parentElement;
    const arrows=leaves(row,n=>!n.contains(label)&&(/^[>›❯»]$/.test(norm(raw(n)))||
      /arrow|chevron/i.test(n.getAttribute('class')||'')||
      (!norm(raw(n))&&n.matches('button,a,[role="button"],svg,img'))),'*');
    return {clicked:arrows.length===1&&click(arrows[0])};
  }
  if(action==='detail'){
    const root=dialog();if(!root)return {open:false,ready:false,probe};
    const text=raw(root),title=incomeHeadings.get(root)?.id;
    if(!currentIncome(root))return {error:'ORDER_INCOME_DIALOG_MISMATCH'};
    if(calculating(root))return {open:true,calculating:true,unnumbered:!title};
    const scrollers=[root,...root.querySelectorAll('*')].filter(n=>n.clientHeight>0&&n.scrollHeight>n.clientHeight+1&&
      /^(auto|scroll|overlay)$/.test(getComputedStyle(n).overflowY)&&visible(n)&&!concealed(n));
    if(value==='start'&&scrollers.some(n=>n.scrollTop>1)){
      for(const n of scrollers)n.scrollTop=0;
      return {open:true,repositioned:true};
    }
    const values=extract(root,fieldNames);
    const hasContent=feeContent.test(text);
    const busy=root.getAttribute('aria-busy')==='true'||loading(root);
    const positions=scrollers.map(n=>[n.scrollTop,n.clientHeight,n.scrollHeight]);
    const next=scrollers.find(n=>n.scrollHeight-n.clientHeight-n.scrollTop>1);
    const state={open:true,unnumbered:!title,ready:hasContent&&!busy,busy,text,values,
      atBottom:!next,positions};
    // Take the snapshot before moving: virtual rows may be replaced on scroll.
    if(value==='next'&&next&&!busy)next.scrollTop+=Math.max(1,Math.floor(next.clientHeight*.8));
    return state;
  }
  return {error:'ORDER_PAGE_NOT_READY'};
}
