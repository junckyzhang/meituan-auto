"""B1 runtime: only read-only local jobs. Never imports merchant action scripts."""

from datetime import datetime, timezone
import json
import logging
import socket
import time
from uuid import uuid4, uuid5, NAMESPACE_URL

from celery import Celery
from sqlalchemy.exc import SQLAlchemyError

from backend.app.db import make_engine, execute, one, rows
from backend.app.domain import DomainError, LOCAL_JOB, next_due
from backend.app.datasets import inspect_dataset, DatasetError
from backend.app.service import Service
from backend.app.settings import Settings

settings = Settings.from_env()
celery_app = Celery("meituan_ops", broker=settings.redis_url)
celery_app.conf.update(task_serializer="json", accept_content=["json"], result_serializer="json",
                       task_ignore_result=True, task_acks_late=True, worker_prefetch_multiplier=1,
                       task_reject_on_worker_lost=True, broker_connection_retry_on_startup=True,
                       broker_transport_options={"visibility_timeout": 120},
                       task_default_queue="local", task_soft_time_limit=60, task_time_limit=75)
engine = None


def get_engine():
    global engine
    # Initialized in the worker process, not before Celery forks.
    if engine is None:
        engine = make_engine(settings)
    return engine


def heartbeat(c, role):
    execute(c, """INSERT INTO runtime_heartbeats(id,role) VALUES(:id,:role)
        ON CONFLICT(id) DO UPDATE SET last_seen_at=now()""", id=role + ":" + socket.gethostname(), role=role)


def step(c, run, name, details):
    execute(c, """INSERT INTO job_steps(workspace_id,channel_store_id,run_id,step,details)
        VALUES(:ws,:store,:run,:name,CAST(:details AS jsonb))""", ws=run["workspace_id"],
        store=run["channel_store_id"], run=run["id"], name=name, details=json.dumps(details))


def authorize_run(c, run):
    service = Service(get_engine())
    actor = one(c, "SELECT id,workspace_id,name,role FROM members WHERE workspace_id=:ws AND id=:id AND active",
                ws=run["workspace_id"], id=run["requested_by"])
    if not actor:
        raise DomainError("REQUESTER_DISABLED", "任务发起账号已停用", 403)
    service.channel(c, actor, str(run["channel_store_id"]), True)


def claim(run_id):
    with get_engine().begin() as c:
        run = one(c, "SELECT * FROM job_runs WHERE id=:id", id=run_id)
        if not run:
            return None
        # Serialize store claims across independent worker processes.
        execute(c, "SELECT id FROM channel_stores WHERE id=:id FOR UPDATE", id=run["channel_store_id"])
        run = one(c, "SELECT * FROM job_runs WHERE id=:id FOR UPDATE", id=run_id)
        if run["status"] != "queued":
            return None
        if run["cancel_requested"]:
            execute(c, "UPDATE job_runs SET status='cancelled',finished_at=now() WHERE id=:id", id=run_id)
            step(c, run, "cancelled", {})
            return None
        try:
            authorize_run(c, run)
        except DomainError as exc:
            execute(c, "UPDATE job_runs SET status='failed',error_code=:code,finished_at=now() WHERE id=:id",
                    id=run_id, code=exc.code)
            step(c, run, "permission_or_scope_failed", {"code": exc.code})
            return None
        if one(c, "SELECT id FROM job_runs WHERE channel_store_id=:store AND status='running' AND id<>:id LIMIT 1",
               store=run["channel_store_id"], id=run_id):
            return None
        lease = uuid4()
        run = one(c, """UPDATE job_runs SET status='running',attempt=attempt+1,lease_token=:lease,
            lease_until=now()+interval '90 seconds' WHERE id=:id RETURNING *""", id=run_id, lease=lease)
        heartbeat(c, "worker")
        step(c, run, "inspect_started", {"attempt": run["attempt"], "read_only": True})
        return run


def finish(run, result=None, error=None):
    with get_engine().begin() as c:
        current = one(c, "SELECT * FROM job_runs WHERE id=:id FOR UPDATE", id=run["id"])
        if (current["status"] != "running" or current["lease_token"] != run["lease_token"]
                or current["lease_until"] <= datetime.now(timezone.utc)):
            return False
        try:
            authorize_run(c, current)
        except DomainError as exc:
            error, result = exc.code, None
        status = "cancelled" if current["cancel_requested"] else "failed" if error else "succeeded"
        if status != "succeeded":
            result = None
        execute(c, """UPDATE job_runs SET status=:status,result=CAST(:result AS jsonb),error_code=:error,
            lease_token=NULL,lease_until=NULL,finished_at=now() WHERE id=:id""", status=status,
            result=json.dumps(result), error=error, id=run["id"])
        step(c, run, status, {"error_code": error} if error else {"result_status": (result or {}).get("status")})
        heartbeat(c, "worker")
        return True


@celery_app.task(name="ops.inspect", bind=True, max_retries=3)
def inspect_task(self, run_id):
    try:
        run = claim(run_id)
        if not run:
            return
        try:
            if run["kind"] != LOCAL_JOB:
                raise DatasetError("CAPABILITY_UNAVAILABLE")
            result = inspect_dataset(settings.data_root, run["workspace_id"], run["channel_store_id"])
            finish(run, result=result)
        except DatasetError as exc:
            finish(run, error=str(exc))
        except Exception:
            finish(run, error="DATASET_READ_FAILED")
    except SQLAlchemyError:
        # The database outbox reconciles the task if this bounded retry exhausts.
        raise self.retry(countdown=10, exc=RuntimeError("DATABASE_UNAVAILABLE"))


@celery_app.task(name="ops.heartbeat")
def worker_heartbeat():
    with get_engine().begin() as c:
        heartbeat(c, "worker")


def scheduler_tick(publish=True):
    service = Service(get_engine())
    with get_engine().begin() as c:
        if not one(c, "SELECT pg_try_advisory_xact_lock(823902) AS acquired")["acquired"]:
            return
        heartbeat(c, "scheduler")
        # Safe only because B1 supports a bounded, read-only local inspection task.
        expired = rows(c, "SELECT * FROM job_runs WHERE status='running' AND lease_until<now() FOR UPDATE SKIP LOCKED")
        for run in expired:
            terminal = run["attempt"] >= 3 or run["cancel_requested"]
            status = "cancelled" if run["cancel_requested"] else "failed" if terminal else "queued"
            execute(c, """UPDATE job_runs SET status=:status,lease_token=NULL,lease_until=NULL,
                finished_at=CASE WHEN :terminal THEN now() ELSE NULL END,error_code=:code WHERE id=:id""",
                status=status, terminal=terminal, code="LEASE_EXPIRED" if terminal else None, id=run["id"])
            step(c, run, "lease_recovered", {"next_status": status})
            execute(c, "UPDATE task_outbox SET next_publish_at=now() WHERE run_id=:id", id=run["id"])
        execute(c, """UPDATE job_runs SET status='cancelled',finished_at=now()
            WHERE status='queued' AND cancel_requested""")
        for schedule in rows(c, """SELECT * FROM local_schedules WHERE enabled AND next_due_at<=now()
            ORDER BY next_due_at LIMIT 100 FOR UPDATE SKIP LOCKED"""):
            actor = one(c, "SELECT id,workspace_id,name,role FROM members WHERE workspace_id=:ws AND id=:id AND active",
                        ws=schedule["workspace_id"], id=schedule["created_by"])
            try:
                if not actor:
                    raise DomainError("REQUESTER_DISABLED", "任务发起账号已停用")
                # Avoid accumulating equivalent refreshes while a store is busy.
                pending = one(c, "SELECT id FROM job_runs WHERE channel_store_id=:id AND status IN ('queued','running') LIMIT 1",
                              id=schedule["channel_store_id"])
                service.channel(c, actor, str(schedule["channel_store_id"]), True)
                if not pending:
                    cmd = uuid5(NAMESPACE_URL, "{}:{}:{}".format(schedule["id"], schedule["version"], schedule["next_due_at"].isoformat()))
                    service.enqueue_in(c, actor, schedule["channel_store_id"], cmd)
                # Coalesce missed checks; never replay a backlog of past intervals.
                execute(c, "UPDATE local_schedules SET next_due_at=:due WHERE id=:id",
                        id=schedule["id"], due=next_due(datetime.now(timezone.utc), schedule["interval_minutes"]))
            except DomainError:
                execute(c, "UPDATE local_schedules SET enabled=false WHERE id=:id", id=schedule["id"])
        if publish:
            # At most one queued task per store in this dispatch wave.
            pending = rows(c, """SELECT DISTINCT ON (j.channel_store_id) j.id,j.channel_store_id
                FROM task_outbox o JOIN job_runs j ON j.id=o.run_id
                WHERE j.status='queued' AND NOT j.cancel_requested AND o.next_publish_at<=now()
                ORDER BY j.channel_store_id,j.created_at,j.id LIMIT 100""")
            for run in pending:
                inspect_task.apply_async(args=[str(run["id"])], queue="local",
                                         retry=False, expires=90)
                execute(c, """UPDATE task_outbox SET next_publish_at=now()+interval '30 seconds',
                    last_published_at=now(),publish_count=publish_count+1 WHERE run_id=:id""", id=run["id"])
            worker_heartbeat.apply_async(queue="local", retry=False, expires=30)
        execute(c, "DELETE FROM task_outbox o USING job_runs j WHERE o.run_id=j.id AND j.status IN ('succeeded','failed','cancelled')")


@celery_app.task(name='ops.deliver', queue='notifications')
def deliver_task(delivery_id):
    from backend.app.operations import Operations
    Operations(Service(get_engine()), settings.data_root).deliver(delivery_id)


def operations_tick():
    from backend.app.operations import Operations
    Operations(Service(get_engine()), settings.data_root).tick()


def delivery_tick():
    # A failed collection/report cycle must not block already-persisted deliveries.
    from backend.app.operations import Operations
    ops = Operations(Service(get_engine()), settings.data_root)
    for delivery_id in ops.pending_deliveries():
        deliver_task.apply_async(args=[delivery_id], queue='notifications', retry=False, expires=90)


def scheduler_once():
    # Redis/task-outbox failure must not starve browser cycle dispatch.
    for tick in (scheduler_tick,operations_tick,delivery_tick,promotion_tick):
        try:tick()
        except Exception as exc:
            logging.warning('Scheduler step %s unavailable (%s); retrying',tick.__name__,type(exc).__name__)

def promotion_tick():
    from backend.app.operations import Operations
    from backend.app.promotion_execution import PromotionExecution
    PromotionExecution(Operations(Service(get_engine()),settings.data_root)).tick()


def main():
    while True:
        scheduler_once()
        time.sleep(5)


if __name__ == "__main__":
    main()
