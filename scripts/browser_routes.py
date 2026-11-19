"""Private local bootstrap routes, delivered only to the paired extension.

Session parameters must not be checked into source, persisted in task receipts,
or printed in diagnostics. Store/profile entries override the local default.
"""
import json
from pathlib import Path
from urllib.parse import urlsplit,unquote,parse_qsl
from scripts.existing_chrome import ExistingChromeError

ROUTES=Path(__file__).resolve().parents[1]/'.local'/'browser-routes.json'

def valid_promotion_route(value):
    try:
        if not isinstance(value,str) or len(value)>16384:return False
        outer=urlsplit(value)
        if outer.scheme!='https' or outer.username or outer.password or outer.port:return False
        if outer.hostname=='shangoue.meituan.com':
            if outer.path not in ('','/'):return False
            outer=urlsplit(unquote(outer.fragment) if outer.fragment.lower().startswith('https%3a') else outer.fragment)
        return (outer.scheme=='https' and outer.hostname=='waimaieapp.meituan.com'
                and not outer.username and not outer.password and not outer.port
                and outer.path=='/ad/v1/rpc'
                and outer.fragment.split('?')[0].rstrip('/')=='/subapp/isomor_sg_onestop/pages/onestop/index')
    except ValueError:return False

def promotion_route(command,path=ROUTES):
    if not path.exists():return None
    try:
        data=json.loads(path.read_text())
        channel_key=str(command.get('workspace_id',''))+':'+str(command.get('channel_store_id',''))
        entry=(data.get('channels',{}).get(channel_key)
               or data.get('stores',{}).get(command.get('external_store_id'))
               or data.get('profiles',{}).get(command.get('source_directory')))
        default=entry is None
        if default:entry=data.get('default')
        if entry is None:return None
        value=entry.get('promotion_url')
        if not valid_promotion_route(value):raise ValueError()
        if default:
            outer=urlsplit(value)
            if outer.hostname=='shangoue.meituan.com':
                outer=urlsplit(unquote(outer.fragment) if outer.fragment.lower().startswith('https%3a') else outer.fragment)
            # Only neutral app/account type defaults can be shared by stores.
            # Device/session/brand/POI routes require an explicit binding above.
            params=parse_qsl(outer.query,keep_blank_values=True)
            if any(key not in {'appType','acctType'} for key,_ in params):return None
            if '?' in outer.fragment:return None
        return value
    except (OSError,ValueError,TypeError,AttributeError):
        raise ExistingChromeError('PROMO_ROUTE_INVALID') from None
