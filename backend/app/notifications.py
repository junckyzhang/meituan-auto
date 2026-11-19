"""Encrypted Feishu credentials and a bounded, non-replaying delivery adapter."""
import base64
import fcntl
import hashlib
import hmac
import json
import os
import re
import time
from pathlib import Path
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
from backend.app.domain import DomainError

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def target_secret(value):
    if not isinstance(value, dict):
        raise DomainError('INVALID_TARGET', '机器人配置格式错误', 422)
    value = {key: item.strip() if isinstance(item, str) else item for key, item in value.items()}
    mode = value.get('mode')
    if mode == 'webhook' and set(value) <= {'mode', 'webhook', 'signing_secret'}:
        if not isinstance(value.get('webhook'), str) or not re.fullmatch(r'https://open\.feishu\.cn/open-apis/bot/v2/hook/[A-Za-z0-9_-]{16,128}', value['webhook']):
            raise DomainError('INVALID_TARGET', '请填写飞书群机器人的 HTTPS Webhook', 422)
        secret = value.get('signing_secret', '')
        if not isinstance(secret, str) or len(secret) > 256:
            raise DomainError('INVALID_TARGET', '签名密钥格式错误', 422)
        return dict(value)
    if mode == 'app' and set(value) == {'mode', 'app_id', 'app_secret', 'chat_id'}:
        if all(isinstance(value[k], str) and 1 <= len(value[k]) <= 256 for k in ('app_id', 'app_secret', 'chat_id')):
            return dict(value)
    raise DomainError('INVALID_TARGET', '请选择 Webhook 或填写完整应用机器人配置', 422)


class Vault:
    def __init__(self, root):
        self.path = Path(root)/'secrets'/'feishu.key'

    def cipher(self):
        from cryptography.fernet import Fernet
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock_path=self.path.parent/'feishu.lock'
        fd=os.open(lock_path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'rb') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            if self.path.is_symlink(): raise RuntimeError('UNSAFE_SECRET_PATH')
            if not self.path.exists():
                key_fd=os.open(self.path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
                with os.fdopen(key_fd,'wb') as f:
                    f.write(Fernet.generate_key());f.flush();os.fsync(f.fileno())
            return Fernet(self.path.read_bytes())

    def encrypt(self, value):
        return self.cipher().encrypt(json.dumps(value).encode()).decode()

    def decrypt(self, value):
        return json.loads(self.cipher().decrypt(value.encode()))


def report_text(store_name, report):
    if report['kind']=='traffic_halfhour' and report['content'].get('table'):
        from backend.app.halfhour_message import halfhour_text
        return halfhour_text(store_name,report['content'])
    labels = {'traffic_halfhour': '半小时流量数据播报', 'business_daily': '日经营情况总结',
              'inventory_daily': '日商品库存预计盘点', 'promotion_action': '投流操作播报', 'test': '机器人连接测试'}
    content = report['content']
    lines = [f"{store_name} · {labels.get(report['kind'], report['kind'])}", str(report['slot']),
             '数据状态：'+str(content.get('quality', 'complete'))]
    names = {'poi_view_uv': '全店曝光人数', 'poi_enter_uv': '全店进店人数', 'poi_ord_uv': '全店下单人数',
             'ad_show': '付费展现', 'ad_click': '付费点击', 'ad_cost': '推广花费（元）'}
    for dataset in content.get('datasets', {}).values():
        if dataset.get('status') == 'missing':
            lines.append('部分来源缺采'); continue
        for key, item in dataset.get('metrics', {}).items():
            if key not in names: continue
            lines.append(f"{names[key]}：{item['value']}；窗口净增：{item.get('interval') if item.get('interval') is not None else '不可计算'}")
            for label, title in (('yesterday','较昨日同时段'), ('last_week','较上周同时段')):
                v=item.get(label,{})
                lines.append(f"  {title}累计：{str(v.get('percent'))+'%' if v.get('percent') is not None else '无可比基数'}")
                interval=item.get('interval_'+label,{})
                lines.append(f"  {title}窗口净增：{str(interval.get('percent'))+'%' if interval.get('percent') is not None else '无可比基数'}")
    if 'summary' in content:
        labels2={'total':'商品数','has_sale':'有销量商品数','sale_sum':'月销合计','stock_sum':'库存合计','out_of_stock':'缺货数'}
        lines.extend(f"{labels2.get(k,k)}：{v}" for k,v in content['summary'].items())
        lines.append('库存预警：提前期 5 天，补货按提前期 + 7 天周转；销量为估算。')
        for p in content.get('alerts', [])[:50]:
            lines.append(f"{p['name']}：库存 {p['stock']}，日均估算 {p['daily']}，剩余 {p['days_left']} 天，建议补 {p['suggested']}")
        lines.append('月销 Top50：')
        lines.extend(f"{p['name']}：月销 {p['month_sale']}，库存 {p['stock']}" for p in content.get('top', [])[:50])
    lines.extend(content.get('conclusions', []))
    lines.extend(content.get('recommendations', []))
    lines.extend(content.get('notes', []))
    if content.get('message'): lines.append(content['message'])
    # Keep well below provider limits, avoiding truncated UTF-8 sequences.
    text='\n'.join(lines)
    return text if len(text.encode()) <= 18000 else text.encode()[:17500].decode('utf-8','ignore')+'\n内容较长，完整结果请在工作台查看。'


def send(secret, text, delivery_id):
    """Return sent/failed/unknown. Ambiguous submission is never auto-replayed."""
    opener=build_opener(NoRedirect)
    def post(url, body, token=None):
        headers={'Content-Type':'application/json'}
        if token: headers['Authorization']='Bearer '+token
        req=Request(url, data=json.dumps(body).encode(), headers=headers, method='POST')
        with opener.open(req, timeout=12) as response:
            return json.loads(response.read(100000))
    submitting=False
    try:
        if secret['mode']=='webhook':
            body={'msg_type':'text','content':{'text':text}}
            if secret.get('signing_secret'):
                timestamp=str(int(time.time()))
                key=(timestamp+'\n'+secret['signing_secret']).encode()
                body.update(timestamp=timestamp,sign=base64.b64encode(hmac.new(key,b'',hashlib.sha256).digest()).decode())
            submitting=True
            response=post(secret['webhook'],body)
        else:
            auth=post('https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal',
                      {k:secret[k] for k in ('app_id','app_secret')})
            if auth.get('code') != 0 or not auth.get('tenant_access_token'): return 'failed','AUTH_REJECTED'
            submitting=True
            response=post('https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id',
                          {'receive_id':secret['chat_id'],'msg_type':'text','content':json.dumps({'text':text}),
                           'uuid':str(delivery_id)},auth['tenant_access_token'])
        if response.get('code',response.get('StatusCode')) == 0: return 'sent',None
        return 'failed','PROVIDER_REJECTED'
    except HTTPError as exc:
        return ('unknown' if submitting and exc.code >= 500 else 'failed'), 'HTTP_'+str(exc.code)
    except (URLError, TimeoutError, OSError, ValueError):
        return ('unknown' if submitting else 'failed'), 'DELIVERY_UNCONFIRMED' if submitting else 'AUTH_UNAVAILABLE'
