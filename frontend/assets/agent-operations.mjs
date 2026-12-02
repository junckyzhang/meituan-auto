import {mountAgentHistory} from './agent-history.mjs';
import {notificationTargets} from './notification-targets.mjs';
import {agentPresentation,operationsLoadError} from './agent-presentation.mjs';
const titles={traffic_halfhour:'半小时流量播报',business_daily:'日经营情况总结',inventory_daily:'日商品库存预计盘点',promotion_action:'投流操作播报',test:'连接测试'};
const statusNames={pending:'等待处理',running:'运行中',complete:'已完成',missed:'缺采',cancelled:'已取消',sending:'发送中',sent:'已送达',failed:'失败',unknown:'结果待核实',skipped:'已跳过',suggested:'建议待执行'};
const el=(tag,text,cls)=>{const x=document.createElement(tag);if(text!=null)x.textContent=text;if(cls)x.className=cls;return x;};
const fmt=x=>x==null?'暂无数据':String(x);
const time=x=>new Date(x).toLocaleString('zh-CN');
function input(form,key,label,value,type='text',options){const box=el('label',null,'operations-field');box.append(el('span',label));const i=el(options?'select':'input');if(options){for(const [v,t] of options){const o=el('option',t);o.value=v;i.append(o);}i.value=value;}else{i.type=type;if(type==='checkbox')i.checked=!!value;else i.value=value??'';if(type==='number')i.step='any';}i.name=key;box.append(i);form.append(box);return i;}
function fieldValue(form,key){const i=form.elements.namedItem(key);return i.type==='checkbox'?i.checked:i.type==='number'?Number(i.value):i.value;}
export async function mountAgentOperations(container,{agent,api,writable,admin,onSaved=async()=>{},downloadOrders}){
  if(!['manager','analyst','bidder'].includes(agent.kind))return;
  const section=el('section',null,'detail-section agent-operations');container.append(section);
  const title=agentPresentation[agent.kind].title;
  section.append(el('h3',title),el('p','正在加载业务配置…','field-help'));
  const message=el('p',null,'field-help');message.setAttribute('role','status');
  const button=(label,action)=>{const b=el('button',label,'small');b.type='button';b.addEventListener('click',async()=>{b.disabled=true;message.className='field-help';try{await action();}catch(e){message.className='error-text';message.textContent=e.message;}finally{b.disabled=false;}});return b;};
  const historySelection={date:null};
  const pendingExecutions=new Map();
  const robots=agent.kind==='manager'?notificationTargets({api,agentId:agent.id,admin,onChange:()=>{}}):null;
  async function load(){
    const data=await api(`/local/agents/${agent.id}/operations`),cfg=data.config;
    if(!section.isConnected)return;
    section.replaceChildren(el('h3',title),message);
    section.append(button('刷新业务状态',load));
    if(agent.kind==='analyst'){
      section.append(el('h4','手动任务'));
      const actions=el('div',null,'actions');
      for(const [kind,label] of [['traffic_halfhour','采集并分析当前时段'],['inventory_daily','采集商品并生成库存建议'],
                                 ['business_daily','生成今日经营总结'],['orders_daily','采集当日订单']]){
        const trigger=button(label,async()=>{
          if(!writable)return;
          const run=await api(`/local/agents/${agent.id}/cycles`,'POST',{kind,request_id:crypto.randomUUID()});
          message.textContent=`手动任务已创建：${run.id} · ${statusNames[run.state]||run.state}${run.error_code?' · '+(run.error_code==='BROWSER_OFFLINE'?'浏览器连接程序离线，请运行 sh scripts/start_browser.sh 并保持窗口运行':run.error_code):''}。浏览器忙时排队执行，可刷新业务状态查看结果。`;
          await load();
        });
        trigger.disabled=!writable;
        if(kind==='orders_daily')trigger.className='primary small';
        actions.append(trigger);
      }
      section.append(actions);
      if(!writable)section.append(el('p','当前门店为只读，无法发起采集。','field-help'));
    }
    const form=el('form',null,'operations-form');section.append(form);
    input(form,'enabled',agent.kind==='manager'?'启用自动播报':agent.kind==='analyst'?'启用固定半小时采集及每日分析':'启用自动策略评估',cfg.enabled,'checkbox');
    if(agent.kind==='analyst'){
      form.append(el('p','每小时整点和半点采集全店流量＋付费流量。手动和自动任务均刷新页面读取；时段净增使用同一天上一条有效采集值（不限手动或自动）。加工后落表交给店长播报，昨日及 7 日前对比使用起止时间匹配的窗口。','field-help'));
      form.append(el('p',`订单数据采集：每天 23:50（${data.timezone||'Asia/Shanghai'}）采集当日已完成订单（含已收货的预约单），并核对取消订单；手动和自动采集成功后均覆盖本店当日数据，不重复存储。`,'field-help'));
      input(form,'products_time','每日商品采集时间',cfg.products_time,'time');input(form,'daily_time','每日经营总结时间',cfg.daily_time,'time');
      form.append(el('p','库存沿用原方案：剩余 ≤5 天预警，按 5 天提前期＋7 天周转估算补货。','field-help'));
    }
    if(agent.kind==='manager'){
      const window=el('fieldset');window.append(el('legend','每日自动播报窗口'));form.append(window);
      input(window,'broadcast_start','开始播报',cfg.broadcast_start??'00:00','time');
      input(window,'broadcast_end','结束播报',cfg.broadcast_end??'00:00','time');
      window.append(el('p',`按门店时区 ${data.timezone||'Asia/Shanghai'}。包含开始时刻，不包含结束时刻；开始与结束相同表示全天，开始晚于结束表示跨午夜。例如 08:30—00:00 表示每天 08:30 起播报。窗口外的自动报告跳过且不补发，手动立即播报不受限制。`,'field-help'));
      for(const [key,title] of Object.entries(titles).filter(([key])=>key!=='test'))input(form,'sub_'+key,title,cfg.subscriptions.includes(key),'checkbox');
    }
    if(agent.kind==='bidder'){
      form.append(el('p',data.write_reason,'note'));
      const basic=el('fieldset');basic.append(el('legend','投放基础设置'));form.append(basic);
      input(basic,'daily_budget','每日预算（元）',cfg.daily_budget,'number');
      input(basic,'base_bid','推广出价（元）',cfg.base_bid,'number');
      input(form,'mode','调价执行模式',cfg.mode||'suggest','text',[['suggest','仅生成建议'],['confirm','手动执行建议'],['auto','自动执行调价']]);
      input(form,'auto_budget','每天自动执行已保存预算',cfg.auto_budget,'checkbox');
      input(form,'budget_time','每日预算执行时间',cfg.budget_time||'00:00','time');
      form.append(el('p','自动执行须同时启用策略评估。每日预算按门店时区执行；改价按最新分析结果执行。保存基础金额本身不会立即提交修改。','field-help'));
      const strategy=el('fieldset');strategy.append(el('legend','自动调价策略'));form.append(strategy);
      for(const [key,title] of Object.entries({conversion_rate:'进店转化率阈值（%，进店→下单）',min_enter_users:'加价最低时段进店用户数',increase_cpo:'加价：时段单均成本低于（元/单）',decrease_cpo:'降价：时段单均成本达到（元/单）',no_order_spend:'降价：无订单且时段花费超过（元）',step:'每次加减价（元）',min_bid:'最低推广出价（元）',max_bid:'最高推广出价（元）',cooldown_minutes:'自动调价冷却（分钟）',daily_limit:'每日最大调价次数',max_age_minutes:'分析数据有效期（分钟）'}))input(strategy,key,title,cfg[key],'number');
      strategy.append(el('p','按原规则：转化率达标、进店人数达标且单均成本低于加价阈值时加价；有订单但推广花费为 0 时也加价。否则，转化率低于阈值、无订单且花费超限、或单均成本达到降价阈值时降价。进店用户数使用全店时段进店人数。平台最低出价为 0.50 元，达到最低价时跳过降价，仍可正常加价。','field-help'));
    }
    input(form,'note','备注',cfg.note);
    for(const field of form.querySelectorAll('input,select'))field.disabled=!writable;
    if(writable){const save=el('button',agent.kind==='manager'?'保存播报设置':'保存配置','primary');save.type='submit';form.append(save);
      form.onsubmit=async event=>{event.preventDefault();save.disabled=true;try{
        const next={...cfg};for(const key of Object.keys(cfg)){if(key==='subscriptions')next[key]=Object.keys(titles).filter(k=>k!=='test'&&fieldValue(form,'sub_'+k));else if(form.elements.namedItem(key))next[key]=fieldValue(form,key);}
        if(agent.kind==='manager'){next.broadcast_start=fieldValue(form,'broadcast_start');next.broadcast_end=fieldValue(form,'broadcast_end');}
        await api(`/local/agents/${agent.id}/config`,'POST',{expected_version:data.version,expected_relation_version:agent.relation_version,config:next});message.textContent='配置已保存。';await onSaved();await load();
      }catch(e){message.className='error-text';message.textContent=e.message;}finally{save.disabled=false;}};
    }
    const executePromotion=async(action,proposalId)=>{
      const key=`${data.version}:${action}:${proposalId||''}`;
      if(!pendingExecutions.has(key))pendingExecutions.set(key,crypto.randomUUID());
      let result;
      try{result=await api(`/local/agents/${agent.id}/promotion-executions`,'POST',{
        action,request_id:pendingExecutions.get(key),expected_version:data.version,...(proposalId?{proposal_id:proposalId}:{})});}
      catch(error){if(error.status>=400&&error.status<500)pendingExecutions.delete(key);throw error;}
      pendingExecutions.delete(key);
      message.textContent=`推广任务已提交：${result.id}。刷新业务状态查看页面核验结果。`;
      await load();
    };
    if(agent.kind==='bidder'){
      section.append(el('h4','执行已保存的设置'));
      section.append(el('p',`已保存：每日预算 ${fmt(cfg.daily_budget)} 元，推广出价 ${fmt(cfg.base_bid)} 元。修改表单后请先保存配置。`,'field-help'));
      if(writable){
        section.append(button('读取当前推广设置',()=>executePromotion('read')));
        section.append(button('执行每日预算修改',()=>executePromotion('daily_budget')));
        section.append(button('执行推广出价修改',()=>executePromotion('base_bid')));
      }
    }
    if(agent.kind==='analyst'&&downloadOrders){
      const row=el('div',null,'actions'),date=el('input');date.type='date';date.setAttribute('aria-label','订单数据日期');
      const p=Object.fromEntries(new Intl.DateTimeFormat('en-CA',{timeZone:data.timezone||'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date()).map(p=>[p.type,p.value]));
      date.value=`${p.year}-${p.month}-${p.day}`;row.append(date,button('下载本店订单表',()=>downloadOrders(date.value)));section.append(row);
    }
    if(robots){
      if(writable){
        section.append(button('立即播报时段数据',async()=>{
          const result=await api(`/local/agents/${agent.id}/broadcast-latest`,'POST',{request_id:crypto.randomUUID()});
          message.textContent=`已提交 ${result.deliveries.length} 个飞书目标播报：${result.source==='manual'?'手动采集':'自动时段采集'} · ${time(result.report_time)}。落表完成后发送，可在推送记录查看结果。`;
          await load();
        }));
        section.append(el('p','优先播报最近已完成的手动时段采集报告；没有时使用最近已完成的自动时段报告。每次点击向本店长已启用的飞书目标发送一次。','field-help'));
      }
      section.append(robots.root);
    }
    if(robots)robots.setTargets(data.targets);
    await mountAgentHistory(section,{agent,api,writable,downloadOrders,selection:historySelection,
      onRetry:async id=>{await api(`/local/agents/${agent.id}/messages/${id}/retry`,'POST',{});await load();},
      onExecute:id=>executePromotion('proposal',id)});

  }
  async function reload(){
    try{await load();}catch(error){
      if(!section.isConnected)return;
      section.replaceChildren(el('h3',title),el('p',operationsLoadError(error),'error-text'),button('重新加载功能',reload));
    }
  }
  await reload();
}
