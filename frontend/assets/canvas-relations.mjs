const parents={physical:'operator',channel:'physical',agent:'channel'};
const collections={operator:'operators',physical:'physical_stores',channel:'channel_stores',agent:'agents'};
const names={operator:'运营人员',physical:'实体门店',channel:'渠道门店',agent:'Agent'};

export function findNode(data,key){
  const [kind,id]=key.split(':');
  const item=data[collections[kind]]?.find(item=>item.id===id);
  if(!item)throw new Error('节点已不存在，请刷新画布。');
  return {kind,item,id:key,name:item.name||item.label||item.kind};
}

export function connectionDraft(data,from,to){
  let parent=findNode(data,from),child=findNode(data,to);
  if(parents[parent.kind]===child.kind)[parent,child]=[child,parent];
  if(parents[child.kind]!==parent.kind)throw new Error('只允许运营人员 → 实体门店 → 渠道门店 → Agent 逐级连线。');
  if(parent.item.archived||child.item.archived||child.item.lifecycle==='archived')throw new Error('已归档的组件不能建立新关联。');
  let previous=null;
  if(child.kind==='physical'){
    const owners=data.operators.filter(o=>o.physical_store_ids.includes(child.item.id));
    if(owners.length>1)throw new Error('此实体门店已有多个负责人，请先整理原分工。');
    if(owners.length)previous='operator:'+owners[0].id;
  }else previous=parents[child.kind]+':'+child.item[child.kind==='channel'?'physical_store_id':'channel_store_id'];
  if(!Number.isInteger(child.item.relation_version))throw new Error('请完成最新数据库迁移并刷新画布。');
  const previousName=previous?findNode(data,previous).name:null;
  return {parent,child,previous,changed:previous!==parent.id,
    message:previous
      ?`将「${child.name}」的${names[parent.kind]}从「${previousName}」更换为「${parent.name}」？保存后旧连线会被替换。`
      :`将「${child.name}」关联到${names[parent.kind]}「${parent.name}」？`,
    request:{parent:parent.id,child:child.id,expected_parent:previous,expected_version:child.item.relation_version}};
}

export function connectionChoices(data,childKind){
  const active=item=>!item.archived&&item.lifecycle!=='archived';
  const parentKind=parents[childKind];
  if(!parentKind)return {parents:[],children:[]};
  const activeStores=new Set(data.physical_stores.filter(active).map(s=>s.id));
  const activeChannels=new Set(data.channel_stores.filter(c=>active(c)&&activeStores.has(c.physical_store_id)).map(c=>c.id));
  const choices=kind=>data[collections[kind]].filter(item=>active(item)
    &&(kind!=='channel'||activeChannels.has(item.id))&&(kind!=='agent'||activeChannels.has(item.channel_store_id)))
    .map(item=>[kind+':'+item.id,item.name||`${item.label||item.kind} · ${data.channel_stores.find(c=>c.id===item.channel_store_id)?.name||''}`]);
  return {parents:choices(parentKind),children:choices(childKind)};
}
