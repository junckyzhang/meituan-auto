export function collectionGate(channel,parent,role){
  if(role==='viewer')return {blocked:true,message:'当前账号只有查看权限。'};
  if(!channel||!parent)return {blocked:true,message:'所属门店不存在或已不在访问范围内。'};
  if(channel.archived||parent.archived)return {blocked:true,message:'所属门店已归档，请先恢复门店。'};
  if(!channel.chrome_profile_id||!channel.cookie_id)return {blocked:true,message:'请先为所属门店绑定 Chrome 资料。'};
  if(channel.session_status==='revoked')return {blocked:true,message:'浏览器绑定已撤销，请重新绑定。'};
  if(!channel.external_store_id)return {blocked:true,message:'请先在所属门店资料中填写平台门店 ID，才能核对实际登录门店。'};
  if(channel.source_directory&&channel.platform==='meituan')return {blocked:false,verify:false,probe:true,
    message:'Chrome 账号已绑定。任务自动打开对应页面、刷新并采集，无需人工选择页面或确认门店编号。'};
  return {blocked:false,verify:channel.session_status!=='ready',message:channel.session_status==='ready'
    ?'已绑定且门店已核验。点击启动单次采集。'
    :'Chrome 资料已绑定，实际登录门店尚未核验。点击后先核验，成功后自动启动采集。'};
}

export async function ensureAgentSession(agentId,api,waitBrowser,onStage=()=>{}){
  const read=async()=>{
    const overview=await api('/local/overview');
    const agent=overview.agents.find(a=>a.id===agentId);
    if(!agent)throw new Error('Agent 已不存在或不在当前访问范围内。');
    const channel=overview.channel_stores.find(c=>c.id===agent.channel_store_id);
    const parent=overview.physical_stores.find(p=>p.id===channel?.physical_store_id);
    const gate=collectionGate(channel,parent,overview.member.role);
    if(gate.blocked)throw new Error(gate.message);
    if(agent.lifecycle==='archived')throw new Error('Agent 已归档，无法执行。');
    return {agent,channel,gate};
  };
  const initial=await read();
  if(initial.gate.probe){onStage('正在自动打开采集页面并刷新数据…');return initial;}
  if(initial.gate.verify){
    onStage('正在核验所绑定 Chrome 的实际门店；若出现门店识别引导，请在 Chrome 中点选当前门店 ID 并确认…');
    const command=await api(`/local/channels/${initial.channel.id}/browser/verify`,'POST',{});
    await waitBrowser(command);
    const latest=await read();
    if(latest.channel.id!==initial.channel.id||latest.channel.cookie_id!==initial.channel.cookie_id
      ||latest.channel.chrome_profile_id!==initial.channel.chrome_profile_id
      ||latest.agent.relation_version!==initial.agent.relation_version)
      throw new Error('核验期间 Agent 或浏览器绑定已变化，请刷新后重试。');
    if(latest.gate.verify)throw new Error('门店核验未通过，采集尚未启动。');
    return latest;
  }
  return initial;
}
