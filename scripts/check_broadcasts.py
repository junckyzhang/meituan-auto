"""Read-only diagnosis of report creation, workbook projection and Feishu delivery.

Only explicit status/configuration columns are returned. No robot secrets or URLs.
"""
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
import argparse
import json
import subprocess

ROOT=Path(__file__).resolve().parents[1]
PROBE=r'''
import json,sys
from sqlalchemy import create_engine,text
from backend.app.settings import Settings
params=json.load(sys.stdin)
engine=create_engine(Settings.from_env().database_url)
with engine.connect() as c:
    c.exec_driver_sql('SET TRANSACTION READ ONLY')
    def query(sql):return [dict(row) for row in c.execute(text(sql),params).mappings()]
    output={'检查范围':params}
    output['数据库及当前时间']=query('SELECT now() AS server_time,version_num AS schema FROM alembic_version')
    output['服务心跳']=query("SELECT role,max(last_seen_at) AS last_seen_at FROM runtime_heartbeats GROUP BY role")
    output['浏览器主机心跳']=query('SELECT name,last_seen_at FROM chrome_hosts ORDER BY last_seen_at DESC')
    output['当前配置']=query("""SELECT s.name AS store,p.timezone,a.kind,a.lifecycle,a.current_version,
        v.config->>'enabled' AS enabled,v.config->'subscriptions' AS subscriptions,
        coalesce(v.config->>'broadcast_start','00:00') AS broadcast_start,
        coalesce(v.config->>'broadcast_end','00:00') AS broadcast_end,
        v.created_at AS config_changed_at,
        (SELECT count(*) FROM notification_targets t WHERE t.agent_id=a.id AND t.enabled) AS enabled_targets
        FROM agent_instances a JOIN agent_config_versions v ON v.agent_id=a.id AND v.version=a.current_version
        JOIN channel_stores s ON s.id=a.channel_store_id JOIN physical_stores p ON p.id=s.physical_store_id
        WHERE a.kind IN ('manager','analyst') ORDER BY s.name,a.kind""")
    output['当天配置变更']=query("""SELECT s.name AS store,a.kind,v.version,v.created_at,
        v.config->>'enabled' AS enabled,v.config->'subscriptions' AS subscriptions,
        v.config->>'broadcast_start' AS broadcast_start,v.config->>'broadcast_end' AS broadcast_end
        FROM agent_config_versions v JOIN agent_instances a ON a.id=v.agent_id
        JOIN channel_stores s ON s.id=a.channel_store_id
        WHERE a.kind IN ('manager','analyst') AND (v.created_at AT TIME ZONE :tz)::date=CAST(:day AS date)
        ORDER BY v.created_at LIMIT 500""")
    output['各店最近已送达']=query("""SELECT s.name AS store,t.name AS target,max(d.updated_at) AS last_sent_at
        FROM agent_deliveries d JOIN channel_stores s ON s.id=d.channel_store_id
        JOIN notification_targets t ON t.id=d.target_id WHERE d.status='sent'
        GROUP BY s.id,s.name,t.id,t.name ORDER BY s.name,t.name""")
    output['各店当天自动计划概况']=query("""SELECT s.name AS store,a.kind,
        (SELECT max(cy.slot) FROM agent_cycles cy WHERE cy.agent_id=a.id AND cy.trigger_source='automatic') AS latest_automatic_slot,
        (SELECT count(*) FROM agent_cycles cy WHERE cy.agent_id=a.id AND cy.trigger_source='automatic'
          AND (cy.slot AT TIME ZONE :tz)::date=CAST(:day AS date)
          AND (cy.slot AT TIME ZONE :tz)::time>CAST(:since AS time)) AS automatic_cycles_after_cutoff,
        (SELECT max(r.created_at) FROM agent_reports r WHERE r.agent_id=a.id) AS latest_report_created_at
        FROM agent_instances a JOIN channel_stores s ON s.id=a.channel_store_id
        WHERE a.kind='analyst' AND a.lifecycle<>'archived' ORDER BY s.name""")
    output['当天采集到发送链路']=query("""SELECT s.name AS store,cy.slot AT TIME ZONE :tz AS report_time,
        cy.trigger_source,cy.state AS cycle_state,cy.error_code AS cycle_error,
        traffic.status AS traffic_status,traffic.error_code AS traffic_error,
        promo.status AS promo_status,promo.error_code AS promo_error,
        r.id AS report_id,r.content->>'quality' AS quality,r.content->>'workbook_state' AS workbook_state,
        t.name AS target,d.id AS delivery_id,d.automatic,d.status AS delivery_status,d.error_code AS delivery_error,
        d.attempts,d.created_at AS delivery_created_at,d.updated_at AS delivery_updated_at,d.next_attempt_at,
        CASE WHEN cy.state IN ('pending','running') THEN '采集/分析任务未完成'
             WHEN cy.state IN ('missed','cancelled') THEN '采集缺失或任务取消，不自动播报'
             WHEN r.id IS NULL THEN '尚无报告'
             WHEN d.id IS NULL AND cy.trigger_source='manual' THEN '手动报告需点击立即播报'
             WHEN d.id IS NULL THEN '未创建发送任务，核对当时店长启用、订阅及机器人状态'
             WHEN d.status='pending' AND r.kind='traffic_halfhour' AND coalesce(r.content->>'workbook_state','pending')<>'saved' THEN '报告未落表，发送等待'
             WHEN d.status='pending' AND d.error_code='WAITING_BID_RESULT' THEN '等待本报告投手执行结束或确认不执行，尚未发送'
             WHEN d.status='pending' THEN '等待发送，核对 scheduler/worker/Redis'
             WHEN d.status='sending' THEN '发送中，核对发送进程是否中断'
             WHEN d.status='sent' THEN '飞书接口已确认接收'
             WHEN d.status='unknown' THEN '结果不明，不自动重发，请核对群内记录'
             ELSE '查看 delivery_error' END AS finding
        FROM agent_cycles cy JOIN channel_stores s ON s.id=cy.channel_store_id
        LEFT JOIN browser_commands traffic ON traffic.id::text=cy.commands->>'traffic'
        LEFT JOIN browser_commands promo ON promo.id::text=cy.commands->>'promo'
        LEFT JOIN agent_reports r ON r.cycle_id=cy.id
        LEFT JOIN agent_deliveries d ON d.report_id=r.id LEFT JOIN notification_targets t ON t.id=d.target_id
        WHERE (cy.slot AT TIME ZONE :tz)::date=CAST(:day AS date)
          AND (cy.slot AT TIME ZONE :tz)::time>=CAST(:since AS time)
        ORDER BY cy.slot,s.name,d.created_at LIMIT 1000""")
    output['当天全部发送记录']=query("""SELECT s.name AS store,t.name AS target,r.kind,r.slot,
        d.id,d.status,d.error_code,d.automatic,d.attempts,d.created_at,d.updated_at,
        r.content->>'workbook_state' AS workbook_state
        FROM agent_deliveries d JOIN notification_targets t ON t.id=d.target_id
        JOIN agent_reports r ON r.id=d.report_id JOIN channel_stores s ON s.id=d.channel_store_id
        WHERE (d.created_at AT TIME ZONE :tz)::date=CAST(:day AS date)
        ORDER BY d.created_at LIMIT 1000""")
    output['当天报告投手最终状态']=query("""SELECT s.name AS store,p.report_id,p.id AS proposal_id,p.status,
        p.decision->>'operation' AS operation,p.decision->>'non_execution_reason' AS non_execution_reason,
        b.id AS command_id,b.status AS execution_status,b.error_code,b.write_started_at,b.finished_at,
        b.result->'promotion_result' AS verified_result
        FROM promotion_proposals p JOIN channel_stores s ON s.id=p.channel_store_id
        JOIN agent_reports r ON r.id=p.report_id
        LEFT JOIN browser_commands b ON b.id=p.command_id
        WHERE (r.slot AT TIME ZONE :tz)::date=CAST(:day AS date)
        ORDER BY r.slot,p.created_at LIMIT 1000""")
try:
    from redis import Redis
    Redis.from_url(Settings.from_env().redis_url,socket_connect_timeout=2,socket_timeout=2).ping()
    output['Redis']='可连接'
except Exception as exc:output['Redis']='连接失败：'+type(exc).__name__
print(json.dumps(output,ensure_ascii=False,indent=2,default=str))
'''


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--date',default=datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat())
    parser.add_argument('--since',default='08:30');args=parser.parse_args()
    datetime.strptime(args.date,'%Y-%m-%d');datetime.strptime(args.since,'%H:%M')
    params={'day':args.date,'since':args.since,'tz':'Asia/Shanghai'}
    try:
        result=subprocess.run(['docker','compose','exec','-T','web','python','-c',PROBE],
                              input=json.dumps(params),text=True,capture_output=True,cwd=ROOT,timeout=30)
    except (OSError,subprocess.TimeoutExpired):
        print('无法执行播报检查，请检查 Docker Desktop 和工作台运行状态。');return 1
    if result.returncode:
        print('无法读取运行数据库。请检查 Docker 访问权限、工作台容器和数据库迁移；尚不能判断未播报原因。');return 1
    # Save only the explicitly selected, credential-free columns from this probe.
    report=json.loads(result.stdout)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    destination=ROOT/'.local'/'diagnostics'/('broadcast-'+args.date+'.json')
    destination.parent.mkdir(parents=True,exist_ok=True)
    destination.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print('诊断结果已保存：'+str(destination))
    return 0


if __name__=='__main__':raise SystemExit(main())
