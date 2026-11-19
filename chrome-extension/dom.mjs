// Functions executed only in an attached merchant document.
export function promoEntry(click){
  const matches=[...document.querySelectorAll('a,button,span,div')].filter(n=>n.textContent?.replace(/[\s\u200b-\u200d\ufeff]/g,'')==='一站式推广'&&n.getClientRects().length&&getComputedStyle(n).visibility==='visible');
  const leaf=matches.filter(n=>!matches.some(other=>other!==n&&n.contains(other)));
  if(leaf.length!==1)return leaf.length;
  if(click)leaf[0].click();return 1;
}
export function promoLinks(){
  // Return only live route candidates; the caller validates exact host/path.
  // URLs stay in memory and never become configuration or task diagnostics.
  const urls=new Set();
  for(const node of document.querySelectorAll('a[href],iframe[src]')){
    if(!node.getClientRects().length||getComputedStyle(node).visibility!=='visible')continue;
    if(node.checkVisibility&&!node.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}))continue;
    const url=node.localName==='iframe'?node.src:node.href;
    if(typeof url==='string'&&url.length<16384&&/isomor_sg_onestop/.test(url))urls.add(url);
    if(urls.size>16)break;
  }
  return [...urls];
}
