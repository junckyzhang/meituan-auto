"""Promotion command validation shared by the service and the local connector."""
from datetime import datetime,timezone
from backend.app.domain import DomainError
from backend.app.agent_policy import valid_number

KINDS={'agent.promotion_write','agent.promotion_read'}
FIELDS={'base_bid','daily_budget'}

def amount(value):
    return valid_number(value) and 0<value<=1000000 and abs(value*100-round(value*100))<1e-6

def validate_payload(value,read=False):
    if read:
        if value:raise DomainError('INVALID_PROMOTION_ACTION','读取任务不接受修改参数',422)
        return {}
    if (not isinstance(value,dict) or set(value)-{'field','target','expected_before','automatic','proposal_id'}
        or value.get('field') not in FIELDS or not amount(value.get('target'))
        or type(value.get('automatic')) is not bool
        or value.get('expected_before') is not None and not amount(value['expected_before'])):
        raise DomainError('INVALID_PROMOTION_ACTION','推广修改参数无效',422)
    return value

def validate_result(value,payload,read=False):
    def bad():raise DomainError('PROMOTION_RESULT_UNKNOWN','未收到可信的页面保存核验结果，请读取当前推广设置核实',409)
    if not isinstance(value,dict):bad()
    if read:
        if set(value)!={'base_bid','daily_budget','verified_at'} or not all(amount(value.get(k)) for k in FIELDS):bad()
    else:
        if set(value)!={'field','before','after','target','verified_at'}:bad()
        if value['field']!=payload['field'] or not all(amount(value.get(k)) for k in ('before','after','target')):bad()
        if abs(value['after']-payload['target'])>.001 or abs(value['target']-payload['target'])>.001:bad()
        expected=payload.get('expected_before')
        if expected is not None and abs(value['before']-expected)>.001 and abs(value['before']-payload['target'])>.001:bad()
    try:
        stamp=value['verified_at']
        if not isinstance(stamp,str):bad()
        at=datetime.fromisoformat(stamp[:-1]+'+00:00' if stamp.endswith('Z') else stamp)
        if at.tzinfo is None or not -5<=(datetime.now(timezone.utc)-at).total_seconds()<=300:bad()
    except (ValueError,TypeError,KeyError):bad()
    return value
