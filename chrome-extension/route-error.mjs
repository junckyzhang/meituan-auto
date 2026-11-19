// Runs inside a page/frame. Return only a fixed code, never platform diagnostics.
export function pageRouteError(){
  const candidates=[document.body,...document.querySelectorAll('pre')];
  for(const node of candidates){
    const text=node?.innerText?.trim();
    if(!text||text.length>32768||!text.startsWith('{'))continue;
    try{
      const value=JSON.parse(text);
      if([602,'602'].includes(value?.status)&&typeof value.message==='string'&&value.message.includes('路由信息未找到'))return 'MERCHANT_ROUTE_NOT_FOUND';
    }catch{/* Normal HTML and loading pages are not route errors. */}
  }
  return null;
}
