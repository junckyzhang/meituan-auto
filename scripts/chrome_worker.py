"""Desktop Chrome owner. Pulls authenticated commands; exposes no listening port.

Run via scripts/start_browser.sh. Managed profiles or explicitly selected desktop
profiles are supported. Cookie values remain on the desktop worker.
"""
import argparse
import asyncio
import fcntl
import json
import os
from pathlib import Path
import socket
import time
import threading
import tempfile
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler
from uuid import uuid4

from backend.app.browser_policy import PORTALS, LOGIN_PORTALS, MERCHANT_HOSTS, command_timeout
from backend.app.domain import identifier, DomainError
from scripts.existing_chrome import inventory, open_login, ExistingChromeError
from scripts.merchant_collection import collect, CollectionError
from scripts.merchant_page import route_failed
from scripts.promotion_route import promo_page
from backend.app.collection import COLLECTIONS, validate_snapshot, validate_identity_evidence, IDENTITY_STAGES, identity_diagnostic, collection_failure
from scripts.identity_text import store_id_text
from scripts.desktop_bridge import DesktopBridge, OrderProgressError
from scripts.command_pool import CommandPool
from backend.app.settings import connector_credential


class BrowserError(Exception):
    pass


def private_json(path, value):
    temporary = path.with_suffix(".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as handle:
        json.dump(value, handle, ensure_ascii=False)
    os.replace(temporary, path)


def private_directory(path):
    if path.is_symlink():
        raise BrowserError("UNSAFE_PROFILE_PATH")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.resolve() != path.absolute():
        raise BrowserError("UNSAFE_PROFILE_PATH")
    path.chmod(0o700)
    return path


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise BrowserError("SERVICE_REDIRECT_REJECTED")


class Client:
    def __init__(self, url, token):
        if url not in {"http://127.0.0.1:8000", "http://localhost:8000"}:
            raise ValueError("Only the local workbench on port 8000 is supported")
        self.url, self.token = url, token
        self.transport = threading.local()
        self.products_supported = True
        self.orders_supported = True
        self.promotion_supported = True

    def post(self, path, data):
        request = Request(self.url + path, data=json.dumps(data,ensure_ascii=False).encode(), method="POST",
                          headers={"Content-Type": "application/json", "Authorization": self.token if self.token.startswith("ChromeHost ") else "Bearer " + self.token})
        try:
            if not hasattr(self.transport, "opener"):
                self.transport.opener = build_opener(ProxyHandler({}), NoRedirect())
            with self.transport.opener.open(request, timeout=10) as response:
                return json.load(response)
        except HTTPError as exc:
            if path.endswith('/order-progress'):
                try:
                    body=json.loads(exc.read(4096))
                except (ValueError,UnicodeError):
                    body={}
                code=body.get('code') if isinstance(body,dict) else None
                known={'STORE_MISMATCH','BROWSER_LEASE_EXPIRED','BROWSER_BINDING_CHANGED','AGENT_BINDING_CHANGED',
                       'CONFIG_CHANGED','REQUESTER_DISABLED','UNAUTHENTICATED','DATABASE_UNAVAILABLE','INVALID_ORDER_COLLECTION'}
                if code not in known:
                    if exc.code in (404,405) and not code:code='ORDER_PROGRESS_API_UNAVAILABLE'
                    elif exc.code in (502,503,504):code='ORDER_PROGRESS_SERVICE_UNAVAILABLE'
                    elif exc.code in (401,403):code='ORDER_PROGRESS_ACCESS_DENIED'
                    elif exc.code==413:code='ORDER_PROGRESS_TOO_LARGE'
                    else:code='ORDER_PROGRESS_REJECTED'
                raise OrderProgressError(code,exc.code) from None
            # Do not echo headers, credentials, cookie values or raw server bodies.
            raise BrowserError("WORKBENCH_HTTP_" + str(exc.code)) from None

    def claim(self, host_id):
        payload = {"supports_existing_chrome": True, "supports_collection": True,
                   "supports_desktop_chrome": True, "supports_page_header_identity": True}
        if self.orders_supported:payload['supports_orders']=True
        if self.products_supported:
            payload["supports_products"] = True
        if self.promotion_supported:payload['supports_promotion_write']=True
        path = "/local/browser/hosts/" + host_id + "/claim"
        try:
            return self.post(path, payload)
        except BrowserError as exc:
            # Older FastAPI rejects the new field before a command is claimed.
            # Retry only that validation rejection; never retry ambiguous claims.
            if str(exc) != "WORKBENCH_HTTP_422" or not self.products_supported:
                raise
        payload.pop('supports_orders',None)
        payload.pop("supports_products")
        payload.pop('supports_promotion_write',None)
        result = self.post(path, payload)
        self.orders_supported = False
        self.products_supported = False
        self.promotion_supported = False
        print("工作台仍为旧版：已兼容登录、核验和流量采集；商品采集及投流执行需更新工作台后重启连接程序。", flush=True)
        return result


def write_order_progress(client,root,host_id,command,data):
    from backend.app.orders import validate_progress,order_workbook
    path='/local/browser/hosts/'+host_id+'/commands/'+command['id']+'/order-progress'
    try:
        result=client.post(path,dict(data,lease_token=command['lease_token'],source_directory=command['source_directory']))
        if not isinstance(result,dict) or result.get('saved') is not True:
            raise OrderProgressError('ORDER_PROGRESS_REJECTED',409)
        return result
    except OrderProgressError as exc:
        if str(exc) not in {'ORDER_PROGRESS_API_UNAVAILABLE','DATABASE_UNAVAILABLE','ORDER_PROGRESS_SERVICE_UNAVAILABLE'}:raise
        cause=str(exc)
    except OSError:
        cause='ORDER_PROGRESS_SERVICE_UNAVAILABLE'

    # Keep a readable, atomic checkpoint on the bound host during an API outage.
    if data['observed_store_id']!=command['external_store_id']:
        raise OrderProgressError('STORE_MISMATCH',409)
    try:
        fields,items=validate_progress(command,data)
    except DomainError as exc:
        raise OrderProgressError(exc.code,422) from None
    try:
        folder=private_directory(root/'order-progress'/identifier(command['workspace_id'])/
                                 identifier(command['channel_store_id'])/identifier(command['id']))
        target=folder/('订单-'+fields['订单序号']+'.xlsx')
        record=dict(fields=fields,items=items,phase=data['phase'],error_code=data['error_code'],task_error_code=cause)
        content=order_workbook([record],diagnostic=True)
        with tempfile.NamedTemporaryFile(dir=folder,delete=False) as file:
            try:
                file.write(content)
                file.flush()
                os.fsync(file.fileno())
                os.replace(file.name,target)
            finally:
                Path(file.name).unlink(missing_ok=True)
    except Exception:
        raise OrderProgressError('ORDER_PROGRESS_BACKUP_FAILED',503) from None
    return {'saved':False,'local_file':str(target),'cause':cause}


def validate_identity_profiles(profiles):
    if not isinstance(profiles, dict) or set(profiles) - set(PORTALS):
        raise ValueError("Unknown platform in identity profiles")
    for platform, profile in profiles.items():
        fields = {"status", "allowed_hosts", "scope_selector", "store_id_selector", "store_id_attribute", "frame_selector"}
        if not fields.issubset(profile) or set(profile) - fields - {"store_id_text_mode"} or profile["status"] != "reviewed":
            raise ValueError("Identity selectors must be reviewed on the actual current-store page")
        if profile.get('store_id_text_mode', 'plain') not in {'plain', 'labelled_id'}:
            raise ValueError('Invalid store ID text mode')
        if profile.get('store_id_text_mode', 'plain') != 'plain' and profile['store_id_attribute'] is not None:
            raise ValueError('Label parsing applies only to visible text')
        if not profile["allowed_hosts"] or not set(profile["allowed_hosts"]).issubset(MERCHANT_HOSTS[platform]):
            raise ValueError("Unapproved merchant host")
        for field in ("scope_selector", "store_id_selector"):
            if not isinstance(profile[field], str) or not profile[field].strip():
                raise ValueError("Explicit current-store selectors required")
        attribute = profile["store_id_attribute"]
        if attribute is not None and (not isinstance(attribute, str) or not attribute.startswith("data-")):
            raise ValueError("Only reviewed data attributes may identify the current store")
        if profile["frame_selector"] is not None and not isinstance(profile["frame_selector"], str):
            raise ValueError("Invalid frame selector")
    return profiles


def load_identity_profiles(explicit_path=None, data_root=None):
    """Load an explicitly selected rule set, or the documented local defaults.

    Invalid explicit/default files never silently fall back to another file.
    Discovery does not invent rules or infer store identity from a profile name.
    """
    if explicit_path:
        path=Path(explicit_path).expanduser().absolute()
    else:
        candidates=[Path(__file__).resolve().parents[1]/'.local'/'identity-profiles.json']
        if data_root is not None:
            candidates.append(Path(data_root)/'identity-profiles.json')
        path=next((candidate for candidate in candidates if candidate.is_file()),None)
        if path is None:
            return {},None
    try:
        profiles=validate_identity_profiles(json.loads(path.read_text(encoding='utf-8')))
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        raise BrowserError('IDENTITY_CONFIG_INVALID') from None
    return profiles,path


async def observe_store(page, platform, profile):
    if platform == 'meituan' and await route_failed(page):
        raise BrowserError('MERCHANT_ROUTE_NOT_FOUND')
    if not profile:
        raise BrowserError("IDENTITY_RULE_MISSING")
    def trusted(url):
        parsed = urlsplit(url)
        return parsed.scheme == "https" and parsed.hostname in profile["allowed_hosts"]
    if not trusted(page.url) or any(part in page.url.lower() for part in ("login", "passport")):
        raise BrowserError("LOGIN_REQUIRED")
    target = page
    if profile["frame_selector"]:
        frame = page.locator(profile["frame_selector"])
        if await frame.count() != 1 or not await frame.is_visible():
            raise BrowserError("IDENTITY_UNVERIFIED")
        element = await frame.element_handle()
        target = await element.content_frame() if element else None
        if target is None or not trusted(target.url):
            raise BrowserError("IDENTITY_UNVERIFIED")
    scope = target.locator(profile["scope_selector"])
    await scope.wait_for(state="visible", timeout=15000)
    if await scope.count() != 1 or not await scope.is_visible():
        raise BrowserError("IDENTITY_UNVERIFIED")
    store = scope.locator(profile["store_id_selector"])
    await store.wait_for(state="visible", timeout=15000)
    if await store.count() != 1 or not await store.is_visible():
        raise BrowserError("IDENTITY_UNVERIFIED")
    value = (await store.get_attribute(profile["store_id_attribute"]) if profile["store_id_attribute"]
             else await store.inner_text())
    value = store_id_text(value, profile.get('store_id_text_mode', 'plain'))
    if value is None:
        raise BrowserError("IDENTITY_UNVERIFIED")
    return value


class ChromeOwner:
    def __init__(self, playwright, root, identity_profiles, identity_path=None, desktop_bridge=None):
        self.playwright, self.root, self.identity_profiles = playwright, root, identity_profiles
        self.identity_path = Path(identity_path) if identity_path else root / 'identity-profiles.json'
        self.rules_from_file = self.identity_path.exists()
        self.contexts, self.pages = {}, {}
        self.desktop_bridge = desktop_bridge

    def reload_identity_profiles(self):
        if self.identity_path.exists() or self.rules_from_file:
            self.identity_profiles, _ = load_identity_profiles(self.identity_path)
            self.rules_from_file = True

    async def identity_profile(self, page, command):
        profile = self.identity_profiles.get(command['platform'])
        if profile:
            return profile
        # Only an explicit verification can open setup; collection never learns
        # an identity from its own data or treats the Chrome profile name as proof.
        if command['kind'] != 'verify' or command['platform'] != 'meituan':
            raise BrowserError('IDENTITY_RULE_MISSING')
        expected = command.get('external_store_id')
        if not expected:
            raise BrowserError('STORE_ID_REQUIRED')
        from scripts.configure_identity import configure_bound_page, IdentitySetupError
        try:
            await configure_bound_page(page, expected, self.identity_path, self.identity_profiles)
        except IdentitySetupError as exc:
            raise BrowserError(exc.code) from None
        except ValueError:
            raise BrowserError('IDENTITY_SETUP_FAILED') from None
        self.reload_identity_profiles()
        return self.identity_profiles['meituan']

    def watch_login(self, page, directory):
        """Bounded transport diagnostics only; never inspect login bodies/headers."""
        from datetime import datetime, timezone
        events = []
        def record(kind, url, status=None):
            parsed = urlsplit(url)
            if parsed.scheme not in {"http", "https"}:
                return
            event = {"time": datetime.now(timezone.utc).isoformat(), "event": kind,
                     "host": parsed.hostname, "status": status}
            events.append(event)
            del events[:-30]
            try:
                private_json(directory.parent / "login-diagnostics.json", {"events": events})
            except OSError:
                # Diagnostic write failure must not interrupt interactive login.
                return
            print("登录连接诊断：" + json.dumps(event, ensure_ascii=False), flush=True)
        def response_received(response):
            if response.status >= 400 and response.request.resource_type in {"document", "xhr", "fetch"}:
                record("http_error", response.url, response.status)
        def request_failed(request):
            if request.resource_type in {"document", "xhr", "fetch"}:
                record("request_failed", request.url)
        page.on("response", response_received)
        page.on("requestfailed", request_failed)

    def profile_path(self, command):
        profile_id = identifier(command["chrome_profile_id"])
        directory = private_directory(self.root / "profiles" / profile_id)
        metadata = directory / "binding.json"
        binding = {k: identifier(command[k]) for k in ("workspace_id", "channel_store_id", "chrome_profile_id")}
        if command.get("source_directory"):
            binding["source_directory"] = command["source_directory"]
        # Persist ownership separately from cookie versions. No cross-store reuse.
        if metadata.is_symlink():
            raise BrowserError("UNSAFE_PROFILE_PATH")
        if metadata.exists() and json.loads(metadata.read_text()) != binding:
            raise BrowserError("PROFILE_OWNER_MISMATCH")
        private_json(metadata, binding)
        private_json(directory / "session.json", dict(binding, cookie_id=identifier(command["cookie_id"]),
                                                      chrome_profile_name=command["chrome_profile_name"]))
        return private_directory(directory / "chrome")

    async def execute_desktop(self, command):
        if self.desktop_bridge is None:
            raise BrowserError('DESKTOP_BRIDGE_UNAVAILABLE')
        identity_path = self.profile_path(command).parent / 'profile-identity.json'
        binding = {key: command[key] for key in ('workspace_id', 'channel_store_id', 'chrome_profile_id',
                                                 'cookie_id', 'source_directory', 'external_store_id', 'channel_version')
                   if key in command}
        try:
            result = await self.desktop_bridge.execute(command, None)
            verifying = command['kind'] == 'verify'
            expected = result.get('observed_store_id') if verifying else command['external_store_id']
            if result.get('observed_store_id') != expected:
                raise BrowserError('STORE_MISMATCH')
            evidence = validate_identity_evidence(result.get('identity_evidence'), expected, COLLECTIONS.get(command['kind']),
                                                  method='store_details' if verifying else 'page_header')
            output = {'observed_store_id': evidence['observed_store_id'],
                      'source_directory': command['source_directory'], 'identity_evidence': evidence}
            if command['kind'] in COLLECTIONS:
                value = result.get('collection')
                validate_snapshot(value, COLLECTIONS[command['kind']], command['external_store_id'])
                if set(value['parts']) != set(evidence['parts']):
                    raise BrowserError('INVALID_IDENTITY_EVIDENCE')
                output['collection'] = value
            if command['kind'] in {'agent.promotion_write','agent.promotion_read'}:
                from backend.app.promotion import validate_result
                output['promotion_result']=validate_result(result.get('promotion_result'),command['payload'],command['kind']=='agent.promotion_read')
            # Profile-specific diagnostic record, never an authorization cache.
            private_json(identity_path, dict(binding, status='verified', identity_evidence=evidence))
            return output
        except (BrowserError, ExistingChromeError, DomainError) as exc:
            code = exc.code if isinstance(exc, DomainError) else str(exc)
            diagnostic = identity_diagnostic(getattr(exc, 'identity_diagnostic', None), command['external_store_id'])
            private_json(identity_path, dict(binding, status='unverified', error_code=code,
                                             identity_diagnostic=diagnostic))
            raise


    async def page(self, command, new=False):
        directory = self.profile_path(command)
        key = command["chrome_profile_id"]
        context = self.contexts.get(key)
        if context is None:
            context = await self.playwright.chromium.launch_persistent_context(
                str(directory), channel="chrome", headless=False, locale="zh-CN",
                viewport=None, args=["--start-maximized"])
            self.contexts[key] = context
            def closed(*_):
                self.contexts.pop(key, None)
                for cookie in list(self.pages):
                    if self.pages[cookie][0] == key:
                        self.pages.pop(cookie, None)
            context.on("close", closed)
        saved = self.pages.get(command["cookie_id"])
        page = saved[1] if saved and saved[0] == key and not saved[1].is_closed() and not new else None
        if page is None:
            page = await context.new_page()
            self.pages[command["cookie_id"]] = (key, page)
            self.watch_login(page, directory)
            destination = LOGIN_PORTALS if command["kind"] == "login" else PORTALS
            await page.goto(destination[command["platform"]], wait_until="domcontentloaded", timeout=30000)
        await page.bring_to_front()
        return page

    async def execute(self, command):
        kind = command["kind"]
        if kind not in {"login", "verify", "agent.inspect",'agent.promotion_write','agent.promotion_read'} | set(COLLECTIONS):
            raise BrowserError("CAPABILITY_UNAVAILABLE")
        if command.get("source_directory"):
            if command["platform"] != "meituan":
                raise BrowserError("EXISTING_CHROME_UNSUPPORTED")
            self.profile_path(command)
            if kind == "login":
                # A new login invalidates the diagnostic identity record as well.
                identity_path = self.profile_path(command).parent / 'profile-identity.json'
                private_json(identity_path, {'status':'unverified','source_directory':command['source_directory'],
                                             'error_code':'LOGIN_REQUIRED'})
                print("打开已有 Chrome 资料：" + command["chrome_profile_name"] + " (" + command["source_directory"] + ")", flush=True)
                await asyncio.to_thread(open_login, command["source_directory"], LOGIN_PORTALS[command["platform"]])
                return {"source_directory": command["source_directory"]}
            if kind != 'verify' and not command.get('external_store_id'):
                raise BrowserError('STORE_ID_REQUIRED')
            return await self.execute_desktop(command)
        if kind in {'agent.promotion_write','agent.promotion_read'}:raise BrowserError('EXISTING_CHROME_REQUIRED')
        if kind == 'verify' and command['platform'] == 'meituan':
            page = await self.page(command)
            url = LOGIN_PORTALS['meituan']
            await page.goto(url, wait_until='domcontentloaded', timeout=30000)
            parser = (Path(__file__).resolve().parents[1] / 'chrome-extension/store-details.mjs').read_text()
            expression = parser.split('export ', 1)[1]
            until = time.monotonic() + 30
            while time.monotonic() < until:
                if page.url != url:
                    raise BrowserError('LOGIN_REQUIRED' if 'login' in page.url.lower() else 'DESKTOP_PAGE_CHANGED')
                ids = set()
                for frame in page.frames:
                    origin = urlsplit(frame.url)
                    if origin.scheme != 'https' or origin.hostname not in MERCHANT_HOSTS['meituan']:
                        continue
                    if frame != page.main_frame and not await (await frame.frame_element()).is_visible():
                        continue
                    ids.update(await frame.evaluate('(' + expression + ')()'))
                if len(ids) > 1:
                    raise BrowserError('PAGE_STORE_ID_AMBIGUOUS')
                if ids:
                    from datetime import datetime, timezone
                    observed = ids.pop()
                    return {'observed_store_id': observed, 'identity_evidence': {
                        'method': 'store_details', 'observed_store_id': observed, 'parts': [],
                        'observed_at': datetime.now(timezone.utc).isoformat()}}
                await asyncio.sleep(.25)
            raise BrowserError('PAGE_STORE_ID_MISSING')
        if kind != 'login' and kind not in COLLECTIONS:
            self.reload_identity_profiles()
            if not self.identity_profiles.get(command['platform']):
                if kind != 'verify' or command['platform'] != 'meituan':
                    raise BrowserError('IDENTITY_RULE_MISSING')
                if not command.get('external_store_id'):
                    raise BrowserError('STORE_ID_REQUIRED')
        page = await self.page(command, new=kind == "login")
        if kind == "login":
            return {}
        # Reload the authoritative home in our own page: another tab may have
        # switched the account/store cookie while this page kept stale DOM.
        if command['platform']=='meituan' and kind in COLLECTIONS and promo_page(page.url):
            await page.reload(wait_until='domcontentloaded',timeout=30000)
        else:
            await page.goto(PORTALS[command["platform"]], wait_until='domcontentloaded',timeout=30000)
        if command['platform'] == 'meituan' and await route_failed(page):
            raise BrowserError('MERCHANT_ROUTE_NOT_FOUND')
        if kind in COLLECTIONS:
            if command["platform"] != "meituan": raise BrowserError("CAPABILITY_UNAVAILABLE")
            async def bound_store(current_page):
                url = urlsplit(current_page.url)
                if url.scheme != 'https' or url.hostname not in MERCHANT_HOSTS['meituan'] or 'login' in current_page.url.lower():
                    raise BrowserError('LOGIN_REQUIRED')
                return command['external_store_id']
            observed = await bound_store(page)
            snapshot = await collect(page,COLLECTIONS[kind],observed,bound_store, use_binding=True)
            return {"observed_store_id":observed,"collection":snapshot, "identity_evidence":{
                "method":"profile_binding","observed_store_id":observed,"parts":snapshot["parts"],
                "observed_at":snapshot["collected_at"]}}
        profile = await self.identity_profile(page, command)
        observed = await observe_store(page, command["platform"], profile)
        if kind.startswith("agent.") and observed != command["external_store_id"]:
            raise BrowserError("STORE_MISMATCH")
        return {"observed_store_id": observed}

    async def close(self):
        for context in list(self.contexts.values()):
            await context.close()


async def execute_with_heartbeat(owner, command, heartbeat):
    task=asyncio.create_task(asyncio.wait_for(owner.execute(command),timeout=command_timeout(command['kind'])))
    try:
        while True:
            done,_=await asyncio.wait({task},timeout=5)
            if done: return await task
            try:
                await asyncio.to_thread(heartbeat)
            except (OSError,BrowserError):
                # Completion still rechecks permissions and the fixed lease.
                print("浏览器操作执行中，连接心跳暂不可达。",flush=True)
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)


async def complete_command(owner,client,host_id,command):
    try:
        result = await asyncio.wait_for(owner.execute(command),timeout=command_timeout(command['kind']))
    except (BrowserError, ExistingChromeError, CollectionError) as exc:
        result = {"error_code": str(exc)}
        if getattr(exc, 'stage', None) in IDENTITY_STAGES:
            result['error_stage'] = exc.stage
        diagnostic = identity_diagnostic(getattr(exc, 'identity_diagnostic', None), command.get('external_store_id'))
        if diagnostic:
            result['identity_diagnostic'] = diagnostic
        failure = collection_failure(getattr(exc, 'collection_failure', None))
        if failure:
            result['collection_failure'] = failure
    except DomainError as exc:
        result = {'error_code': exc.code}
    except asyncio.TimeoutError:
        result = {"error_code": "COLLECTION_TIMEOUT" if command["kind"] in COLLECTIONS else
                  "DESKTOP_OPERATION_TIMEOUT" if command.get('source_directory') else "CHROME_OPERATION_FAILED"}
    except Exception:
        result = {"error_code": "CHROME_OPERATION_FAILED"}
    result["lease_token"] = command["lease_token"]
    if result.get('error_code'):
        print("浏览器任务失败：" + command['kind'] + " · " + result['error_code'], flush=True)
    for attempt in range(3):
        try:
            await asyncio.to_thread(client.post, "/local/browser/hosts/" + host_id + "/commands/" + command["id"] + "/complete", result)
            break
        except OSError:
            if attempt==2: raise
            await asyncio.sleep(2)


async def serve_commands(owner,client,host_id,register,concurrency=None):
    last_inventory=time.monotonic()
    pool=CommandPool(concurrency)
    try:
        waiting_for_workspace = False
        while True:
            try:
                await asyncio.to_thread(register)
                break
            except BrowserError as exc:
                if str(exc) != "WORKBENCH_HTTP_425":
                    raise
                if not waiting_for_workspace:
                    print("本机连接已就绪，等待工作台首次初始化。", flush=True)
                    waiting_for_workspace = True
                await asyncio.sleep(5)
        announced = False
        while True:
            command=None
            try:
                if time.monotonic() - last_inventory >= 5:
                    await asyncio.to_thread(register)
                    last_inventory = time.monotonic()
                # Drain completed receipts; failures in one store do not strand another.
                for outcome in await pool.drain():
                    if isinstance(outcome, BrowserError):
                        print("浏览器连接：" + str(outcome), flush=True)
                        if str(outcome) in {"WORKBENCH_HTTP_401", "WORKBENCH_HTTP_403", "WORKBENCH_HTTP_404", "WORKBENCH_HTTP_422"}:
                            raise outcome
                    elif isinstance(outcome, BaseException):
                        print("任务回执暂未确认，后台将按原任务核实状态；其他门店继续运行。", flush=True)
                # Do not claim work without a slot: its server lease starts at claim.
                command = await asyncio.to_thread(client.claim, host_id) if pool.available else None
                if not announced:
                    print("Chrome 连接程序已在线，任务领取接口正常，18765 端口已就绪。请在渠道门店点击「登录门店绑定」。", flush=True)
                    print(f"不同门店并发上限：{pool.limit or '所有独立资料'}；同一门店和 Chrome 资料串行执行。",flush=True)
                    announced = True
                if command:
                    print("已领取浏览器任务：" + command['kind'] + " · " + command['id'], flush=True)
                    pool.submit(command,lambda job:complete_command(owner,client,host_id,job))
            except BrowserError as exc:
                print("浏览器连接：" + str(exc), flush=True)
                if str(exc) in {"WORKBENCH_HTTP_401", "WORKBENCH_HTTP_403", "WORKBENCH_HTTP_404", "WORKBENCH_HTTP_422"}:
                    raise
            except (OSError, TimeoutError):
                print("工作台暂不可达，稍后重连。", flush=True)
            await asyncio.sleep(0 if command else 2)
    finally:
        await pool.close()


async def run(args, root):
    try:
        profiles,rule_path = load_identity_profiles(args.identity_profiles,root)
    except BrowserError:
        # Desktop header verification does not depend on legacy DOM rules.
        profiles,rule_path = {}, args.identity_profiles
        print('旧 DOM 规则无效；桌面 Profile 数据核验仍可使用，专用资料任务会单独检查规则。', flush=True)
    from playwright.async_api import async_playwright
    host_file = root / "host.json"
    if host_file.is_symlink():
        raise BrowserError("UNSAFE_PROFILE_PATH")
    if not host_file.exists():
        private_json(host_file, {"host_id": str(uuid4())})
    host_id = identifier(json.loads(host_file.read_text())["host_id"])
    token = os.environ.get("WORKBENCH_TOKEN")
    if not token:
        secret = os.environ.get("BOOTSTRAP_TOKEN")
        config = Path(__file__).resolve().parents[1] / ".env"
        if not secret and config.is_file():
            secret = next((line.partition("=")[2] for line in config.read_text().splitlines()
                           if line.startswith("BOOTSTRAP_TOKEN=")), None)
        if not secret:
            raise BrowserError("请先运行 sh scripts/start_local.sh 生成本机连接配置。")
        token = connector_credential(secret, host_id)
    client = Client(args.url, token.strip())
    if rule_path:
        print('已读取门店识别配置：'+str(rule_path),flush=True)
    print('桌面 Profile 读取页面右上角门店 ID 核验；接口内部 ID 不与显示编号比较。',flush=True)
    def register():
        try:
            discovered = inventory()
        except ExistingChromeError as exc:
            print("Chrome 资料列表暂不可用：" + str(exc), flush=True)
            discovered = None
        payload={"host_id":host_id,"name":socket.gethostname()}
        if discovered is not None:payload['profiles']=discovered
        client.post("/local/browser/hosts/register",payload)
    async with async_playwright() as playwright:
        def save_order_progress(command,data):
            return write_order_progress(client,root,host_id,command,data)
        bridge = DesktopBridge(save_order_progress=save_order_progress,authorize_write=lambda command:client.post('/local/browser/hosts/'+host_id+'/commands/'+command['id']+'/permit-write',{'lease_token':command['lease_token']}))
        bridge.start()
        owner = ChromeOwner(playwright, root, profiles, rule_path, desktop_bridge=bridge)
        try:
            await serve_commands(owner,client,host_id,register,args.concurrency)
        finally:
            try:
                await owner.close()
            finally:
                await asyncio.to_thread(bridge.close)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--data-root", type=Path, default=Path(__file__).resolve().parents[1] / ".local" / "chrome-host")
    parser.add_argument("--identity-profiles", help="Reviewed current-store DOM selectors, keyed by platform")
    parser.add_argument("--check-config", action="store_true", help="Check identity rules without credentials, browser launch or service access")
    parser.add_argument("--concurrency", type=int, choices=range(1,9), default=None,
                        help="同时执行的门店任务数（可选 1–8，默认所有独立资料并行）；同一门店/Chrome 资料保持串行")
    args = parser.parse_args()
    if args.check_config:
        try:
            profiles,path=load_identity_profiles(args.identity_profiles,args.data_root)
        except BrowserError:
            raise SystemExit('门店识别配置无法读取或校验失败。请检查文件格式和已核对的规则。') from None
        print('配置文件：'+(str(path) if path else '未找到'))
        print('可核验渠道：'+('、'.join(sorted(profiles)) if profiles else '无'))
        if 'meituan' not in profiles:
            raise SystemExit('尚未配置美团门店识别规则。正常启动连接程序后，在工作台发起首次核验即可进入点选引导。')
        print('规则格式检查通过；是否匹配实际商家页面仍需运行核验。')
        return
    os.umask(0o077)
    root = private_directory(args.data_root.absolute())
    fd = os.open(root / ".lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("本机 Chrome 连接程序已运行。")
        try:
            asyncio.run(run(args, root))
        except KeyboardInterrupt:
            pass
        except (BrowserError, ExistingChromeError) as exc:
            tips = {
                'WORKBENCH_HTTP_401': '本机连接凭据无效，请确认工作台与连接程序使用同一份本地配置。',
                'WORKBENCH_HTTP_403': '当前连接程序所属账号没有本机连接权限。',
                'WORKBENCH_HTTP_404': '工作台接口版本不匹配，请运行 sh scripts/start_local.sh 更新服务后重试。',
                'WORKBENCH_HTTP_422': '工作台拒绝连接协议，请更新服务并重启连接程序，不要继续等待浏览器任务。',
                'DESKTOP_BRIDGE_UNAVAILABLE': '18765 端口无法监听，请检查是否已有另一个连接程序运行。',
            }
            raise SystemExit(tips.get(str(exc), str(exc))) from None


if __name__ == "__main__":
    main()
