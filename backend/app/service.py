"""Application boundary: every store operation resolves authenticated scope."""

from datetime import datetime, timezone
from hashlib import sha256
import json
import secrets
from uuid import uuid4

from backend.app.db import rows, one, execute
from backend.app.canvas import visible_nodes, validate_layout, filter_layout
from backend.app.relation_policy import relation_request, check_relation_version, require_unused_agent
from backend.app.collection import AGENT_COLLECTIONS
from backend.app.domain import (
    AGENTS, PLATFORMS, ROLES, LOCAL_JOB, TERMINAL, DomainError, identifier,
    label, choice, external_id, timezone_name, require_admin, require_scope,
    require_write, config_value, command_hash, inspect_payload, next_due,
)


class Service:
    def __init__(self, engine):
        self.engine = engine

    def actor(self, token):
        with self.engine.connect() as c:
            actor = one(c, "SELECT id,workspace_id,name,role FROM members WHERE token_hash=:hash AND active",
                        hash=sha256(token.encode()).hexdigest())
        if not actor:
            raise DomainError("UNAUTHENTICATED", "登录凭据无效或已停用", 401)
        return actor

    def fresh_actor(self, c, actor):
        fresh = one(c, "SELECT id,workspace_id,name,role FROM members WHERE id=:id AND workspace_id=:ws AND active",
                    id=actor["id"], ws=actor["workspace_id"])
        if not fresh:
            raise DomainError("UNAUTHENTICATED", "账号已失效", 401)
        return fresh

    def bootstrap(self, workspace_name, admin_name):
        token = secrets.token_urlsafe(36)
        with self.engine.begin() as c:
            execute(c, "SELECT pg_advisory_xact_lock(823901)")
            if one(c, "SELECT id FROM workspaces LIMIT 1"):
                raise DomainError("ALREADY_INITIALIZED", "工作空间已初始化，请使用已有登录凭据", 409)
            ws, member = uuid4(), uuid4()
            execute(c, "INSERT INTO workspaces(id,name) VALUES(:id,:name)", id=ws, name=label(workspace_name))
            execute(c, "INSERT INTO members(id,workspace_id,name,role,token_hash) VALUES(:id,:ws,:name,'admin',:hash)",
                    id=member, ws=ws, name=label(admin_name), hash=sha256(token.encode()).hexdigest())
        return {"token": token, "workspace_id": str(ws), "member_id": str(member)}

    def scopes(self, c, actor):
        return {str(r["physical_store_id"]) for r in rows(c,
            "SELECT physical_store_id FROM member_store_scopes WHERE workspace_id=:ws AND member_id=:id",
            ws=actor["workspace_id"], id=actor["id"])}

    def physical(self, c, actor, store_id, writable=False):
        store_id = identifier(store_id)
        store = one(c, "SELECT * FROM physical_stores WHERE workspace_id=:ws AND id=:id",
                    ws=actor["workspace_id"], id=store_id)
        if not store:
            raise DomainError("NOT_FOUND", "门店不存在", 404)
        require_scope(actor, store_id, self.scopes(c, actor))
        if writable:
            require_write(actor)
            if store["archived"]:
                raise DomainError("STORE_ARCHIVED", "门店已归档", 409)
        return store

    def channel(self, c, actor, store_id, writable=False):
        store_id = identifier(store_id)
        store = one(c, "SELECT * FROM channel_stores WHERE workspace_id=:ws AND id=:id",
                    ws=actor["workspace_id"], id=store_id)
        if not store:
            raise DomainError("NOT_FOUND", "渠道门店不存在", 404)
        self.physical(c, actor, str(store["physical_store_id"]), writable)
        if writable and store["archived"]:
            raise DomainError("STORE_ARCHIVED", "渠道门店已归档", 409)
        return store

    def audit(self, c, actor, event, object_id):
        execute(c, "INSERT INTO audit_events(workspace_id,actor_id,event,object_id) VALUES(:ws,:actor,:event,:id)",
                ws=actor["workspace_id"], actor=actor["id"], event=event, id=object_id)

    def overview(self, actor):
        with self.engine.begin() as c:
            actor = self.fresh_actor(c, actor)
            ws = actor["workspace_id"]
            scopes = self.scopes(c, actor)
            physical = rows(c, "SELECT * FROM physical_stores WHERE workspace_id=:ws ORDER BY created_at,id", ws=ws)
            physical = [s for s in physical if actor["role"] == "admin" or str(s["id"]) in scopes]
            physical_ids = {s["id"] for s in physical}
            channels = rows(c, """SELECT s.*,b.cookie_id,bs.status AS session_status,
                bs.chrome_profile_id,cp.name AS chrome_profile_name,cp.host_id AS chrome_host_id,cp.source_directory,
                bs.last_verified_at,last_check.status AS verification_status,last_check.error_code AS verification_error,
                last_check.result->>'error_stage' AS verification_stage,
                last_check.result->'identity_evidence' AS identity_evidence,
                last_check.result->'identity_diagnostic' AS identity_diagnostic
                FROM channel_stores s LEFT JOIN active_session_bindings b
                ON b.workspace_id=s.workspace_id AND b.channel_store_id=s.id
                LEFT JOIN browser_sessions bs ON bs.cookie_id=b.cookie_id
                LEFT JOIN chrome_profiles cp ON cp.id=bs.chrome_profile_id
                LEFT JOIN LATERAL (SELECT command.status,command.error_code,command.result FROM browser_commands command
                    WHERE command.workspace_id=s.workspace_id AND command.channel_store_id=s.id
                        AND command.cookie_id=b.cookie_id AND command.kind<>'login'
                        AND command.channel_version=s.version
                    ORDER BY command.created_at DESC,command.id DESC LIMIT 1) last_check ON true
                WHERE s.workspace_id=:ws ORDER BY s.created_at,s.id""", ws=ws)
            channels = [s for s in channels if s["physical_store_id"] in physical_ids]
            channel_ids = {s["id"] for s in channels}
            agents = rows(c, "SELECT * FROM agent_instances WHERE workspace_id=:ws ORDER BY created_at,id", ws=ws)
            agents = [a for a in agents if a["channel_store_id"] in channel_ids]
            for agent in agents:
                agent["capability"] = "not_connected"
                agent["label"] = AGENTS[agent["kind"]]
                channel = next(s for s in channels if s["id"] == agent["channel_store_id"])
                agent["collections"] = AGENT_COLLECTIONS.get(agent["kind"],[]) if channel["platform"]=="meituan" else []
                if agent["collections"]:
                    agent["capability"] = "read_only_collection"
                agent["cookie_id"] = channel["cookie_id"]
                agent["chrome_profile_id"] = channel["chrome_profile_id"]
                agent["chrome_profile_name"] = channel["chrome_profile_name"]
            operators = rows(c, "SELECT * FROM operators WHERE workspace_id=:ws ORDER BY created_at,id", ws=ws)
            links = rows(c, "SELECT operator_id,physical_store_id FROM operator_stores WHERE workspace_id=:ws", ws=ws)
            links = [r for r in links if r["physical_store_id"] in physical_ids]
            visible_operators = {r["operator_id"] for r in links}
            operators = [o for o in operators if actor["role"] == "admin" or o["id"] in visible_operators]
            for operator in operators:
                operator["physical_store_ids"] = [r["physical_store_id"] for r in links if r["operator_id"] == operator["id"]]
            workspace = one(c, "SELECT id,name FROM workspaces WHERE id=:ws", ws=ws)
            return {"workspace": workspace, "member": actor, "physical_stores": physical,
                    "channel_stores": channels, "agents": agents, "operators": operators,
                    "capabilities": {"local_dataset_inspection": True, "merchant_collection": True,
                                     "merchant_actions": False, "canvas": True, "chrome_binding": True}}

    def canvas_layout(self, actor, data=None):
        # Both reads share a connection and transaction so scope/objects are
        # resolved on the same snapshot. No business object is mutated by layout.
        with self.engine.connect().execution_options(isolation_level="REPEATABLE READ") as c:
            with c.begin():
                actor = self.fresh_actor(c, actor)
                ws = actor["workspace_id"]
                scopes = self.scopes(c, actor)
                physical = rows(c, "SELECT id FROM physical_stores WHERE workspace_id=:ws", ws=ws)
                physical = [p for p in physical if actor["role"] == "admin" or str(p["id"]) in scopes]
                physical_ids = {p["id"] for p in physical}
                channels = rows(c, "SELECT id,physical_store_id FROM channel_stores WHERE workspace_id=:ws", ws=ws)
                channels = [p for p in channels if p["physical_store_id"] in physical_ids]
                channel_ids = {p["id"] for p in channels}
                agents = [a for a in rows(c, "SELECT id,channel_store_id FROM agent_instances WHERE workspace_id=:ws", ws=ws)
                          if a["channel_store_id"] in channel_ids]
                operators = rows(c, "SELECT id FROM operators WHERE workspace_id=:ws", ws=ws)
                if actor["role"] != "admin":
                    links = rows(c, "SELECT operator_id,physical_store_id FROM operator_stores WHERE workspace_id=:ws", ws=ws)
                    operator_ids = {r["operator_id"] for r in links if r["physical_store_id"] in physical_ids}
                    operators = [o for o in operators if o["id"] in operator_ids]
                allowed = visible_nodes({"physical_stores": physical, "channel_stores": channels,
                                         "agents": agents, "operators": operators})
                if data is not None:
                    layout = validate_layout(data["layout"], allowed)
                    version = data["version"]
                    if version == 0:
                        result = one(c, """INSERT INTO canvas_layouts(workspace_id,member_id,version,layout)
                            VALUES(:ws,:member,1,CAST(:layout AS jsonb))
                            ON CONFLICT(workspace_id,member_id) DO NOTHING RETURNING version,layout""",
                            ws=ws, member=actor["id"], layout=json.dumps(layout))
                    else:
                        result = one(c, """UPDATE canvas_layouts SET layout=CAST(:layout AS jsonb),
                            version=version+1,updated_at=now() WHERE workspace_id=:ws AND member_id=:member
                            AND version=:version RETURNING version,layout""", ws=ws, member=actor["id"],
                            version=version, layout=json.dumps(layout))
                    if not result:
                        raise DomainError("CANVAS_VERSION_CONFLICT", "另一窗口已保存画布，请重新加载后继续", 409)
                    return result
                current = one(c, "SELECT version,layout FROM canvas_layouts WHERE workspace_id=:ws AND member_id=:member",
                              ws=ws, member=actor["id"])
                if current:
                    return {"version": current["version"], "layout": filter_layout(current["layout"], allowed)}
                return {"version": 0, "layout": {"positions": {},
                        "collapsed": [key for key, kind in allowed.items() if kind == "physical"],
                        "viewport": {"x": 50, "y": 50, "zoom": 0.8}}}

    def lock_relations(self, c, workspace_id):
        execute(c, "SELECT pg_advisory_xact_lock(hashtextextended(:key,0))", key="relations:" + str(workspace_id))

    def record_relation(self, c, actor, child, previous, parent, version):
        execute(c, """INSERT INTO relationship_events(workspace_id,actor_id,child,old_parent,new_parent,relation_version)
            VALUES(:ws,:actor,:child,:old,:new,:version)""", ws=actor["workspace_id"], actor=actor["id"],
            child=child, old=previous, new=parent, version=version)

    def connect_relation(self, actor, data):
        parent_kind, parent_id, child_kind, child_id, expected, expected_version = relation_request(data)
        tables = {"physical": "physical_stores", "channel": "channel_stores", "agent": "agent_instances"}
        parent = parent_kind + ":" + parent_id
        child_key = child_kind + ":" + child_id
        with self.engine.begin() as c:
            actor = self.fresh_actor(c, actor)
            require_admin(actor)
            ws = actor["workspace_id"]
            self.lock_relations(c, ws)
            child = one(c, "SELECT * FROM " + tables[child_kind] + " WHERE workspace_id=:ws AND id=:id", ws=ws, id=child_id)
            if not child:
                raise DomainError("NOT_FOUND", "连线节点不存在", 404)
            # Lock physical parents before channels, matching archival order.
            # Moving a channel keeps its stable ID, credentials and data directory.
            if child_kind == "physical":
                physical_ids, channel_ids = {child_id}, set()
                if not one(c, "SELECT id FROM operators WHERE workspace_id=:ws AND id=:id", ws=ws, id=parent_id):
                    raise DomainError("NOT_FOUND", "运营人员不存在", 404)
            elif child_kind == "channel":
                physical_ids = {str(child["physical_store_id"]), parent_id}
                channel_ids = {child_id}
            else:
                channel_ids = {str(child["channel_store_id"]), parent_id}
                physical_ids = set()
                for cid in sorted(channel_ids):
                    channel = self.channel(c, actor, cid, True)
                    physical_ids.add(str(channel["physical_store_id"]))
            for pid in sorted(physical_ids):
                execute(c, "SELECT id FROM physical_stores WHERE workspace_id=:ws AND id=:id FOR UPDATE", ws=ws, id=pid)
                self.physical(c, actor, pid, True)
            for cid in sorted(channel_ids):
                execute(c, "SELECT id FROM channel_stores WHERE workspace_id=:ws AND id=:id FOR UPDATE", ws=ws, id=cid)
                self.channel(c, actor, cid, True)
            child = one(c, "SELECT * FROM " + tables[child_kind] + " WHERE workspace_id=:ws AND id=:id FOR UPDATE", ws=ws, id=child_id)
            if child_kind == "physical":
                binding = one(c, "SELECT operator_id FROM operator_stores WHERE workspace_id=:ws AND physical_store_id=:id", ws=ws, id=child_id)
                previous = "operator:" + str(binding["operator_id"]) if binding else None
            else:
                field = "physical_store_id" if child_kind == "channel" else "channel_store_id"
                previous = parent_kind + ":" + str(child[field])
            check_relation_version(previous, child["relation_version"], expected, expected_version)
            if child_kind == "agent" and child["lifecycle"] == "archived":
                raise DomainError("AGENT_ARCHIVED", "已归档 Agent 不能连线", 409)
            if previous == parent:
                return {"parent": parent, "child": child_key, "relation_version": child["relation_version"], "changed": False}
            if child_kind == "physical":
                execute(c, "DELETE FROM operator_stores WHERE workspace_id=:ws AND physical_store_id=:id", ws=ws, id=child_id)
                execute(c, "INSERT INTO operator_stores(workspace_id,operator_id,physical_store_id) VALUES(:ws,:parent,:child)",
                        ws=ws, parent=parent_id, child=child_id)
            elif child_kind == "channel":
                execute(c, "UPDATE channel_stores SET physical_store_id=:parent,version=version+1 WHERE workspace_id=:ws AND id=:id",
                        ws=ws, parent=parent_id, id=child_id)
            else:
                configs = rows(c, "SELECT version,config FROM agent_config_versions WHERE workspace_id=:ws AND agent_id=:id", ws=ws, id=child_id)
                require_unused_agent(child, configs)
                if one(c, "SELECT id FROM agent_cycles WHERE workspace_id=:ws AND agent_id=:id LIMIT 1", ws=ws, id=child_id) or one(c, "SELECT id FROM notification_targets WHERE workspace_id=:ws AND agent_id=:id LIMIT 1", ws=ws, id=child_id):
                    raise DomainError('AGENT_HAS_HISTORY', '此 Agent 已有计划或通知配置，请在目标门店新建实例', 409)
                if one(c, "SELECT id FROM browser_commands WHERE workspace_id=:ws AND agent_id=:id LIMIT 1", ws=ws, id=child_id):
                    raise DomainError("AGENT_HAS_HISTORY", "此 Agent 已使用门店浏览器，请在目标门店新建实例", 409)
                if one(c, """SELECT id FROM agent_instances WHERE workspace_id=:ws AND channel_store_id=:parent
                    AND kind=:kind AND lifecycle<>'archived' AND id<>:id""", ws=ws, parent=parent_id, kind=child["kind"], id=child_id):
                    raise DomainError("AGENT_KIND_EXISTS", "目标渠道店已有同类型 Agent，请选择其他渠道店", 409)
                execute(c, "UPDATE agent_instances SET channel_store_id=:parent WHERE workspace_id=:ws AND id=:id",
                        ws=ws, parent=parent_id, id=child_id)
            version = child["relation_version"] + 1
            execute(c, "UPDATE " + tables[child_kind] + " SET relation_version=:version WHERE workspace_id=:ws AND id=:id",
                    ws=ws, id=child_id, version=version)
            self.record_relation(c, actor, child_key, previous, parent, version)
            self.audit(c, actor, "relation.connected", child_id)
            return {"parent": parent, "child": child_key, "relation_version": version, "changed": True}

    def create_physical(self, actor, data):
        with self.engine.begin() as c:
            actor = self.fresh_actor(c, actor)
            require_admin(actor)
            result = one(c, """INSERT INTO physical_stores(id,workspace_id,name,address,timezone)
                VALUES(:id,:ws,:name,:address,:tz) RETURNING *""", id=uuid4(), ws=actor["workspace_id"],
                name=label(data["name"]), address=data.get("address", "").strip(),
                tz=timezone_name(data.get("timezone", "Asia/Shanghai")))
            self.audit(c, actor, "physical.created", result["id"])
            return result

    def update_physical(self, actor, store_id, data):
        with self.engine.begin() as c:
            actor = self.fresh_actor(c, actor)
            require_admin(actor)
            self.physical(c, actor, store_id)
            result = one(c, """UPDATE physical_stores SET name=:name,address=:address,version=version+1
                WHERE workspace_id=:ws AND id=:id AND version=:version RETURNING *""",
                ws=actor["workspace_id"], id=store_id, version=data["version"],
                name=label(data["name"]), address=data.get("address", "").strip())
            if not result:
                raise DomainError("VERSION_CONFLICT", "门店已被修改，请刷新后重试", 409)
            self.audit(c, actor, "physical.updated", result["id"])
            return result

    def create_channel(self, actor, physical_id, data):
        with self.engine.begin() as c:
            actor = self.fresh_actor(c, actor)
            require_admin(actor)
            self.physical(c, actor, physical_id, True)
            result = one(c, """INSERT INTO channel_stores(id,workspace_id,physical_store_id,platform,external_store_id,name)
                VALUES(:id,:ws,:physical,:platform,:external,:name) RETURNING *""",
                id=uuid4(), ws=actor["workspace_id"], physical=physical_id,
                platform=choice(data["platform"], PLATFORMS, "渠道"), external=external_id(data.get("external_store_id")),
                name=label(data["name"]))
            relative = "stores/{}/{}".format(actor["workspace_id"], result["id"])
            execute(c, """INSERT INTO store_dataset_bindings(workspace_id,channel_store_id,relative_directory)
                VALUES(:ws,:id,:path)""", ws=actor["workspace_id"], id=result["id"], path=relative)
            self.audit(c, actor, "channel.created", result["id"])
            return result

    def create_operator(self, actor, data):
        with self.engine.begin() as c:
            actor = self.fresh_actor(c, actor)
            require_admin(actor)
            member = data.get("member_id")
            if member:
                member = identifier(member)
                if not one(c, "SELECT id FROM members WHERE workspace_id=:ws AND id=:id AND active",
                           ws=actor["workspace_id"], id=member):
                    raise DomainError("NOT_FOUND", "登录账号不在当前工作空间", 404)
            result = one(c, "INSERT INTO operators(id,workspace_id,name,member_id) VALUES(:id,:ws,:name,:member) RETURNING *",
                         id=uuid4(), ws=actor["workspace_id"], name=label(data["name"]), member=member)
            self.audit(c, actor, "operator.created", result["id"])
            return result

    def update_channel(self, actor, channel_id, data):
        with self.engine.begin() as c:
            actor = self.fresh_actor(c, actor)
            require_admin(actor)
            previous = self.channel(c, actor, channel_id, True)
            external = external_id(data.get("external_store_id"))
            result = one(c, """UPDATE channel_stores SET name=:name,external_store_id=:external,version=version+1
                WHERE workspace_id=:ws AND id=:id AND version=:version RETURNING *""",
                ws=actor["workspace_id"], id=channel_id, version=data["version"],
                name=label(data["name"]), external=external)
            if not result:
                raise DomainError("VERSION_CONFLICT", "渠道门店已被修改，请刷新后重试", 409)
            if external != previous["external_store_id"]:
                execute(c, """UPDATE browser_sessions SET status='identity_unverified',last_verified_at=NULL
                    WHERE workspace_id=:ws AND channel_store_id=:id AND status<>'revoked'""",
                    ws=actor["workspace_id"], id=channel_id)
            self.audit(c, actor, "channel.updated", channel_id)
            return result

    def assign_operator(self, actor, operator_id, store_ids):
        with self.engine.begin() as c:
            actor = self.fresh_actor(c, actor)
            require_admin(actor)
            self.lock_relations(c, actor["workspace_id"])
            operator_id = identifier(operator_id)
            if not one(c, "SELECT id FROM operators WHERE workspace_id=:ws AND id=:id",
                       ws=actor["workspace_id"], id=operator_id):
                raise DomainError("NOT_FOUND", "人员不存在", 404)
            ids = sorted(set(identifier(s) for s in store_ids))
            previous = {str(r["physical_store_id"]) for r in rows(c,
                "SELECT physical_store_id FROM operator_stores WHERE workspace_id=:ws AND operator_id=:id",
                ws=actor["workspace_id"], id=operator_id)}
            for store in sorted(set(ids) | previous):
                execute(c, "SELECT id FROM physical_stores WHERE workspace_id=:ws AND id=:id FOR UPDATE", ws=actor["workspace_id"], id=store)
                self.physical(c, actor, store, store in set(ids) - previous)
                if store in ids and one(c, """SELECT operator_id FROM operator_stores WHERE workspace_id=:ws
                        AND physical_store_id=:store AND operator_id<>:operator""", ws=actor["workspace_id"], store=store, operator=operator_id):
                    raise DomainError("STORE_ALREADY_ASSIGNED", "实体门店已有运营人员，请在画布中连线并确认更换负责人", 409)
            execute(c, "DELETE FROM operator_stores WHERE workspace_id=:ws AND operator_id=:id",
                    ws=actor["workspace_id"], id=operator_id)
            for store in ids:
                execute(c, "INSERT INTO operator_stores(workspace_id,operator_id,physical_store_id) VALUES(:ws,:id,:store)",
                        ws=actor["workspace_id"], id=operator_id, store=store)
            for store in sorted(set(ids) ^ previous):
                updated = one(c, """UPDATE physical_stores SET relation_version=relation_version+1
                    WHERE workspace_id=:ws AND id=:id RETURNING relation_version""", ws=actor["workspace_id"], id=store)
                self.record_relation(c, actor, "physical:" + store,
                                     "operator:" + operator_id if store in previous else None,
                                     "operator:" + operator_id if store in ids else None, updated["relation_version"])
            self.audit(c, actor, "operator.assigned", operator_id)
            return {"physical_store_ids": ids, "note": "人员分工已保存，登录账号访问范围由成员管理单独设置"}

    def create_member(self, actor, data):
        with self.engine.begin() as c:
            actor = self.fresh_actor(c, actor)
            require_admin(actor)
            role = choice(data["role"], ROLES, "角色")
            ids = sorted(set(identifier(s) for s in data.get("physical_store_ids", [])))
            for store in ids:
                self.physical(c, actor, store)
            token = secrets.token_urlsafe(36)
            member = one(c, """INSERT INTO members(id,workspace_id,name,role,token_hash)
                VALUES(:id,:ws,:name,:role,:hash) RETURNING id,name,role""",
                id=uuid4(), ws=actor["workspace_id"], name=label(data["name"]), role=role,
                hash=sha256(token.encode()).hexdigest())
            for store in ids:
                execute(c, "INSERT INTO member_store_scopes(workspace_id,member_id,physical_store_id) VALUES(:ws,:id,:store)",
                        ws=actor["workspace_id"], id=member["id"], store=store)
            self.audit(c, actor, "member.created", member["id"])
            return dict(member, token=token, physical_store_ids=ids)

    def list_members(self, actor):
        with self.engine.begin() as c:
            actor = self.fresh_actor(c, actor)
            require_admin(actor)
            members = rows(c, "SELECT id,name,role,active FROM members WHERE workspace_id=:ws ORDER BY created_at,id",
                           ws=actor["workspace_id"])
            scopes = rows(c, "SELECT member_id,physical_store_id FROM member_store_scopes WHERE workspace_id=:ws",
                          ws=actor["workspace_id"])
            for member in members:
                member["physical_store_ids"] = [s["physical_store_id"] for s in scopes if s["member_id"] == member["id"]]
            return members

    def set_member_scopes(self, actor, member_id, store_ids):
        with self.engine.begin() as c:
            actor = self.fresh_actor(c, actor)
            require_admin(actor)
            member_id = identifier(member_id)
            if not one(c, "SELECT id FROM members WHERE workspace_id=:ws AND id=:id", ws=actor["workspace_id"], id=member_id):
                raise DomainError("NOT_FOUND", "成员不存在", 404)
            ids = sorted(set(identifier(s) for s in store_ids))
            for store in ids:
                self.physical(c, actor, store)
            execute(c, "DELETE FROM member_store_scopes WHERE workspace_id=:ws AND member_id=:id",
                    ws=actor["workspace_id"], id=member_id)
            for store in ids:
                execute(c, "INSERT INTO member_store_scopes(workspace_id,member_id,physical_store_id) VALUES(:ws,:id,:store)",
                        ws=actor["workspace_id"], id=member_id, store=store)
            self.audit(c, actor, "member.scopes_updated", member_id)
            return {"physical_store_ids": ids}

    def create_session(self, actor, channel_id):
        with self.engine.begin() as c:
            actor = self.fresh_actor(c, actor)
            channel = self.channel(c, actor, channel_id, True)
            execute(c, "SELECT id FROM channel_stores WHERE id=:id FOR UPDATE", id=channel_id)
            existing = one(c, """SELECT s.cookie_id,s.status,s.session_version FROM browser_sessions s
                JOIN active_session_bindings b ON b.cookie_id=s.cookie_id
                WHERE b.workspace_id=:ws AND b.channel_store_id=:id""", ws=actor["workspace_id"], id=channel_id)
            if existing:
                return existing
            cookie = uuid4()
            execute(c, "INSERT INTO browser_sessions(cookie_id,workspace_id,channel_store_id,platform) VALUES(:cookie,:ws,:id,:platform)",
                    cookie=cookie, ws=actor["workspace_id"], id=channel_id, platform=channel["platform"])
            execute(c, "INSERT INTO active_session_bindings(workspace_id,channel_store_id,cookie_id) VALUES(:ws,:id,:cookie)",
                    ws=actor["workspace_id"], id=channel_id, cookie=cookie)
            self.audit(c, actor, "session.created", cookie)
            return {"cookie_id": cookie, "status": "login_required", "session_version": 0}

    def create_agent(self, actor, channel_id, kind):
        with self.engine.begin() as c:
            actor = self.fresh_actor(c, actor)
            self.channel(c, actor, channel_id, True)
            result = one(c, """INSERT INTO agent_instances(id,workspace_id,channel_store_id,kind)
                VALUES(:id,:ws,:store,:kind) RETURNING *""", id=uuid4(), ws=actor["workspace_id"],
                store=channel_id, kind=choice(kind, AGENTS, "Agent 类型"))
            execute(c, """INSERT INTO agent_config_versions(workspace_id,channel_store_id,agent_id,version,config,created_by)
                VALUES(:ws,:store,:agent,1,CAST(:config AS jsonb),:actor)""", ws=actor["workspace_id"],
                store=channel_id, agent=result["id"], config=json.dumps({"note": ""}), actor=actor["id"])
            self.audit(c, actor, "agent.created", result["id"])
            return result

    def configure_agent(self, actor, agent_id, expected_version, config, expected_relation_version):
        with self.engine.begin() as c:
            actor = self.fresh_actor(c, actor)
            agent = one(c, "SELECT * FROM agent_instances WHERE workspace_id=:ws AND id=:id FOR UPDATE",
                        ws=actor["workspace_id"], id=identifier(agent_id))
            if not agent:
                raise DomainError("NOT_FOUND", "Agent 不存在", 404)
            self.channel(c, actor, str(agent["channel_store_id"]), True)
            if (agent["current_version"] != expected_version or agent["lifecycle"] == "archived"
                    or agent["relation_version"] != expected_relation_version):
                raise DomainError("VERSION_CONFLICT", "Agent 配置或归属已修改，请刷新后重试", 409)
            from backend.app.agent_policy import configuration
            if set(config) == {'note'}:
                previous = one(c, 'SELECT config FROM agent_config_versions WHERE agent_id=:id AND version=:v', id=agent_id, v=expected_version)
                config = dict(previous['config'], **config)
            config = configuration(agent['kind'], config)
            version = expected_version + 1
            execute(c, """INSERT INTO agent_config_versions(workspace_id,channel_store_id,agent_id,version,config,created_by)
                VALUES(:ws,:store,:agent,:version,CAST(:config AS jsonb),:actor)""", ws=actor["workspace_id"],
                store=agent["channel_store_id"], agent=agent_id, version=version, config=json.dumps(config), actor=actor["id"])
            execute(c, "UPDATE agent_instances SET current_version=:version WHERE id=:id", version=version, id=agent_id)
            self.audit(c, actor, "agent.configured", agent_id)
            return {"version": version, "config": config}

    def archive(self, actor, kind, object_id):
        # Keep old URLs explicit for already-open clients; no mutation is allowed.
        require_admin(actor)
        raise DomainError("ARCHIVING_DISABLED", "归档功能已关闭，门店将继续保留在画布中", 409)

    def restore_channel(self, actor, channel_id):
        from backend.app.store_recovery import restore_channel_record
        with self.engine.begin() as c:
            actor = self.fresh_actor(c, actor)
            require_admin(actor)
            self.lock_relations(c, actor["workspace_id"])
            channel = self.channel(c, actor, channel_id)
            parent = one(c, "SELECT * FROM physical_stores WHERE workspace_id=:ws AND id=:id FOR UPDATE",
                         ws=actor["workspace_id"], id=channel["physical_store_id"])
            channel = one(c, "SELECT * FROM channel_stores WHERE workspace_id=:ws AND id=:id FOR UPDATE",
                          ws=actor["workspace_id"], id=channel_id)
            result = restore_channel_record(c, dict(channel, parent_archived=parent["archived"]))
            if result["status"] == "restored":
                self.audit(c, actor, "channel.restored", channel["id"])
            return result

    def enqueue_in(self, c, actor, channel_id, command_id, kind=LOCAL_JOB, payload=None):
        channel_id, command_id = identifier(str(channel_id)), identifier(str(command_id))
        self.channel(c, actor, channel_id, True)
        if kind != LOCAL_JOB:
            raise DomainError("CAPABILITY_UNAVAILABLE", "本批仅接入本地数据结构检查，商家采集与操作将在后续批次启用", 409)
        payload = inspect_payload({} if payload is None else payload)
        fingerprint = command_hash(channel_id, kind, payload)
        # Serialize identical commands before testing whether their contents differ.
        execute(c, "SELECT pg_advisory_xact_lock(hashtextextended(:key,0))", key=str(actor["workspace_id"]) + command_id)
        existing = one(c, "SELECT * FROM job_runs WHERE workspace_id=:ws AND command_id=:cmd",
                       ws=actor["workspace_id"], cmd=command_id)
        if existing:
            if existing["command_hash"] != fingerprint:
                raise DomainError("IDEMPOTENCY_CONFLICT", "同一请求编号不能用于不同任务", 409)
            return existing
        run = one(c, """INSERT INTO job_runs(id,workspace_id,channel_store_id,command_id,command_hash,requested_by,kind,payload)
            VALUES(:id,:ws,:store,:cmd,:hash,:actor,:kind,CAST(:payload AS jsonb)) RETURNING *""",
            id=uuid4(), ws=actor["workspace_id"], store=channel_id, cmd=command_id, hash=fingerprint,
            actor=actor["id"], kind=kind, payload=json.dumps(payload))
        execute(c, "INSERT INTO task_outbox(run_id) VALUES(:id)", id=run["id"])
        self.audit(c, actor, "job.queued", run["id"])
        return run

    def enqueue(self, actor, channel_id, data):
        with self.engine.begin() as c:
            actor = self.fresh_actor(c, actor)
            return self.enqueue_in(c, actor, channel_id, data["command_id"], data["kind"], data.get("payload"))

    def get_run(self, actor, run_id):
        with self.engine.begin() as c:
            actor = self.fresh_actor(c, actor)
            run = one(c, "SELECT * FROM job_runs WHERE workspace_id=:ws AND id=:id",
                      ws=actor["workspace_id"], id=identifier(run_id))
            if not run:
                raise DomainError("NOT_FOUND", "任务不存在", 404)
            self.channel(c, actor, str(run["channel_store_id"]))
            run["steps"] = rows(c, "SELECT step,details,created_at FROM job_steps WHERE run_id=:id ORDER BY id", id=run_id)
            return run

    def list_runs(self, actor, channel_id, limit=50):
        with self.engine.begin() as c:
            actor = self.fresh_actor(c, actor)
            self.channel(c, actor, channel_id)
            return rows(c, """SELECT id,kind,status,attempt,cancel_requested,created_at,finished_at,error_code
                FROM job_runs WHERE workspace_id=:ws AND channel_store_id=:id ORDER BY created_at DESC,id LIMIT :limit""",
                ws=actor["workspace_id"], id=channel_id, limit=min(max(limit, 1), 200))

    def cancel_run(self, actor, run_id):
        with self.engine.begin() as c:
            actor = self.fresh_actor(c, actor)
            run = one(c, "SELECT * FROM job_runs WHERE workspace_id=:ws AND id=:id FOR UPDATE",
                      ws=actor["workspace_id"], id=identifier(run_id))
            if not run:
                raise DomainError("NOT_FOUND", "任务不存在", 404)
            self.channel(c, actor, str(run["channel_store_id"]))
            require_write(actor)
            if run["status"] not in TERMINAL:
                execute(c, "UPDATE job_runs SET cancel_requested=true WHERE id=:id", id=run_id)
                self.audit(c, actor, "job.cancel_requested", run_id)
            return {"cancel_requested": run["status"] not in TERMINAL, "status": run["status"]}

    def retry_run(self, actor, run_id, command_id):
        with self.engine.begin() as c:
            actor = self.fresh_actor(c, actor)
            run = one(c, "SELECT * FROM job_runs WHERE workspace_id=:ws AND id=:id",
                      ws=actor["workspace_id"], id=identifier(run_id))
            if not run:
                raise DomainError("NOT_FOUND", "任务不存在", 404)
            self.channel(c, actor, str(run["channel_store_id"]), True)
            if run["status"] not in {"failed", "cancelled"}:
                raise DomainError("NOT_RETRYABLE", "只有失败或取消的检查任务可以重试", 409)
            result = self.enqueue_in(c, actor, run["channel_store_id"], command_id, run["kind"], run["payload"])
            self.audit(c, actor, "job.retried", run["id"])
            return result

    def schedule(self, actor, channel_id, data=None):
        with self.engine.begin() as c:
            actor = self.fresh_actor(c, actor)
            self.channel(c, actor, channel_id, data is not None)
            if data is not None:
                due = next_due(datetime.now(timezone.utc), data["interval_minutes"])
                execute(c, """INSERT INTO local_schedules(id,workspace_id,channel_store_id,created_by,kind,enabled,interval_minutes,next_due_at)
                    VALUES(:id,:ws,:store,:actor,'dataset.inspect',:enabled,:interval,:due)
                    ON CONFLICT(workspace_id,channel_store_id,kind) DO UPDATE SET enabled=EXCLUDED.enabled,
                    interval_minutes=EXCLUDED.interval_minutes,next_due_at=EXCLUDED.next_due_at,
                    created_by=EXCLUDED.created_by,version=local_schedules.version+1""",
                    id=uuid4(), ws=actor["workspace_id"], store=channel_id, actor=actor["id"],
                    enabled=data["enabled"], interval=data["interval_minutes"], due=due)
                self.audit(c, actor, "local_schedule.updated", channel_id)
            return one(c, "SELECT * FROM local_schedules WHERE workspace_id=:ws AND channel_store_id=:id",
                       ws=actor["workspace_id"], id=channel_id)
