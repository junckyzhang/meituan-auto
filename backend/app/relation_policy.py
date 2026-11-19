"""Rules for authoritative canvas edges; independent of personal layouts."""
from backend.app.domain import DomainError, identifier

PARENTS = {"physical": "operator", "channel": "physical", "agent": "channel"}


def node_reference(value):
    if not isinstance(value, str) or ":" not in value:
        raise DomainError("INVALID_RELATION", "连线节点格式不正确")
    kind, object_id = value.split(":", 1)
    if kind not in {"operator", "physical", "channel", "agent"}:
        raise DomainError("INVALID_RELATION", "不支持此节点类型")
    return kind, identifier(object_id)


def relation_request(data):
    parent_kind, parent_id = node_reference(data["parent"])
    child_kind, child_id = node_reference(data["child"])
    if PARENTS.get(child_kind) != parent_kind:
        raise DomainError("INVALID_RELATION", "只允许运营人员→实体门店→渠道门店→Agent逐级连线")
    expected = data["expected_parent"]
    if expected is not None:
        kind, object_id = node_reference(expected)
        if kind != parent_kind:
            raise DomainError("INVALID_RELATION", "原上级类型不正确")
        expected = kind + ":" + object_id
    version = data["expected_version"]
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise DomainError("INVALID_RELATION", "关系版本无效")
    return parent_kind, parent_id, child_kind, child_id, expected, version


def check_relation_version(actual_parent, actual_version, expected_parent, expected_version):
    if actual_parent != expected_parent or actual_version != expected_version:
        raise DomainError("RELATION_CONFLICT", "归属已被其他操作修改，请刷新画布后重新连线", 409)


def require_unused_agent(agent, configs):
    if (agent["lifecycle"] != "disabled" or agent["current_version"] != 1 or len(configs) != 1
            or configs[0]["version"] != 1 or configs[0]["config"] != {"note": ""}):
        raise DomainError("AGENT_HAS_HISTORY", "此 Agent 已有配置或使用记录，请在目标渠道门店新建独立实例", 409)
