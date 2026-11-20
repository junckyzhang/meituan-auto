"""Resolve a report's bid outcome before its delivery can start."""
from datetime import datetime,timezone
from uuid import uuid5,NAMESPACE_URL
from backend.app.agent_policy import configuration,at_platform_bid_floor


def non_execution_reason(proposal,now):
    if at_platform_bid_floor(proposal['decision']):return 'PLATFORM_MIN_BID'
    if proposal['decision'].get('operation') not in ('increase','decrease'):
        return 'NO_BID_CHANGE'
    if proposal.get('lifecycle')=='archived' or proposal.get('current_version')!=proposal['config_version']:
        return 'CONFIG_CHANGED'
    cfg=configuration('bidder',proposal.get('config') or {})
    if not cfg['enabled'] or cfg['mode']!='auto':return 'AUTO_EXECUTION_DISABLED'
    if not proposal.get('owner_active'):return 'REQUESTER_DISABLED'
    # Bound dispatch waiting even when the connector/scheduler is unavailable.
    # Commands already accepted have their own queue/lease deadlines instead.
    if (now-proposal['created_at']).total_seconds()>=min(120,cfg['max_age_minutes']*60):
        return 'PROMOTION_DISPATCH_TIMEOUT'
    return None


def settle_report(c,report,service):
    from backend.app.db import one,rows,execute
    from backend.app.browser_service import BrowserService
    BrowserService(service).expire(c)
    proposals=rows(c,'''SELECT id FROM promotion_proposals
        WHERE report_id=:report AND workspace_id=:ws AND channel_store_id=:store ORDER BY id''',
        report=report['id'],ws=report['workspace_id'],store=report['channel_store_id'])
    ready=True
    for item in proposals:
        # The enqueue/link transaction gap must not be mistaken for no execution.
        key='promotion-proposal:'+str(item['id'])
        if not one(c,'SELECT pg_try_advisory_xact_lock(hashtextextended(:key,0)) AS ok',key=key)['ok']:
            ready=False;continue
        p=one(c,'''SELECT p.*,a.lifecycle,a.current_version,v.config,m.active AS owner_active,
            b.status AS execution_status FROM promotion_proposals p
            JOIN agent_instances a ON a.id=p.agent_id
            JOIN agent_config_versions v ON v.agent_id=a.id AND v.version=a.current_version
            LEFT JOIN members m ON m.id=v.created_by
            LEFT JOIN browser_commands b ON b.id=p.command_id AND b.workspace_id=p.workspace_id
              AND b.channel_store_id=p.channel_store_id
            WHERE p.id=:id FOR UPDATE OF p''',id=item['id'])
        if not p:ready=False;continue
        if not p['command_id']:
            # Recover a command committed before a process died linking it.
            command=one(c,'''SELECT id,status FROM browser_commands
                WHERE workspace_id=:ws AND channel_store_id=:store AND agent_id=:agent AND command_key=:key''',
                ws=p['workspace_id'],store=p['channel_store_id'],agent=p['agent_id'],key=str(uuid5(NAMESPACE_URL,key)))
            if command:
                execute(c,"UPDATE promotion_proposals SET command_id=:command,status='queued' WHERE id=:id",
                        command=command['id'],id=p['id'])
                p=dict(p,command_id=command['id'],execution_status=command['status'])
        if p['command_id']:
            if p['execution_status'] not in ('succeeded','failed','cancelled'):ready=False
            continue
        if p['status'] in ('skipped','failed'):continue
        reason=non_execution_reason(p,datetime.now(timezone.utc))
        if reason is None:ready=False;continue
        execute(c,"""UPDATE promotion_proposals SET status='skipped',
            decision=jsonb_set(decision,'{non_execution_reason}',to_jsonb(CAST(:reason AS text))) WHERE id=:id""",
            id=p['id'],reason=reason)
    return ready
