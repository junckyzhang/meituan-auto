"""Authenticated command queue between the web app and desktop Chrome owner."""
from datetime import datetime, timezone
import json
from uuid import uuid4

from backend.app.browser_policy import PORTALS, assert_binding, verified_status, command_timeout
from backend.app.db import execute, one, rows
from backend.app.domain import DomainError, identifier, label, require_admin
from backend.app.collection import COLLECTIONS, AGENT_COLLECTIONS, validate_snapshot, validate_identity_evidence, IDENTITY_STAGES, identity_diagnostic, collection_failure
from backend.app.promotion import KINDS as PROMOTION_KINDS,validate_payload,validate_result


class BrowserService:
    def __init__(self, service):
        self.service, self.engine = service, service.engine

    def expire(self, c):
        # Never replay a command automatically: a lost completion can follow a real action.
        execute(c, """UPDATE browser_commands SET status='failed',
            error_code=CASE WHEN write_started_at IS NOT NULL THEN 'PROMOTION_RESULT_UNKNOWN'
              WHEN status='queued' THEN 'BROWSER_NOT_CLAIMED' ELSE 'BROWSER_EXECUTION_TIMEOUT' END,finished_at=now()
            WHERE (status='running' AND lease_until<now())
               OR (status='queued' AND created_at<now()-interval '2 minutes')""")

    def host(self, actor, host_id, name=None, profiles=None):
        host_id = identifier(host_id)
        with self.engine.begin() as c:
            actor = self.service.fresh_actor(c, actor)
            require_admin(actor)
            if name is not None:
                execute(c, """INSERT INTO chrome_hosts(id,workspace_id,member_id,name)
                    VALUES(:id,:ws,:member,:name) ON CONFLICT(id) DO NOTHING""",
                    id=host_id, ws=actor["workspace_id"], member=actor["id"], name=label(name))
            host = self.owned_host(c, actor, host_id)
            if profiles is not None:
                execute(c, "UPDATE chrome_hosts SET profile_inventory=CAST(:profiles AS jsonb) WHERE id=:id",
                        id=host_id, profiles=json.dumps(profiles))
            return {key: value for key, value in host.items() if key != "profile_inventory"}

    def owned_host(self, c, actor, host_id):
        require_admin(actor)
        host = one(c, """UPDATE chrome_hosts SET last_seen_at=now()
            WHERE id=:id AND workspace_id=:ws AND member_id=:member RETURNING *""",
            id=identifier(host_id), ws=actor["workspace_id"], member=actor["id"])
        if not host:
            raise DomainError("BROWSER_HOST_UNKNOWN", "浏览器连接程序尚未登记或不属于当前管理员", 403)
        return host

    def options(self, actor, channel_id):
        with self.engine.begin() as c:
            actor = self.service.fresh_actor(c, actor)
            channel = self.service.channel(c, actor, channel_id, True)
            self.expire(c)
            hosts = rows(c, """SELECT id,name,last_seen_at>now()-interval '45 seconds' AS online
                FROM chrome_hosts WHERE workspace_id=:ws ORDER BY name,id""", ws=actor["workspace_id"])
            profiles = rows(c, """SELECT p.id,p.name,p.host_id,p.source_directory,s.cookie_id,s.channel_store_id
                FROM chrome_profiles p LEFT JOIN browser_sessions s
                ON s.chrome_profile_id=p.id AND s.status<>'revoked'
                WHERE p.workspace_id=:ws AND p.channel_store_id=:store
                ORDER BY p.name,p.id""", ws=actor["workspace_id"], store=channel_id)
            existing = []
            if channel["platform"] == "meituan":
                from backend.app.chrome_ownership import OCCUPANCY_SQL,occupancy_reason
                sources = rows(c, "SELECT id,profile_inventory FROM chrome_hosts WHERE workspace_id=:ws",
                               ws=actor["workspace_id"])
                assigned = rows(c,OCCUPANCY_SQL,ws=actor['workspace_id'])
                used = {(str(p["host_id"]), p["source_directory"]):p for p in assigned}
                for host in sources:
                    for p in host['profile_inventory']:
                        bound=used.get((str(host['id']),p['directory']))
                        if bound and str(bound['channel_store_id'])==str(channel_id):continue
                        reason=occupancy_reason(bound) if bound else None
                        existing.append(dict(p,host_id=host['id'],unavailable_reason=reason,
                            bound_store_name=bound['store_name'] if reason and actor['role']=='admin' else None))
            return {"hosts": hosts, "profiles": profiles, "existing_profiles": existing}

    def binding(self, c, actor, channel_id):
        return one(c, """SELECT s.*,p.host_id,p.name AS chrome_profile_name,p.source_directory
            FROM active_session_bindings b JOIN browser_sessions s ON s.cookie_id=b.cookie_id
            LEFT JOIN chrome_profiles p ON p.id=s.chrome_profile_id
            WHERE b.workspace_id=:ws AND b.channel_store_id=:store""", ws=actor["workspace_id"], store=channel_id)

    def enqueue(self, actor, channel_id, kind, data=None, agent_id=None):
        data = data or {}
        with self.engine.begin() as c:
            actor = self.service.fresh_actor(c, actor)
            self.service.lock_relations(c, actor["workspace_id"])
            channel = self.service.channel(c, actor, channel_id, True)
            command_key = identifier(data["command_id"]) if kind in set(COLLECTIONS)|PROMOTION_KINDS else None
            if command_key:
                previous = one(c, "SELECT * FROM browser_commands WHERE workspace_id=:ws AND command_key=:key",
                               ws=actor["workspace_id"], key=command_key)
                if previous:
                    if (str(previous["agent_id"]) != agent_id or previous["kind"] != kind
                            or str(previous["channel_store_id"]) != channel_id or previous["requested_by"] != actor["id"]):
                        raise DomainError("COMMAND_CONFLICT", "此操作编号已用于其他请求", 409)
                    if kind in PROMOTION_KINDS and previous['payload']!=data.get('payload',{}):
                        raise DomainError('COMMAND_CONFLICT','此操作编号的推广参数已变化',409)
                    return previous
            execute(c, "SELECT id FROM channel_stores WHERE id=:id FOR UPDATE", id=channel["id"])
            channel = self.service.channel(c, actor, channel_id, True)
            self.expire(c)
            if one(c, "SELECT id FROM browser_commands WHERE channel_store_id=:id AND status IN ('queued','running')", id=channel_id):
                raise DomainError("BROWSER_BUSY", "本店浏览器正在处理操作，请稍后重试", 409)
            session = self.binding(c, actor, channel_id)
            agent = None
            if kind == "login":
                if data.get("profile_id") and data.get("source_directory"):
                    raise DomainError("INVALID_INPUT", "请选择一种 Chrome 资料来源", 422)
                if data.get("profile_id"):
                    profile = one(c, "SELECT * FROM chrome_profiles WHERE workspace_id=:ws AND id=:id FOR UPDATE",
                                  ws=actor["workspace_id"], id=identifier(data["profile_id"]))
                    if not profile:
                        raise DomainError("PROFILE_NOT_FOUND", "Chrome 资料不存在", 404)
                    if str(profile["channel_store_id"]) != channel_id:
                        raise DomainError("PROFILE_ALREADY_BOUND", "此 Chrome 资料属于其他渠道门店", 409)
                else:
                    host = one(c, "SELECT * FROM chrome_hosts WHERE workspace_id=:ws AND id=:id",
                               ws=actor["workspace_id"], id=identifier(data.get("host_id")))
                    if not host:
                        raise DomainError("BROWSER_HOST_UNKNOWN", "请先启动本机浏览器连接程序", 409)
                    source = data.get("source_directory")
                    profile_name = data.get("profile_name")
                    profile = None
                    if source:
                        if channel["platform"] != "meituan":
                            raise DomainError("EXISTING_CHROME_UNSUPPORTED", "当前已有 Chrome 登录态接入支持美团渠道", 409)
                        item = next((p for p in host["profile_inventory"] if p["directory"] == source), None)
                        if not item:
                            raise DomainError("SOURCE_PROFILE_NOT_FOUND", "所选 Chrome 资料已不存在，请刷新列表", 409)
                        profile_name = item["name"]
                        execute(c, "SELECT id FROM chrome_hosts WHERE id=:id FOR UPDATE", id=host["id"])
                        profile = one(c, "SELECT * FROM chrome_profiles WHERE host_id=:host AND source_directory=:source",
                                      host=host["id"], source=source)
                        if profile and str(profile["channel_store_id"]) != channel_id:
                            from backend.app.chrome_ownership import release_inactive_source
                            release_inactive_source(c,actor,profile)
                            profile=None
                    if profile is None:
                        profile = one(c, """INSERT INTO chrome_profiles(id,workspace_id,host_id,channel_store_id,name,source_directory)
                            VALUES(:id,:ws,:host,:store,:name,:source) RETURNING *""", id=uuid4(), ws=actor["workspace_id"],
                            host=host["id"], store=channel_id, name=label(profile_name, "Chrome 资料名称"), source=source)
                owner = one(c, "SELECT * FROM browser_sessions WHERE chrome_profile_id=:id AND channel_store_id<>:store LIMIT 1",
                            id=profile["id"], store=channel_id)
                if owner and str(owner["channel_store_id"]) != channel_id:
                    raise DomainError("PROFILE_ALREADY_BOUND", "此 Chrome 资料已绑定其他渠道门店", 409)
                self.require_online(c, profile["host_id"])
                if not session or session["chrome_profile_id"] != profile["id"]:
                    if session:
                        execute(c, "DELETE FROM active_session_bindings WHERE cookie_id=:id", id=session["cookie_id"])
                        execute(c, "UPDATE browser_sessions SET status='revoked' WHERE cookie_id=:id", id=session["cookie_id"])
                    cookie = uuid4()
                    execute(c, """INSERT INTO browser_sessions(cookie_id,workspace_id,channel_store_id,platform,chrome_profile_id)
                        VALUES(:id,:ws,:store,:platform,:profile)""", id=cookie, ws=actor["workspace_id"],
                        store=channel_id, platform=channel["platform"], profile=profile["id"])
                    execute(c, "INSERT INTO active_session_bindings(workspace_id,channel_store_id,cookie_id) VALUES(:ws,:store,:cookie)",
                            ws=actor["workspace_id"], store=channel_id, cookie=cookie)
                # Opening login suspends Agent use until identity is checked again.
                execute(c, "UPDATE browser_sessions SET status='login_required',last_verified_at=NULL WHERE chrome_profile_id=:id AND status<>'revoked'", id=profile["id"])
                session = self.binding(c, actor, channel_id)
            if not session or not session["chrome_profile_id"]:
                raise DomainError("CHROME_NOT_BOUND", "请先为本店绑定 Chrome 资料", 409)
            self.require_online(c, session["host_id"])
            if agent_id:
                agent = one(c, "SELECT * FROM agent_instances WHERE workspace_id=:ws AND id=:id",
                            ws=actor["workspace_id"], id=identifier(agent_id))
                if data.get("expected_config_version") is not None and (not agent or agent["current_version"] != data["expected_config_version"]):
                    raise DomainError("CONFIG_CHANGED", "Agent 配置已变化，旧任务停止", 409)
            if kind in COLLECTIONS:
                if channel["platform"] != "meituan" or not agent or COLLECTIONS[kind] not in AGENT_COLLECTIONS.get(agent["kind"], []):
                    raise DomainError("CAPABILITY_UNAVAILABLE", "此 Agent 尚未支持该渠道的采集任务", 409)
            payload={}
            if kind=='agent.collect_orders':
                from zoneinfo import ZoneInfo
                tz=one(c,'SELECT timezone FROM physical_stores WHERE id=:id',id=channel['physical_store_id'])['timezone']
                today=datetime.now(ZoneInfo(tz)).date()
                from datetime import date
                target=date.fromisoformat(data.get('collection_date') or today.isoformat())
                if target!=today:
                    raise DomainError('ORDER_DATE_CHANGED','订单任务日期已过期',409)
                payload={'target_date':target.isoformat(),'timezone':tz}
            if kind in PROMOTION_KINDS:
                if channel['platform']!='meituan' or not agent or agent['kind']!='bidder' or not session.get('source_directory'):
                    raise DomainError('CAPABILITY_UNAVAILABLE','推广执行需要 AI 投手绑定已有 Chrome 门店账号',409)
                payload=validate_payload(data.get('payload',{}),kind=='agent.promotion_read')
            command = dict(id=uuid4(), workspace_id=actor["workspace_id"], channel_store_id=channel["id"],
                           cookie_id=session["cookie_id"], chrome_profile_id=session["chrome_profile_id"],
                           requested_by=actor["id"], kind=kind, channel_version=channel["version"],
                           command_key=command_key,
                           agent_config_version=data.get("expected_config_version"),
                           agent_id=agent["id"] if agent else None,
                           agent_relation_version=agent["relation_version"] if agent else None)
            assert_binding(command, channel, session, agent)
            if kind=='agent.promotion_write':
                from backend.app.promotion_execution import validate_execution
                validate_execution(c,dict(command,payload=payload,created_at=datetime.now(timezone.utc)),channel)
            result = one(c, """INSERT INTO browser_commands(id,workspace_id,channel_store_id,cookie_id,
                chrome_profile_id,requested_by,kind,channel_version,agent_id,agent_relation_version,command_key,agent_config_version,payload)
                VALUES(:id,:workspace_id,:channel_store_id,:cookie_id,:chrome_profile_id,:requested_by,
                :kind,:channel_version,:agent_id,:agent_relation_version,:command_key,:agent_config_version,CAST(:payload AS jsonb)) RETURNING *""", **command,payload=json.dumps(payload))
            self.service.audit(c, actor, "browser." + kind, command["id"])
            return result

    def require_online(self, c, host_id):
        if not one(c, "SELECT id FROM chrome_hosts WHERE id=:id AND last_seen_at>now()-interval '45 seconds'", id=host_id):
            raise DomainError("BROWSER_OFFLINE", "本机 Chrome 连接程序未在线，请先运行 scripts/start_browser.sh", 409)

    def agent_command(self, actor, agent_id, dataset=None, command_id=None, expected_config_version=None, collection_date=None):
        with self.engine.connect() as c:
            agent = one(c, "SELECT * FROM agent_instances WHERE workspace_id=:ws AND id=:id",
                        ws=actor["workspace_id"], id=identifier(agent_id))
        if not agent:
            raise DomainError("NOT_FOUND", "Agent 不存在", 404)
        if dataset is not None:
            kind = "agent.collect_" + dataset
            if kind not in COLLECTIONS:
                raise DomainError("CAPABILITY_UNAVAILABLE", "不支持此采集类型", 409)
            return self.enqueue(actor, str(agent["channel_store_id"]), kind, {"command_id": command_id,"expected_config_version":expected_config_version,"collection_date":collection_date}, agent_id=agent_id)
        return self.enqueue(actor, str(agent["channel_store_id"]), "agent.inspect", agent_id=agent_id)

    def authorize(self, c, command):
        actor = one(c, "SELECT id,workspace_id,role FROM members WHERE id=:id AND active", id=command["requested_by"])
        if not actor:
            raise DomainError("REQUESTER_DISABLED", "任务发起账号已停用", 403)
        channel = self.service.channel(c, actor, str(command["channel_store_id"]), True)
        session = self.binding(c, actor, str(channel["id"]))
        agent = one(c, "SELECT * FROM agent_instances WHERE id=:id", id=command["agent_id"]) if command["agent_id"] else None
        assert_binding(command, channel, session, agent)
        if command['kind']=='agent.promotion_write':
            from backend.app.promotion_execution import validate_execution
            validate_execution(c,command,channel)
        return channel, session

    def claim(self, actor, host_id, supports_existing=False, supports_collection=False, supports_desktop=False, supports_response_identity=False, supports_page_header_identity=False, supports_products=False,supports_promotion_write=False,supports_orders=False):
        with self.engine.begin() as c:
            actor = self.service.fresh_actor(c, actor)
            self.owned_host(c, actor, host_id)
            self.expire(c)
            command = one(c, """SELECT b.* FROM browser_commands b JOIN chrome_profiles p ON p.id=b.chrome_profile_id
                WHERE b.workspace_id=:ws AND p.host_id=:host AND b.status='queued'
                ORDER BY b.created_at LIMIT 1 FOR UPDATE OF b SKIP LOCKED""", ws=actor["workspace_id"], host=host_id)
            if not command:
                return None
            if command['kind'] in PROMOTION_KINDS and not supports_promotion_write:
                self.fail(c,command['id'],'BROWSER_WORKER_UPDATE_REQUIRED');return None
            try:
                channel, session = self.authorize(c, command)
            except DomainError as exc:
                self.fail(c, command["id"], exc.code)
                return None
            if session["source_directory"] and not supports_existing:
                self.fail(c, command["id"], "BROWSER_WORKER_UPDATE_REQUIRED")
                return None
            if session['source_directory'] and command['kind'] != 'login' and not supports_desktop:
                self.fail(c, command['id'], 'BROWSER_WORKER_UPDATE_REQUIRED')
                return None
            if session['source_directory'] and command['kind'] != 'login' and not supports_page_header_identity:
                self.fail(c, command['id'], 'BROWSER_WORKER_UPDATE_REQUIRED')
                return None
            if command['kind'] == 'agent.collect_orders' and (not supports_orders or not session['source_directory']):
                self.fail(c,command['id'],'BROWSER_WORKER_UPDATE_REQUIRED');return None
            if command['kind'] == 'agent.collect_products' and (not supports_products or not session['source_directory']):
                self.fail(c, command['id'], 'BROWSER_WORKER_UPDATE_REQUIRED')
                return None
            if command["kind"] in COLLECTIONS and not supports_collection:
                self.fail(c, command["id"], "BROWSER_WORKER_UPDATE_REQUIRED")
                return None
            command = one(c, """UPDATE browser_commands SET status='running',lease_token=:token,
                lease_until=now()+(:seconds * interval '1 second') WHERE id=:id RETURNING *""", id=command["id"], token=uuid4(),
                seconds=command_timeout(command["kind"])+40)
            return dict(command, platform=channel["platform"], external_store_id=channel["external_store_id"],
                        portal=PORTALS[channel["platform"]], chrome_profile_name=session["chrome_profile_name"],
                        source_directory=session["source_directory"])

    def fail(self, c, command_id, code):
        execute(c, "UPDATE browser_commands SET status='failed',error_code=CASE WHEN write_started_at IS NOT NULL THEN 'PROMOTION_RESULT_UNKNOWN' ELSE :code END,finished_at=now() WHERE id=:id", id=command_id, code=code)

    def save_order_progress(self,actor,host_id,command_id,data):
        from backend.app.orders import save_progress
        with self.engine.begin() as c:
            actor=self.service.fresh_actor(c,actor);self.service.lock_relations(c,actor['workspace_id'])
            self.owned_host(c,actor,host_id)
            command=one(c,'''SELECT b.* FROM browser_commands b JOIN chrome_profiles p ON p.id=b.chrome_profile_id
                WHERE b.id=:id AND b.workspace_id=:ws AND p.host_id=:host FOR UPDATE OF b''',
                id=identifier(command_id),ws=actor['workspace_id'],host=host_id)
            if (not command or command['kind']!='agent.collect_orders' or command['status']!='running'
                or str(command['lease_token'])!=data['lease_token'] or command['lease_until']<=datetime.now(timezone.utc)):
                raise DomainError('BROWSER_LEASE_EXPIRED','浏览器任务已失效',409)
            channel,session=self.authorize(c,command)
            if session['source_directory']!=data['source_directory'] or channel['external_store_id']!=data['observed_store_id']:
                raise DomainError('STORE_MISMATCH','订单进度所属门店与绑定不符',409)
            save_progress(c,command,data)
            return {'saved':True}

    def permit_write(self,actor,host_id,command_id,lease_token):
        with self.engine.begin() as c:
            actor=self.service.fresh_actor(c,actor);self.service.lock_relations(c,actor['workspace_id'])
            self.owned_host(c,actor,host_id)
            command=one(c,'''SELECT b.* FROM browser_commands b JOIN chrome_profiles p ON p.id=b.chrome_profile_id
                WHERE b.id=:id AND b.workspace_id=:ws AND p.host_id=:host FOR UPDATE OF b''',
                id=identifier(command_id),ws=actor['workspace_id'],host=host_id)
            if (not command or command['kind']!='agent.promotion_write' or command['status']!='running'
                or str(command['lease_token'])!=lease_token or command['lease_until']<=datetime.now(timezone.utc)):
                raise DomainError('BROWSER_LEASE_EXPIRED','修改任务已失效',409)
            self.authorize(c,command)
            if command['write_started_at'] is not None:
                raise DomainError('PROMOTION_RESULT_UNKNOWN','已签发过保存许可，不可重复保存，请核实页面结果',409)
            execute(c,'UPDATE browser_commands SET write_started_at=now() WHERE id=:id',id=command_id)
            return {'permitted':True}

    def fail_identity(self, c, command, session, code, stage=None, diagnostic=None, failure=None):
        result = {'status': 'failed', 'error_code': code}
        if stage in IDENTITY_STAGES:
            result['error_stage'] = stage
        if diagnostic:
            result['identity_diagnostic'] = diagnostic
        if failure:
            result['collection_failure'] = failure
        self.fail(c, command['id'], code)
        execute(c, 'UPDATE browser_commands SET result=CAST(:result AS jsonb) WHERE id=:id',
                id=command['id'], result=json.dumps(result))
        if command['kind'] != 'login':
            status = ('store_mismatch' if code == 'STORE_MISMATCH' else
                      'login_required' if code in {'LOGIN_REQUIRED', 'SOURCE_LOGIN_REQUIRED'} else 'identity_unverified')
            execute(c, "UPDATE browser_sessions SET status=:status,last_verified_at=NULL WHERE cookie_id=:id",
                    id=session['cookie_id'], status=status)
        return result

    def complete(self, actor, host_id, command_id, data):
        with self.engine.begin() as c:
            actor = self.service.fresh_actor(c, actor)
            self.service.lock_relations(c, actor["workspace_id"])
            self.owned_host(c, actor, host_id)
            command = one(c, """SELECT b.* FROM browser_commands b JOIN chrome_profiles p ON p.id=b.chrome_profile_id
                WHERE b.id=:id AND b.workspace_id=:ws AND p.host_id=:host FOR UPDATE OF b""",
                id=identifier(command_id), ws=actor["workspace_id"], host=host_id)
            if command and command["status"]=="succeeded" and str(command["lease_token"])==data["lease_token"]:
                return command["result"]
            if (not command or command["status"] != "running" or str(command["lease_token"]) != data["lease_token"]
                    or command["lease_until"] <= datetime.now(timezone.utc)):
                raise DomainError("BROWSER_LEASE_EXPIRED", "浏览器操作已过期，请重新发起", 409)
            execute(c,"SELECT id FROM channel_stores WHERE id=:id FOR UPDATE",id=command["channel_store_id"])
            try:
                channel, session = self.authorize(c, command)
            except DomainError as exc:
                self.fail(c, command_id, exc.code)
                return {"status": "failed", "error_code": exc.code}
            error = data.get("error_code")
            if session["source_directory"] != data.get("source_directory") and not error:
                error = "SOURCE_PROFILE_ACK_MISMATCH"
            if error:
                if command['kind'] in PROMOTION_KINDS:
                    self.fail(c,command_id,error)
                    return {'status':'failed','error_code':'PROMOTION_RESULT_UNKNOWN' if command['write_started_at'] else error}
                return self.fail_identity(c, command, session, error, data.get('error_stage'),
                                          identity_diagnostic(data.get('identity_diagnostic'), channel['external_store_id']),
                                          collection_failure(data.get('collection_failure')))
            evidence = None
            if command['kind'] == 'verify' and channel['platform'] == 'meituan':
                observed = data.get('observed_store_id')
                try:
                    evidence = validate_identity_evidence(data.get('identity_evidence'), observed, method='store_details')
                except DomainError as exc:
                    return self.fail_identity(c, command, session, exc.code, 'identity')
                previous = channel['external_store_id'] or ''
                if previous != observed:
                    if previous.isascii() and previous.isdigit():
                        return self.fail_identity(c, command, session, 'STORE_MISMATCH', 'identity')
                    from sqlalchemy.exc import IntegrityError
                    try:
                        with c.begin_nested():
                            execute(c, """UPDATE channel_stores SET external_store_id=:observed,version=version+1
                                WHERE id=:id""", observed=observed, id=channel['id'])
                    except IntegrityError:
                        return self.fail_identity(c, command, session, 'STORE_ID_ALREADY_BOUND', 'identity')
                    execute(c, """UPDATE browser_sessions SET status='identity_unverified',last_verified_at=NULL
                        WHERE channel_store_id=:id AND status<>'revoked'""", id=channel['id'])
                    channel['external_store_id'] = observed
                    self.service.audit(c, actor, 'channel.store_id_verified', channel['id'])
            elif (session['source_directory'] and command['kind'] != 'login') or (command['kind'] in COLLECTIONS and data.get('identity_evidence')):
                try:
                    if data.get('observed_store_id') != channel['external_store_id']:
                        raise DomainError('STORE_MISMATCH', '数据所属门店与绑定不符', 409)
                    evidence = validate_identity_evidence(data.get('identity_evidence'), channel['external_store_id'],
                                                          COLLECTIONS.get(command['kind']))
                except DomainError as exc:
                    return self.fail_identity(c, command, session, exc.code, 'identity')
            snapshot = None
            promotion_result=None
            if command['kind'] in PROMOTION_KINDS:
                try:
                    promotion_result=validate_result(data.get('promotion_result'),command['payload'],command['kind']=='agent.promotion_read')
                    if command['kind']=='agent.promotion_write' and promotion_result['before']!=promotion_result['after'] and not command['write_started_at']:
                        raise DomainError('PROMOTION_RESULT_UNKNOWN','缺少保存许可',409)
                except DomainError as exc:
                    self.fail(c,command_id,exc.code);return {'status':'failed','error_code':exc.code}
            if command["kind"] in COLLECTIONS:
                try:
                    if data.get("observed_store_id") != channel["external_store_id"]:
                        raise DomainError("STORE_MISMATCH", "采集结果门店不符", 409)
                    snapshot = validate_snapshot(data.get("collection"), COLLECTIONS[command["kind"]], channel["external_store_id"])
                    if snapshot['dataset']=='orders':
                        from zoneinfo import ZoneInfo
                        target=snapshot['metrics']['target_date']
                        if target!=command['payload'].get('target_date'):
                            raise DomainError('INVALID_ORDER_COLLECTION','订单日期与任务不一致',422)
                        if target!=datetime.now(ZoneInfo(command['payload']['timezone'])).date().isoformat():
                            raise DomainError('ORDER_DATE_CHANGED','仅允许保存当日订单，请重新发起采集',409)
                    if evidence and set(evidence['parts']) != set(snapshot['parts']):
                        raise DomainError('INVALID_IDENTITY_EVIDENCE', '门店证据与采集数据不一致', 422)
                except DomainError as exc:
                    return self.fail_identity(c, command, session, exc.code, 'metrics')
            status = "login_required" if command["kind"] == "login" else verified_status(channel["external_store_id"], data.get("observed_store_id"))
            from_binding = command['kind'] in COLLECTIONS and (evidence or {}).get('method') == 'profile_binding'
            if from_binding:
                status = session['status']
            else:
                execute(c, """UPDATE browser_sessions SET status=:status,session_version=session_version+1,
                    last_verified_at=CASE WHEN :status='ready' THEN now() ELSE NULL END WHERE cookie_id=:id""",
                    status=status, id=session["cookie_id"])
            result = {"session_status": status, "cookie_id": str(session["cookie_id"]),
                      "chrome_profile_id": str(session["chrome_profile_id"]),
                      "chrome_profile_name": session["chrome_profile_name"],
                      "source_directory": session["source_directory"],
                      "observed_store_id": data.get("observed_store_id") if command["kind"] != "login" else None}
            if evidence:
                result['identity_evidence'] = evidence
            if promotion_result is not None:result['promotion_result']=promotion_result
            success = from_binding or command["kind"] == "login" or status == "ready"
            if snapshot is not None:
                if snapshot['dataset']=='orders':
                    from backend.app.orders import persist_orders
                    try:snapshot=persist_orders(c,command,snapshot)
                    except DomainError as exc:
                        self.fail(c,command_id,exc.code);return {'status':'failed','error_code':exc.code}
                if snapshot['dataset']=='orders':
                    execute(c,'DELETE FROM order_collection_progress WHERE command_id=:id',id=command['id'])
                execute(c, """INSERT INTO collection_snapshots(command_id,workspace_id,channel_store_id,cookie_id,agent_id,dataset,collected_at,snapshot)
                    VALUES(:id,:ws,:store,:cookie,:agent,:dataset,:collected,CAST(:snapshot AS jsonb))""",
                    id=command["id"], ws=command["workspace_id"], store=command["channel_store_id"], cookie=command["cookie_id"],
                    agent=command["agent_id"], dataset=snapshot["dataset"], collected=datetime.fromisoformat(snapshot["collected_at"]), snapshot=json.dumps(snapshot))
                result["collection"] = snapshot
            execute(c, """UPDATE browser_commands SET status=:status,result=CAST(:result AS jsonb),
                error_code=:error,finished_at=now() WHERE id=:id""", id=command_id,
                status="succeeded" if success else "failed", result=json.dumps(result),
                error=None if success else status.upper())
            return result

    def runs(self, actor, agent_id):
        with self.engine.begin() as c:
            actor = self.service.fresh_actor(c, actor)
            agent = one(c, "SELECT * FROM agent_instances WHERE workspace_id=:ws AND id=:id",
                        ws=actor["workspace_id"], id=identifier(agent_id))
            if not agent:
                raise DomainError("NOT_FOUND", "Agent 不存在", 404)
            self.service.channel(c, actor, str(agent["channel_store_id"]))
            self.expire(c)
            return rows(c, """SELECT id,kind,status,result,error_code,created_at,finished_at
                FROM browser_commands WHERE workspace_id=:ws AND agent_id=:agent
                ORDER BY created_at DESC LIMIT 30""", ws=actor["workspace_id"], agent=agent_id)

    def get(self, actor, command_id):
        with self.engine.begin() as c:
            actor = self.service.fresh_actor(c, actor)
            self.expire(c)
            command = one(c, "SELECT * FROM browser_commands WHERE workspace_id=:ws AND id=:id",
                          ws=actor["workspace_id"], id=identifier(command_id))
            if not command:
                raise DomainError("NOT_FOUND", "浏览器任务不存在", 404)
            self.service.channel(c, actor, str(command["channel_store_id"]))
            return {k: v for k, v in command.items() if k not in {"lease_token"}}
