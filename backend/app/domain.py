"""Dependency-free validation and authorization policies shared by all entrypoints."""

from datetime import datetime, timezone
from hashlib import sha256
import json
import re
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

PLATFORMS = {"meituan": "美团闪购", "taobao_flash": "淘宝闪购", "jd_instant": "京东秒送"}
AGENTS = {
    "manager": "AI 店长", "analyst": "AI 分析师", "bidder": "AI 投手",
    "customer_service": "AI 客服", "buyer": "AI 采购", "merchandiser": "AI 商品运营",
    "store_operator": "AI 门店运营",
}
ROLES = {"admin", "operator", "viewer"}
TERMINAL = {"succeeded", "failed", "cancelled"}
LOCAL_JOB = "dataset.inspect"


class DomainError(Exception):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def identifier(value):
    try:
        canonical = str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise DomainError("INVALID_ID", "对象编号格式不正确") from None
    if canonical != str(value):
        raise DomainError("INVALID_ID", "对象编号必须使用标准 UUID 格式")
    return canonical


def label(value, field="名称", max_length=160):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > max_length:
        raise DomainError("INVALID_FIELD", field + "不能为空或超出长度限制")
    return value.strip()


def choice(value, options, field):
    if value not in options:
        raise DomainError("INVALID_FIELD", field + "不在支持范围内")
    return value


def external_id(value):
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
        raise DomainError("INVALID_FIELD", "平台门店 ID 格式不正确")
    return value


def timezone_name(value):
    try:
        ZoneInfo(value)
    except (ValueError, TypeError, ZoneInfoNotFoundError):
        raise DomainError("INVALID_TIMEZONE", "门店时区无效") from None
    return value


def require_write(actor):
    if actor["role"] == "viewer":
        raise DomainError("FORBIDDEN", "当前账号只有查看权限", 403)


def require_admin(actor):
    if actor["role"] != "admin":
        raise DomainError("FORBIDDEN", "此操作需要管理员权限", 403)


def require_scope(actor, physical_store_id, assigned_ids):
    if actor["role"] != "admin" and physical_store_id not in assigned_ids:
        raise DomainError("NOT_FOUND", "门店不存在或不在当前账号范围内", 404)


def command_hash(channel_store_id, kind, payload):
    serialized = json.dumps({"channel_store_id": channel_store_id, "kind": kind, "payload": payload},
                            sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256(serialized.encode("utf-8")).hexdigest()


def inspect_payload(payload):
    if not isinstance(payload, dict) or payload:
        raise DomainError("INVALID_PAYLOAD", "数据结构检查不接受文件路径或额外参数")
    return {}


def config_value(value):
    # B1 only persists a user's note. Production strategy schemas follow with each Agent.
    if not isinstance(value, dict) or set(value) - {"note"}:
        raise DomainError("CONFIG_UNAVAILABLE", "本批仅支持备注，业务策略在 Agent 接入时配置")
    note = value.get("note", "")
    if not isinstance(note, str) or len(note) > 2000:
        raise DomainError("INVALID_CONFIG", "备注不能超过 2000 字")
    return {"note": note}


def next_due(now, interval_minutes):
    if isinstance(interval_minutes, bool) or not isinstance(interval_minutes, int) or not 5 <= interval_minutes <= 1440:
        raise DomainError("INVALID_INTERVAL", "检查间隔须为 5–1440 分钟的整数")
    from datetime import timedelta
    if now.tzinfo is None:
        raise DomainError("INVALID_TIME", "计划时间必须含时区")
    return now.astimezone(timezone.utc) + timedelta(minutes=interval_minutes)
