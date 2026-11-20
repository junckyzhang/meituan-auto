"""Saved settings and report decisions become versioned, non-replayed browser commands."""
from datetime import datetime,timezone
from uuid import uuid4,uuid5,NAMESPACE_URL
from zoneinfo import ZoneInfo
from backend.app.db import one,rows,execute
from backend.app.domain import DomainError,identifier
from backend.app.agent_policy import configuration,bid_decision
from backend.app.browser_service import BrowserService


def history(c,store,now,tz,exclude=None):
    start=now.astimezone(ZoneInfo(tz)).replace(hour=0,minute=0,second=0,microsecond=0)
    return one(c,'''SELECT max(finished_at) AS last_action,
        count(*) FILTER(WHERE finished_at>=:start) AS daily_count FROM browser_commands
        WHERE channel_store_id=:store AND kind='agent.promotion_write' AND status='succeeded'
          AND payload->>'field'='base_bid' AND result->'promotion_result'->>'before'<>result->'promotion_result'->>'after'
          AND (CAST(:exclude AS uuid) IS NULL OR id<>CAST(:exclude AS uuid))''',store=store,start=start,exclude=exclude)


def validate_execution(c,command,channel):
    """Recheck persisted policy at claim, immediately before save, and on receipt."""
    payload=command['payload'];now=datetime.now(timezone.utc)
    cfg=configuration('bidder',one(c,'SELECT config FROM agent_config_versions WHERE agent_id=:id AND version=:v',
                                  id=command['agent_id'],v=command['agent_config_version'])['config'])
    if payload['automatic']:
        if not cfg['enabled'] or (payload['field']=='base_bid' and cfg['mode']!='auto') or (payload['field']=='daily_budget' and not cfg['auto_budget']):
            raise DomainError('AUTO_EXECUTION_DISABLED','自动执行已关闭',409)
        uncertain=one(c,'''SELECT id FROM browser_commands b WHERE b.channel_store_id=:store
            AND b.error_code='PROMOTION_RESULT_UNKNOWN' AND b.finished_at>coalesce((SELECT max(finished_at)
              FROM browser_commands WHERE channel_store_id=:store AND kind='agent.promotion_read' AND status='succeeded'),'-infinity'::timestamptz)
            LIMIT 1''',store=channel['id'])
        if uncertain:raise DomainError('PROMOTION_RECHECK_REQUIRED','上次保存结果待核实，请先读取当前推广设置',409)
    if payload.get('proposal_id'):
        proposal=one(c,'''SELECT p.*,r.content FROM promotion_proposals p JOIN agent_reports r ON r.id=p.report_id
            WHERE p.id=:id AND p.agent_id=:agent AND p.channel_store_id=:store''',id=identifier(payload['proposal_id']),agent=command['agent_id'],store=channel['id'])
        if not proposal or proposal['config_version']!=command['agent_config_version']:
            raise DomainError('CONFIG_CHANGED','投放建议已过期',409)
        tz=one(c,'SELECT timezone FROM physical_stores WHERE id=:id',id=channel['physical_store_id'])['timezone']
        state=history(c,channel['id'],now,tz,command['id'])
        decision=bid_decision(cfg,proposal['content'],now,state['last_action'],state['daily_count'])
        if decision['operation'] not in ('increase','decrease') or decision.get('target')!=payload['target'] or decision.get('before')!=payload['expected_before']:
            raise DomainError('PROMOTION_DECISION_EXPIRED','建议不再满足当前策略，请重新采集分析',409)
    elif payload['target']!=cfg[payload['field']]:
        raise DomainError('CONFIG_CHANGED','执行金额与已保存配置不一致',409)
    if payload['automatic'] and payload['field']=='daily_budget':
        tz=ZoneInfo(one(c,'SELECT timezone FROM physical_stores WHERE id=:id',id=channel['physical_store_id'])['timezone'])
        if command['created_at'].astimezone(tz).date()!=now.astimezone(tz).date():
            raise DomainError('PROMOTION_DECISION_EXPIRED','每日预算任务已跨日',409)


class PromotionExecution:
    def __init__(self,operations):
        self.ops=operations;self.engine=operations.engine;self.browser=BrowserService(operations.service)

    def request(self,actor,agent_id,action,request_id,version,proposal_id=None,automatic=False):
        if action!='proposal':return self._request(actor,agent_id,action,request_id,version,proposal_id,automatic)
        # Serialize request, enqueue and link with the report's delivery check.
        key='promotion-proposal:'+str(identifier(proposal_id))
        with self.engine.connect() as guard:
            one(guard,'SELECT pg_advisory_lock(hashtextextended(:key,0))',key=key)
            try:return self._request(actor,agent_id,action,request_id,version,proposal_id,automatic)
            finally:execute(guard,'SELECT pg_advisory_unlock(hashtextextended(:key,0))',key=key)

    def _request(self,actor,agent_id,action,request_id,version,proposal_id=None,automatic=False):
        if action not in ('read','base_bid','daily_budget','proposal'):
            raise DomainError('INVALID_PROMOTION_ACTION','不支持的推广操作',422)
        with self.engine.begin() as c:
            agent,channel,stored=self.ops.agent(c,actor,agent_id,True)
            if agent['kind']!='bidder':raise DomainError('CAPABILITY_UNAVAILABLE','仅 AI 投手可执行推广修改',409)
            if agent['current_version']!=version:raise DomainError('CONFIG_CHANGED','请刷新并使用已保存的最新配置',409)
            cfg=configuration('bidder',stored['config']);payload={}
            proposal=None
            if action=='proposal':
                proposal=one(c,'''SELECT * FROM promotion_proposals WHERE id=:id AND agent_id=:agent
                    AND channel_store_id=:store''',id=identifier(proposal_id),agent=agent['id'],store=channel['id'])
                if not proposal or proposal['config_version']!=version:raise DomainError('CONFIG_CHANGED','建议已过期或不属于本投手',409)
                if proposal['decision']['operation'] not in ('increase','decrease'):raise DomainError('NO_BID_CHANGE','此建议不需要改价',409)
                if proposal['command_id']:
                    return self.browser.get(actor,str(proposal['command_id']))
                if proposal['status']!='suggested':
                    raise DomainError('PROMOTION_FINALIZED','本轮已确认不执行，请重新采集分析',409)
                from backend.app.agent_policy import at_platform_bid_floor
                if automatic and at_platform_bid_floor(proposal['decision']):
                    execute(c,"""UPDATE promotion_proposals SET status='skipped',
                        decision=jsonb_set(decision,'{non_execution_reason}',to_jsonb(CAST(:reason AS text)))
                        WHERE id=:id AND command_id IS NULL AND status='suggested'""",
                        id=proposal['id'],reason='PLATFORM_MIN_BID')
                    return {'id':proposal['id'],'status':'skipped','non_execution_reason':'PLATFORM_MIN_BID'}
                # One proposal has one execution identity, even across repeated clicks.
                request_id=str(uuid5(NAMESPACE_URL,'promotion-proposal:'+str(proposal['id'])))
                payload={'field':'base_bid','target':proposal['decision']['target'],
                         'expected_before':proposal['decision']['before'],'proposal_id':str(proposal['id']),'automatic':automatic}
            elif action!='read':payload={'field':action,'target':cfg[action],'expected_before':None,'automatic':automatic}
        command=self.browser.enqueue(actor,str(channel['id']),'agent.promotion_read' if action=='read' else 'agent.promotion_write',
            {'command_id':identifier(request_id),'payload':payload,'expected_config_version':version},agent_id)
        if proposal:
            with self.engine.begin() as c:
                execute(c,"UPDATE promotion_proposals SET command_id=:command,status='queued' WHERE id=:id AND command_id IS NULL",command=command['id'],id=proposal['id'])
        return {k:v for k,v in command.items() if k!='lease_token'}

    def tick(self,host_id=None,actor=None):
        """Poll/scheduler continuation; never retries a submitted save operation."""
        with self.engine.connect() as c:
            agents=rows(c,'''SELECT a.*,v.config,v.created_by,p.timezone FROM agent_instances a
                JOIN agent_config_versions v ON v.agent_id=a.id AND v.version=a.current_version
                JOIN channel_stores s ON s.id=a.channel_store_id JOIN physical_stores p ON p.id=s.physical_store_id
                JOIN active_session_bindings ab ON ab.channel_store_id=s.id
                JOIN browser_sessions bs ON bs.cookie_id=ab.cookie_id JOIN chrome_profiles cp ON cp.id=bs.chrome_profile_id
                WHERE a.kind='bidder' AND a.lifecycle<>'archived' AND NOT s.archived AND NOT p.archived
                  AND (CAST(:host AS uuid) IS NULL OR cp.host_id=CAST(:host AS uuid))
                  AND (CAST(:ws AS uuid) IS NULL OR a.workspace_id=CAST(:ws AS uuid))''',host=host_id,ws=actor['workspace_id'] if actor else None)
        for agent in agents:
            try:self.advance(agent)
            except DomainError:continue  # Busy/offline/config changed: persisted state is inspected next time.

    def advance(self,agent):
        cfg=configuration('bidder',agent['config']);now=datetime.now(timezone.utc)
        with self.engine.connect() as c:
            owner=one(c,'SELECT id,workspace_id,role FROM members WHERE id=:id AND active',id=agent['created_by'])
        if not owner or not cfg['enabled']:return
        if cfg['auto_budget']:
            local=now.astimezone(ZoneInfo(agent['timezone']))
            if local.strftime('%H:%M')>=cfg['budget_time']:
                key=str(uuid5(NAMESPACE_URL,'promotion-budget:'+str(agent['id'])+':'+str(agent['current_version'])+':'+local.date().isoformat()))
                with self.engine.connect() as c:existing=one(c,'SELECT id FROM browser_commands WHERE workspace_id=:ws AND command_key=:key',ws=agent['workspace_id'],key=key)
                if not existing:
                    self.request(owner,str(agent['id']),'daily_budget',key,agent['current_version'],automatic=True);return
        if cfg['mode']!='auto':return
        with self.engine.connect() as c:
            proposal=one(c,'''SELECT p.* FROM promotion_proposals p JOIN agent_reports r ON r.id=p.report_id
                WHERE p.agent_id=:agent AND p.config_version=:v
                  AND r.created_at>=now()-(:age*interval '1 minute') ORDER BY r.created_at DESC LIMIT 1''',agent=agent['id'],v=agent['current_version'],age=cfg['max_age_minutes'])
        if proposal and not proposal['command_id'] and proposal['status']=='suggested' and proposal['decision']['operation'] in ('increase','decrease'):
            self.request(owner,str(agent['id']),'proposal',str(uuid4()),agent['current_version'],str(proposal['id']),True)
