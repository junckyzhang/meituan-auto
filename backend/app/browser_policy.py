"""Browser ownership checks shared with the desktop worker; no cookie payloads."""
from backend.app.domain import DomainError

PORTALS = {
    "meituan": "https://shangoue.meituan.com/",
    "taobao_flash": "https://napos.ele.me/",
    "jd_instant": "https://store.jddj.com/",
}
# Use the established merchant sign-in entry before visiting the work page.
LOGIN_PORTALS = {**PORTALS, "meituan": "https://shangoue.meituan.com/#/page/sellercenter/commonWrapper?tabId=20&menuId=800005"}
MERCHANT_HOSTS = {
    "meituan": {"shangoue.meituan.com", "waimaie.meituan.com", "e.meituan.com"},
    "taobao_flash": {"napos.ele.me"},
    "jd_instant": {"store.jddj.com"},
}


def command_timeout(kind):
    if kind in {'agent.promotion_write','agent.promotion_read'}:return 240
    # First verification may include a person selecting the current-store ID.
    if kind == "agent.collect_orders":
        return 1800
    if kind == "agent.collect_products":
        return 600
    if kind == "verify":
        return 300
    if kind in {"agent.collect_traffic", "agent.collect_promo"}:
        return 260
    return 50


def assert_binding(command, channel, session, agent=None):
    same = lambda a, b: a is not None and b is not None and str(a) == str(b)
    if (not session or session["status"] == "revoked"
            or not same(command["cookie_id"], session["cookie_id"])
            or not same(command["chrome_profile_id"], session["chrome_profile_id"])
            or not same(command["workspace_id"], session["workspace_id"])
            or not same(command["channel_store_id"], session["channel_store_id"])
            or not same(command["channel_store_id"], channel["id"])
            or command["channel_version"] != channel["version"]):
        raise DomainError("BROWSER_BINDING_CHANGED", "门店或 Chrome 绑定已变化，请重新发起操作", 409)
    if command["kind"].startswith("agent."):
        if (not agent or not same(agent["id"], command["agent_id"])
                or not same(agent["workspace_id"], command["workspace_id"])
                or not same(agent["channel_store_id"], command["channel_store_id"])
                or agent["relation_version"] != command["agent_relation_version"]
                or agent["lifecycle"] == "archived"):
            raise DomainError("AGENT_BINDING_CHANGED", "Agent 所属门店已变化", 409)
        if command.get('agent_config_version') is not None and agent['current_version'] != command['agent_config_version']:
            raise DomainError('CONFIG_CHANGED', 'Agent 配置已变化，旧任务停止', 409)
        # Only these read-only desktop commands may discover identity from data.
        # Unknown/future actions retain the verified-session gate.
        probe = (session.get('source_directory') and session.get('platform') == 'meituan'
                 and command['kind'] in {'agent.inspect', 'agent.collect_traffic', 'agent.collect_promo', 'agent.collect_products', 'agent.collect_orders'})
        if probe and not channel.get('external_store_id'):
            raise DomainError('STORE_ID_REQUIRED', '请先填写平台门店 ID', 409)
        if session["status"] != "ready" and not probe:
            raise DomainError("LOGIN_REQUIRED", "请先登录并核验所属门店", 409)


def verified_status(expected_id, observed_id):
    if not expected_id or not observed_id:
        return "identity_unverified"
    return "ready" if expected_id == observed_id else "store_mismatch"
