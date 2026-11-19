"""Read-only verification of the two requested stores; never prints credentials."""
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
PROBE=r'''
import json
from sqlalchemy import create_engine,text
from backend.app.settings import Settings
from backend.app.datasets import dataset_directory
settings=Settings.from_env()
engine=create_engine(settings.database_url)
output={}
with engine.connect() as c:
    c.exec_driver_sql('SET TRANSACTION READ ONLY')
    def query(sql,**params):return [dict(row) for row in c.execute(text(sql),params).mappings()]
    stores=query("""SELECT s.id,s.workspace_id,s.name,s.external_store_id,s.archived,
        p.name AS physical_store,p.archived AS physical_archived
        FROM channel_stores s JOIN physical_stores p ON p.id=s.physical_store_id
        WHERE s.platform='meituan' AND
          (s.name LIKE :yi OR s.name LIKE :cq OR p.name LIKE :yi OR p.name LIKE :cq)
        ORDER BY s.name""",yi='%柴小囤%',cq='%1314%')
    output['stores']=stores
    for store in stores:
        params={'ws':store['workspace_id'],'store':store['id']}
        store['agents']=query('SELECT id,kind,current_version,lifecycle FROM agent_instances WHERE workspace_id=:ws AND channel_store_id=:store ORDER BY kind',**params)
        store['bindings']=query("""SELECT b.cookie_id,bs.chrome_profile_id,cp.host_id,cp.source_directory,cp.name AS profile_name,bs.status
            FROM active_session_bindings b JOIN browser_sessions bs ON bs.cookie_id=b.cookie_id
            JOIN chrome_profiles cp ON cp.id=bs.chrome_profile_id
            WHERE b.workspace_id=:ws AND b.channel_store_id=:store""",**params)
        store['counts']={table:query('SELECT count(*) AS n FROM '+table+' WHERE workspace_id=:ws AND channel_store_id=:store',**params)[0]['n']
            for table in ('collection_snapshots','agent_cycles','agent_reports','promotion_proposals','agent_deliveries','notification_targets','browser_commands','job_runs')}
        store['snapshots']=query("""SELECT dataset,count(*) AS count,max(collected_at) AS latest,
            count(*) FILTER(WHERE snapshot->>'observed_store_id' IS DISTINCT FROM :external) AS identity_mismatches
            FROM collection_snapshots WHERE workspace_id=:ws AND channel_store_id=:store GROUP BY dataset""",**params,external=store['external_store_id'])
        store['cross_store_links']={}
        for table,joins,predicate in [
          ('collection_snapshots','JOIN browser_commands b ON b.id=x.command_id JOIN agent_instances a ON a.id=x.agent_id',
           '(b.workspace_id,b.channel_store_id) IS DISTINCT FROM (x.workspace_id,x.channel_store_id) OR (a.workspace_id,a.channel_store_id) IS DISTINCT FROM (x.workspace_id,x.channel_store_id)'),
          ('agent_cycles','JOIN agent_instances a ON a.id=x.agent_id',
           '(a.workspace_id,a.channel_store_id) IS DISTINCT FROM (x.workspace_id,x.channel_store_id)'),
          ('agent_reports','JOIN agent_instances a ON a.id=x.agent_id LEFT JOIN agent_cycles cy ON cy.id=x.cycle_id',
           '(a.workspace_id,a.channel_store_id) IS DISTINCT FROM (x.workspace_id,x.channel_store_id) OR (cy.id IS NOT NULL AND (cy.workspace_id,cy.channel_store_id) IS DISTINCT FROM (x.workspace_id,x.channel_store_id))'),
          ('promotion_proposals','JOIN agent_reports r ON r.id=x.report_id JOIN agent_instances a ON a.id=x.agent_id LEFT JOIN browser_commands b ON b.id=x.command_id',
           '(r.workspace_id,r.channel_store_id) IS DISTINCT FROM (x.workspace_id,x.channel_store_id) OR (a.workspace_id,a.channel_store_id) IS DISTINCT FROM (x.workspace_id,x.channel_store_id) OR (b.id IS NOT NULL AND (b.workspace_id,b.channel_store_id) IS DISTINCT FROM (x.workspace_id,x.channel_store_id))'),
          ('agent_deliveries','JOIN agent_reports r ON r.id=x.report_id JOIN notification_targets t ON t.id=x.target_id',
           '(r.workspace_id,r.channel_store_id) IS DISTINCT FROM (x.workspace_id,x.channel_store_id) OR (t.workspace_id,t.channel_store_id) IS DISTINCT FROM (x.workspace_id,x.channel_store_id)')]:
            store['cross_store_links'][table]=query('SELECT count(*) AS n FROM '+table+' x '+joins+
                ' WHERE x.workspace_id=:ws AND x.channel_store_id=:store AND ('+predicate+')',**params)[0]['n']
        store['cross_store_links']['cycle_commands']=query("""SELECT count(*) AS n FROM agent_cycles cy
            CROSS JOIN LATERAL jsonb_each_text(cy.commands) ref JOIN browser_commands b ON b.id::text=ref.value
            WHERE cy.workspace_id=:ws AND cy.channel_store_id=:store
              AND (b.workspace_id,b.channel_store_id) IS DISTINCT FROM (cy.workspace_id,cy.channel_store_id)""",**params)[0]['n']
        store['cross_store_links']['report_snapshot_references']=query("""SELECT count(*) AS n FROM agent_reports r
            CROSS JOIN LATERAL jsonb_each(coalesce(r.content->'datasets','{}')) ds
            CROSS JOIN LATERAL (SELECT ds.value->>'snapshot_id' AS id UNION ALL SELECT ds.value->>'previous_snapshot_id'
                UNION ALL SELECT ds.value->'baseline_ids'->>'yesterday' UNION ALL SELECT ds.value->'baseline_ids'->>'last_week') ref
            JOIN collection_snapshots s ON s.command_id::text=ref.id
            WHERE r.workspace_id=:ws AND r.channel_store_id=:store
              AND (s.workspace_id,s.channel_store_id) IS DISTINCT FROM (r.workspace_id,r.channel_store_id)""",**params)[0]['n']
        path=dataset_directory(settings.data_root,store['workspace_id'],store['id'])/'meituan_data.xlsx'
        store['workbook']={'path':str(path),'exists':path.is_file()}
    active=[s for s in stores if not s['archived'] and not s['physical_archived']]
    reasons=[]
    if len(active)!=2:reasons.append('必须核对恰好两家在用目标门店，当前匹配数量为 '+str(len(active)))
    if any(not s['external_store_id'] for s in active):reasons.append('存在尚未填写美团门店 ID 的门店')
    if len({s['external_store_id'] for s in active})!=len(active):reasons.append('目标门店使用相同的美团门店 ID')
    sources=[(str(b['host_id']),b['source_directory']) for s in active for b in s['bindings'] if b['source_directory']]
    if len(set(sources))!=len(sources):reasons.append('目标门店同时绑定同一主机的同一 Chrome 资料')
    if any(len(s['bindings'])!=1 for s in active):reasons.append('存在未绑定或绑定数量异常的门店')
    if any(sum(s['cross_store_links'].values()) or any(row['identity_mismatches'] for row in s['snapshots']) for s in stores):
        reasons.append('发现不一致的门店引用或采集身份，需检查明细')
    output['findings']=reasons
    output['result']='needs_review' if reasons else 'stored_ownership_checks_passed'
    output['limit']='检查存储归属及已记录的采集身份，不代表已现场验证商家页面内容；没有采集记录的门店无法验证采集结果。'
print(json.dumps(output,ensure_ascii=False,indent=2,default=str))
'''


def main():
    try:
        result=subprocess.run(['docker','compose','exec','-T','web','python','-'],input=PROBE,
                              text=True,capture_output=True,cwd=ROOT,timeout=45)
    except (OSError,subprocess.TimeoutExpired):
        print('未能执行门店隔离检查，尚未核实运行数据。');return 1
    if result.returncode:
        print('无法读取运行数据库，请检查 Docker 访问权限及工作台状态；不能据此认定两店数据已核验通过。');return 1
    report=json.loads(result.stdout)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    directory=ROOT/'.local'/'diagnostics';directory.mkdir(parents=True,exist_ok=True)
    (directory/'store-isolation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    return 0 if report['result']=='stored_ownership_checks_passed' else 2


if __name__=='__main__':sys.exit(main())
