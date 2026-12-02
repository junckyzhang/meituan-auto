"""Persisted Agent workflows, per-store reports and independent delivery outbox."""
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
import json
from uuid import uuid4, uuid5, NAMESPACE_URL
from backend.app.db import one, rows, execute
from backend.app.domain import DomainError, identifier, require_admin, label
from backend.app.agent_policy import configuration, slot_at, traffic_report, bid_decision,in_broadcast_window
from backend.app.notifications import Vault, target_secret, report_text, send
from backend.app.inventory import restock_alerts, summarize, top_n_by_sale

class Operations:
    def __init__(self, service, root):
        self.service, self.engine, self.vault = service, service.engine, Vault(root)
        self.data_root=root

    def agent(self, c, actor, agent_id, write=False):
        actor=self.service.fresh_actor(c,actor)
        a=one(c,'SELECT * FROM agent_instances WHERE workspace_id=:ws AND id=:id',ws=actor['workspace_id'],id=identifier(agent_id))
        if not a: raise DomainError('NOT_FOUND','Agent 不存在',404)
        channel=self.service.channel(c,actor,str(a['channel_store_id']),write)
        if a['lifecycle']=='archived': raise DomainError('AGENT_ARCHIVED','Agent 已归档',409)
        config=one(c,'SELECT * FROM agent_config_versions WHERE agent_id=:id AND version=:v',id=a['id'],v=a['current_version'])
        return a,channel,config

    def detail(self, actor, agent_id, include_history=True):
        with self.engine.begin() as c:
            a,channel,config=self.agent(c,actor,agent_id)
            params={'store':channel['id']}
            def history_rows(*args,**kwargs):return rows(*args,**kwargs) if include_history else []
            return {'config':configuration(a['kind'],config['config']), 'version':a['current_version'],
                    'timezone':one(c,'SELECT timezone FROM physical_stores WHERE id=:id',id=channel['physical_store_id'])['timezone'],
                    'kind':a['kind'], 'reports':history_rows(c,'SELECT * FROM agent_reports WHERE channel_store_id=:store ORDER BY slot DESC LIMIT 30',**params),
                    'cycles':history_rows(c,'''SELECT cy.*,coalesce((SELECT jsonb_object_agg(replace(b.kind,'agent.collect_',''),
                        jsonb_build_object('status',b.status,'error_code',b.error_code)) FROM browser_commands b
                        WHERE b.channel_store_id=cy.channel_store_id AND b.workspace_id=cy.workspace_id
                          AND cy.commands @> jsonb_build_object(replace(b.kind,'agent.collect_',''),b.id::text)), '{}'::jsonb) AS command_statuses
                        FROM agent_cycles cy WHERE cy.channel_store_id=:store ORDER BY cy.slot DESC LIMIT 30''',**params),
                    'targets':rows(c,'SELECT id,name,version,enabled FROM notification_targets WHERE agent_id=:id',id=a['id']),
                    'deliveries':history_rows(c,'''SELECT d.id,d.status,d.attempts,d.error_code,d.created_at,d.updated_at,d.automatic,
                       r.kind AS report_kind,r.slot AS report_slot,r.content->>'workbook_state' AS workbook_state,t.name AS target_name
                       FROM agent_deliveries d JOIN notification_targets t ON t.id=d.target_id
                       JOIN agent_reports r ON r.id=d.report_id
                       WHERE d.channel_store_id=:store ORDER BY d.created_at DESC LIMIT 30''',**params),
                    'proposals':history_rows(c,'''SELECT p.*,b.status AS execution_status,b.error_code AS execution_error
                        FROM promotion_proposals p LEFT JOIN browser_commands b ON b.id=p.command_id
                        WHERE p.agent_id=:id ORDER BY p.created_at DESC LIMIT 30''',id=a['id']),
                    'executions':history_rows(c,'''SELECT id,kind,status,payload,result,error_code,created_at,finished_at
                        FROM browser_commands WHERE channel_store_id=:store AND kind IN ('agent.promotion_write','agent.promotion_read')
                        ORDER BY created_at DESC LIMIT 30''',**params),
                    'write_capabilities':{'base_bid':True,'targeting':False,'budget':True},
                    'write_reason':'保存配置后可分别执行预算和出价修改；自动调价需选择自动执行模式。使用绑定的门店 Chrome，刷新回读金额后才记为成功。'}

    def target(self, actor, agent_id, data):
        with self.engine.begin() as c:
            actor=self.service.fresh_actor(c,actor); require_admin(actor)
            a,channel,_=self.agent(c,actor,agent_id,True)
            if a['kind']!='manager': raise DomainError('CAPABILITY_UNAVAILABLE','仅 AI 店长可配置机器人',409)
            name=label(data['name'],'接收群备注')
            target_id=identifier(data['id']) if data.get('id') else str(uuid4())
            old=one(c,'SELECT * FROM notification_targets WHERE id=:id AND agent_id=:agent FOR UPDATE',id=target_id,agent=a['id'])
            if data.get('id') and not old: raise DomainError('NOT_FOUND','接收目标不存在',404)
            if old and old['version']!=data.get('expected_version'): raise DomainError('VERSION_CONFLICT','目标已修改，请刷新',409)
            cipher=self.vault.encrypt(target_secret(data['secret'])) if data.get('secret') is not None else old['secret_cipher'] if old else None
            if not cipher: raise DomainError('INVALID_TARGET','新目标需要机器人配置',422)
            if old:
                execute(c,'''UPDATE notification_targets SET name=:name,enabled=:enabled,secret_cipher=:cipher,version=version+1 WHERE id=:id''',
                        id=target_id,name=name,enabled=data['enabled'],cipher=cipher)
                execute(c,"UPDATE agent_deliveries SET status='skipped',error_code='TARGET_CHANGED' WHERE target_id=:id AND status IN ('pending','failed')",id=target_id)
            else:
                execute(c,'''INSERT INTO notification_targets(id,workspace_id,channel_store_id,agent_id,name,enabled,secret_cipher,created_by)
                    VALUES(:id,:ws,:store,:agent,:name,:enabled,:cipher,:actor)''',id=target_id,ws=a['workspace_id'],store=channel['id'],agent=a['id'],name=name,enabled=data['enabled'],cipher=cipher,actor=actor['id'])
            self.service.audit(c,actor,'agent.notification_target',target_id)
            return {'id':target_id,'name':name,'version':old['version']+1 if old else 1,'enabled':data['enabled']}

    def queue_message(self, actor, agent_id, target_id, report_id=None):
        with self.engine.begin() as c:
            actor=self.service.fresh_actor(c,actor)
            a,channel,_=self.agent(c,actor,agent_id,True)
            if a['kind']!='manager': raise DomainError('CAPABILITY_UNAVAILABLE','仅店长可发送播报',409)
            target=one(c,'SELECT * FROM notification_targets WHERE id=:id AND agent_id=:agent',id=identifier(target_id),agent=a['id'])
            if not target or not target['enabled']: raise DomainError('TARGET_DISABLED','请先启用本店接收目标',409)
            if report_id:
                report=one(c,'SELECT * FROM agent_reports WHERE id=:id AND channel_store_id=:store',id=identifier(report_id),store=channel['id'])
                if not report: raise DomainError('NOT_FOUND','报告不存在',404)
            else:
                require_admin(actor)
                report=one(c,'''INSERT INTO agent_reports(id,workspace_id,channel_store_id,agent_id,kind,slot,content)
                  VALUES(:id,:ws,:store,:agent,'test',now(),CAST(:content AS jsonb)) RETURNING *''',
                  id=uuid4(),ws=a['workspace_id'],store=channel['id'],agent=a['id'],content=json.dumps({'message':'这是一条由管理员触发的连接测试消息。'}))
            return self.delivery(c,target,report,actor['id'])

    def delivery(self,c,target,report,actor_id,automatic=False,manager_version=None,skip_reason=None):
        return one(c,'''INSERT INTO agent_deliveries(id,workspace_id,channel_store_id,target_id,target_version,report_id,requested_by,automatic,manager_version,status,error_code)
           VALUES(:id,:ws,:store,:target,:v,:report,:actor,:automatic,:manager_version,:status,:error) ON CONFLICT(target_id,report_id) WHERE request_id IS NULL DO UPDATE SET report_id=EXCLUDED.report_id RETURNING id,status''',
           id=uuid4(),ws=report['workspace_id'],store=report['channel_store_id'],target=target['id'],v=target['version'],report=report['id'],actor=actor_id,automatic=automatic,manager_version=manager_version,
           status='skipped' if skip_reason else 'pending',error=skip_reason)

    def broadcast_latest(self,actor,agent_id,request_id):
        from backend.app.manual_operations import select_latest_report
        request_id=identifier(request_id)
        with self.engine.begin() as c:
            a,channel,_=self.agent(c,actor,agent_id,True)
            if a['kind']!='manager':raise DomainError('CAPABILITY_UNAVAILABLE','请在 AI 店长中播报',409)
            execute(c,'SELECT pg_advisory_xact_lock(hashtextextended(:key,0))',key='broadcast:'+agent_id+':'+request_id)
            existing=rows(c,'''SELECT d.id,d.status,d.report_id FROM agent_deliveries d JOIN notification_targets t ON t.id=d.target_id
                WHERE t.agent_id=:agent AND d.request_id=:request''',agent=a['id'],request=request_id)
            if existing:
                report=one(c,'SELECT * FROM agent_reports WHERE id=:id',id=existing[0]['report_id'])
                return {'report_id':str(report['id']),'source':report['content'].get('trigger_source','automatic'),
                        'report_time':report['content'].get('window_end',report['slot']),'deliveries':existing}
            targets=rows(c,'SELECT * FROM notification_targets WHERE agent_id=:agent AND enabled ORDER BY id FOR UPDATE',agent=a['id'])
            if not targets:raise DomainError('TARGET_DISABLED','请先配置并启用飞书接收目标',409)
            candidates=rows(c,'''SELECT DISTINCT ON (cy.trigger_source) r.*,cy.trigger_source,cy.state AS cycle_state
                FROM agent_reports r JOIN agent_cycles cy ON cy.id=r.cycle_id
                WHERE r.channel_store_id=:store AND r.workspace_id=:ws AND r.kind='traffic_halfhour' AND cy.state='complete'
                AND (r.content->'datasets'->'traffic'->>'status'='ready' OR r.content->'datasets'->'promo'->>'status'='ready')
                ORDER BY cy.trigger_source,
                greatest((r.content->'datasets'->'traffic'->>'collected_at')::timestamptz,
                         (r.content->'datasets'->'promo'->>'collected_at')::timestamptz) DESC NULLS LAST,r.created_at DESC,r.id DESC''',store=channel['id'],ws=a['workspace_id'])
            report=select_latest_report(candidates)
            if not report:raise DomainError('NO_TRAFFIC_REPORT','暂无已完成且有数据的时段报告，请先在分析师发起采集',409)
            deliveries=[]
            for target in targets:
                deliveries.append(one(c,'''INSERT INTO agent_deliveries(id,workspace_id,channel_store_id,target_id,target_version,report_id,requested_by,automatic,request_id)
                    VALUES(:id,:ws,:store,:target,:version,:report,:actor,false,:request) RETURNING id,status''',
                    id=uuid4(),ws=a['workspace_id'],store=channel['id'],target=target['id'],version=target['version'],
                    report=report['id'],actor=actor['id'],request=request_id))
            return {'report_id':str(report['id']),'source':report['trigger_source'],
                    'report_time':report['content'].get('window_end',report['slot']),'deliveries':deliveries}

    def retry_delivery(self,actor,agent_id,delivery_id):
        with self.engine.begin() as c:
            a,_,_=self.agent(c,actor,agent_id,True)
            d=one(c,'''SELECT d.* FROM agent_deliveries d JOIN notification_targets t ON t.id=d.target_id
              WHERE d.id=:id AND t.agent_id=:agent FOR UPDATE OF d''',id=identifier(delivery_id),agent=a['id'])
            if not d: raise DomainError('NOT_FOUND','消息不存在',404)
            if d['status']!='failed': raise DomainError('DELIVERY_NOT_RETRYABLE','只允许重试已明确失败的消息，待核实消息请先检查群内记录',409)
            execute(c,"UPDATE agent_deliveries SET status='pending',error_code=NULL,requested_by=:actor,updated_at=now(),next_attempt_at=now() WHERE id=:id",id=d['id'],actor=actor['id'])
            return {'id':d['id'],'status':'pending'}

    def cycle(self, actor, agent_id, kind='traffic_halfhour', request_id=None):
        request_id=identifier(request_id) if request_id else str(uuid4())
        with self.engine.begin() as c:
            a,channel,config=self.agent(c,actor,agent_id,True)
            if a['kind']!='analyst' or kind not in ('traffic_halfhour','inventory_daily','business_daily','orders_daily'):
                raise DomainError('CAPABILITY_UNAVAILABLE','请在分析师中启动采集分析',409)
            cycle=one(c,'''INSERT INTO agent_cycles(id,workspace_id,channel_store_id,agent_id,kind,slot,config_version,requested_by,trigger_source,request_id)
                VALUES(:id,:ws,:store,:agent,:kind,now(),:v,:actor,'manual',:request)
                ON CONFLICT(agent_id,request_id) WHERE request_id IS NOT NULL DO UPDATE SET request_id=EXCLUDED.request_id RETURNING *''',
                id=uuid4(),ws=a['workspace_id'],store=channel['id'],agent=a['id'],kind=kind,v=a['current_version'],actor=actor['id'],request=request_id)
            if cycle['kind']!=kind:raise DomainError('REQUEST_CONFLICT','请求编号已用于另一类任务',409)
        self.try_advance(str(cycle['id']),datetime.now(timezone.utc))
        with self.engine.connect() as c:
            return one(c,'SELECT * FROM agent_cycles WHERE id=:id',id=cycle['id'])

    def try_advance(self,cycle_id,now):
        try:self.advance(cycle_id,now)
        except DomainError as exc:
            with self.engine.begin() as c:
                execute(c,'UPDATE agent_cycles SET error_code=:error WHERE id=:id',id=cycle_id,error=exc.code)
                if exc.code not in {'BROWSER_BUSY','BROWSER_OFFLINE','CHROME_NOT_BOUND','LOGIN_REQUIRED'}:
                    execute(c,"UPDATE agent_cycles SET state='cancelled' WHERE id=:id",id=cycle_id)

    def create_cycle(self,c,a,kind,slot,actor_id):
        return one(c,'''INSERT INTO agent_cycles(id,workspace_id,channel_store_id,agent_id,kind,slot,config_version,requested_by)
          VALUES(:id,:ws,:store,:agent,:kind,:slot,:v,:actor)
          ON CONFLICT(channel_store_id,kind,slot) WHERE trigger_source='automatic' DO UPDATE SET slot=EXCLUDED.slot RETURNING *''',
          id=uuid4(),ws=a['workspace_id'],store=a['channel_store_id'],agent=a['id'],kind=kind,slot=slot,v=a['current_version'],actor=actor_id)

    def plan(self, now):
        with self.engine.begin() as c:
            agents=rows(c,'''SELECT a.*,v.config,v.created_by,p.timezone FROM agent_instances a
              JOIN agent_config_versions v ON v.agent_id=a.id AND v.version=a.current_version
              JOIN channel_stores s ON s.id=a.channel_store_id JOIN physical_stores p ON p.id=s.physical_store_id
              WHERE a.kind='analyst' AND a.lifecycle<>'archived' AND NOT s.archived AND NOT p.archived
              AND v.config->>'enabled'='true' ''')
            for a in agents:
                cfg=configuration('analyst',a['config'])
                local=now.astimezone(ZoneInfo(a['timezone']))
                current=slot_at(now,a['timezone'])
                last=one(c,"SELECT max(slot) AS slot FROM agent_cycles WHERE agent_id=:id AND kind='traffic_halfhour' AND trigger_source='automatic'",id=a['id'])['slot']
                if last:
                    cursor=max(last+timedelta(minutes=30),current-timedelta(hours=24))
                    while cursor<current:
                        self.create_cycle(c,a,'traffic_halfhour',cursor,a['created_by'])
                        cursor+=timedelta(minutes=30)
                self.create_cycle(c,a,'traffic_halfhour',current,a['created_by'])
                cfg['orders_time']='23:50'
                for kind,key in (('inventory_daily','products_time'),('business_daily','daily_time'),('orders_daily','orders_time')):
                    hour,minute=map(int,cfg[key].split(':'))
                    if (local.hour,local.minute)>=(hour,minute):
                        self.create_cycle(c,a,kind,local.replace(hour=hour,minute=minute,second=0,microsecond=0),a['created_by'])

    def tick(self):
        # Session lock spans short independent transactions; another scheduler cannot duplicate work.
        with self.engine.connect() as guard:
            if not one(guard,'SELECT pg_try_advisory_lock(823903) AS ok')['ok']: return
            try:
                now=datetime.now(timezone.utc)
                self.plan(now)
                with self.engine.connect() as c:
                    cycles=rows(c,"SELECT id FROM agent_cycles WHERE state IN ('pending','running') ORDER BY (trigger_source='manual') DESC,slot LIMIT 50")
                for cycle in cycles:
                    self.try_advance(str(cycle['id']),now)
            finally:
                execute(guard,'SELECT pg_advisory_unlock(823903)')

    def resume_host(self,actor,host_id,command_id=None):
        """Continue persisted cycles when their browser host reports/polls, without Redis."""
        from backend.app.browser_service import BrowserService
        with self.engine.begin() as c:
            actor=self.service.fresh_actor(c,actor)
            BrowserService(self.service).owned_host(c,actor,identifier(host_id))
            cycles=rows(c,'''SELECT DISTINCT cy.id,cy.slot FROM agent_cycles cy
                JOIN browser_commands b ON b.workspace_id=cy.workspace_id AND b.channel_store_id=cy.channel_store_id
                  AND cy.commands @> jsonb_build_object(replace(b.kind,'agent.collect_',''),b.id::text)
                JOIN chrome_profiles p ON p.id=b.chrome_profile_id
                WHERE cy.workspace_id=:ws AND p.host_id=:host AND cy.state IN ('pending','running')
                  AND b.status IN ('succeeded','failed','cancelled')
                  AND (CAST(:command AS uuid) IS NULL OR b.id=CAST(:command AS uuid))
                ORDER BY cy.slot LIMIT 20''',ws=actor['workspace_id'],host=host_id,command=command_id)
        for cycle in cycles:self.try_advance(str(cycle['id']),datetime.now(timezone.utc))
        from backend.app.promotion_execution import PromotionExecution
        PromotionExecution(self).tick(host_id,actor)

    def advance(self,cycle_id,now):
        # Serialize API-triggered dispatch with the scheduler for this cycle.
        with self.engine.connect() as guard:
            key='agent-cycle:'+cycle_id
            if not one(guard,'SELECT pg_try_advisory_lock(hashtextextended(:key,0)) AS ok',key=key)['ok']:return
            try:self._advance(cycle_id,now)
            finally:execute(guard,'SELECT pg_advisory_unlock(hashtextextended(:key,0))',key=key)

    def _advance(self,cycle_id,now):
        from backend.app.browser_service import BrowserService
        with self.engine.begin() as c:
            BrowserService(self.service).expire(c)
            cycle=one(c,'SELECT * FROM agent_cycles WHERE id=:id',id=cycle_id)
            if not cycle or cycle['state'] not in ('pending','running'): return
            actor=one(c,'SELECT id,workspace_id,role FROM members WHERE id=:id AND active',id=cycle['requested_by'])
            if not actor:
                execute(c,"UPDATE agent_cycles SET state='cancelled',error_code='REQUESTER_DISABLED' WHERE id=:id",id=cycle_id);return
            a,channel,config=self.agent(c,actor,str(cycle['agent_id']),True)
            if a['current_version']!=cycle['config_version']:
                execute(c,"UPDATE agent_cycles SET state='cancelled',error_code='CONFIG_CHANGED' WHERE id=:id",id=cycle_id);return
            tz=one(c,'SELECT timezone FROM physical_stores WHERE id=:id',id=channel['physical_store_id'])['timezone']
            commands=cycle['commands']
            datasets=['traffic','promo'] if cycle['kind']=='traffic_halfhour' else ['products'] if cycle['kind']=='inventory_daily' else ['orders'] if cycle['kind']=='orders_daily' else []
            stale=cycle['kind']=='traffic_halfhour' and now-cycle['slot']>timedelta(minutes=10)
            if cycle['kind']!='traffic_halfhour' and cycle['slot'].astimezone(ZoneInfo(tz)).date()!=now.astimezone(ZoneInfo(tz)).date():
                stale=True
            if cycle['trigger_source']=='manual':stale=now-cycle['created_at']>timedelta(minutes=30)
            if cycle['kind']=='orders_daily':
                # A 23:50 scan may finish after midnight; its task date stays fixed.
                stale=now-cycle['created_at']>timedelta(minutes=60)
            if stale:
                self.finish(c,cycle,a,channel,tz,now,missed=True);return
            for dataset in datasets:
                if dataset not in commands: break
                command=one(c,'SELECT status FROM browser_commands WHERE id=:id',id=commands[dataset])
                if command['status'] in ('queued','running'): return
            else:
                self.finish(c,cycle,a,channel,tz,now);return
        key=str(uuid5(NAMESPACE_URL,cycle_id+':'+dataset))
        command=BrowserService(self.service).agent_command(actor,str(a['id']),dataset,key,expected_config_version=cycle['config_version'],
                    **({'collection_date':cycle['slot'].astimezone(ZoneInfo(tz)).date().isoformat()} if dataset=='orders' else {}))
        with self.engine.begin() as c:
            commands[dataset]=str(command['id'])
            execute(c,"UPDATE agent_cycles SET state='running',commands=CAST(:commands AS jsonb),error_code=NULL WHERE id=:id",id=cycle_id,commands=json.dumps(commands))

    def finish(self,c,cycle,a,channel,tz,now,missed=False):
        if one(c,'SELECT id FROM agent_reports WHERE cycle_id=:id',id=cycle['id']): return
        if cycle['kind']=='orders_daily':
            command=cycle['commands'].get('orders')
            snapshot=one(c,'SELECT snapshot FROM collection_snapshots WHERE command_id=:id AND workspace_id=:ws AND channel_store_id=:store',
                         id=command,ws=cycle['workspace_id'],store=channel['id']) if command else None
            if snapshot:
                value=snapshot['snapshot'];m=value['metrics']
                content={'quality':value['quality'],'order_days':[{'date':d['date'],'orders':d.get('total',len(d.get('orders',[]))),
                    'items':d.get('item_count',sum(len(o['items']) for o in d.get('orders',[]))),'invalid':d.get('invalid_count',len(d.get('cancelled_sequences',[])))} for d in m['days']],
                    'order_errors':m['errors'],'message':'当日订单已覆盖保存，同店当天仅保留最新一次完整数据。'}
            else:content={'quality':'missing','message':'订单采集未完成，原订单数据未修改。'}
        elif cycle['kind']=='inventory_daily':
            command=cycle['commands'].get('products')
            snapshot=one(c,'SELECT * FROM collection_snapshots WHERE command_id=:id',id=command) if command else None
            if snapshot:
                value=snapshot['snapshot']; products=value['metrics']['products']
                previous=one(c,'''SELECT snapshot,collected_at FROM collection_snapshots WHERE channel_store_id=:store AND dataset='products'
                  AND (collected_at AT TIME ZONE :tz)::date < (:at AT TIME ZONE :tz)::date ORDER BY collected_at DESC LIMIT 1''',store=channel['id'],tz=tz,at=snapshot['collected_at'])
                prev={'date':previous['collected_at'].astimezone(ZoneInfo(tz)).date().isoformat(),
                      'by_id':{p['sku_id']:p for p in previous['snapshot']['metrics']['products']}} if previous else None
                # Legacy datetime.today semantics are preserved; current task date is the collection day.
                content={'quality':value['quality'],'summary':summarize(products),'top':top_n_by_sale(products),
                         'alerts':restock_alerts(products,prev,5,as_of=snapshot['collected_at'].astimezone(ZoneInfo(tz)).date()),'snapshot_id':str(snapshot['command_id']),
                         'notes':['库存预警沿用旧方案；月销及近期增量用于估算。']}
            else: content={'quality':'missing','message':'商品采集未完成，暂无库存建议。'}
        else:
            end=cycle['slot'] if cycle['kind']=='traffic_halfhour' else slot_at(now,tz)
            if cycle['kind']=='business_daily':
                end=end-timedelta(minutes=30) if now.minute%30<10 else end
            records=rows(c,'''SELECT s.*, EXISTS(SELECT 1 FROM agent_cycles mc WHERE mc.trigger_source='manual' AND mc.channel_store_id=s.channel_store_id AND mc.commands @> jsonb_build_object(s.dataset,s.command_id::text)) AS manual_sample FROM collection_snapshots s WHERE channel_store_id=:store AND dataset IN ('traffic','promo')
              AND collected_at>=:start AND collected_at<=:finish''',store=channel['id'],start=end-timedelta(days=8),finish=now if cycle['trigger_source']=='manual' else end+timedelta(minutes=10))
            if cycle['kind']=='traffic_halfhour' and cycle['trigger_source']=='automatic':
                from backend.app.manual_operations import automatic_report
                previous_cycle=one(c,"""SELECT id,commands FROM agent_cycles
                  WHERE workspace_id=:ws AND channel_store_id=:store AND kind='traffic_halfhour'
                    AND trigger_source='automatic' AND slot<:slot
                  ORDER BY slot DESC LIMIT 1""",ws=cycle['workspace_id'],store=channel['id'],slot=cycle['slot'])
                content=automatic_report(records,cycle,previous_cycle,now,tz)
            elif cycle['trigger_source']=='manual':
                from backend.app.manual_operations import manual_report
                content=manual_report(records,cycle,now,tz)
            else:content=traffic_report(records,end,tz)
            if cycle['kind']=='business_daily':
                content['notes'].append('日经营总结使用截至报告时间已采集的日累计值；未另行采集营业额或订单明细。')
        if missed:
            content['quality']='partial' if content.get('datasets') else 'missing'
            content.setdefault('notes',[]).append('计划窗口已过期，缺失数据未补零。')
            if content.get('table'):content['table']['quality']=content['quality']
        content['trigger_source']=cycle['trigger_source']
        content['cycle_id']=str(cycle['id'])
        from backend.app.collection_errors import report_errors
        failed_commands=rows(c,"""SELECT selected.key AS dataset,b.status,b.error_code,b.result
          FROM browser_commands b JOIN jsonb_each_text(CAST(:commands AS jsonb)) selected ON b.id::text=selected.value
          WHERE b.workspace_id=:ws AND b.channel_store_id=:store AND b.agent_id=:agent
            AND b.kind='agent.collect_' || selected.key AND b.status IN ('failed','cancelled')""",
          commands=json.dumps(cycle['commands']),ws=a['workspace_id'],store=channel['id'],agent=a['id'])
        content['collection_errors']=report_errors(failed_commands)
        proposals=[]
        if cycle['kind']=='traffic_halfhour':
            content['bid_actions']=[]
            content['workbook_state']='pending'
            bidders=rows(c,'''SELECT a.*,v.config FROM agent_instances a JOIN agent_config_versions v ON v.agent_id=a.id AND v.version=a.current_version
              WHERE a.channel_store_id=:store AND a.kind='bidder' AND a.lifecycle<>'archived' AND v.config->>'enabled'='true' ''',store=channel['id'])
            for bidder in bidders:
                from backend.app.promotion_execution import history
                state=history(c,channel['id'],now,tz)
                decision=bid_decision(configuration('bidder',bidder['config']),content,now,state['last_action'],state['daily_count'])
                decision.update(executable=decision['operation'] in ('increase','decrease'),execution_status='suggested')
                content['bid_actions'].append(decision);proposals.append((bidder,decision))
        if cycle['kind']=='traffic_halfhour':
            content['broadcast_text']=report_text(channel['name'],{'kind':cycle['kind'],'content':content})
        report=one(c,'''INSERT INTO agent_reports(id,workspace_id,channel_store_id,agent_id,cycle_id,kind,slot,content)
          VALUES(:id,:ws,:store,:agent,:cycle,:kind,:slot,CAST(:content AS jsonb)) RETURNING *''',id=uuid4(),ws=a['workspace_id'],store=channel['id'],agent=a['id'],cycle=cycle['id'],kind=cycle['kind'],slot=cycle['slot'],content=json.dumps(content))
        for bidder,decision in proposals:
            execute(c,'''INSERT INTO promotion_proposals(id,workspace_id,channel_store_id,agent_id,report_id,config_version,decision)
              VALUES(:id,:ws,:store,:agent,:report,:v,CAST(:decision AS jsonb)) ON CONFLICT DO NOTHING''',id=uuid4(),ws=a['workspace_id'],store=channel['id'],agent=bidder['id'],report=report['id'],v=bidder['current_version'],decision=json.dumps(decision))
        execute(c,'UPDATE agent_cycles SET state=:state WHERE id=:id',id=cycle['id'],state='missed' if missed or (cycle['kind']=='orders_daily' and content['quality']=='missing') else 'complete')
        targets=rows(c,'''SELECT t.*,v.config,v.version AS manager_version,v.created_by AS owner FROM notification_targets t
          JOIN agent_instances a ON a.id=t.agent_id JOIN agent_config_versions v ON v.agent_id=a.id AND v.version=a.current_version
          WHERE t.channel_store_id=:store AND t.enabled AND a.lifecycle<>'archived' AND v.config->>'enabled'='true' ''',store=channel['id'])
        for target in targets:
            if not missed and cycle['trigger_source']=='automatic' and cycle['kind'] in target['config'].get('subscriptions',[]):
                allowed=in_broadcast_window(target['config'],report['slot'],tz) and in_broadcast_window(target['config'],now,tz)
                self.delivery(c,target,report,target['owner'],True,target['manager_version'],None if allowed else 'OUTSIDE_BROADCAST_WINDOW')

    def sync_workbooks(self):
        """Materialize committed tables before deliveries; failure retries without re-collecting."""
        from backend.app.collection_export import export_workbook
        from backend.app.datasets import DatasetError
        with self.engine.connect() as c:
            pending=rows(c,"""SELECT r.id,r.channel_store_id,r.workspace_id,cy.requested_by FROM agent_reports r
                JOIN agent_cycles cy ON cy.id=r.cycle_id WHERE r.kind='traffic_halfhour' AND r.content ? 'table'
                AND coalesce(r.content->>'workbook_state','pending')<>'saved' ORDER BY r.slot LIMIT 100""")
        groups={}
        for report in pending:groups.setdefault((str(report['channel_store_id']),str(report['requested_by'])),[]).append(report)
        for (store,owner),reports in groups.items():
            state='saved'
            try:
                with self.engine.connect() as c:
                    actor=one(c,'SELECT id,workspace_id,role FROM members WHERE id=:id AND active',id=owner)
                if not actor:raise DomainError('REQUESTER_DISABLED','报告发起人已停用',409)
                export_workbook(self.service,actor,store,self.data_root)
            except (DomainError,DatasetError,OSError,ValueError):
                state='failed'
            with self.engine.begin() as c:
                for report in reports:
                    execute(c,"UPDATE agent_reports SET content=jsonb_set(content,'{workbook_state}',CAST(:state AS jsonb)) WHERE id=:id",
                            state=json.dumps(state),id=report['id'])

    def pending_deliveries(self):
        self.sync_workbooks()
        with self.engine.begin() as c:
            # A worker dying after remote delivery leaves an ambiguous outcome, never a blind resend.
            execute(c,"UPDATE agent_deliveries SET status='unknown',error_code='WORKER_INTERRUPTED' WHERE status='sending' AND updated_at<now()-interval '2 minutes'")
            execute(c,"UPDATE agent_deliveries SET status='pending' WHERE status='failed' AND automatic AND attempts<3 AND next_attempt_at<=now() AND error_code IN ('HTTP_429','AUTH_UNAVAILABLE')")
            return [str(x['id']) for x in rows(c,"SELECT id FROM agent_deliveries WHERE status='pending' AND next_attempt_at<=now() ORDER BY created_at LIMIT 100")]

    def deliver(self, delivery_id):
        with self.engine.begin() as c:
            d=one(c,"SELECT * FROM agent_deliveries WHERE id=:id AND status='pending' FOR UPDATE SKIP LOCKED",id=delivery_id)
            if not d: return
            target=one(c,'SELECT * FROM notification_targets WHERE id=:id FOR UPDATE',id=d['target_id'])
            actor=one(c,'SELECT id,workspace_id,role FROM members WHERE id=:id AND active',id=d['requested_by'])
            try:
                if not actor or not target['enabled'] or target['version']!=d['target_version']: raise DomainError('TARGET_CHANGED','目标失效')
                a,channel,config=self.agent(c,actor,str(target['agent_id']),True)
                report=one(c,'SELECT * FROM agent_reports WHERE id=:id AND channel_store_id=:store',id=d['report_id'],store=channel['id'])
                if not report: raise DomainError('REPORT_MISMATCH','报告归属失效')
                if d['automatic'] and (not config['config'].get('enabled') or config['version']!=d['manager_version']
                                       or report['kind'] not in config['config'].get('subscriptions',[])):
                    raise DomainError('SUBSCRIPTION_CHANGED','播报订阅已变更')
                if d['automatic']:
                    tz=one(c,'SELECT timezone FROM physical_stores WHERE id=:id',id=channel['physical_store_id'])['timezone']
                    if not in_broadcast_window(config['config'],report['slot'],tz) or not in_broadcast_window(config['config'],datetime.now(timezone.utc),tz):
                        raise DomainError('OUTSIDE_BROADCAST_WINDOW','不在自动播报时间窗口内',409)
                if report['kind']=='traffic_halfhour' and report['content'].get('table') and report['content'].get('workbook_state')!='saved': return
                if report['kind']=='traffic_halfhour':
                    from backend.app.promotion_settlement import settle_report
                    if not settle_report(c,report,self.service):
                        execute(c,"""UPDATE agent_deliveries SET error_code='WAITING_BID_RESULT',
                            next_attempt_at=now()+interval '5 seconds',updated_at=now() WHERE id=:id""",id=d['id'])
                        return
                    from backend.app.bid_presentation import delivery_bid_actions
                    report=delivery_bid_actions(c,report)
                secret=self.vault.decrypt(target['secret_cipher'])
            except DomainError as exc:
                execute(c,"UPDATE agent_deliveries SET status='skipped',error_code=:code WHERE id=:id",id=d['id'],code=exc.code);return
            execute(c,"UPDATE agent_deliveries SET status='sending',error_code=NULL,attempts=attempts+1,updated_at=now() WHERE id=:id",id=d['id'])
        status,error=send(secret,report_text(channel['name'],report),d['id'])
        with self.engine.begin() as c:
            execute(c,"UPDATE agent_deliveries SET status=:status,error_code=:error,updated_at=now(),next_attempt_at=now()+(power(2,attempts)*30*interval '1 second') WHERE id=:id AND status='sending'",id=d['id'],status=status,error=error)
