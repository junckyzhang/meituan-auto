"""Compare the workbench policy with the original collect_all.py decision block."""
import ast
from datetime import datetime,timezone,timedelta
from pathlib import Path
from unittest import TestCase

from backend.app.agent_policy import bid_decision,configuration


def original_direction(enters,orders,cost):
    tree=ast.parse(Path('collect_all.py').read_text())
    block=next(n for n in ast.walk(tree) if isinstance(n,ast.If) and ast.unparse(n.test)=='promo_delta and promo_current and traffic_delta')
    statements=[]
    for node in block.body:
        if isinstance(node,ast.If) and 'delta_bid != 0' in ast.unparse(node.test):break
        statements.append(node)
    ns={'traffic_delta':{'poi_enter_uv':enters,'poi_ord_uv':orders},'promo_delta':{'ad_cost':cost},'promo_current':{'ad_bid':1.7}}
    exec(compile(ast.Module(body=statements,type_ignores=[]),'original-policy','exec'),ns)
    return ns['delta_bid']


def observation(enters,orders,cost,bid=1.7):
    now=datetime.now(timezone.utc)
    return now,{'datasets':{
        'traffic':{'status':'ready','collected_at':now.isoformat(),'interval':{'poi_enter_uv':enters,'poi_ord_uv':orders}},
        'promo':{'status':'ready','collected_at':now.isoformat(),'interval':{'ad_cost':cost,'ad_order_roi':cost/orders if orders else 0},
                 'metrics':{'ad_bid':{'value':bid},'ad_cost':{'value':cost}}}}}


class OriginalBidPolicyTests(TestCase):
    def test_failed_traffic_cycle_causes_different_baselines_then_next_complete_pair_recovers(self):
        from backend.app.manual_operations import manual_report
        from uuid import uuid4
        start=datetime.fromisoformat('2026-11-19T13:00:00+08:00');records=[]
        def add(dataset,minutes,values):
            record={'dataset':dataset,'command_id':str(uuid4()),'collected_at':start+timedelta(minutes=minutes),
                    'snapshot':{'quality':'complete','metrics':values}}
            records.append(record);return record
        add('traffic',0,{'poi_view_uv':100,'poi_enter_uv':10,'poi_ord_uv':2})
        add('promo',.5,{'ad_cost':5,'ad_show':50,'ad_click':5,'ad_bid':1.7})
        # At 13:30 only promotion succeeded, as in a partial collection cycle.
        add('promo',30.5,{'ad_cost':8,'ad_show':70,'ad_click':7,'ad_bid':1.7})
        flow=add('traffic',60,{'poi_view_uv':150,'poi_enter_uv':20,'poi_ord_uv':2})
        promo=add('promo',60.5,{'ad_cost':10,'ad_show':100,'ad_click':10,'ad_bid':1.7})
        def report(flow,promo):
            now=promo['collected_at'];cycle={'kind':'traffic_halfhour','commands':{'traffic':flow['command_id'],'promo':promo['command_id']}}
            content=manual_report(records,cycle,now,'Asia/Shanghai')
            return bid_decision(configuration('bidder',{}),content,now)
        decision=report(flow,promo)
        self.assertEqual(decision['operation'],'hold');self.assertEqual(decision['reason'],'window_mismatch')
        self.assertEqual(decision['window_evidence']['start_gap_seconds'],1830)
        self.assertEqual(decision['window_evidence']['end_gap_seconds'],30)
        self.assertNotIn('target',decision)
        flow=add('traffic',90,{'poi_view_uv':160,'poi_enter_uv':24,'poi_ord_uv':2})
        promo=add('promo',90.5,{'ad_cost':12,'ad_show':120,'ad_click':12,'ad_bid':1.7})
        self.assertEqual(report(flow,promo)['operation'],'decrease')

    def test_window_evidence_distinguishes_endpoint_skew_and_missing_times(self):
        from backend.app.window_evidence import window_evidence
        datasets={'traffic':{'collected_at':'2026-11-19T14:00:00+08:00','window_start':'2026-11-19T13:30:00+08:00'},
                  'promo':{'collected_at':'2026-11-19T06:02:00Z','window_start':'2026-11-19T05:32:00Z'}}
        self.assertTrue(window_evidence(datasets)['aligned'])
        datasets['promo']['collected_at']='2026-11-19T06:02:01Z'
        self.assertFalse(window_evidence(datasets)['aligned'])
        self.assertEqual(window_evidence(datasets)['end_gap_seconds'],121)
        datasets['promo'].pop('window_start')
        self.assertIsNone(window_evidence(datasets)['start_gap_seconds'])

    def test_original_priority_thresholds_and_zero_order_behavior(self):
        cfg=configuration('bidder',{})
        cases=[(3,1,2.99),(3,1,3),(3,1,3.49),(3,1,3.5),(10,3,8.9),
               (10,2,1),(100,1,0),(0,1,0),(0,0,3),(0,0,3.01),(0,0,0),
               (2,1,1),(3,0,0),(3,0,2),(3,0,5)]
        for enters,orders,cost in cases:
            with self.subTest(enters=enters,orders=orders,cost=cost):
                now,report=observation(enters,orders,cost)
                decision=bid_decision(cfg,report,now)
                self.assertEqual(decision['target'],round(1.7+original_direction(enters,orders,cost),2))

    def test_configured_thresholds_change_decisions_and_preserve_bounds(self):
        cfg=configuration('bidder',{'conversion_rate':40,'min_enter_users':4,'increase_cpo':2,'decrease_cpo':4,'no_order_spend':5,'step':.2})
        now,report=observation(4,2,3)
        self.assertEqual(bid_decision(cfg,report,now)['target'],1.9)
        cfg['min_enter_users']=5
        self.assertEqual(bid_decision(cfg,report,now)['operation'],'hold')
        now,report=observation(0,0,4)
        self.assertEqual(bid_decision(cfg,report,now)['operation'],'hold')
        now,report=observation(0,0,6)
        self.assertEqual(bid_decision(cfg,report,now)['target'],1.5)
        now,report=observation(3,0,1,bid=.5)
        self.assertEqual(bid_decision(cfg,report,now)['reason'],'platform_min_bid')


    def test_platform_minimum_skips_all_decrease_conditions_even_with_old_config(self):
        for values in ({},{'min_bid':.1}):
            cfg=configuration('bidder',values)
            for enters,orders,cost in [(3,0,1),(0,0,4),(3,1,4)]:
                with self.subTest(config=values,enters=enters,orders=orders,cost=cost):
                    now,report=observation(enters,orders,cost,bid=.5)
                    decision=bid_decision(cfg,report,now)
                    self.assertEqual(decision['operation'],'hold')
                    self.assertEqual(decision['reason'],'platform_min_bid')
                    self.assertEqual(decision['target'],.5)
                    self.assertNotIn('condition',decision)

    def test_floor_still_allows_increases_and_decreases_stop_at_floor(self):
        cfg=configuration('bidder',{'min_bid':.1,'step':.2})
        now,report=observation(3,1,1,bid=.5)
        self.assertEqual(bid_decision(cfg,report,now)['target'],.7)
        self.assertEqual(bid_decision(cfg,report,now)['operation'],'increase')
        for bid in (.51,.6,.7):
            now,report=observation(3,0,1,bid=bid)
            decision=bid_decision(cfg,report,now)
            self.assertEqual(decision['target'],.5)
            self.assertEqual(decision['operation'],'decrease')
        cfg['min_bid']=.8
        now,report=observation(3,0,1,bid=.8)
        self.assertEqual(bid_decision(cfg,report,now)['reason'],'bid_limit')
        now,report=observation(0,0,0,bid=1)
        self.assertEqual(bid_decision(cfg,report,now)['target'],1)

    def test_missing_negative_and_unaligned_inputs_never_trigger_adjustment(self):
        cfg=configuration('bidder',{})
        for enters in (None,-1,float('nan'),True):
            now,report=observation(enters,1,0)
            self.assertEqual(bid_decision(cfg,report,now)['reason'],'insufficient_data')
        now,report=observation(3,1,1)
        report['datasets']['promo']['interval']['ad_order_roi']=None
        self.assertEqual(bid_decision(cfg,report,now)['reason'],'window_mismatch')
