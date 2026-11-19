import ast
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from uuid import uuid4

from backend.app.agent_policy import configuration, comparison, slot_at, traffic_report, bid_decision
from backend.app.collection import validate_snapshot, validate_identity_evidence
from backend.app.collection_export import workbook_rows
from backend.app.domain import DomainError
from backend.app.inventory import restock_alerts, summarize, top_n_by_sale
from backend.app.notifications import target_secret, send, report_text

class AgentPolicyTests(unittest.TestCase):
    def test_configs_are_different_and_defaults_do_not_share_lists(self):
        analyst=configuration('analyst',{})
        self.assertEqual(analyst['interval_minutes'],30)
        for cfg in ({'interval_minutes':60},{'interval_minutes':True},{'products_time':'25:00'},{'subscriptions':[]}):
            with self.assertRaises(DomainError): configuration('analyst',cfg)
        one=configuration('manager',{});one['subscriptions'].clear()
        self.assertEqual(len(configuration('manager',{})['subscriptions']),4)
        for cfg in ({'mode':'invalid'},{'conversion_rate':101},{'conversion_rate':True},{'min_enter_users':1.5},{'increase_cpo':4,'decrease_cpo':3.5},{'base_bid':float('nan')},{'daily_budget':0},{'step':True},{'targeting':[{'type':'product','value':'x','premium':-1}]}):
            with self.assertRaises(DomainError): configuration('bidder',cfg)
        self.assertTrue(configuration('bidder',{'enabled':True})['enabled'])
        self.assertEqual(configuration('bidder',{'daily_budget':1000,'store_budget_cap':10})['daily_budget'],1000)

    def test_calendar_slots_and_missing_baselines(self):
        now=datetime(2026,11,16,6,47,tzinfo=timezone.utc)
        self.assertEqual(slot_at(now,'Asia/Shanghai').isoformat(),'2026-11-16T14:30:00+08:00')
        self.assertIsNone(comparison(5,0)['percent'])
        self.assertIsNone(comparison(None,5)['difference'])
        self.assertEqual(comparison(20,10)['percent'],100)

    def records(self):
        end=datetime(2026,11,16,6,30,tzinfo=timezone.utc)
        records=[]
        for days,factor in ((0,2),(1,1),(7,1)):
            for minute,cumulative in ((-30,10),(0,20)):
                at=end-timedelta(days=days)+timedelta(minutes=minute)
                for ds,metrics in [('traffic',{'poi_view_uv':cumulative*factor,'poi_enter_uv':10*factor,'poi_ord_uv':factor}),('promo',{'ad_cost':cumulative*factor,'ad_click':cumulative*factor,'ad_show':cumulative*factor*10,'ad_bid':1})]:
                    records.append({'command_id':str(uuid4()),'dataset':ds,'collected_at':at,'snapshot':{'metrics':metrics,'quality':'complete'}})
        return end,records

    def test_both_sources_have_daily_and_weekly_interval_and_cumulative_comparisons(self):
        end,records=self.records();r=traffic_report(records,end,'Asia/Shanghai')
        v=r['datasets']['traffic']['metrics']['poi_view_uv']
        self.assertEqual(v['value'],40);self.assertEqual(v['interval'],20)
        for key in ('yesterday','last_week','interval_yesterday','interval_last_week'):
            self.assertEqual(v[key]['percent'],100)
        self.assertEqual(r['datasets']['promo']['interval']['cpc'],1)

    def test_missing_slot_revision_and_midnight_never_create_fake_increment(self):
        end,records=self.records()
        records=[r for r in records if r['collected_at']!=end-timedelta(minutes=30)]
        report=traffic_report(records,end,'Asia/Shanghai')
        self.assertIsNone(report['datasets']['traffic']['metrics']['poi_view_uv']['interval'])
        end,records=self.records()
        for r in records:
            if r['dataset']=='traffic' and r['collected_at']==end:r['snapshot']['metrics']['poi_view_uv']=1
        self.assertIsNone(traffic_report(records,end,'Asia/Shanghai')['datasets']['traffic']['metrics']['poi_view_uv']['interval'])
        end=datetime(2026,11,16,16,0,tzinfo=timezone.utc)
        records=[{'command_id':'x','dataset':'traffic','collected_at':end-timedelta(minutes=m),'snapshot':{'metrics':{'poi_view_uv':100}}} for m in (0,30)]
        self.assertIsNone(traffic_report(records,end,'Asia/Shanghai')['datasets']['traffic']['metrics']['poi_view_uv']['interval'])

    def test_bid_decisions_need_fresh_samples_and_obey_limits(self):
        end,records=self.records();report=traffic_report(records,end,'Asia/Shanghai')
        cfg=configuration('bidder',{'plan_id':'plan','enabled':True})
        d=bid_decision(cfg,report,end)
        self.assertEqual(d['operation'],'decrease');self.assertEqual(d['target'],.9)
        cfg['max_cpc']=.5
        # Retained legacy CPC settings no longer replace the original conversion/CPO rule.
        self.assertEqual(bid_decision(cfg,report,end)['operation'],'decrease')
        self.assertEqual(bid_decision(cfg,report,end,last_action=end)['reason'],'cooldown')
        self.assertEqual(bid_decision(cfg,report,end,daily_count=6)['reason'],'daily_limit')
        self.assertEqual(bid_decision(cfg,report,end+timedelta(hours=2))['reason'],'stale_data')

class LegacyInventoryTests(unittest.TestCase):
    def test_old_function_and_new_function_produce_identical_results(self):
        source=Path('collect_products.py').read_text();tree=ast.parse(source)
        scope={'datetime':datetime,'Optional':Optional}
        for node in tree.body:
            if isinstance(node,ast.FunctionDef) and node.name in {'restock_alerts','summarize','top_n_by_sale'}:
                exec(compile(ast.Module(body=[node],type_ignores=[]),'legacy','exec'),scope)
        products=[{'sku_id':str(i),'name':'p'+str(i),'month_sale':sales,'stock':stock}
                  for i,(sales,stock) in enumerate([(300,50),(300,51),(0,0),(None,0),(300,None),(30,0),(15,1.5),(30,100),(300,0)])]
        prev={'date':(datetime.now().date()-timedelta(days=2)).isoformat(),'by_id':{'0':{'month_sale':200},'8':{'month_sale':400}}}
        for history in (None,prev,dict(prev,date='bad-date')):
            self.assertEqual(restock_alerts(products,history),scope['restock_alerts'](products,history))
        self.assertEqual(summarize(products),scope['summarize'](products))
        self.assertEqual(top_n_by_sale(products),scope['top_n_by_sale'](products))

class ProductSnapshotTests(unittest.TestCase):
    def snapshot(self):
        return {'dataset':'products','observed_store_id':'test','collected_at':datetime.now(timezone.utc).isoformat(),'parts':['products'],
                'metrics':{'products':[{'sku_id':'1','name':'商品','month_sale':30,'stock':3},{'sku_id':'2','name':'商品2','month_sale':0,'stock':0}], 'total':2,'pages':1,'expected_pages':1}}
    def test_identity_completeness_and_validation(self):
        value=self.snapshot()
        self.assertEqual(validate_snapshot(value,'products','test')['quality'],'complete')
        validate_identity_evidence({'method':'page_header','observed_store_id':'test','observed_at':value['collected_at'],'parts':['products']},'test','products')
        value['metrics']['total']=3
        self.assertEqual(validate_snapshot(value,'products','test')['quality'],'partial')
        for change in ('duplicate','negative','extra'):
            v=self.snapshot()
            if change=='duplicate':v['metrics']['products'][1]['sku_id']='1'
            if change=='negative':v['metrics']['products'][0]['stock']=-1
            if change=='extra':v['metrics']['cookie']='secret'
            with self.assertRaises(DomainError):validate_snapshot(v,'products','test')
    def test_export_keeps_multiple_products_in_same_slot_and_original_columns(self):
        output=list(workbook_rows([{'snapshot':self.snapshot()}],'Asia/Shanghai'))
        self.assertEqual(len(output),2)
        self.assertEqual([x[0] for x in output],['商品数据']*2)
        self.assertEqual(set(output[0][1]),{'ts','date','sku_id','name','month_sale','stock'})

class NotificationTests(unittest.TestCase):
    def test_target_credentials_trim_pasted_whitespace(self):
        url='https://open.feishu.cn/open-apis/bot/v2/hook/'+'a'*32
        source={'mode':'webhook','webhook':' '+url+'\n','signing_secret':' secret '}
        self.assertEqual(target_secret(source),{'mode':'webhook','webhook':url,'signing_secret':'secret'})
        self.assertTrue(source['webhook'].startswith(' '))
        with self.assertRaises(DomainError):
            target_secret({'mode':'app','app_id':' ','app_secret':'secret','chat_id':'chat'})

    def test_targets_reject_foreign_hosts_and_redirect_paths(self):
        url='https://open.feishu.cn/open-apis/bot/v2/hook/'+'a'*32
        target_secret({'mode':'webhook','webhook':url})
        for value in (url.replace('open.feishu.cn','127.0.0.1'),url+'?redirect=x',url.replace('https:','http:')):
            with self.assertRaises(DomainError):target_secret({'mode':'webhook','webhook':value})
    def test_timeout_is_unknown_and_not_replayed(self):
        with patch('backend.app.notifications.build_opener') as build:
            build.return_value.open.side_effect=TimeoutError()
            self.assertEqual(send({'mode':'webhook','webhook':'https://open.feishu.cn/test'},'message','id')[0],'unknown')
            self.assertEqual(build.return_value.open.call_count,1)
    def test_success_and_explicit_rejection_are_distinct(self):
        for body,expected in ((b'{"code":0}','sent'),(b'{"code":19021}','failed')):
            with patch('backend.app.notifications.build_opener') as build:
                build.return_value.open.return_value.__enter__.return_value.read.return_value=body
                self.assertEqual(send({'mode':'webhook','webhook':'https://open.feishu.cn/test'},'message','id')[0],expected)
    def test_report_keeps_missing_data_visible_and_includes_store(self):
        text=report_text('测试店',{'kind':'traffic_halfhour','slot':'2026-11-16 14:30','content':{'quality':'partial','datasets':{'traffic':{'status':'missing'}}}})
        self.assertIn('测试店',text);self.assertIn('缺采',text)
