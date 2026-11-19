"""Live one-stop promotion entry selection; never persist account URL parameters."""
from urllib.parse import urlsplit,unquote
from backend.app.browser_policy import MERCHANT_HOSTS

ROUTE='/subapp/isomor_sg_onestop/pages/onestop/index'

def promo_page(value):
    if not isinstance(value,str):return False
    def trusted(u):return u.scheme=='https' and not u.username and not u.password and not u.port
    try:
        u=urlsplit(value)
        if not trusted(u):return False
        if u.hostname in MERCHANT_HOSTS['meituan']:
            if u.path!='/':return False
            nested=u.fragment
            if nested.lower().startswith('https%3a%2f%2f'):nested=unquote(nested)
            u=urlsplit(nested)
        route=urlsplit(u.fragment)
        return (trusted(u) and u.hostname=='waimaieapp.meituan.com' and u.path=='/ad/v1/rpc'
                and not route.scheme and not route.netloc and route.path.rstrip('/')==ROUTE)
    except ValueError:return False


def promo_shell(value,current):
    if not promo_page(value) or not isinstance(current,str):return None
    try:
        u=urlsplit(current)
        if u.scheme!='https' or u.hostname not in MERCHANT_HOSTS['meituan'] or u.username or u.password or u.port:return None
    except ValueError:return None
    return value if urlsplit(value).hostname in MERCHANT_HOSTS['meituan'] else 'https://'+u.hostname+'/#'+value

LIVE_LINKS="""() => [...document.querySelectorAll('a[href],iframe[src]')]
    .filter(n=>n.getClientRects().length && getComputedStyle(n).visibility==='visible'
      && (!n.checkVisibility || n.checkVisibility({checkOpacity:true,checkVisibilityCSS:true})))
    .map(n=>n.localName==='iframe'?n.src:n.href)
    .filter(u=>typeof u==='string' && u.length<16384 && u.includes('isomor_sg_onestop')).slice(0,17)"""

async def open_promo(page,verify_identity,expected,error,refresh=True):
    """Listeners must already be attached before refresh/navigation/click."""
    if promo_page(page.url):
        if refresh:await page.reload(wait_until='domcontentloaded',timeout=30000)
        return
    targets={target for f in page.frames if promo_page(f.url) and (target:=promo_shell(f.url,page.url))}
    for frame in page.frames:
        u=urlsplit(frame.url)
        if u.scheme!='https' or u.hostname not in MERCHANT_HOSTS['meituan']:continue
        links=await frame.evaluate(LIVE_LINKS)
        if not isinstance(links,list) or len(links)>16:raise error('PROMO_ENTRY_AMBIGUOUS')
        for link in links:
            target=promo_shell(link,page.url)
            if target:targets.add(target)
    if len(targets)>1:raise error('PROMO_ENTRY_AMBIGUOUS')
    if await verify_identity(page)!=expected:raise error('STORE_MISMATCH')
    if targets:
        await page.goto(targets.pop(),wait_until='domcontentloaded',timeout=30000);return
    entry=page.get_by_text('一站式推广',exact=True)
    if await entry.count()!=1 or not await entry.is_visible():raise error('PROMO_ENTRY_UNAVAILABLE')
    await entry.click(timeout=15000)
