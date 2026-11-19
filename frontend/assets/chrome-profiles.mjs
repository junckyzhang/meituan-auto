export function chromeChoices(options, currentProfileId){
  const online=new Set(options.hosts.filter(h=>h.online).map(h=>h.id));
  const bound=options.profiles.filter(p=>online.has(p.host_id)).map(p=>[
    `profile:${p.id}`,`${p.name}${p.source_directory?` · 已有 Chrome (${p.source_directory})`:''}${p.id===currentProfileId?' · 本店当前绑定':''}`
  ]);
  const existing=(options.existing_profiles||[]).filter(p=>online.has(p.host_id)).map(p=>[
    `existing:${p.host_id}:${p.directory}`,`${p.name} · 已有 Chrome (${p.directory})${p.unavailable_reason?
      (p.unavailable_reason==='PROFILE_IN_USE'?' · 正在执行任务':' · 已绑定')+(p.bound_store_name?'：'+p.bound_store_name:'其他门店'):''}`,!!p.unavailable_reason
  ]);
  return [...bound,...existing,...options.hosts.filter(h=>online.has(h.id)).map(h=>[
    `new:${h.id}`,`新建本店专用 Chrome 资料 · ${h.name}`
  ])];
}

export function chromeLoginPayload(selection, name){
  if(!selection)throw new Error('请先选择本次要打开的 Chrome 资料');
  const [mode,id,source]=selection.split(':');
  if(mode==='profile')return {profile_id:id};
  if(mode==='existing')return {host_id:id,source_directory:source};
  if(mode==='new')return {host_id:id,profile_name:name};
  throw new Error('请选择有效的 Chrome 资料');
}

export function chromeSelectionLabel(choices,selection){
  const choice=choices.find(([value])=>value===selection);
  if(!choice||choice[2])throw new Error(choice?.[2]?'此 Chrome 资料已绑定其他门店，请选择新门店的账号':'请先选择本次要打开的 Chrome 资料');
  return choice[1];
}

export function watchChromeChoices({load,apply,isOpen,onError,interval=5000}){
  let stopped=false,busy=false;
  async function refresh(){
    if(stopped||busy||!isOpen())return;
    busy=true;
    try{const options=await load();if(!stopped&&isOpen())apply(options);}
    catch(error){if(!stopped&&isOpen())onError(error);}
    finally{busy=false;}
  }
  const timer=setInterval(()=>{if(!isOpen())stop();else void refresh();},interval);
  function stop(){stopped=true;clearInterval(timer);}
  return {refresh,stop};
}
