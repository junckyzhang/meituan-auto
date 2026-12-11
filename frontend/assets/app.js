import {agentPresentation} from './agent-presentation.mjs';
import {waitBrowserCommand} from './browser-wait.mjs';
import {mountAgentOperations} from './agent-operations.mjs';
import {mountCanvas} from './canvas.js';
import {connectionChoices} from './canvas-relations.mjs';
import {chromeChoices,chromeLoginPayload,chromeSelectionLabel,watchChromeChoices} from './chrome-profiles.mjs';
import {collectionGate,ensureAgentSession} from './agent-session.mjs';
const $ = (selector) => document.querySelector(selector);
const state = {token: sessionStorage.getItem('ops-token') || '', tab: 'canvas', data: null, setup: false, pending: new Map()};
let canvasController=null;
let renderQueue=Promise.resolve();
let pendingCanvasReveal=null;
const platforms = {meituan: '美团闪购', taobao_flash: '淘宝闪购', jd_instant: '京东秒送'};
const kinds = {manager:'AI 店长',analyst:'AI 分析师',bidder:'AI 投手',customer_service:'AI 客服',buyer:'AI 采购',merchandiser:'AI 商品运营',store_operator:'AI 门店运营'};
const statuses = {login_required:'待登录',state_saved:'已保存 · 待核验',identity_unverified:'待核验',ready:'已核验',store_mismatch:'门店不符',revoked:'已解绑',queued:'排队中',running:'检查中',succeeded:'已完成',failed:'失败',cancelled:'已取消',not_collected:'未采集',compatible:'结构兼容',partial_count:'部分计数',missing_sheet:'工作表缺失',schema_mismatch:'表结构不匹配',needs_review:'待检查',no_data:'暂无数据'};
const headers = {canvas:['运营画布','每一家门店，每一个专属 Agent','展开门店查看渠道与 Agent；拖动卡片排列，连接圆点设置唯一归属。','＋ 新增'],stores:['门店中心','让每家门店，各自有序运行','建立实体门店与渠道关系，独立管理每家店的登录会话和 Agent。','＋ 新增实体门店'],operators:['运营人员','清晰分工，协同管理','分配运营人员负责的实体门店；登录账号的访问范围在成员管理设置。','＋ 新增运营人员'],agents:['Agent 中心','每家渠道门店的专属团队','店长负责飞书播报，分析师负责采集分析，投手负责投放策略与建议。','＋ 新增 Agent'],system:['运行状态','看见后台的每一步','查看本地服务、任务队列和执行进程的实际状态。',null],members:['成员与权限','让每位成员看到负责的门店','管理员拥有全部门店范围；运营和观察者按实体门店分配权限。','＋ 新增成员']};

function el(tag, className='', text='') {const n=document.createElement(tag); if(className)n.className=className; n.textContent=text; return n;}
function append(parent,...children){children.filter(Boolean).forEach(c=>parent.append(c));return parent;}
function button(text, fn, cls='secondary small'){const n=el('button',cls,text);n.type='button';n.addEventListener('click',()=>Promise.resolve().then(fn).catch(error=>notify(error.message,true)));return n;}
function badge(text, cls=''){return el('span',`badge ${cls}`,text);}
function admin(){return state.data?.member.role==='admin';}
function writable(){return state.data?.member.role!=='viewer';}
function notify(message,error=false){if(error){$('#alert').hidden=false;$('#alert').textContent=message;return;}const toast=$('#toast');toast.textContent=message;toast.hidden=false;setTimeout(()=>toast.hidden=true,4500);}
function accessHeaders(){
  return state.token ? {Authorization:`Bearer ${state.token}`} : {'X-Workbench-Local':'1'};
}
async function api(path,method='GET',body,extra={}){
  let response;
  try{response=await fetch(path,{method,headers:{'Content-Type':'application/json',...accessHeaders(),...extra},body:body===undefined?undefined:JSON.stringify(body)});}catch{throw new Error('暂时连接不到本地服务，请检查后台是否启动。');}
  let value;try{value=await response.json();}catch{throw new Error('服务未返回有效结果，请检查启动状态。');}
  if(!response.ok){if(response.status===401 && path!=='/local/bootstrap'){state.token='';sessionStorage.removeItem('ops-token');if(!$('#auth-dialog').open)$('#auth-dialog').showModal();}const error=new Error(value.message||'操作未完成');error.code=value.code;error.status=response.status;throw error;}
  return value;
}
async function refresh(){
  $('#connection').textContent='更新中';
  try{state.data=await api('/local/overview');$('#workspace-name').textContent=state.data.workspace.name;$('#member-name').textContent=state.data.member.name;$('#connection').textContent='已连接';$('#connection').className='badge good';$('#alert').hidden=true;await render();}
  catch(error){if(error.status===401)return;$('#connection').textContent='连接异常';$('#connection').className='badge bad';notify(error.message,true);}
}
function empty(title,description,action){return append(el('div','empty'),el('div','empty-icon','◇'),el('h3','',title),el('p','',description),action);}
function stat(label,value,hint){return append(el('div','stat'),el('div','stat-label',label),el('div','stat-value',String(value)),el('div','stat-hint',hint));}
function showForm(title,fields,submit,label='保存'){
  $('#form-title').textContent=title;$('#form-fields').replaceChildren();$('#form-error').textContent='';$('#form-submit').textContent=label;
  for(const field of fields){const wrapper=el('label','',field.label);let input;
    if(field.options){input=el('select');input.multiple=!!field.multiple;for(const [value,text,disabled] of field.options){const option=el('option','',text);option.value=value;option.disabled=!!disabled;option.selected=field.multiple?(field.value||[]).includes(value):field.value===value;input.append(option);}}
    else{input=el(field.area?'textarea':'input');if(!field.area)input.type=field.type||'text';input.value=field.value||'';input.maxLength=field.max||160;}
    input.name=field.name;input.required=!!field.required;wrapper.append(input);if(field.hint)wrapper.append(el('p','field-help',field.hint));$('#form-fields').append(wrapper);
  }
  $('#generic-form').onsubmit=async event=>{event.preventDefault();$('#form-submit').disabled=true;$('#form-error').textContent='';const data={};for(const field of fields){const input=$('#generic-form').elements.namedItem(field.name);data[field.name]=field.multiple?[...input.selectedOptions].map(x=>x.value):input.value;}
    try{await submit(data);$('#form-dialog').close();await refresh();}catch(error){$('#form-error').textContent=error.message;}finally{$('#form-submit').disabled=false;}
  };$('#form-dialog').showModal();
}
function storeOptions(){return state.data.physical_stores.filter(s=>!s.archived).map(s=>[s.id,s.name]);}
function operatorStoreOptions(person){return storeOptions().filter(([id])=>!state.data.operators.some(o=>o.id!==person.id&&o.physical_store_ids.includes(id)));}
function newPhysical(){showForm('新增实体门店',[{name:'name',label:'门店名称',required:true},{name:'address',label:'地址',max:500}],data=>api('/local/physical-stores','POST',data));}
function editPhysical(store){
  showForm('编辑门店',[{name:'name',label:'门店名称',value:store.name,required:true},{name:'address',label:'地址',value:store.address,max:500}],d=>api(`/local/physical-stores/${store.id}`,'PATCH',{...d,version:store.version}));
}
function newChannel(store){showForm(`为「${store.name}」新增渠道门店`,[{name:'platform',label:'线上渠道',options:Object.entries(platforms)},{name:'name',label:'渠道门店名称',required:true},{name:'external_store_id',label:'平台门店 ID',hint:'可稍后核验；保存 ID 不代表已验证登录。',max:128}],async data=>{const channel=await api(`/local/physical-stores/${store.id}/channels`,'POST',{...data,external_store_id:data.external_store_id||null});pendingCanvasReveal='channel:'+channel.id;});}
function newAgent(channelId){const choices=state.data.channel_stores.filter(c=>!c.archived).map(c=>[c.id,`${c.name} · ${platforms[c.platform]}`]);if(!choices.length){notify('请先创建渠道门店。');return;}showForm('新增渠道店专属 Agent',[{name:'channel',label:'所属渠道门店',options:choices,value:channelId},{name:'kind',label:'Agent 类型',options:Object.entries(kinds)}],async d=>{const agent=await api(`/local/channels/${d.channel}/agents`,'POST',{kind:d.kind});pendingCanvasReveal='agent:'+agent.id;state.tab='canvas';$('#detail-dialog').close();});}
function newOperator(){showForm('新增运营人员',[{name:'name',label:'姓名',required:true}],d=>api('/local/operators','POST',d));}
function showSecret(token,title='请保存登录凭据'){$('#detail-title').textContent=title;$('#detail-body').replaceChildren(el('p','muted','此凭据只显示一次，用于登录本地工作台。'),el('div','mono secret',token));$('#detail-dialog').showModal();}
function newMember(){let token;showForm('新增成员',[{name:'name',label:'成员姓名',required:true},{name:'role',label:'角色',options:[['operator','运营人员'],['viewer','只读观察者'],['admin','管理员']]},{name:'physical_store_ids',label:'可访问实体门店',options:storeOptions(),multiple:true,hint:'可按住 Command 多选；管理员始终拥有全部门店。'}],async d=>{const member=await api('/local/members','POST',d);token=member.token;showSecret(token,`${member.name}的登录凭据`);});}

function render(){renderQueue=renderQueue.catch(()=>{}).then(renderCurrent);return renderQueue;}
async function renderCurrent(){if(!state.data)return;if(canvasController){await canvasController.dispose();canvasController=null;}$('.content').classList.toggle('canvas-mode',state.tab==='canvas');const h=headers[state.tab];$('#breadcrumb-page').textContent=h[0];$('#page-title').textContent=h[1];$('#page-description').textContent=h[2];const primary=$('#create-primary');primary.hidden=!h[3]||(['agents','canvas'].includes(state.tab)?!writable():!admin());primary.textContent=h[3]||'';primary.onclick={canvas:canvasAdd,stores:newPhysical,operators:newOperator,agents:()=>newAgent(),members:newMember}[state.tab]||null;document.querySelectorAll('.nav-item').forEach(n=>n.classList.toggle('active',n.dataset.tab===state.tab));$('#main-panel').replaceChildren();if(state.tab==='canvas')await renderCanvas();if(state.tab==='stores')renderStores();if(state.tab==='operators')renderOperators();if(state.tab==='agents')renderAgents();if(state.tab==='system')await renderSystem();if(state.tab==='members')await renderMembers();}

function canvasAdd(){
  $('#detail-title').textContent='新增画布对象';const body=$('#detail-body');body.replaceChildren(el('p','muted','创建业务对象后，画布会按真实归属自动连接。'));
  const open=fn=>async()=>{if(canvasController)await canvasController.flush();$('#detail-dialog').close();fn();};
  const actions=el('div','actions');
  if(admin())actions.append(button('运营人员',open(newOperator)),button('实体门店',open(newPhysical)));
  if(writable())actions.append(button('渠道店专属 Agent',open(()=>newAgent())));
  body.append(actions);
  if(admin()){
    body.append(el('h3','','为实体门店添加渠道'));
    for(const store of state.data.physical_stores.filter(s=>!s.archived))body.append(append(el('div','row'),el('span','',store.name),button('＋ 渠道门店',open(()=>newChannel(store)))));
  }
  $('#detail-dialog').showModal();
}
function operatorDetail(person){
  $('#detail-title').textContent=person.name;const body=$('#detail-body');
  const stores=state.data.physical_stores.filter(s=>person.physical_store_ids.includes(s.id));
  body.replaceChildren(el('p','muted',stores.map(s=>s.name).join('、')||'尚未分配门店'),el('p','field-help','人员分工与登录账号权限分开管理；访问范围在「成员与权限」设置。'));
  if(admin())body.append(button('分配门店',()=>{ $('#detail-dialog').close();showForm('分配负责门店',[{name:'physical_store_ids',label:'实体门店',options:operatorStoreOptions(person),multiple:true,value:person.physical_store_ids,hint:'每家实体店只能关联一位运营人员；更换负责人请在画布中连线。'}],d=>api(`/local/operators/${person.id}/stores`,'PUT',d));}));
  $('#detail-dialog').showModal();
}
async function agentDetail(agent){
  // Reopening details must use server status, not the overview cached before login.
  const fresh=await api('/local/overview');state.data=fresh;
  agent=fresh.agents.find(a=>a.id===agent.id);
  if(!agent)throw new Error('Agent 已不存在或不在当前访问范围内。');
  const channel=state.data.channel_stores.find(c=>c.id===agent.channel_store_id);
  const parent=state.data.physical_stores.find(s=>s.id===channel?.physical_store_id);
  const gate=collectionGate(channel,parent,state.data.member.role);
  $('#detail-title').textContent=agent.label||kinds[agent.kind];let body=$('#detail-body');
  const datasets=agent.collections||[];
  const presentation=agentPresentation[agent.kind];
  body.replaceChildren(el('p','muted',`${channel?.name||'渠道门店'} · ${platforms[channel?.platform]||''}`),el('p','',`配置版本 v${agent.current_version}`));
  if(presentation)body.append(el('p','agent-summary',presentation.summary));
  const operationsRoot=el('div','agent-primary');body.append(operationsRoot);
  const connectionSection=el('details','agent-connection');connectionSection.append(el('summary','','浏览器连接与单次采集'));
  body.append(connectionSection);
  const contentBody=body;
  body=connectionSection;

  body.append(el('p','',channel?.chrome_profile_name?`专用 Chrome · ${channel.chrome_profile_name}`:'所属门店尚未绑定 Chrome'),el('p','mono',`cookie ID · ${channel?.cookie_id||'待绑定'}`));
  body.append(badge(channel?.chrome_profile_id?'Chrome Profile 已绑定':'Chrome Profile 未绑定',channel?.chrome_profile_id?'good':'warn'));
  const identityStatus={ready:'最近门店核验通过',login_required:'登录状态待检查',store_mismatch:'数据所属门店不符',identity_unverified:'尚未取得有效门店证据'};
  body.append(badge(identityStatus[channel?.session_status]||'门店待核验',channel?.session_status==='ready'?'good':'warn'),el('p','field-help',gate.message));
  if(channel?.identity_evidence)body.append(el('p','field-help',`核验来源：${channel.identity_evidence.method==='profile_binding'?'已绑定 Chrome 资料':channel.identity_evidence.method==='store_details'?'门店资料页':channel.identity_evidence.method==='page_header'?'页面右上角门店 ID':'历史接口核验（需重新核验）'} · 门店 ID ${channel.identity_evidence.observed_store_id} · ${new Date(channel.identity_evidence.observed_at).toLocaleString('zh-CN')}`));
  body.append(el('p','',`平台门店 ID · ${channel?.external_store_id||'未填写'}`));
  if(channel?.identity_diagnostic)body.append(identityDiagnosticView(channel.identity_diagnostic));
  if(channel?.last_verified_at&&channel.session_status==='ready')body.append(el('p','field-help',`最近核验：${new Date(channel.last_verified_at).toLocaleString('zh-CN')}`));
  const recentFailure=el('p','error-text');
  if(channel?.verification_status==='failed'&&channel.session_status!=='ready'){recentFailure.textContent=`最近核验失败${channel.verification_stage?'（'+identityStages[channel.verification_stage]+'）':''}：${browserErrors[channel.verification_error]||channel.verification_error||'请重新核验'}`;body.append(recentFailure);}
  if(gate.verify&&!gate.blocked)body.append(el('p','field-help','请在绑定的 Chrome 账号加载 1.6.0 或更新版连接扩展。收到任务后自动打开目标页面并读取门店信息，无需选择页面或人工确认。'));
  if(admin()&&channel&&!channel.archived&&!parent?.archived)body.append(button(channel.external_store_id?'修正平台门店 ID':'填写平台门店 ID',()=>{
    $('#detail-dialog').close();
    showForm('核验实际门店',[{name:'external_store_id',label:'平台门店 ID',required:true,value:channel.external_store_id||'',max:128,hint:'填写商家后台显示的实际门店 ID，不是 Chrome 资料名称或 cookie ID。'}],async data=>{
      await api(`/local/channels/${channel.id}`,'PATCH',{name:channel.name,external_store_id:data.external_store_id,version:channel.version});
      await agentDetail(agent);
    });
  }));
  const operationStatus=el('p','field-help');operationStatus.setAttribute('role','status');operationStatus.setAttribute('aria-live','polite');body.append(operationStatus);
  const operationButtons=[];
  let operationBusy=false;
  async function operate(action){
    if(operationBusy)return;operationBusy=true;recentFailure.hidden=true;operationButtons.forEach(b=>b.disabled=true);operationStatus.className='field-help';operationStatus.textContent='正在检查最新绑定状态…';
    try{await action();}catch(error){operationStatus.className='error-text';operationStatus.textContent=error.message;}
    finally{operationBusy=false;operationButtons.forEach(b=>b.disabled=gate.blocked);}
  }
  if(writable()&&!channel?.archived&&channel?.chrome_profile_id){
    const verify=button('核验本 Agent 所属门店',()=>operate(async()=>{
      const fresh=await api('/local/overview'),currentAgent=fresh.agents.find(a=>a.id===agent.id);
      if(!currentAgent||currentAgent.channel_store_id!==channel.id)throw new Error('Agent 所属门店已变化，请刷新详情后重试。');
      const current=fresh.channel_stores.find(c=>c.id===channel.id);
      const currentGate=collectionGate(current,fresh.physical_stores.find(p=>p.id===current?.physical_store_id),fresh.member.role);
      if(currentGate.blocked)throw new Error(currentGate.message);
      const command=await api(`/local/channels/${channel.id}/browser/verify`,'POST',{});
      operationStatus.textContent=gate.probe?'正在通过绑定 Profile 的业务数据响应核验门店，无需点选 ID…':'正在核验实际登录门店…';await waitBrowser(command);await agentDetail(agent);
    }));verify.disabled=gate.blocked;operationButtons.push(verify);body.append(verify);
  }
  body.append(button('刷新绑定与核验状态',()=>agentDetail(agent)));
  if(writable()&&!channel?.archived)body.append(button('新增备注版本',()=>{$('#detail-dialog').close();showForm('保存 Agent 备注',[{name:'note',label:'备注',area:true,max:2000}],d=>api(`/local/agents/${agent.id}/config`,'POST',{expected_version:agent.current_version,expected_relation_version:agent.relation_version,config:d}));}));
  if(channel)body.append(button('管理所属门店',()=>channelDetail(channel)));
  if(datasets.length){
    const controls=el('div','actions');
    if(writable()&&!channel?.archived)for(const dataset of datasets){
      const label=(gate.verify?'核验并启动':'启动')+({traffic:'全店流量采集',promo:'付费流量采集',products:'商品采集',orders:'订单数据采集'}[dataset]);
      const start=button(label,()=>operate(()=>startCollection(agent,dataset,message=>{operationStatus.textContent=message;})),'primary small');
      start.disabled=gate.blocked;start.title=gate.message;operationButtons.push(start);controls.append(start);
    }
    controls.append(button('下载本店采集表',()=>downloadCollection(channel.id)));
    body.append(controls,el('p','field-help',gate.probe?'点击执行一次只读采集；门店证据缺失或不符时不入库，原窗口保留。':'点击执行一次；核验失败会在此处显示原因，且不会提交采集。'));
  }
  if(!presentation)connectionSection.open=true;
  if(!$('#detail-dialog').open)$('#detail-dialog').showModal();
  $('#detail-dialog').scrollTop=0;
  await mountAgentOperations(operationsRoot,{agent,api,downloadOrders:(...args)=>downloadOrders(channel.id,...args),writable:writable()&&!channel?.archived&&!parent?.archived,admin:admin()&&!channel?.archived&&!parent?.archived,onSaved:async()=>{state.data=await api('/local/overview');}});
  if(!contentBody.contains(operationsRoot)||presentation)return;
  const runs=append(el('section','detail-section'),el('h3','','最近运行'),el('p','muted','正在读取…'));body.append(runs);
  try{const list=await api(`/local/agents/${agent.id}/runs`);if(!runs.isConnected)return;runs.replaceChildren(el('h3','','最近运行'));if(!list.length)runs.append(el('p','muted','尚未运行'));for(const run of list)runs.append(append(el('div','row'),el('span','',`${collectionKindLabel(run.kind)} · ${new Date(run.created_at).toLocaleString('zh-CN')}`),badge(statuses[run.status]||run.status),button('查看结果',()=>collectionDetail(run.id,channel.id))));}
  catch(error){if(runs.isConnected)runs.append(el('p','error-text',error.message));}
}

function collectionKindLabel(kind){return {'agent.collect_traffic':'流量采集','agent.collect_promo':'付费流量采集','agent.collect_products':'商品采集','agent.collect_orders':'订单数据采集','agent.inspect':'会话检查'}[kind]||kind;}
async function startCollection(agent,dataset,onStage=()=>{}){
  await ensureAgentSession(agent.id,api,waitBrowser,onStage);
  onStage('正在提交单次采集任务，结果将在门店归属确认后入库…');
  const key=`collect:${agent.id}:${dataset}`;
  if(!state.pending.has(key))state.pending.set(key,crypto.randomUUID());
  let command;
  try{command=await api(`/local/agents/${agent.id}/collect`,'POST',{dataset,command_id:state.pending.get(key)});}
  catch(error){if(error.status&&error.status<500)state.pending.delete(key);throw error;}
  state.pending.delete(key);
  await collectionDetail(command.id,agent.channel_store_id);
}
async function collectionDetail(id,channelId){
  const command=await api(`/local/browser/commands/${id}`);
  $('#detail-title').textContent=collectionKindLabel(command.kind);
  const body=$('#detail-body');body.replaceChildren(badge(statuses[command.status]||command.status),el('p','mono',`任务 ${id}`));
  if(!$('#detail-dialog').open)$('#detail-dialog').showModal();
  body.append(button('刷新进度',()=>collectionDetail(id,channelId)));
  if(['queued','running'].includes(command.status))body.append(el('p','muted','任务在本机 Chrome 连接程序中执行，请保持连接程序在线。完成后点击刷新进度，或从 Agent 的最近运行中查看。'));
  if(command.error_code)body.append(el('p','error-text',`${command.result?.error_stage?identityStages[command.result.error_stage]+'：':''}${browserErrors[command.error_code]||command.error_code}`));
  if(command.result?.identity_diagnostic)body.append(identityDiagnosticView(command.result.identity_diagnostic));
  const snapshot=command.result?.collection;
  if(snapshot){
    body.append(badge(snapshot.quality==='partial'?'部分指标已采集':'采集完成',snapshot.quality==='partial'?'warn':'good'),el('p','muted',`门店 ID ${snapshot.observed_store_id} · ${new Date(snapshot.collected_at).toLocaleString('zh-CN')}`));
    const names={poi_view_uv:'曝光人数',poi_enter_uv:'进店人数',poi_ord_uv:'下单人数',poi_view_enter_rate:'曝光→进店率（%）',poi_enter_ord_rate:'进店→下单率（%）',poi_view_ord_rate:'曝光→下单率（%）',ad_cost:'推广花费（元）',ad_show:'推广曝光量',ad_click:'推广进店量',ad_click_rate:'推广进店率（%）',ad_bid:'出价（元）',ad_orient_product:'商品定向加价（元）',ad_orient_other:'其他定向加价（元）',ad_cost_per_click:'人均进店成本（元）',ad_final_bid_range:'最终出价范围（元）',ad_order_roi:'推广花费/下单人数（非广告 ROI）'};
    if(snapshot.dataset==='products')body.append(el('p','',`已采集商品 ${snapshot.metrics.products.length} / ${snapshot.metrics.total}，页数 ${snapshot.metrics.pages}/${snapshot.metrics.expected_pages}；库存分析请在分析师的采集分析任务中查看。`));
    if(snapshot.dataset==='orders'){
      for(const day of snapshot.metrics.days)body.append(el('p','',`${day.date}：${day.total??day.orders?.length??0} 单，取消 ${day.invalid_count??day.cancelled_sequences?.length??0} 单`),button('下载 '+day.date+' 订单表',()=>downloadOrders(channelId,day.date)));
      for(const error of snapshot.metrics.errors)body.append(el('p','error-text',`${error.date} 未完成：${error.code}`));
      return;
    }
    for(const [key,value] of Object.entries(snapshot.metrics).filter(([key])=>key!=='products'))body.append(append(el('div','row'),el('span','',names[key]||key),el('strong','',value==null?'未取得':String(value))));
    body.append(el('p','muted','结果已入库。下载时更新本店独立工作簿，保留原表列序；同一半小时槽保留首条记录，增量暂留空。'),button('下载本店采集表',()=>downloadCollection(channelId)));
  }
}
async function downloadOrders(channelId,day,commandId,kind){
  const query=new URLSearchParams({day});
  let path=`/local/channels/${channelId}/orders.xlsx`,filename=`orders_${day}.xlsx`;
  if(kind==='complete'){
    path=`/local/channels/${channelId}/order-collections/${encodeURIComponent(commandId)}/orders.xlsx`;
    filename=`订单采集结果_${day}_${commandId}.xlsx`;
  }else{
    if(commandId){
      query.set('command_id',commandId);
      filename=`订单采集进度_${day}_${commandId}.xlsx`;
    }
    path+='?'+query;
  }
  const response=await fetch(path,{headers:accessHeaders()});
  if(!response.ok){let error;try{error=await response.json();}catch{}throw new Error(error?.message||'订单表下载失败');}
  const url=URL.createObjectURL(await response.blob()),link=el('a');link.href=url;link.download=filename;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
async function downloadCollection(channelId){
  const response=await fetch(`/local/channels/${channelId}/collection.xlsx`,{headers:accessHeaders()});
  if(!response.ok){let error;try{error=await response.json();}catch{}throw new Error(error?.message||'采集表下载失败');}
  const url=URL.createObjectURL(await response.blob()),link=el('a');link.href=url;link.download='meituan_data.xlsx';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
async function renderCanvas(){
  const archived=state.data.channel_stores.filter(channel=>channel.archived||state.data.physical_stores.find(store=>store.id===channel.physical_store_id)?.archived);
  if(archived.length){
    const recovery=append(el('section','panel'),el('h3','',`${archived.length} 个历史归档渠道未在画布显示`),el('p','muted',admin()?'恢复后将展开所属门店并定位到该渠道。':'请管理员恢复这些渠道门店。'));
    for(const channel of archived){
      const store=state.data.physical_stores.find(s=>s.id===channel.physical_store_id);
      recovery.append(append(el('div','row'),el('span','',`${store?.name||''} · ${platforms[channel.platform]} · ${channel.name}`),admin()?button('恢复并定位',()=>restoreChannel(channel),'primary small'):null));
    }
    $('#main-panel').append(recovery);
  }
  const actions={operator:operatorDetail,channel:channelDetail,agent:agentDetail};
  if(admin())Object.assign(actions,{addPhysical:newPhysical,editPhysical,addChannel:newChannel,connect:connectCanvasRelation,chooseConnection:chooseCanvasConnection});
  if(writable()){actions.addAgent=newAgent;actions.login=loginChannel;}
  const revealId=pendingCanvasReveal;
  canvasController=await mountCanvas($('#main-panel'),{data:state.data,api,notify,actions,revealId});
  if(canvasController.revealedId===revealId&&pendingCanvasReveal===revealId)pendingCanvasReveal=null;
}
async function locateChannel(channel){pendingCanvasReveal='channel:'+channel.id;state.tab='canvas';await render();}
async function restoreChannel(channel){
  // Flush the old layout before the server increments layout versions. Otherwise
  // disposing the old canvas would try to save its obsolete collapsed state.
  if(canvasController){await canvasController.dispose();canvasController=null;}
  try{await api(`/local/channels/${channel.id}/restore`,'POST',{});}
  catch(error){await render();throw error;}
  $('#detail-dialog').close();
  const target='channel:'+channel.id;pendingCanvasReveal=target;state.tab='canvas';
  await refresh();
  if(canvasController?.revealedId===target)notify('渠道门店已恢复并定位到画布。');
}
async function connectCanvasRelation(draft){
  const result=await api('/local/canvas/relation','PUT',draft.request);
  try{const data=await api('/local/overview');state.data=data;$('#alert').hidden=true;return {result,data};}
  catch(error){throw new Error('关联已保存，但刷新失败，请点击页面刷新查看最新归属。'+error.message);}
}
function chooseCanvasConnection(connect){
  $('#detail-title').textContent='手动关联组件';const body=$('#detail-body');body.replaceChildren(el('p','muted','每个下级只能拥有一个上级；更换上级将替换旧连线。可在这里选择画布外的组件。'));
  const type=el('select'),parent=el('select'),child=el('select');
  for(const [value,label] of [['physical','运营人员 → 实体门店'],['channel','实体门店 → 渠道门店'],['agent','渠道门店 → Agent']]){const option=el('option','',label);option.value=value;type.append(option);}
  for(const [label,select] of [['关联类型',type],['上级组件',parent],['下级组件',child]])body.append(append(el('label','',label),select));
  const draw=()=>{const choices=connectionChoices(state.data,type.value);for(const [select,items] of [[parent,choices.parents],[child,choices.children]]){select.replaceChildren();for(const [value,label] of items){const option=el('option','',label);option.value=value;select.append(option);}}};
  type.onchange=draw;draw();
  const submit=button('建立关联',async()=>{if(!parent.value||!child.value){notify('请先创建对应的上级和下级组件。',true);return;}submit.disabled=true;try{if(await connect(parent.value,child.value))$('#detail-dialog').close();}finally{submit.disabled=false;}},'primary');body.append(submit);
  $('#detail-dialog').showModal();
}
function renderStores(){
  const {physical_stores:stores,channel_stores:channels,agents}=state.data;const panel=$('#main-panel');
  panel.append(append(el('section','stats'),stat('实体门店',stores.filter(s=>!s.archived).length,'当前账号可见的在营实体门店'),stat('渠道门店',channels.filter(c=>!c.archived).length,'各渠道拥有独立数据与会话'),stat('已分配会话',channels.filter(c=>c.cookie_id).length,'会话登记与实际登录分别核验'),stat('Agent 实例',agents.length,'配置已保存 · 业务待接入')));
  const bar=append(el('div','list-bar'),el('h2','','我的门店'));const search=el('input','search');search.placeholder='搜索门店、渠道或平台';search.setAttribute('aria-label','搜索门店');bar.append(search);panel.append(bar);const list=el('div');panel.append(list);
  const draw=()=>{list.replaceChildren();const q=search.value.trim().toLowerCase();const filtered=stores.filter(s=>!q||`${s.name} ${s.address} ${channels.filter(c=>c.physical_store_id===s.id).map(c=>c.name+platforms[c.platform]).join(' ')}`.toLowerCase().includes(q));
    if(!stores.length){list.append(empty('从第一家实体门店开始','创建实体门店后，绑定美团、淘宝闪购或京东秒送店铺。',admin()?button('＋ 新增实体门店',newPhysical,'primary'):null));return;}
    if(!filtered.length){list.append(empty('没有找到匹配的门店','试试其他名称或渠道。'));return;}
    for(const store of filtered){const card=el('article','store-card');const title=append(el('div','store-title'),el('span','store-symbol','▥'),append(el('div'),el('h3','',store.name),el('div','store-sub',store.address||'地址未填写')));const actions=el('div','actions');if(store.archived)actions.append(badge('已归档'));else if(admin()){actions.append(button('编辑',()=>editPhysical(store)),button('＋ 渠道门店',()=>newChannel(store)));}
      card.append(append(el('div','store-heading'),title,actions));const grid=el('div','channel-grid');const children=channels.filter(c=>c.physical_store_id===store.id);if(!children.length)grid.append(append(el('div','empty compact'),el('p','','还没有渠道门店，点击上方「＋ 渠道门店」开始绑定。')));
      for(const channel of children){const n=el('div','channel');n.append(append(el('div','channel-top'),el('span',`platform ${channel.platform}`,platforms[channel.platform]),el('div','channel-name',channel.name)),el('p','muted',channel.external_store_id?`平台 ID · ${channel.external_store_id}`:'平台门店 ID 待核验'));n.append(append(el('div'),badge(channel.archived?'已归档':channel.cookie_id?(statuses[channel.session_status]||channel.session_status):'未分配会话',channel.session_status==='ready'?'good':'warn')));n.append(append(el('div','channel-footer'),el('span','agent-mini',`${agents.filter(a=>a.channel_store_id===channel.id).length} 个专属 Agent`),!channel.archived&&!store.archived?button('画布定位',()=>locateChannel(channel)):null,button('管理门店 →',()=>channelDetail(channel))));grid.append(n);}
      card.append(grid);list.append(card);
    }
  };search.addEventListener('input',draw);draw();
}
function renderOperators(){const panel=$('#main-panel');if(!state.data.operators.length){panel.append(empty('还没有运营人员','建立人员档案，再分配负责的实体门店。',admin()?button('＋ 新增运营人员',newOperator,'primary'):null));return;}const grid=el('div','grid');for(const person of state.data.operators){const names=state.data.physical_stores.filter(s=>person.physical_store_ids.includes(s.id)).map(s=>s.name);const card=append(el('article','panel'),el('h3','',person.name),el('p','muted',names.join('、')||'尚未分配门店'));if(admin())card.append(button('分配门店',()=>showForm('分配负责门店',[{name:'physical_store_ids',label:'实体门店',options:operatorStoreOptions(person),multiple:true,value:person.physical_store_ids,hint:'每家实体店只能关联一位运营人员；更换负责人请在画布中连线。'}],d=>api(`/local/operators/${person.id}/stores`,'PUT',d))));grid.append(card);}panel.append(grid);}
function renderAgents(){
  const panel=$('#main-panel');
  panel.append(el('div','note','选择本店 Agent 配置业务功能。店长管理播报，分析师负责采集分析，投手维护投放策略与建议。'));
  if(!state.data.agents.length){panel.append(empty('还没有 Agent 实例','先选择一家渠道门店，再为它添加专属 Agent。',writable()?button('＋ 新增 Agent',()=>newAgent(),'primary'):null));return;}
  const grid=el('div','grid agent-catalog');
  for(const agent of state.data.agents){
    const channel=state.data.channel_stores.find(c=>c.id===agent.channel_store_id),presentation=agentPresentation[agent.kind];
    const card=el('article',`agent-card agent-${agent.kind}`);
    card.append(append(el('div','agent-head'),el('div','agent-icon',presentation?.icon||'◇'),el('h3','',agent.label||kinds[agent.kind])),el('p','muted',`${channel?.name||'渠道门店'} · ${platforms[channel?.platform]||''}`));
    if(presentation){
      card.append(el('p','agent-summary',presentation.summary));
      const features=el('ul','agent-features');presentation.features.forEach(text=>features.append(el('li','',text)));
      card.append(features,el('p','field-help',presentation.note));
    }else card.append(badge(agent.collections?.length?'可单次采集':'待接入',agent.collections?.length?'good':'warn'));
    card.append(el('p','field-help',`配置版本 v${agent.current_version} · 独立运行实例`),button(presentation?.entry||'运行与结果',()=>agentDetail(agent),'primary'));
    if(!presentation&&writable()&&!channel?.archived)card.append(button('新增备注版本',()=>showForm('保存 Agent 备注',[{name:'note',label:'备注',area:true,max:2000}],d=>api(`/local/agents/${agent.id}/config`,'POST',{expected_version:agent.current_version,expected_relation_version:agent.relation_version,config:d}))));
    grid.append(card);
  }
  panel.append(grid);
}

async function renderSystem(){const panel=$('#main-panel');const loading=el('p','muted','正在读取服务心跳…');panel.append(loading);try{const status=await api('/local/status');if(state.tab!=='system')return;loading.remove();const grid=el('div','grid');for(const [key,name] of [['database','框架数据存储'],['queue','后台任务队列'],['scheduler','定时调度'],['worker','任务执行进程'],['merchant_browser','本机 Chrome 连接']]){const ok=['ready','online'].includes(status[key]);grid.append(append(el('div','panel'),el('h3','',name),badge(ok?'在线':'未就绪',ok?'good':'bad')));}panel.append(grid,el('div','note','本机 Chrome 连接在线后，可从渠道门店打开专用登录页面并核验门店。支持全店与付费流量、商品采集；定时分析与飞书播报需在 Agent 中配置启用。投放平台写入待接入。'),append(el('div','panel'),el('h3','','原采集表沿用'),el('p','muted','流量数据 15 列 · 推广数据 19 列（新增付费流量占比、付费进店占比）· 商品数据 6 列，并新增半小时分析数据表。按渠道门店独立落表后播报。')));}catch(error){loading.textContent=error.message;}}
async function renderMembers(){const panel=$('#main-panel');if(!admin()){panel.append(empty('仅管理员可管理成员','你的可访问门店由管理员分配。'));return;}const members=await api('/local/members');if(state.tab!=='members')return;for(const member of members){const card=append(el('div','panel'),append(el('div','row'),el('h3','',member.name),badge({admin:'管理员',operator:'运营',viewer:'只读观察者'}[member.role])),el('p','muted',member.role==='admin'?'全部实体门店':state.data.physical_stores.filter(s=>member.physical_store_ids.includes(s.id)).map(s=>s.name).join('、')||'未分配门店'));if(member.role!=='admin')card.append(button('调整访问范围',()=>showForm('成员可访问门店',[{name:'physical_store_ids',label:'实体门店',options:storeOptions(),multiple:true,value:member.physical_store_ids}],d=>api(`/local/members/${member.id}/stores`,'PUT',d))));panel.append(card);}}

function identityDiagnosticView(diagnostic){
  const sources={page_header:'页面右上角',query:'请求地址参数',request:'请求正文',response:'响应顶层',response_data:'响应 data'};
  const parts={header:'页面门店信息',funnel:'流量',today:'推广统计',plans:'推广计划',orient:'推广定向'};
  const panel=append(el('section','detail-section'),el('h3','','门店 ID 核对明细'),
    el('p','',`工作台登记 ID：${diagnostic.expected_store_id}`),
    el('p','field-help',`数据来源：${parts[diagnostic.part]||diagnostic.part}。请将页面右上角显示的门店 ID 与工作台登记值核对。`));
  for(const item of diagnostic.candidates||[])panel.append(append(el('div','row'),el('span','',`${sources[item.source]||item.source} · ${item.field==='store_id'?'显示的门店 ID':item.field}`),el('strong','mono',item.value)));
  if(!diagnostic.candidates?.length)panel.append(el('p','muted','本次未取得可显示的有效门店 ID。'));
  panel.append(el('p','field-help','当前版本以页面右上角显示的门店 ID 核验，不将接口内部 poiId、wmPoiId 与显示编号比较。系统未自动修改门店绑定。'));
  return panel;
}
const identityStages={profile:'Chrome Profile 连接',page:'商家页面加载',response:'业务响应读取',identity:'数据归属核对',metrics:'指标格式检查'};
const browserErrors={BROWSER_NOT_CLAIMED:'任务在两分钟内未被本机连接程序领取。请检查连接终端是否报错或退出；运行 sh scripts/start_browser.sh，待显示“任务领取接口正常”后重试。',BROWSER_EXECUTION_TIMEOUT:'任务已被领取，但执行期限内未收到完成回执。请查看 Chrome 连接终端和当前页面；连接程序退出或回执失败也可能导致此提示。',BROWSER_TIMEOUT:'浏览器操作超时，请检查本机连接程序后重试。',CHROME_OPERATION_FAILED:'Chrome 未能完成操作，请检查浏览器是否已安装、资料是否被占用，或登录页面是否可达。',IDENTITY_RULE_MISSING:'本机连接程序未加载本渠道的门店识别规则。更新并重启连接程序后重试核验，将在 Chrome 中引导点选当前门店 ID；当前未启动采集。',IDENTITY_UNVERIFIED:'无法确认当前页面所属门店，请进入已登录的门店主页后重试。',STORE_MISMATCH:'当前 Chrome 页面与此渠道门店的 ID 不符，请切换到正确门店后重新核验。',LOGIN_REQUIRED:'请先在打开的 Chrome 页面完成登录。',PROFILE_OWNER_MISMATCH:'此 Chrome 资料属于另一家门店，请创建本店专用资料。',BROWSER_BINDING_CHANGED:'门店或浏览器绑定已变化，请重新发起操作。',AGENT_BINDING_CHANGED:'Agent 所属门店已变化，请刷新重试。'};
Object.assign(browserErrors,{
  TRAFFIC_API_REJECTED:'全店流量接口返回业务错误，请检查任务页面的登录和接口状态。',
  TRAFFIC_RESPONSE_FORMAT_INVALID:'全店流量接口结构不兼容，请查看扩展中该任务的字段诊断。',
  TRAFFIC_TOTAL_MISSING:'等待结束后仍未收到全店汇总数据，未使用其他流量分组代替。',
  TRAFFIC_TOTAL_AMBIGUOUS:'接口返回多个全店汇总，无法确定本次采集值。',
  TRAFFIC_METRIC_MISSING:'全店汇总缺少曝光、进店或下单人数，请查看扩展中的字段诊断。',
  TRAFFIC_METRIC_INVALID:'全店流量指标包含无法识别的数值，请查看扩展中的字段诊断。',
  TRAFFIC_METRIC_AMBIGUOUS:'全店流量汇总包含重复指标，本次未入库。',
  PAGE_STORE_REGION_NOT_FOUND:'目标页面加载后未读到门店编号，请检查登录状态和工作台登记的门店 ID。扩展会自动定位，无需人工标记。',
  PAGE_STORE_REGION_AMBIGUOUS:'目标页面存在多个门店编号，无法确认本次数据归属；请查看任务页面的实际门店。',
  PAGE_STORE_REGION_INVALID:'目标页面的门店信息暂不可读；扩展已尝试自动重新定位，请检查登录或页面加载状态。',
  PAGE_STORE_READ_FAILED:'读取页面右上角门店 ID 的脚本执行失败。请将连接扩展重新加载到 1.3.0 或更新版本后重试。',
  DESKTOP_PAGE_SCRIPT_FAILED:'商家页面操作脚本执行失败，请更新连接扩展后重试。',
  STORE_ID_ALREADY_BOUND:'这个门店 ID 已绑定其他渠道门店，请核对 Chrome 中选中的门店。',
  STORE_MISMATCH:'实际门店 ID 与工作台登记值不一致，请核对当前门店。',
  PAGE_STORE_ID_MISSING:'未读到门店 ID。绑定核验时请确认门店资料页已加载并显示「门店ID」和数字编号。',
  PAGE_STORE_ID_AMBIGUOUS:'页面右上角发现多个门店 ID，无法确定当前门店。请关闭门店切换列表后重试。',
  PAGE_STORE_CHANGED:'采集过程中页面右上角门店 ID 发生变化，本次数据未入库。请保持目标门店不变后重试。',
  RESPONSE_IDENTITY_AMBIGUOUS:'本次数据携带不同类型的门店 ID，数值不一致，尚不能确定对应关系。请查看核对明细；数据未入库。',
  RESPONSE_IDENTITY_PRECISION:'接口将超出精确整数范围的门店 ID 作为数字返回，暂无法可靠比较；数据未入库，需要适配该字段的原始精度。',
  RESPONSE_IDENTITY_INVALID:'本次门店 ID 字段格式无效或候选过多，无法可靠核对；数据未入库。',
  RESPONSE_IDENTITY_STALE:'本次读取命中了旧缓存，尚未取得新鲜门店证据，数据未入库。请刷新商家数据页后重试。',
  INVALID_IDENTITY_EVIDENCE:'缺少本次页面右上角门店 ID 的有效核验记录，数据未入库。请更新连接程序和扩展后重试。',
  DESKTOP_EXTENSION_UPDATE_REQUIRED:'请在绑定账号的 chrome://extensions 中重新加载扩展至 1.6.0 或更新版本，并重启本机连接程序，以启用自动跳转采集。',
  DESKTOP_EXTENSION_REQUIRED:'请在此门店绑定的 Chrome 账号中加载项目 chrome-extension 目录的连接扩展，然后重试。连接页必须在该账号中打开。',
  DESKTOP_BRIDGE_UNAVAILABLE:'本机浏览器连接端口 18765 无法启动，请检查是否已有另一个连接程序占用。',
  DESKTOP_BRIDGE_DISCONNECTED:'桌面 Chrome 连接已中断，请确认本机连接程序在线后重试。',
  DESKTOP_TAB_AMBIGUOUS:'这是旧版扩展的页面选择限制。重新加载扩展至 1.6.0 后，任务会自动使用独立采集标签页。',
  DESKTOP_MERCHANT_TAB_MISSING:'请重新加载 1.6.0 或更新版扩展；新版会自动打开目标页面，无需预先打开美团标签页。',
  DESKTOP_SELECTED_TAB_UNAVAILABLE:'请更新连接扩展后重试；新版会在采集标签页关闭后自动重新创建，无需重新选择。',
  DESKTOP_PAGE_CHANGED:'执行中的美团标签页已切换到其他网站或登录页，任务已停止。请回到对应门店页面后重试。',
  DESKTOP_DEBUGGER_UNAVAILABLE:'暂时无法控制所选标签页，请关闭该页开发者工具或其他调试连接后重试。',
  DESKTOP_OPERATION_TIMEOUT:'桌面页面操作超时或连接被取消；原窗口仍保留，请检查页面状态后重试。',
  DESKTOP_PAGE_LOAD_TIMEOUT:'当前美团页面未能完成必要加载；原窗口仍保留，请在该页面检查登录和网络后重试。',
  DESKTOP_OPERATION_FAILED:'桌面美团页面操作未完成，原窗口仍保留。请检查页面状态和连接扩展后重试。',
  DESKTOP_RESPONSE_INVALID:'桌面连接返回的数据不符合当前任务要求，未入库，请更新连接程序和扩展。',
  IDENTITY_CONFIG_CHANGED:'核验期间门店识别配置已被修改，请重新核验。',
  STORE_ID_REQUIRED:'请先填写商家后台显示的实际平台门店 ID，再重新核验。',
  IDENTITY_CONFIG_INVALID:'门店识别配置无法读取或格式无效，请检查连接程序使用的配置文件。',
  IDENTITY_SETUP_CANCELLED:'已取消门店识别配置，未启动采集。重新核验可再次打开引导。',
  IDENTITY_SETUP_TIMEOUT:'门店核验或点选等待超时，未启动采集。请重试核验，并在 Chrome 引导中及时确认当前门店 ID。',
  IDENTITY_SETUP_FAILED:'门店识别配置未保存。请确认点选的 ID 与工作台登记值一致，且刷新后仍位于当前门店主页，再重试核验。',
  RESPONSE_IDENTITY_MISSING:'数据响应缺少可核验的门店 ID，已停止入库；需核对当前平台请求字段。',
  MERCHANT_RESPONSE_INVALID:'平台响应字段与已接入的采集格式不符，未保存该批次。',
  MERCHANT_HTTP_ERROR:'商家数据请求失败，请检查登录状态和平台页面。',
  MERCHANT_ROUTE_NOT_FOUND:'目标页面返回美团路由错误（602），本次数据未入库。扩展 1.6.0 会直接跳转并刷新采集地址；请检查登录状态及目标路由是否仍有效。',
  PROMO_ROUTE_INVALID:'本机推广地址配置无效，请检查 .local/browser-routes.json；仅支持指定的美团一站式推广地址。',
  PROMO_ENTRY_UNAVAILABLE:'未能打开推广页面。请更新扩展至 1.6.0 并重启本机连接程序，任务将自动使用配置的推广地址。',
  PROMO_ENTRY_AMBIGUOUS:'推广页面包含多个可操作入口，未能唯一定位。请检查任务页面是否正常加载。',
  COLLECTION_TIMEOUT:'等待采集数据超时，未取得必需指标。',
  INVALID_COLLECTION:'采集结果格式或门店证据无效，未入库。',
  BROWSER_WORKER_UPDATE_REQUIRED:'连接程序版本过旧，未打开任何资料。请在连接程序终端按 Ctrl+C，再运行 sh scripts/start_browser.sh 后重试。',
  SOURCE_PROFILE_ACK_MISMATCH:'连接程序返回的 Chrome 资料与所选资料不一致，本次操作未确认成功。请重启连接程序后重试。',
  SOURCE_PROFILE_NOT_FOUND:'所选 Chrome 资料已不存在，请启动连接程序刷新列表后重新选择。',
  PROFILE_IN_USE:'该 Chrome 资料正在执行工作台任务，请等待任务结束后刷新列表。',
  SOURCE_CHROME_OPEN_FAILED:'无法打开所选 Chrome 资料，请检查 Google Chrome 是否安装在应用程序目录。',
  CHROME_KEYCHAIN_DENIED:'无法读取该 Chrome 资料的登录态。若 macOS 弹出 Chrome Safe Storage 访问提示，请核对后允许，再重试核验。',
  SOURCE_LOGIN_REQUIRED:'所选 Chrome 资料中没有可用的美团 Cookie，请在原 Chrome 资料登录美团后重试。',
  SOURCE_COOKIES_UNAVAILABLE:'暂时无法读取所选 Chrome 资料的 Cookie 数据库，请稍后重试。',
  SOURCE_COOKIE_DATABASE_MISSING:'未找到所选 Chrome 资料的 Cookie 数据库，请在该资料中完成美团登录。',
  CHROME_COOKIE_DECRYPT_FAILED:'Chrome 登录态解密校验失败，已停止使用该会话。',
  CHROME_COOKIE_FORMAT_UNSUPPORTED:'当前 Chrome Cookie 加密格式尚不支持接入。',
  CHROME_PARTITIONED_COOKIE_UNSUPPORTED:'当前登录态包含暂不支持的分区 Cookie，未导入，请使用本店专用 Chrome 资料。',
  EXISTING_CHROME_UNSUPPORTED:'已有 Chrome 资料的登录态接入目前支持 macOS 的美团渠道。'
});
async function waitBrowser(command,onProgress=()=>{}){
  return waitBrowserCommand(command,{api,errors:browserErrors,onProgress});
}

let chromeChoiceWatch=null;
async function loginChannel(channel){
  chromeChoiceWatch?.stop();
  const options=await api(`/local/channels/${channel.id}/chrome-options`);
  const online=options.hosts.filter(h=>h.online);
  if(!online.length)throw new Error('本机浏览器连接程序未在线。请在项目目录运行 sh scripts/start_browser.sh，连接后重试。');
  let choices=chromeChoices(options,channel.chrome_profile_id);
  $('#detail-dialog').close();
  showForm(`登录门店绑定 · ${channel.name}`,[{name:'selection',label:'本次要打开的 Chrome 资料',options:[['','请选择资料（不会自动沿用旧绑定）'],...choices],value:'',required:true,hint:`当前绑定：${channel.chrome_profile_name||'无'}。在 Chrome 中创建新账号资料并打开窗口后，列表会自动更新；请选择该门店对应的账号。已绑定其他门店的资料会显示但不可重复绑定。`},
    {name:'profile_name',label:'新建资料名称',value:`${channel.name} · ${platforms[channel.platform]}`,hint:'选择已有资料时无需修改此项。'}],async d=>{
      const payload=chromeLoginPayload(d.selection,d.profile_name);
      const selectedLabel=chromeSelectionLabel(choices,d.selection);
      const command=await api(`/local/channels/${channel.id}/browser/login`,'POST',payload);
      $('#form-submit').textContent=`正在打开 ${selectedLabel}…`;
      const completed=await waitBrowser(command,message=>{$('#form-submit').textContent=message;});
      const source=completed.result?.source_directory;
      notify(`已请求打开：${completed.result?.chrome_profile_name||selectedLabel}${source?` (${source})`:''}。请确认 Chrome 头像菜单中的账号，再核验门店。`);
    },'打开 Chrome 登录');
  const selection=$('#generic-form').elements.namedItem('selection'),fields=$('#form-fields');
  const status=el('p','field-help','列表每 5 秒刷新；新建 Chrome 资料后通常约 10 秒内出现。');
  const reload=button('刷新 Chrome 账号列表',()=>chromeChoiceWatch.refresh());
  fields.append(reload,status);
  let choicesSignature=JSON.stringify(choices);
  chromeChoiceWatch=watchChromeChoices({load:()=>api(`/local/channels/${channel.id}/chrome-options`),
    isOpen:()=>$('#form-dialog').open&&fields.contains(selection),
    apply:options=>{
      if($('#form-submit').disabled)return;
      const previous=selection.value;choices=chromeChoices(options,channel.chrome_profile_id);
      const signature=JSON.stringify(choices);
      if(signature!==choicesSignature){
        choicesSignature=signature;
        const available=choices.some(([value,,disabled])=>value===previous&&!disabled);
        selection.replaceChildren();
        for(const [value,text,disabled] of [['','请选择资料（不会自动沿用旧绑定）'],...choices]){
          const option=el('option','',text);option.value=value;option.disabled=!!disabled;selection.append(option);
        }
        selection.value=available?previous:'';
      }
      const count=choices.filter(([value])=>!value.startsWith('new:')).length;
      status.textContent=options.hosts.some(h=>h.online)?`已识别 ${count} 个 Chrome 资料；列表每 5 秒自动刷新。`:'本机连接程序离线，请启动后等待列表更新。';
    },onError:error=>{status.textContent=`列表刷新失败：${error.message}，稍后自动重试。`;}});
}
async function verifyChannel(channel){
  const command=await api(`/local/channels/${channel.id}/browser/verify`,'POST',{});
  notify(channel.platform==='meituan'?'正在读取所选浏览器中门店资料页的「门店ID」。':'正在核验 Chrome 页面所属门店。');
  try{await waitBrowser(command);notify('门店已核验，所有专属 Agent 将使用此 Chrome 资料和 cookie ID。');}
  finally{await refresh();await channelDetail(state.data.channel_stores.find(c=>c.id===channel.id)||channel);}
}
async function channelDetail(channel){
  $('#detail-title').textContent=channel.name;const body=$('#detail-body');body.replaceChildren();if(!$('#detail-dialog').open)$('#detail-dialog').showModal();
  if(admin()&&(channel.archived||state.data.physical_stores.find(store=>store.id===channel.physical_store_id)?.archived))body.append(button('恢复并定位',()=>restoreChannel(channel),'primary small'));
  if(admin()&&!channel.archived)body.append(button('编辑门店资料',()=>showForm('编辑渠道门店',[{name:'name',label:'渠道门店名称',value:channel.name,required:true},{name:'external_store_id',label:'平台门店 ID',value:channel.external_store_id||'',hint:'修改 ID 后会重新标记为待核验。'}],async d=>{await api(`/local/channels/${channel.id}`,'PATCH',{...d,external_store_id:d.external_store_id||null,version:channel.version});$('#detail-dialog').close();})));
  body.append(el('p','muted',`${platforms[channel.platform]} · 平台 ID ${channel.external_store_id||'待核验'}`));const session=append(el('section','detail-section'),el('h3','','本店 Chrome 登录会话'));
  if(channel.cookie_id)session.append(el('p','mono',`cookie ID · ${channel.cookie_id}`),badge(statuses[channel.session_status]||channel.session_status,channel.session_status==='ready'?'good':'warn'));
  if(channel.source_directory)session.append(el('p','muted',`来源：已有 Chrome 资料 ${channel.source_directory}。核验和采集直接复用此账号已打开的美团标签页；需在该账号加载连接扩展，任务结束后页面保留。`));
  session.append(el('p','',channel.chrome_profile_name?`Chrome 资料 · ${channel.chrome_profile_name}`:'尚未绑定 Chrome 账号资料'),el('p','muted','本店所有 Agent 共用绑定的 Chrome 资料和 cookie ID；已有资料通过连接扩展复用同一美团页面。'));
  if(writable()&&!channel.archived){session.append(button('登录门店绑定',()=>loginChannel(channel),'primary small'));if(channel.chrome_profile_id)session.append(button('完成登录并核验',()=>verifyChannel(channel)));}body.append(session);
  const data=append(el('section','detail-section'),el('h3','','本地采集数据'),el('p','muted','检查本店既有流量、推广、商品工作表结构。此操作不登录商家平台，也不触发采集、调价或消息发送。'));const actions=el('div','actions');
  if(writable()&&!channel.archived){actions.append(button('检查本地表结构',async()=>{if(!state.pending.has(channel.id))state.pending.set(channel.id,crypto.randomUUID());const run=await api(`/local/channels/${channel.id}/jobs`,'POST',{command_id:state.pending.get(channel.id),kind:'dataset.inspect',payload:{}});state.pending.delete(channel.id);await runDetail(run.id);},'primary small'),button('检查计划',async()=>{const schedule=await api(`/local/channels/${channel.id}/schedule`);showForm('定时检查本地表结构',[{name:'enabled',label:'计划状态',options:[['false','暂停'],['true','启用']],value:String(schedule?.enabled||false)},{name:'interval_minutes',label:'间隔（分钟，5–1440）',type:'number',value:String(schedule?.interval_minutes||60)}],d=>api(`/local/channels/${channel.id}/schedule`,'PUT',{enabled:d.enabled==='true',interval_minutes:Number(d.interval_minutes)}));}),button('添加 Agent',()=>newAgent(channel.id)));}data.append(actions);body.append(data);
  const jobs=append(el('section','detail-section'),el('h3','','最近检查任务'));body.append(jobs);const list=await api(`/local/channels/${channel.id}/jobs`);if(!list.length)jobs.append(el('p','muted','还没有检查任务。'));for(const job of list){jobs.append(append(el('div','row'),append(el('div'),el('div','','本地数据结构检查'),el('small','',new Date(job.created_at).toLocaleString('zh-CN'))),badge(statuses[job.status]||job.status),button('查看',()=>runDetail(job.id))));}
}
async function runDetail(id){const run=await api(`/local/jobs/${id}`);$('#detail-title').textContent='本地数据结构检查';const body=$('#detail-body');body.replaceChildren(badge(statuses[run.status]||run.status,run.status==='succeeded'?'good':run.status==='failed'?'bad':'warn'),el('p','mono',`任务 ${run.id}`));if(!$('#detail-dialog').open)$('#detail-dialog').showModal();body.append(el('p','muted',`执行尝试 ${run.attempt} 次 · ${new Date(run.created_at).toLocaleString('zh-CN')}`));const actions=el('div','actions');actions.append(button('刷新进度',()=>runDetail(id)));if(['queued','running'].includes(run.status)&&writable())actions.append(button('取消任务',async()=>{await api(`/local/jobs/${id}/cancel`,'POST',{});await runDetail(id);}));if(['failed','cancelled'].includes(run.status)&&writable())actions.append(button('\u91cd\u8bd5\u68c0\u67e5',async()=>{const retried=await api(`/local/jobs/${id}/retry`,'POST',{command_id:crypto.randomUUID()});await runDetail(retried.id);}));body.append(actions);if(run.result){body.append(el('div','note',run.result.workbook_exists?'已读取本店文件，结果如下。':'本店目录尚无采集文件。未调用商家采集，也没有创建空白工作簿。'));for(const sheet of run.result.sheets)body.append(append(el('div','row'),append(el('div'),el('h3','',sheet.name),el('small','',`${sheet.expected_columns} 列${sheet.rows===null?'':` · ${sheet.rows} 行`}`)),badge(statuses[sheet.status]||sheet.status,sheet.status==='compatible'?'good':'warn')));}if(run.error_code)body.append(el('p','error-text',`检查未完成：${run.error_code}`));if(run.cancel_requested)body.append(el('p','muted','已请求取消，运行中的检查将在安全边界结束。'));const steps=append(el('section','detail-section'),el('h3','','任务步骤'));const stepNames={inspect_started:'开始检查本地数据',succeeded:'检查完成',failed:'检查失败',cancelled:'已取消',lease_recovered:'执行中断，已恢复任务状态',permission_or_scope_failed:'权限或门店状态检查未通过'};for(const step of run.steps||[])steps.append(append(el('div','row'),el('span','',stepNames[step.step]||step.step),el('small','',new Date(step.created_at).toLocaleTimeString('zh-CN'))));body.append(steps);}

document.querySelectorAll('.nav-item').forEach(n=>n.onclick=async()=>{const previous=state.tab;state.tab=n.dataset.tab;try{await render();}catch(e){state.tab=previous;notify(e.message,true);}});
$('#refresh').onclick=refresh;$('#signout').onclick=async()=>{await renderQueue.catch(()=>{});if(canvasController){try{await canvasController.dispose();canvasController=null;}catch(e){if(!confirm('布局未能保存。放弃未保存的布局并退出登录？'))return;await canvasController.dispose({discard:true});canvasController=null;}}state.token='';state.data=null;pendingCanvasReveal=null;sessionStorage.removeItem('ops-token');$('#main-panel').replaceChildren();$('#member-name').textContent='未登录';$('#auth-dialog').showModal();};
$('#form-close').onclick=$('#form-cancel').onclick=()=>$('#form-dialog').close();$('#detail-close').onclick=()=>$('#detail-dialog').close();
function authMode(setup){state.setup=setup;$('#setup-fields').hidden=!setup;$('#auth-login').classList.toggle('selected',!setup);$('#auth-setup').classList.toggle('selected',setup);$('#auth-submit').textContent=setup?'初始化工作空间':'进入工作台';$('#auth-hint').textContent=setup?'初始化口令位于本地 .env 的 BOOTSTRAP_TOKEN，仅首次使用需要。':'登录凭据由初始化流程或管理员创建，不是美团账号密码。';$('#credential').value='';$('#auth-error').textContent='';}
$('#auth-login').onclick=()=>authMode(false);$('#auth-setup').onclick=()=>authMode(true);$('#auth-dialog').addEventListener('cancel',event=>{if(!state.token)event.preventDefault();});
$('#auth-form').onsubmit=async event=>{event.preventDefault();$('#auth-submit').disabled=true;$('#auth-error').textContent='';try{pendingCanvasReveal=null;await renderQueue.catch(()=>{});if(canvasController){await canvasController.dispose({discard:true});canvasController=null;}let generated=null;if(state.setup){const form=new FormData(event.target);const result=await api('/local/bootstrap','POST',{workspace_name:form.get('workspace_name'),admin_name:form.get('admin_name')},{'X-Bootstrap-Token':$('#credential').value.trim()});state.token=result.token;generated=result.token;}else state.token=$('#credential').value.trim();await api('/local/overview');sessionStorage.setItem('ops-token',state.token);$('#credential').value='';$('#auth-dialog').close();await refresh();if(generated)showSecret(generated,'管理员登录凭据');}catch(error){state.token='';$('#auth-error').textContent=error.message;}finally{$('#auth-submit').disabled=false;}};
const hadSavedLogin = Boolean(state.token);
await refresh();
if(hadSavedLogin && !state.token){
  $('#auth-dialog').close();
  await refresh();
}
