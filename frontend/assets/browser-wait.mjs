// Queue admission and browser execution have separate time budgets.
export function browserWaitMilliseconds(kind){
  const execution={login:50,verify:300,'agent.inspect':50,'agent.collect_traffic':260,'agent.collect_promo':260,'agent.collect_products':600}[kind]??50;
  return (120+execution+40+20)*1000;
}
export async function waitBrowserCommand(command,{api,errors={},onProgress=()=>{},now=Date.now,sleep=ms=>new Promise(r=>setTimeout(r,ms))}){
  const deadline=now()+browserWaitMilliseconds(command.kind);
  let phase;
  while(now()<deadline){
    const current=await api(`/local/browser/commands/${command.id}`);
    if(current.status==='succeeded')return current;
    if(current.status==='failed'||current.status==='cancelled')throw Error(errors[current.error_code]||`浏览器操作未完成：${current.error_code||current.status}`);
    if(current.status!==phase){
      phase=current.status;
      onProgress(phase==='queued'?'等待本机连接程序领取任务…请保持连接终端运行。':'连接程序已领取任务，正在打开或检查 Chrome…');
    }
    await sleep(1000);
  }
  throw Error(phase==='queued'?'本机连接程序一直未领取任务。请检查连接终端是否报 422、凭据错误或已退出，并重启连接程序。':'任务已领取，但尚未收到完成回执。请检查连接终端和 Chrome 页面，再刷新门店状态；不要重复提交。');
}
