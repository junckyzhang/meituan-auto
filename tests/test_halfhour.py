import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timedelta,timezone
from uuid import uuid4
from openpyxl import Workbook,load_workbook
from backend.app.agent_policy import traffic_report
from backend.app.collection_export import write_workbook
from backend.app.datasets import source_schema,inspect_dataset,dataset_directory
from backend.app.halfhour import TABLE_SHEET,TABLE_COLUMNS
from backend.app.notifications import report_text
from backend.app.domain import DomainError


def sample():
    end=datetime.fromisoformat('2026-08-12T22:30:00+08:00');records=[]
    for days,old,new in [(0,(553,73,23),(576,77,23)),(1,(550,72,20),(571,75,21)),(7,(548,71,18),(566,74,20))]:
        for minutes,counts in [(-30,old),(0,new)]:
            at=end-timedelta(days=days)+timedelta(minutes=minutes)
            traffic=dict(zip(('poi_view_uv','poi_enter_uv','poi_ord_uv'),counts))
            if days==0:
                traffic.update(poi_view_enter_rate=13.20 if minutes else 13.37,poi_enter_ord_rate=31.51 if minutes else 29.87)
            promo={'ad_cost':48.02 if minutes else 53.35,'ad_show':316 if minutes else 362,'ad_click':34 if minutes else 37,
                   'ad_bid':1.7,'ad_orient_product':.2,'ad_orient_other':.3,'ad_final_bid_range':'0.5-3.2'}
            for dataset,metrics in [('traffic',traffic),('promo',promo)]:
                snapshot={'dataset':dataset,'collected_at':at.isoformat(),'metrics':metrics,'quality':'complete'}
                records.append({'dataset':dataset,'collected_at':at,'command_id':str(uuid4()),'snapshot':snapshot})
    return end,records

class HalfhourTests(unittest.TestCase):
    def test_cumulative_entry_cost_recomputes_from_counts_and_preserves_zero(self):
        for clicks,cost,expected in [(37,53.35,.69),(0,5,0),(5,0,0),(0,0,0),(None,5,None),(5,None,None)]:
            end,records=sample()
            for record in records:
                if record['dataset']=='promo' and record['collected_at']==end:
                    record['snapshot']['metrics'].update(ad_click=clicks,ad_cost=cost,ad_cost_per_click=99)
            content=traffic_report(records,end,'Asia/Shanghai')
            self.assertEqual(content['table']['ad_cost_per_click'],expected)
            self.assertEqual(content['cumulative_cost_formula'],'entries_per_spend')
            if expected==0:
                text=report_text('店',{'kind':'traffic_halfhour','content':content})
                self.assertIn('累计 0.00 人/元',text)
        end,records=sample();content=traffic_report(records,end,'Asia/Shanghai')
        from backend.app.collection_export import table_source_rows
        self.assertEqual(dict(table_source_rows(content['table']))['推广数据']['ad_cost_per_click'],.69)
        # Saved reports without the new marker retain their original units.
        content.pop('cumulative_cost_formula')
        self.assertIn('元/人',report_text('店',{'kind':'traffic_halfhour','content':content}))

    def test_broadcast_bid_section_is_short_and_shows_actual_failure(self):
        end,records=sample();content=traffic_report(records,end,'Asia/Shanghai')
        content['notes'].extend(['以上为本次分析建议，实际执行状态及保存后的金额请查看工作台投手执行记录。',
                                '当前值使用本轮任务的采集结果，时段基数为同一天上一条有效采集记录。'])
        content['bid_actions']=[{'operation':'hold','reason':'within_target'}]
        text=report_text('店',{'kind':'traffic_halfhour','content':content})
        self.assertEqual(text.split('── 自动调价 ──\n')[1],'投放无异常')
        for note in content['notes']:self.assertNotIn(note,text)
        content['table']['quality']='partial'
        content['bid_actions']=[{'operation':'decrease','execution_status':'failed','execution_error':'PROMOTION_FRAME_NOT_FOUND'}]
        self.assertEqual(report_text('店',{'kind':'traffic_halfhour','content':content}).split('── 自动调价 ──\n')[1],
                         '调价失败：未找到推广操作页面')
        content['bid_actions']=[{'operation':'decrease','reason':'conversion_below_target','before':2,'target':1.9,
                                'execution_status':'succeeded','execution_result':{'before':1.7,'after':1.6}}]
        summary=report_text('店',{'kind':'traffic_halfhour','content':content}).split('── 自动调价 ──\n')[1]
        self.assertEqual(summary,'已降价：1.70 → 1.60 元。进店转化率低于策略阈值。'.replace('策略阈值','阈值'))
        self.assertNotIn('建议',summary)

    def test_interval_cost_formulas_zero_inputs_and_missing_data(self):
        for clicks,cost,orders,per_entry,per_order in [(4,2,1,2,2),(0,2,1,0,2),(4,0,1,0,0),(4,2,0,2,0),(0,0,0,0,0)]:
            end,records=sample()
            for r in records:
                if r['collected_at']!=end:continue
                if r['dataset']=='promo':r['snapshot']['metrics'].update(ad_click=34+clicks,ad_cost=48.02+cost)
                else:r['snapshot']['metrics'].update(poi_ord_uv=23+orders)
            content=traffic_report(records,end,'Asia/Shanghai');row=content['table']
            self.assertEqual(row['ad_cost_per_click_interval'],per_entry)
            self.assertEqual(row['ad_order_roi_interval'],per_order)
            self.assertAlmostEqual(row['ad_cost_per_click'],round((34+clicks)/(48.02+cost),2))
            self.assertEqual(content['datasets']['promo']['interval']['cpc'],per_entry)
            text=report_text('店',{'kind':'traffic_halfhour','content':content})
            if per_entry==0:self.assertIn('人均进店成本　时段 0.00 ➡️ 人/元',text)
            if per_order==0:self.assertIn('单均成本(元/单)　时段 0.00 ➡️',text)
        end,records=sample()
        records=[r for r in records if r['collected_at']!=end-timedelta(minutes=30)]
        content=traffic_report(records,end,'Asia/Shanghai')
        self.assertIsNone(content['table']['ad_cost_per_click_interval'])
        self.assertIsNone(content['table']['ad_order_roi_interval'])

    def test_utc_database_times_and_old_reports_render_in_store_timezone(self):
        for hour in (13,0):
            end,records=sample();local_end=end.replace(hour=hour)
            shift=local_end-end
            records=[dict(r,collected_at=(r['collected_at']+shift).astimezone(timezone.utc)) for r in records]
            content=traffic_report(records,local_end.astimezone(timezone.utc),'Asia/Shanghai')
            self.assertEqual(content['window_end'],local_end.isoformat())
            self.assertEqual(content['window_start'],(local_end-timedelta(minutes=30)).isoformat())
            # Previously persisted reports mixed UTC end with naive local table start.
            content['window_end']=local_end.astimezone(timezone.utc).isoformat()
            for source in ('automatic','manual'):
                content['trigger_source']=source
                text=report_text('测试店',{'kind':'traffic_halfhour','content':content})
                suffix=':00' if source=='manual' else ''
                self.assertIn(f'2026-08-12 {hour:02}:30'+suffix,text)
                self.assertEqual(text.count(f'窗口：{hour:02}:00{suffix} → {hour:02}:30{suffix}'),2)

    def test_example_values_comparisons_and_rendering(self):
        end,records=sample();content=traffic_report(records,end,'Asia/Shanghai');row=content['table']
        expected={'poi_view_uv_interval':23,'poi_enter_uv_interval':4,'poi_ord_uv_interval':0,
                  'poi_view_uv_interval_yesterday':2,'poi_view_uv_interval_last_week':5,
                  'poi_view_uv_yesterday':5,'poi_view_uv_last_week':10,
                  'poi_enter_uv_interval_yesterday':1,'poi_enter_uv_interval_last_week':1,
                  'poi_ord_uv_interval_yesterday':-1,'poi_ord_uv_interval_last_week':-2,
                  'poi_view_enter_rate_interval':17.39,'poi_view_enter_rate_delta':.17,
                  'poi_enter_ord_rate_interval':0,'poi_enter_ord_rate_delta':-1.64,
                  'ad_cost_interval':5.33,'ad_show_interval':46,'ad_click_interval':3,
                  'paid_traffic_share':200,'paid_entry_share':75,'ad_click_rate_interval':6.52,
                  'ad_click_rate':10.22,'ad_click_rate_delta':-.54,'ad_cost_per_click_interval':.56,
                  'ad_cost_per_click':.69,'ad_cost_per_click_delta':-.02,'ad_order_roi':2.32,
                  'ad_order_roi_interval':0}
        for key,value in expected.items():self.assertEqual(row[key],value,key)
        self.assertEqual(set(row),set(TABLE_COLUMNS))
        text=report_text('测试店',{'kind':'traffic_halfhour','content':content})
        for fragment in ('📊 美团半小时报告 · 2026-08-12 22:30','窗口：22:00 → 22:30','付费流量占比 200.00%','付费进店占比 75.00%',
                         '时段 +0.56','同比昨日 +2 📈','同比7日前 +5 📈','暂无调价评估','个百分点'):
            self.assertIn(fragment,text)
        # The example's cost increment must follow actual source values, not copied text.
        self.assertEqual(row['ad_order_roi_delta'],.23)
        content['bid_actions']=[{'operation':'decrease','reason':'cpc_above_limit','before':1.7,'target':1.6}]
        text=report_text('测试店',{'kind':'traffic_halfhour','content':content})
        self.assertIn('本次未执行调价',text);self.assertNotIn('建议',text);self.assertNotIn('出价调整：',text);self.assertNotIn('以上为本次分析建议',text)

    def test_zero_denominators_missing_samples_revisions_and_midnight(self):
        end,records=sample()
        for r in records:
            if r['dataset']=='traffic' and r['collected_at']==end:
                r['snapshot']['metrics'].update(poi_view_uv=553,poi_enter_uv=73)
        row=traffic_report(records,end,'Asia/Shanghai')['table']
        self.assertIsNone(row['paid_traffic_share']);self.assertIsNone(row['paid_entry_share'])
        self.assertIsNone(row['poi_view_enter_rate_interval'])
        end,records=sample();records=[r for r in records if r['collected_at']!=end-timedelta(minutes=30)]
        row=traffic_report(records,end,'Asia/Shanghai')['table']
        self.assertIsNone(row['poi_view_uv_interval']);self.assertIsNone(row['ad_order_roi_interval'])
        self.assertIsNone(row['paid_entry_share'])
        end,records=sample()
        for r in records:
            if r['collected_at']==end and r['dataset']=='promo':r['snapshot']['metrics']['ad_show']=1
        self.assertIsNone(traffic_report(records,end,'Asia/Shanghai')['table']['paid_traffic_share'])
        midnight=end.replace(hour=0,minute=0)
        shifted=[dict(r,collected_at=r['collected_at']+(midnight-end)) for r in records]
        self.assertIsNone(traffic_report(shifted,midnight,'Asia/Shanghai')['table']['poi_view_uv_interval'])

    def test_cross_source_skew_and_wrong_day_never_produce_shares(self):
        end,records=sample()
        for r in records:
            if r['dataset']=='promo':r['collected_at']+=timedelta(minutes=3)
        row=traffic_report(records,end,'Asia/Shanghai')['table']
        self.assertIsNone(row['paid_traffic_share']);self.assertIsNone(row['ad_order_roi'])
        end,records=sample();records=[r for r in records if r['collected_at'].date()!=end.date()-timedelta(days=7)]
        row=traffic_report(records,end,'Asia/Shanghai')['table']
        self.assertIsNone(row['poi_view_uv_last_week']);self.assertIsNone(row['poi_view_uv_interval_last_week'])

    def test_duplicate_slot_first_observation_is_deterministic(self):
        end,records=sample();duplicate=dict(records[2],command_id='later',collected_at=end+timedelta(minutes=1),snapshot={'metrics':{'poi_view_uv':9999}})
        expected=traffic_report(records,end,'Asia/Shanghai')['table']
        self.assertEqual(traffic_report([duplicate,*reversed(records)],end,'Asia/Shanghai')['table'],expected)

    def test_workbook_upgrade_preserves_old_rows_and_matches_broadcast_table(self):
        end,records=sample();content=traffic_report(records,end,'Asia/Shanghai');table=content['table']
        with tempfile.TemporaryDirectory() as root:
            ws,store=str(uuid4()),str(uuid4());directory=dataset_directory(root,ws,store);directory.mkdir(parents=True)
            path=directory/'meituan_data.xlsx';book=Workbook();book.remove(book.active)
            for t in source_schema()['tables']:book.create_sheet(t['sheet_name']).append(t['columns'])
            book['商品数据'].append(['old','date','sku','原商品',30,6]);book['推广数据'].append(['old','date',7])
            book.save(path);book.close()
            for _ in range(2):write_workbook(path,records,'Asia/Shanghai',[table])
            book=load_workbook(path)
            self.assertEqual(book['推广数据'].max_column,19)
            self.assertEqual(book['商品数据'].cell(2,4).value,'原商品')
            self.assertEqual(book['推广数据'].cell(2,3).value,7)
            def row(name,ts):
                headers=[c.value for c in book[name][1]]
                return next(dict(zip(headers,r)) for r in book[name].iter_rows(min_row=2,values_only=True) if r[0]==ts)
            promo=row('推广数据',table['ts']);traffic=row('流量数据',table['ts'])
            self.assertEqual(promo['paid_traffic_share'],200);self.assertEqual(promo['paid_entry_share'],75)
            self.assertEqual(promo['ad_order_roi'],2.32);self.assertEqual(traffic['delta_poi_view_uv'],23)
            self.assertEqual(traffic['prev_ts'],'2026-08-12 22:00:00')
            self.assertEqual(row(TABLE_SHEET,table['ts']),table)
            self.assertEqual(book[TABLE_SHEET].max_row,2);book.close()
            self.assertEqual(inspect_dataset(root,ws,store)['status'],'compatible')
            book=load_workbook(path);book['推广数据'].cell(1,1,'wrong');book.save(path);book.close();before=path.read_bytes()
            with self.assertRaises(DomainError):write_workbook(path,records,'Asia/Shanghai',[table])
            self.assertEqual(before,path.read_bytes())

if __name__=='__main__':unittest.main()
