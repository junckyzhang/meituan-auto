// Keep the editor mounted across business-status refreshes so drafts survive.
export function notificationTargets({api,agentId,admin,onChange}){
  const el=(tag,text)=>{const node=document.createElement(tag);if(text)node.textContent=text;return node;};
  const root=el('div'),list=el('div'),form=el('form'),heading=el('h4','添加机器人'),status=el('p');
  form.className='operations-form';status.setAttribute('role','status');
  root.append(el('h4','飞书接收目标'),list);
  let targets=[],editing=null,busy=false;
  const fields={};
  function field(parent,key,label,type='text',options){
    const box=el('label'),control=el(options?'select':'input');box.className='operations-field';
    control.name=key;if(!options)control.type=type;
    if(options){for(const [value,label] of options){const item=el('option',label);item.value=value;control.append(item);}control.value=options[0][0];}
    else if(type==='checkbox')control.checked=false;else control.value='';
    if(type==='password')control.autocomplete='new-password';
    box.append(el('span',label),control);parent.append(box);fields[key]=control;return control;
  }
  function button(label,action){const b=el('button',label);b.type='button';b.className='small';b.addEventListener('click',async()=>{
    if(busy)return;b.disabled=true;try{await action();}catch(error){feedback(error.message,true);}finally{b.disabled=false;}
  });return b;}
  function feedback(text,error=false){status.textContent=text;status.className=error?'error-text':'field-help';}
  form.append(heading,el('p','机器人连接与播报设置分别保存。保存成功后凭据不回显，编辑时留用原凭据即可。'));
  field(form,'name','飞书群备注').required=true;fields.name.maxLength=160;
  const replace=field(form,'replace_secret','更换机器人凭据','checkbox'),credentials=el('div');
  form.append(credentials);
  const mode=field(credentials,'mode','接入方式','text',[['webhook','群自定义机器人'],['app','应用机器人']]);
  const web=el('div'),app=el('div');credentials.append(web,app);
  field(web,'webhook','Webhook','password');field(web,'signing_secret','签名密钥（可选）','password');
  field(app,'app_id','App ID');field(app,'app_secret','App Secret','password');field(app,'chat_id','接收群 chat_id');
  field(form,'enabled','启用此接收目标','checkbox');
  const save=el('button','保存机器人');save.type='submit';
  const add=button('添加另一个机器人',()=>{start(null);feedback('请填写新机器人的连接信息。');});
  form.append(save,add,status);if(admin)root.append(form);else root.append(status);
  function visibility(){
    credentials.hidden=!!editing&&!replace.checked;
    web.hidden=mode.value!=='webhook';app.hidden=mode.value!=='app';
    for(const key of ['webhook','app_id','app_secret','chat_id'])fields[key].required=!credentials.hidden&&(key==='webhook'?mode.value==='webhook':mode.value==='app');
    replace.disabled=!editing||busy;
  }
  mode.onchange=visibility;replace.onchange=visibility;
  function clearSecrets(){for(const key of ['webhook','signing_secret','app_id','app_secret','chat_id'])fields[key].value='';}
  function start(target){
    editing=target?{...target}:null;heading.textContent=target?'编辑机器人':'添加机器人';
    fields.name.value=target?.name||'';fields.enabled.checked=target?.enabled||false;
    clearSecrets();replace.checked=!target;mode.value='webhook';visibility();
  }
  function render(){
    list.replaceChildren();
    if(!targets.length)list.append(el('p','尚未保存机器人。请在下方填写后点击“保存机器人”。'));
    for(const target of targets){
      const row=el('div');row.className='row';row.append(el('span',`${target.name} · ${target.enabled?'启用':'停用'} · 已保存`));
      if(admin){
        row.append(button('编辑机器人',()=>{start(target);feedback(`正在编辑「${target.name}」，原凭据已保存。`);}));
        if(target.enabled)row.append(button(`发送测试到「${target.name}」`,async()=>{
          await api(`/local/agents/${agentId}/messages`,'POST',{target_id:target.id});feedback('测试消息已加入发送队列，可刷新业务状态查看推送记录。');
        }));
      }
      list.append(row);
    }
  }
  function setTargets(incoming){
    // A GET started before a save may arrive after it: never roll back its version.
    const merged=new Map(targets.map(t=>[t.id,t]));
    for(const target of incoming){const old=merged.get(target.id);if(!old||target.version>=old.version)merged.set(target.id,target);}
    targets=[...merged.values()];render();onChange(targets);
  }
  form.onsubmit=async event=>{
    event.preventDefault();if(busy)return;
    const body={name:fields.name.value.trim(),enabled:fields.enabled.checked};
    if(!body.name){feedback('请填写飞书群备注。',true);return;}
    if(editing){body.id=editing.id;body.expected_version=editing.version;}
    if(!editing||replace.checked){
      body.secret={mode:mode.value};
      for(const key of mode.value==='webhook'?['webhook','signing_secret']:['app_id','app_secret','chat_id'])body.secret[key]=fields[key].value.trim();
      if(mode.value==='webhook'&&!/^https:\/\/open\.feishu\.cn\/open-apis\/bot\/v2\/hook\/[A-Za-z0-9_-]{16,128}$/.test(body.secret.webhook)){
        feedback('请填写完整的飞书群机器人 HTTPS Webhook。',true);return;
      }
      if(mode.value==='app'&&['app_id','app_secret','chat_id'].some(key=>!body.secret[key])){feedback('请填写完整的应用机器人配置。',true);return;}
    }
    busy=true;for(const control of form.querySelectorAll('input,select,button'))control.disabled=true;
    feedback('正在保存机器人…');
    try{
      const saved=await api(`/local/agents/${agentId}/targets`,'POST',body);
      if(!saved?.id||!Number.isInteger(saved.version))throw Error('未收到完整保存结果，请刷新业务状态核对目标列表后再试。');
      setTargets([saved]);start(saved);
      feedback(`「${saved.name}」已保存，${saved.enabled?'已启用':'当前停用，可勾选启用后再次保存'}。凭据已安全保存，无需重复填写。`);
    }catch(error){feedback(`保存未确认：${error.message}。输入已保留；若连接中断，请先刷新业务状态核对目标列表。`,true);}
    finally{busy=false;for(const control of form.querySelectorAll('input,select,button'))control.disabled=false;visibility();}
  };
  start(null);
  return {root,setTargets};
}
