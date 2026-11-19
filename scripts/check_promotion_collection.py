"""Read-only diagnostics: promotion collection, report baselines and bid execution.

Run from the project: python3 scripts/check_promotion_collection.py
Only whitelisted metrics/statuses are printed; no credentials or merchant URLs.
"""
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
PROBE=r'''
import json
from sqlalchemy import create_engine,text
from backend.app.settings import Settings
engine=create_engine(Settings.from_env().database_url)
with engine.connect() as c:
    c.exec_driver_sql('SET TRANSACTION READ ONLY')
    cycles=[dict(r) for r in c.execute(text("""SELECT cy.id,s.name AS store,cy.trigger_source,
        cy.created_at,cy.state,cy.error_code,
        t.id AS traffic_command_id,t.status AS traffic_status,t.error_code AS traffic_error,
        p.id AS promo_command_id,p.status AS promo_status,p.error_code AS promo_error
        FROM agent_cycles cy JOIN channel_stores s ON s.id=cy.channel_store_id
        LEFT JOIN browser_commands t ON t.id::text=cy.commands->>'traffic'
          AND t.workspace_id=cy.workspace_id AND t.channel_store_id=cy.channel_store_id
        LEFT JOIN browser_commands p ON p.id::text=cy.commands->>'promo'
          AND p.workspace_id=cy.workspace_id AND p.channel_store_id=cy.channel_store_id
        WHERE cy.kind='traffic_halfhour' ORDER BY cy.created_at DESC LIMIT 10""")).mappings()]
    tasks=[dict(r) for r in c.execute(text("""SELECT b.id,s.name AS store,b.status,b.error_code,b.created_at,b.finished_at
        FROM browser_commands b JOIN channel_stores s ON s.id=b.channel_store_id
        WHERE b.kind='agent.collect_promo' ORDER BY b.created_at DESC LIMIT 10""")).mappings()]
    samples=[dict(r) for r in c.execute(text("""SELECT s.name AS store,x.command_id,x.collected_at,
        x.snapshot->>'quality' AS quality,x.snapshot->'parts' AS parts,
        x.snapshot->'metrics'->'ad_cost' AS ad_cost,x.snapshot->'metrics'->'ad_show' AS ad_show,
        x.snapshot->'metrics'->'ad_click' AS ad_click,x.snapshot->'metrics'->'ad_bid' AS ad_bid
        FROM collection_snapshots x JOIN channel_stores s ON s.id=x.channel_store_id
        WHERE x.dataset='promo' ORDER BY x.collected_at DESC LIMIT 10""")).mappings()]
    reports=[dict(r) for r in c.execute(text("""SELECT s.name AS store,r.id,r.slot,
        r.content->>'trigger_source' AS source,r.content->'datasets'->'promo'->>'status' AS promo_status,
        r.content->'datasets'->'promo'->>'snapshot_id' AS snapshot_id,
        r.content->'datasets'->'promo'->>'previous_snapshot_id' AS previous_snapshot_id,
        r.content->'datasets'->'traffic'->>'collected_at' AS traffic_end,
        r.content->'datasets'->'traffic'->>'window_start' AS traffic_start,
        r.content->'datasets'->'promo'->>'collected_at' AS promo_end,
        r.content->'datasets'->'promo'->>'window_start' AS promo_start,
        r.content->'datasets'->'promo'->'metrics'->'ad_cost'->'value' AS total_cost,
        r.content->'datasets'->'promo'->'metrics'->'ad_cost'->'interval' AS interval_cost,
        r.content->>'workbook_state' AS workbook_state
        FROM agent_reports r JOIN channel_stores s ON s.id=r.channel_store_id
        WHERE r.kind='traffic_halfhour' ORDER BY r.created_at DESC LIMIT 10""")).mappings()]
    bidders=[dict(r) for r in c.execute(text("""SELECT s.name AS store,a.id,a.current_version,
        coalesce(v.config->>'enabled','false') AS enabled,coalesce(v.config->>'mode','suggest') AS mode,
        coalesce(v.config->>'auto_budget','false') AS auto_budget
        FROM agent_instances a JOIN channel_stores s ON s.id=a.channel_store_id
        JOIN agent_config_versions v ON v.agent_id=a.id AND v.version=a.current_version
        WHERE a.kind='bidder' AND a.lifecycle<>'archived'""")).mappings()]
    proposals=[dict(r) for r in c.execute(text("""SELECT s.name AS store,p.id,p.created_at,p.status,
        p.decision->>'operation' AS operation,p.decision->>'reason' AS reason,
        p.decision->'before' AS before,p.decision->'target' AS target,p.command_id,p.report_id,
        p.decision->'window_evidence' AS window_evidence,
        b.status AS execution_status,b.error_code AS execution_error,
        p.decision->>'non_execution_reason' AS non_execution_reason,b.write_started_at,b.finished_at,
        b.result->'promotion_result' AS verified_result
        FROM promotion_proposals p JOIN channel_stores s ON s.id=p.channel_store_id
        LEFT JOIN browser_commands b ON b.id=p.command_id ORDER BY p.created_at DESC LIMIT 10""")).mappings()]
    executions=[dict(r) for r in c.execute(text("""SELECT s.name AS store,b.id,b.kind,b.created_at,b.finished_at,
        b.status,b.error_code,b.write_started_at,b.payload->>'field' AS field,
        b.payload->'target' AS target,b.result->'promotion_result' AS verified_result
        FROM browser_commands b JOIN channel_stores s ON s.id=b.channel_store_id
        WHERE b.kind IN ('agent.promotion_write','agent.promotion_read') ORDER BY b.created_at DESC LIMIT 10""")).mappings()]
print(json.dumps({'分析师流量与推广派发状态':cycles,'推广采集任务':tasks,'已入库推广快照':samples,'时段报告推广来源':reports,
    '投手自动执行配置':bidders,'投放评估及执行关联':proposals,'推广执行与读取核验':executions},ensure_ascii=False,indent=2,default=str))
'''

def main():
    try:
        result=subprocess.run(['docker','compose','exec','-T','web','python','-'],input=PROBE,
                              text=True,capture_output=True,cwd=ROOT,timeout=30)
    except (OSError,subprocess.TimeoutExpired):
        print('无法执行推广采集检查，请确认 Docker 和工作台已启动。');return 1
    if result.returncode:
        print('无法读取运行服务的推广任务和数据库，请检查 Docker 访问权限、容器状态及数据库版本。');return 1
    print(result.stdout.strip())
    print('派发判读：流量 succeeded 且 promo_command_id 为空=尚未派发推广；推广 queued=等待浏览器领取；running=浏览器执行中；failed=结合 promo_error 排查。请对照同一轮任务 ID 和时间。')
    print('判读：有快照且累计值有效=采集已入库；报告累计有效但时段为空=缺少有效连续基数；任务失败且无对应快照=本次采集未成功。')
    print('调价判读：queued=等待领取；running 且 write_started_at 为空=尚未获准保存；running 且 write_started_at 非空=已进入保存阶段但尚无最终回执；只有 succeeded 且 verified_result 有保存后金额才确认成功。failed=查看 execution_error；skipped=已确认本轮不执行，查看 non_execution_reason。PROMOTION_RESULT_UNKNOWN=任务已结束但保存结果未确认，不能认定成功。WAITING_BID_RESULT=店长等待本报告投手最终结果，未发送。')
    return 0

if __name__=='__main__':sys.exit(main())
