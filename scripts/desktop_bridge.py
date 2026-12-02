"""Loopback bridge to an extension running inside the explicitly bound profile.

No cookies, profile copies or arbitrary JS cross this bridge. Promotion routes
come only from validated private local configuration and the paired binding.
Pairing challenges are opened by Chrome's --profile-directory routing and are
single-use. Tokens are scoped to a host-local workspace/store/profile binding.
"""
import asyncio
import hashlib
import html
import json
from pathlib import Path
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from scripts.existing_chrome import open_profile_url, selected_profile, ExistingChromeError
from backend.app.browser_policy import command_timeout
from backend.app.collection import identity_diagnostic, collection_failure
from scripts.browser_routes import promotion_route

ADDRESS = ('127.0.0.1', 18765)
BASE = 'http://127.0.0.1:18765'
EXTENSION = Path(__file__).resolve().parents[1] / 'chrome-extension'


def binding_key(command):
    return tuple(str(command[key]) for key in
                 ('workspace_id', 'channel_store_id', 'chrome_profile_id', 'source_directory'))


class OrderProgressError(ValueError):
    def __init__(self,code,status):
        super().__init__(code)
        self.status=status


class BridgeState:
    def __init__(self):
        self.lock = threading.RLock()
        self.pairs, self.clients, self.jobs = {}, {}, {}

    def challenge(self, command):
        nonce = secrets.token_urlsafe(32)
        with self.lock:
            self.pairs = {k: v for k, v in self.pairs.items() if v['expires'] > time.monotonic()}
            self.pairs[nonce] = dict(binding=binding_key(command), name=command['chrome_profile_name'],
                                     expires=time.monotonic()+120)
        return nonce

    def pair(self, nonce, origin):
        with self.lock:
            pair = self.pairs.pop(nonce, None)
            if not pair or pair['expires'] <= time.monotonic():
                raise ValueError('PAIR_EXPIRED')
            # A new pairing revokes the old extension connection for this binding.
            for key in list(self.clients):
                if self.clients[key]['binding'] == pair['binding']:
                    del self.clients[key]
            token = secrets.token_urlsafe(32)
            self.clients[hashlib.sha256(token.encode()).hexdigest()] = dict(
                binding=pair['binding'], origin=origin, seen=time.monotonic())
            return dict(token=token, source_directory=pair['binding'][3], name=pair['name'])

    def client(self, token, origin):
        client = self.clients.get(hashlib.sha256(token.encode()).hexdigest())
        if not client or client['origin'] != origin:
            raise ValueError('BRIDGE_UNAUTHORIZED')
        client['seen'] = time.monotonic()
        return client

    def connected(self, command):
        with self.lock:
            return any(c['binding'] == binding_key(command) and time.monotonic()-c['seen'] < 15
                       for c in self.clients.values())

    def dispatch(self, token, origin, path, data):
        if path=='/order-progress':
            with self.lock:
                client=self.client(token,origin)
                job=self.jobs.get(client['binding'])
                if (not job or not job['claimed'] or job['done'].is_set() or job['expires']<=time.monotonic()
                    or job['payload']['id']!=data.get('id') or job['payload']['kind']!='agent.collect_orders'):
                    raise ValueError('BRIDGE_JOB_EXPIRED')
                save=job['save_progress']
                lock=job.setdefault('progress_lock',threading.Lock())
            progress={k:data[k] for k in ('order','phase','revision','error_code','observed_store_id')}
            if progress['observed_store_id']!=job['payload']['expected_store_id']:
                raise OrderProgressError('STORE_MISMATCH',409)
            sequence=progress['order']['fields']['订单序号']
            revision=progress['revision']
            if not isinstance(sequence,str) or not re.fullmatch(r'\d{1,10}',sequence) or type(revision)!=int or revision<1:
                raise OrderProgressError('INVALID_ORDER_COLLECTION',422)
            # A lost HTTP acknowledgement can leave two requests for one order in flight.
            with lock:
                with self.lock:
                    self.client(token,origin)
                    if self.jobs.get(client['binding']) is not job or job['done'].is_set() or job['expires']<=time.monotonic():
                        raise OrderProgressError('BROWSER_LEASE_EXPIRED',409)
                receipts=job.setdefault('progress_receipts',{})
                previous=receipts.get(sequence)
                if previous and previous[0]>=revision:return previous[1]
                result=save(progress)
                receipts[sequence]=(revision,result)
                return result
        if path=='/authorize-write':
            with self.lock:
                client=self.client(token,origin);job=self.jobs.get(client['binding'])
                if (not job or not job['claimed'] or job['done'].is_set() or job['expires']<=time.monotonic()
                    or job['payload']['id']!=data.get('id') or job['payload']['kind']!='agent.promotion_write'
                    or job.get('permit_requested')):raise ValueError('BRIDGE_JOB_EXPIRED')
                job['permit_requested']=True;authorize=job['authorize_write']
            # Never retry an ambiguous permit. The service records the save boundary.
            try:return authorize()
            except Exception:return {'permitted':False}
        with self.lock:
            client = self.client(token, origin)
            job = self.jobs.get(client['binding'])
            if path == '/poll':
                if not job or job['expires'] <= time.monotonic() or job['claimed'] or job['done'].is_set():
                    return None
                if (data.get('protocol') != 3
                    or job['payload'].get('automatic_navigation') and data.get('supports_auto_navigation') is not True
                    or job['payload'].get('kind')=='agent.collect_orders' and data.get('supports_orders') is not True
                    or job['payload'].get('kind') in {'agent.promotion_write','agent.promotion_read'} and data.get('supports_promotion_write') is not True):
                    job['result'] = {'error_code': 'DESKTOP_EXTENSION_UPDATE_REQUIRED', 'error_stage': 'profile'}
                    job['done'].set()
                    return None
                job['claimed'] = True
                return job['payload']
            if (not job or job['expires'] <= time.monotonic() or not job['claimed']
                    or data.get('id') != job['payload']['id']):
                raise ValueError('BRIDGE_JOB_EXPIRED')
            if path == '/active':
                return {'active': not job['done'].is_set()}
            if path != '/complete':
                raise ValueError('BRIDGE_UNKNOWN_OPERATION')
            if not job['done'].is_set():
                job['result'] = data.get('result')
                job['done'].set()
            return {'ok': True}


class DesktopBridge:
    def __init__(self,authorize_write=None,save_order_progress=None):
        self.state = BridgeState()
        self.server = None
        self.save_order_progress=save_order_progress
        self.authorize_write=authorize_write

    def start(self):
        state = self.state
        class Handler(BaseHTTPRequestHandler):
            def setup(self):
                super().setup()
                self.connection.settimeout(5)

            def log_message(self, *args):
                pass  # Never log pairing URLs, bearer tokens or merchant results.

            def valid_host(self):
                return self.headers.get('Host') == '127.0.0.1:18765'

            def origin(self):
                value = self.headers.get('Origin', '')
                return value if re.fullmatch(r'chrome-extension://[a-p]{32}', value) else None

            def reply(self, status, value):
                raw = json.dumps(value).encode()
                self.send_response(status)
                if self.origin():
                    self.send_header('Access-Control-Allow-Origin', self.origin())
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_OPTIONS(self):
                if not self.valid_host() or not self.origin():
                    return self.reply(403, {})
                self.send_response(204)
                self.send_header('Access-Control-Allow-Origin', self.origin())
                self.send_header('Access-Control-Allow-Headers', 'Authorization, Content-Type')
                self.send_header('Access-Control-Allow-Methods', 'POST')
                self.end_headers()

            def do_GET(self):
                path = urlsplit(self.path).path
                if not self.valid_host() or path != '/connect':
                    return self.reply(404, {})
                body = ('<!doctype html><meta charset="utf-8"><title>连接美团工作台</title>'
                        '<h2>连接此 Chrome 账号</h2><p>请确认 Chrome 头像中的账号是门店绑定账号。</p>'
                        '<p>已安装连接扩展时会自动配对；成功后此连接页关闭，美团页面保留。</p>'
                        '<p>首次使用：打开 chrome://extensions，开启开发者模式，点击“加载已解压的扩展程序”，选择：</p>'
                        '<pre>'+html.escape(str(EXTENSION))+'</pre>'
                        '<p>加载后任务将自动打开采集页面，无需选择标签页、标记门店 ID 或人工绑定推广入口。</p>').encode()
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Security-Policy', "default-src 'none'; frame-ancestors 'none'")
                self.send_header('Referrer-Policy', 'no-referrer')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                if not self.valid_host() or not self.origin():
                    return self.reply(403, {})
                try:
                    length = int(self.headers.get('Content-Length', '0'))
                    if self.headers.get('Transfer-Encoding'):
                        return self.reply(400, {})
                    if not 0 < length <= 16000000:
                        return self.reply(413, {})
                    data = json.loads(self.rfile.read(length))
                    if not isinstance(data, dict):
                        raise ValueError()
                    path = urlsplit(self.path).path
                    if path == '/pair':
                        result = state.pair(data.get('nonce'), self.origin())
                    else:
                        header = self.headers.get('Authorization', '')
                        if not header.startswith('Bearer '):
                            raise ValueError()
                        result = state.dispatch(header[7:], self.origin(), path, data)
                    self.reply(200, result)
                except OrderProgressError as exc:
                    self.reply(exc.status,{'error':str(exc)})
                except (ValueError, TypeError, KeyError):
                    self.reply(409, {'error': 'BRIDGE_REQUEST_REJECTED'})

        try:
            self.server = ThreadingHTTPServer(ADDRESS, Handler)
            self.server.daemon_threads = True
            self.server.timeout = 5
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
        except OSError:
            raise ExistingChromeError('DESKTOP_BRIDGE_UNAVAILABLE') from None

    async def execute(self, command, rule):
        selected_profile(command['source_directory'])
        if not self.state.connected(command):
            nonce = self.state.challenge(command)
            # Routing by the real directory is the pairing proof, never a window title.
            await asyncio.to_thread(open_profile_url, command['source_directory'], BASE+'/connect#'+nonce)
            deadline = time.monotonic()+25
            while not self.state.connected(command):
                if time.monotonic() > deadline:
                    raise ExistingChromeError('DESKTOP_EXTENSION_REQUIRED')
                await asyncio.sleep(.25)
        key = binding_key(command)
        job_id = secrets.token_urlsafe(24)
        payload = dict(id=job_id, protocol=3, kind=command['kind'], expected_store_id=command['external_store_id'],
                       source_directory=command['source_directory'],
                       automatic_navigation=True,duration_seconds=max(15, command_timeout(command['kind'])-35))
        if command['kind']=='agent.collect_orders':payload['orders']=command['payload']
        if command['kind'] in {'agent.collect_promo','agent.promotion_write','agent.promotion_read'}:
            route=promotion_route(command)
            if route:payload['promotion_url']=route
        if command['kind'] in {'agent.promotion_write','agent.promotion_read'}:
            payload['promotion']=command['payload']
        if command['kind']=='agent.promotion_write' and self.authorize_write is None:
            raise ExistingChromeError('BROWSER_WORKER_UPDATE_REQUIRED')
        job = dict(payload=payload, expires=time.monotonic()+payload['duration_seconds'],
                   claimed=False, done=threading.Event(), result=None,authorize_write=lambda:self.authorize_write(command))
        if command['kind']=='agent.collect_orders':job['save_progress']=lambda data:self.save_order_progress(command,data)
        with self.state.lock:
            if key in self.state.jobs:
                raise ExistingChromeError('BROWSER_BUSY')
            self.state.jobs[key] = job
        try:
            while not job['done'].is_set():
                if time.monotonic() >= job['expires']:
                    raise ExistingChromeError('DESKTOP_OPERATION_TIMEOUT')
                await asyncio.sleep(.2)
            result = job['result']
            if not isinstance(result, dict):
                raise ExistingChromeError('DESKTOP_RESPONSE_INVALID')
            if result.get('error_code'):
                code = result['error_code']
                stage = result.get('error_stage')
                raise ExistingChromeError(code if isinstance(code, str) and re.fullmatch(r'[A-Z_]{1,64}', code)
                                          else 'DESKTOP_RESPONSE_INVALID',
                                          stage if stage in {'profile', 'page', 'response', 'identity', 'metrics'} else None,
                                          identity_diagnostic(result.get('identity_diagnostic'), command['external_store_id']),
                                          collection_failure(result.get('collection_failure')))
            if result.get('source_directory') != command['source_directory']:
                raise ExistingChromeError('SOURCE_PROFILE_ACK_MISMATCH')
            return result
        finally:
            with self.state.lock:
                self.state.jobs.pop(key, None)

    def close(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
