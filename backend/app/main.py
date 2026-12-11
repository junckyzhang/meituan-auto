"""Local web application; merchant operations are not exposed in B1."""

from datetime import datetime, timezone
from pathlib import Path
import hmac
from typing import Optional
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Depends, BackgroundTasks
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from backend.app.db import make_engine, one, rows
from backend.app.domain import DomainError, require_admin
from backend.app.service import Service
from backend.app.browser_service import BrowserService
from backend.app.settings import Settings, REPO_ROOT, connector_credential


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Bootstrap(Input):
    workspace_name: str = Field(min_length=1, max_length=160)
    admin_name: str = Field(min_length=1, max_length=160)


class Physical(Input):
    name: str = Field(min_length=1, max_length=160)
    address: str = Field(default="", max_length=500)
    timezone: str = "Asia/Shanghai"


class PhysicalUpdate(Input):
    name: str = Field(min_length=1, max_length=160)
    address: str = Field(default="", max_length=500)
    version: int = Field(ge=1, strict=True)


class Channel(Input):
    name: str = Field(min_length=1, max_length=160)
    platform: str
    external_store_id: Optional[str] = None


class Operator(Input):
    name: str = Field(min_length=1, max_length=160)
    member_id: Optional[str] = None


class ChannelUpdate(Input):
    name: str = Field(min_length=1, max_length=160)
    external_store_id: Optional[str] = None
    version: int = Field(ge=1, strict=True)


class Retry(Input):
    command_id: str


class Scopes(Input):
    physical_store_ids: list[str] = Field(default_factory=list, max_length=500)


class Member(Scopes):
    name: str = Field(min_length=1, max_length=160)
    role: str


class Agent(Input):
    kind: str


class ChromeLogin(Input):
    profile_id: Optional[str] = None
    host_id: Optional[str] = None
    profile_name: Optional[str] = Field(default=None, max_length=160)
    source_directory: Optional[str] = Field(default=None, pattern=r"^(Default|Profile [0-9]+)$")


class ExistingChromeProfile(Input):
    directory: str = Field(pattern=r"^(Default|Profile [0-9]+)$")
    name: str = Field(min_length=1, max_length=160)


class ChromeHost(Input):
    host_id: str
    name: str = Field(min_length=1, max_length=160)
    profiles: Optional[list[ExistingChromeProfile]] = Field(default=None, max_length=1000)


class BrowserCompletion(Input):
    lease_token: str
    observed_store_id: Optional[str] = Field(default=None, max_length=128)
    error_code: Optional[str] = Field(default=None, pattern=r"^[A-Z_]{1,64}$")
    source_directory: Optional[str] = Field(default=None, pattern=r"^(Default|Profile [0-9]+)$")
    collection: Optional[dict] = None
    promotion_result: Optional[dict] = None
    identity_evidence: Optional[dict] = None
    identity_diagnostic: Optional[dict] = None
    collection_failure: Optional[dict] = None
    error_stage: Optional[str] = Field(default=None, pattern=r'^(profile|page|response|identity|metrics)$')


class BrowserClaim(Input):
    supports_orders: StrictBool = False
    supports_promotion_write: StrictBool = False
    supports_existing_chrome: StrictBool = False
    supports_products: StrictBool = False
    supports_collection: StrictBool = False
    supports_desktop_chrome: StrictBool = False
    supports_response_identity: StrictBool = False
    supports_page_header_identity: StrictBool = False


class AgentCollection(Input):
    dataset: str = Field(pattern=r"^(traffic|promo|products|orders)$")
    command_id: str

class PromotionRequest(Input):
    action: str = Field(pattern=r'^(read|base_bid|daily_budget|proposal)$')
    request_id: str
    expected_version: int = Field(ge=1,strict=True)
    proposal_id: Optional[str] = None

class OrderProgress(Input):
    lease_token: str
    source_directory: str
    observed_store_id: str
    order: dict
    phase: str = Field(pattern=r'^(card|expanded|income_read|income_detail|complete)$')
    revision: int = Field(gt=0,le=2147483647,strict=True)
    error_code: Optional[str] = Field(default=None,pattern=r'^[A-Z_]{1,64}$')


class WritePermit(Input):
    lease_token: str


class NotificationTarget(Input):
    id: Optional[str] = None
    expected_version: Optional[int] = Field(default=None, ge=1, strict=True)
    name: str = Field(min_length=1, max_length=160)
    enabled: StrictBool = False
    secret: Optional[dict] = None


class SendReport(Input):
    target_id: str
    report_id: Optional[str] = None


class ImmediateBroadcast(Input):
    request_id: str


class AgentCycle(Input):
    request_id: Optional[str] = None
    kind: str = Field(default='traffic_halfhour', pattern=r'^(traffic_halfhour|inventory_daily|business_daily|orders_daily)$')


class Config(Input):
    expected_version: int = Field(ge=1, strict=True)
    expected_relation_version: int = Field(ge=1, strict=True)
    config: dict = Field(default_factory=dict)


class Job(Input):
    command_id: str
    kind: str = "dataset.inspect"
    payload: dict = Field(default_factory=dict)


class Schedule(Input):
    enabled: StrictBool
    interval_minutes: int = Field(ge=5, le=1440, strict=True)


class CanvasLayout(Input):
    version: int = Field(ge=0, strict=True)
    layout: dict


class CanvasRelation(Input):
    parent: str = Field(max_length=64)
    child: str = Field(max_length=64)
    expected_parent: Optional[str] = Field(max_length=64)
    expected_version: int = Field(ge=1, strict=True)


def create_app(settings=None, engine=None):
    settings = settings or Settings.from_env()
    engine = engine or make_engine(settings)
    service = Service(engine)
    browsers = BrowserService(service)
    from backend.app.operations import Operations
    operations = Operations(service, settings.data_root)
    app = FastAPI(title="闪购门店工作台 · B2", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.service = service

    @app.exception_handler(DomainError)
    async def domain_error(request, exc):
        return JSONResponse({"code": exc.code, "message": exc.message}, status_code=exc.status)

    @app.exception_handler(IntegrityError)
    async def integrity_error(request, exc):
        return JSONResponse({"code": "CONFLICT", "message": "对象已存在或关联不匹配，请刷新检查"}, status_code=409)

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request, exc):
        if (request.url.path == "/local/canvas/layout"
                and getattr(getattr(exc, "orig", None), "sqlstate", None) == "40001"):
            return JSONResponse({"code": "CANVAS_VERSION_CONFLICT", "message": "画布或访问范围已变化，请重新加载后继续"}, status_code=409)
        return JSONResponse({"code": "DATABASE_UNAVAILABLE", "message": "数据库暂不可用，请检查服务状态"}, status_code=503)

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, exc):
        # Pydantic's default response can echo secrets in submitted inputs.
        return JSONResponse({"code": "INVALID_INPUT", "message": "输入字段或格式不正确"}, status_code=422)

    @app.middleware("http")
    async def local_boundary(request: Request, call_next):
        host = request.headers.get("host", "")
        allowed = {"127.0.0.1:8000", "localhost:8000", "127.0.0.1", "localhost", "testserver"}
        if host not in allowed:
            return JSONResponse({"message": "仅支持本机访问"}, status_code=400)
        origin = request.headers.get("origin")
        if origin:
            parsed = urlsplit(origin)
            if parsed.scheme not in {"http", "https"} or parsed.netloc != host:
                return JSONResponse({"message": "请求来源不匹配"}, status_code=403)
        if request.method in {"POST", "PUT", "PATCH"}:
            if not request.headers.get("content-type", "").startswith("application/json"):
                return JSONResponse({"message": "需要 JSON 请求"}, status_code=415)
            raw_size = request.headers.get("content-length")
            limit = 16000000 if request.url.path.startswith('/local/browser/hosts/') and request.url.path.endswith(('/complete','/order-progress')) else 524288 if request.url.path == '/local/canvas/layout' else 65536
            if raw_size and (not raw_size.isdigit() or int(raw_size) > limit):
                return JSONResponse({"message": "请求体过大"}, status_code=413)
            chunks, size = [], 0
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    return JSONResponse({"message": "请求体过大"}, status_code=413)
                chunks.append(chunk)
            # Starlette's cached request forwards this body to the route after
            # checking the real streamed size, including chunked requests.
            request._body = b"".join(chunks)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; img-src 'self' data:; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        return response

    def actor(request: Request):
        authorization = request.headers.get("authorization", "")
        if (settings.local_admin_access and not authorization
                and request.headers.get("sec-fetch-site") == "same-origin"
                and request.headers.get("x-workbench-local") == "1"
                and not request.url.path.startswith("/local/browser/hosts/")):
            with engine.connect() as c:
                admin = one(c, """SELECT id,workspace_id,name,role FROM members
                    WHERE active AND role='admin' ORDER BY created_at,id LIMIT 1""")
            if admin:
                return admin
        if not authorization.startswith("Bearer ") or len(authorization) > 512:
            raise DomainError("UNAUTHENTICATED", "请先登录工作台", 401)
        return service.actor(authorization[7:])

    def connector_actor(request, host_id):
        authorization = request.headers.get("authorization", "")
        if not authorization.startswith("ChromeHost "):
            return actor(request)
        expected = connector_credential(settings.bootstrap_token, host_id)
        if not hmac.compare_digest(authorization.encode(), expected.encode()):
            raise DomainError("UNAUTHENTICATED", "本机连接程序认证失败", 401)
        with engine.connect() as c:
            # A registered host always belongs to its original member.
            owner = one(c, """SELECT m.id,m.workspace_id,m.role,m.name,m.active FROM chrome_hosts h JOIN members m ON m.id=h.member_id
                WHERE h.id=:host""", host=host_id)
            if owner is None:
                owner = one(c, """SELECT id,workspace_id,role,name,active FROM members WHERE active AND role='admin'
                    ORDER BY created_at,id LIMIT 1""")
            if owner is None:
                raise DomainError("WORKSPACE_PENDING", "等待工作台首次初始化", 425)
            if not owner["active"] or owner["role"] != "admin":
                raise DomainError("CONNECTOR_DISABLED", "连接程序所属管理员已停用", 403)
            return {key: owner[key] for key in ("id", "workspace_id", "role", "name")}

    def registered_connector(request: Request, host_id: str):
        return connector_actor(request, host_id)

    @app.get("/health")
    def health():
        try:
            with engine.connect() as c:
                one(c, "SELECT 1 AS ok")
                version = one(c, "SELECT version_num FROM alembic_version")
            return {"status": "ready", "database": "postgresql", "schema": version["version_num"]}
        except SQLAlchemyError:
            return JSONResponse({"status": "unavailable", "database": "not_ready"}, status_code=503)

    @app.post("/local/bootstrap")
    def bootstrap(data: Bootstrap, request: Request):
        if not hmac.compare_digest(request.headers.get("x-bootstrap-token", ""), settings.bootstrap_token):
            raise DomainError("UNAUTHENTICATED", "初始化口令不正确", 401)
        return service.bootstrap(data.workspace_name, data.admin_name)

    @app.get("/local/overview")
    def overview(user=Depends(actor)):
        return service.overview(user)

    @app.get("/local/canvas/layout")
    def canvas_layout(user=Depends(actor)):
        return service.canvas_layout(user)

    @app.put("/local/canvas/relation")
    def connect_canvas(data: CanvasRelation, user=Depends(actor)):
        return service.connect_relation(user, data.model_dump())

    @app.put("/local/canvas/layout")
    def save_canvas_layout(data: CanvasLayout, user=Depends(actor)):
        return service.canvas_layout(user, data.model_dump())

    @app.get("/local/status")
    def status(user=Depends(actor)):
        with engine.connect() as c:
            beats = rows(c, "SELECT role,max(last_seen_at) AS last_seen_at FROM runtime_heartbeats GROUP BY role")
            browser_online = one(c, """SELECT EXISTS(SELECT 1 FROM chrome_hosts
                WHERE workspace_id=:ws AND last_seen_at>now()-interval '45 seconds') AS online""", ws=user["workspace_id"])["online"]
        now = datetime.now(timezone.utc)
        roles = {r["role"]: (now - r["last_seen_at"]).total_seconds() < 45 for r in beats}
        redis_ok = False
        try:
            from redis import Redis
            redis_ok = bool(Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2).ping())
        except Exception:
            pass
        return {"database": "ready", "queue": "ready" if redis_ok else "unavailable",
                "scheduler": "online" if roles.get("scheduler") else "offline",
                "worker": "online" if roles.get("worker") else "offline",
                "merchant_browser": "online" if browser_online else "offline", "phase": "B2"}

    @app.post("/local/physical-stores", status_code=201)
    def create_physical(data: Physical, user=Depends(actor)):
        return service.create_physical(user, data.model_dump())

    @app.patch("/local/physical-stores/{store_id}")
    def update_physical(store_id: str, data: PhysicalUpdate, user=Depends(actor)):
        return service.update_physical(user, store_id, data.model_dump())

    @app.post("/local/physical-stores/{store_id}/archive")
    def archive_physical(store_id: str, user=Depends(actor)):
        return service.archive(user, "physical", store_id)

    @app.post("/local/physical-stores/{store_id}/channels", status_code=201)
    def create_channel(store_id: str, data: Channel, user=Depends(actor)):
        return service.create_channel(user, store_id, data.model_dump())

    @app.post("/local/channels/{store_id}/archive")
    def archive_channel(store_id: str, user=Depends(actor)):
        return service.archive(user, "channel", store_id)

    @app.post("/local/channels/{store_id}/restore")
    def restore_channel(store_id: str, user=Depends(actor)):
        return service.restore_channel(user, store_id)

    @app.patch("/local/channels/{store_id}")
    def update_channel(store_id: str, data: ChannelUpdate, user=Depends(actor)):
        return service.update_channel(user, store_id, data.model_dump())

    @app.post("/local/operators", status_code=201)
    def create_operator(data: Operator, user=Depends(actor)):
        return service.create_operator(user, data.model_dump())

    @app.put("/local/operators/{operator_id}/stores")
    def assign_operator(operator_id: str, data: Scopes, user=Depends(actor)):
        return service.assign_operator(user, operator_id, data.physical_store_ids)

    @app.get("/local/members")
    def members(user=Depends(actor)):
        return service.list_members(user)

    @app.post("/local/members", status_code=201)
    def create_member(data: Member, user=Depends(actor)):
        return service.create_member(user, data.model_dump())

    @app.put("/local/members/{member_id}/stores")
    def member_scopes(member_id: str, data: Scopes, user=Depends(actor)):
        return service.set_member_scopes(user, member_id, data.physical_store_ids)

    @app.post("/local/channels/{store_id}/session")
    def create_session(store_id: str, user=Depends(actor)):
        return service.create_session(user, store_id)

    @app.get("/local/channels/{store_id}/chrome-options")
    def chrome_options(store_id: str, user=Depends(actor)):
        return browsers.options(user, store_id)

    @app.post("/local/channels/{store_id}/browser/login", status_code=202)
    def chrome_login(store_id: str, data: ChromeLogin, user=Depends(actor)):
        return browsers.enqueue(user, store_id, "login", data.model_dump())

    @app.post("/local/channels/{store_id}/browser/verify", status_code=202)
    def chrome_verify(store_id: str, user=Depends(actor)):
        return browsers.enqueue(user, store_id, "verify")

    @app.post("/local/agents/{agent_id}/browser/inspect", status_code=202)
    def agent_browser(agent_id: str, user=Depends(actor)):
        return browsers.agent_command(user, agent_id)

    @app.post("/local/agents/{agent_id}/collect", status_code=202)
    def collect_agent(agent_id: str, data: AgentCollection, user=Depends(actor)):
        return browsers.agent_command(user, agent_id, data.dataset, data.command_id)

    @app.get("/local/agents/{agent_id}/runs")
    def agent_runs(agent_id: str, user=Depends(actor)):
        return browsers.runs(user, agent_id)

    @app.get("/local/channels/{store_id}/orders.xlsx")
    def orders_export(store_id: str, day: str, command_id: Optional[str]=None, user=Depends(actor)):
        from backend.app.orders import export_orders
        return Response(export_orders(service,user,store_id,day,command_id),
            media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            headers={'Content-Disposition':'attachment; filename="orders.xlsx"'})

    @app.get("/local/channels/{store_id}/order-collections/{command_id}/orders.xlsx")
    def order_collection_export(store_id: str, command_id: str, user=Depends(actor)):
        from backend.app.orders import export_order_collection
        return Response(export_order_collection(service,user,store_id,command_id),
            media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            headers={'Content-Disposition':f'attachment; filename="orders_{command_id}.xlsx"'})

    @app.get("/local/channels/{store_id}/collection.xlsx")
    def collection_export(store_id: str, user=Depends(actor)):
        from backend.app.collection_export import export_workbook
        from backend.app.datasets import DatasetError
        try:
            content=export_workbook(service,user,store_id,settings.data_root)
        except (OSError,DatasetError):
            raise DomainError("COLLECTION_EXPORT_FAILED","工作簿导出失败，采集结果仍保留在数据库中",503) from None
        return Response(content,media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="meituan_data.xlsx"'})

    @app.get("/local/browser/commands/{command_id}")
    def browser_command(command_id: str, user=Depends(actor)):
        return browsers.get(user, command_id)

    @app.post("/local/browser/hosts/register")
    def register_browser(data: ChromeHost, request: Request):
        user = connector_actor(request, data.host_id)
        return browsers.host(user, data.host_id, data.name, None if data.profiles is None else [p.model_dump() for p in data.profiles])

    @app.post("/local/browser/hosts/{host_id}/claim")
    def claim_browser(host_id: str, data: BrowserClaim, user=Depends(registered_connector)):
        from backend.app.continuation import resume_browser_work
        resume_browser_work(operations,user,host_id)
        return browsers.claim(user, host_id, supports_existing=data.supports_existing_chrome,
                              supports_collection=data.supports_collection, supports_desktop=data.supports_desktop_chrome,
                              supports_response_identity=data.supports_response_identity,
                              supports_page_header_identity=data.supports_page_header_identity, supports_products=data.supports_products, supports_orders=data.supports_orders,
                              supports_promotion_write=data.supports_promotion_write)

    @app.post('/local/browser/hosts/{host_id}/commands/{command_id}/order-progress')
    def save_order_progress(host_id:str,command_id:str,data:OrderProgress,user=Depends(registered_connector)):
        return browsers.save_order_progress(user,host_id,command_id,data.model_dump())

    @app.post('/local/browser/hosts/{host_id}/commands/{command_id}/permit-write')
    def permit_promotion(host_id:str,command_id:str,data:WritePermit,user=Depends(registered_connector)):
        return browsers.permit_write(user,host_id,command_id,data.lease_token)

    @app.post("/local/browser/hosts/{host_id}/commands/{command_id}/complete")
    def complete_browser(host_id: str, command_id: str, data: BrowserCompletion, background_tasks: BackgroundTasks, user=Depends(registered_connector)):
        from backend.app.continuation import resume_browser_work
        result=browsers.complete(user, host_id, command_id, data.model_dump())
        background_tasks.add_task(resume_browser_work,operations,user,host_id,command_id)
        return result

    @app.post("/local/channels/{store_id}/agents", status_code=201)
    def create_agent(store_id: str, data: Agent, user=Depends(actor)):
        return service.create_agent(user, store_id, data.kind)

    @app.get('/local/agents/{agent_id}/operations')
    def agent_operations(agent_id: str, user=Depends(actor)):
        return operations.detail(user, agent_id, include_history=False)

    @app.get('/local/agents/{agent_id}/history')
    def agent_history(agent_id:str,date:Optional[str]=None,cursor:Optional[str]=None,user=Depends(actor)):
        from backend.app.agent_history import history_page
        return history_page(operations,user,agent_id,date,cursor)

    @app.post('/local/agents/{agent_id}/promotion-executions',status_code=202)
    def execute_promotion(agent_id:str,data:PromotionRequest,user=Depends(actor)):
        from backend.app.promotion_execution import PromotionExecution
        return PromotionExecution(operations).request(user,agent_id,data.action,data.request_id,data.expected_version,data.proposal_id)

    @app.post('/local/agents/{agent_id}/cycles', status_code=202)
    def start_cycle(agent_id: str, data: AgentCycle, user=Depends(actor)):
        return operations.cycle(user, agent_id, data.kind, data.request_id)

    @app.get('/local/agents/{agent_id}/cycles/{cycle_id}')
    def agent_cycle_detail(agent_id:str,cycle_id:str,user=Depends(actor)):
        from backend.app.agent_history import cycle_detail
        return cycle_detail(operations,user,agent_id,cycle_id)

    @app.post('/local/agents/{agent_id}/targets')
    def save_target(agent_id: str, data: NotificationTarget, user=Depends(actor)):
        return operations.target(user, agent_id, data.model_dump())

    @app.post('/local/agents/{agent_id}/messages', status_code=202)
    def send_report(agent_id: str, data: SendReport, user=Depends(actor)):
        return operations.queue_message(user, agent_id, data.target_id, data.report_id)

    @app.post('/local/agents/{agent_id}/broadcast-latest', status_code=202)
    def broadcast_latest(agent_id: str, data: ImmediateBroadcast, user=Depends(actor)):
        return operations.broadcast_latest(user, agent_id, data.request_id)

    @app.post('/local/agents/{agent_id}/messages/{delivery_id}/retry', status_code=202)
    def retry_message(agent_id: str, delivery_id: str, user=Depends(actor)):
        return operations.retry_delivery(user, agent_id, delivery_id)

    @app.post("/local/agents/{agent_id}/config")
    def configure_agent(agent_id: str, data: Config, user=Depends(actor)):
        return service.configure_agent(user, agent_id, data.expected_version, data.config, data.expected_relation_version)

    @app.post("/local/channels/{store_id}/jobs", status_code=202)
    def queue_job(store_id: str, data: Job, user=Depends(actor)):
        return service.enqueue(user, store_id, data.model_dump())

    @app.get("/local/channels/{store_id}/jobs")
    def jobs(store_id: str, user=Depends(actor)):
        return service.list_runs(user, store_id)

    @app.get("/local/jobs/{run_id}")
    def job(run_id: str, user=Depends(actor)):
        return service.get_run(user, run_id)

    @app.post("/local/jobs/{run_id}/cancel")
    def cancel_job(run_id: str, user=Depends(actor)):
        return service.cancel_run(user, run_id)

    @app.post("/local/jobs/{run_id}/retry", status_code=202)
    def retry_job(run_id: str, data: Retry, user=Depends(actor)):
        return service.retry_run(user, run_id, data.command_id)

    @app.get("/local/channels/{store_id}/schedule")
    def get_schedule(store_id: str, user=Depends(actor)):
        return service.schedule(user, store_id)

    @app.put("/local/channels/{store_id}/schedule")
    def save_schedule(store_id: str, data: Schedule, user=Depends(actor)):
        return service.schedule(user, store_id, data.model_dump())

    frontend = REPO_ROOT / "frontend"
    app.mount("/assets", StaticFiles(directory=frontend / "assets"), name="assets")

    @app.get("/")
    def index():
        return FileResponse(frontend / "index.html")

    return app


app = create_app()
