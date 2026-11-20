import ast
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock
from backend.app.bid_presentation import bid_summary
from backend.app.agent_policy import configuration,bid_decision
from test_original_bid_policy import observation

class BidPresentationTests(TestCase):
    def test_only_actual_result_shows_amounts_and_one_sentence_reason(self):
        now,report=observation(4,0,2)
        action=bid_decision(configuration('bidder',{'conversion_rate':35}),report,now)
        lines=bid_summary(action)
        self.assertEqual(lines,['本次未执行调价'])
        self.assertEqual(bid_summary(dict(action,execution_status='queued'))[0],'调价待执行')
        self.assertEqual(bid_summary(dict(action,execution_status='succeeded',execution_result={'before':1.7,'after':1.6}))[0],'已降价：1.70 → 1.60 元。进店转化率 0.00% < 35%。')
        self.assertEqual(bid_summary(dict(action,execution_status='succeeded')),['调价结果待核实：缺少保存后的金额。'])
        self.assertEqual(bid_summary(dict(action,execution_status='succeeded',execution_result={'before':1.6,'after':1.6})),['投放无异常'])

    def test_hold_and_errors_are_short_and_do_not_disguise_unknown_results(self):
        self.assertEqual(bid_summary({'operation':'hold','reason':'within_target'}),['投放无异常'])
        self.assertEqual(bid_summary({'operation':'hold','reason':'window_mismatch'}),['暂不调价：流量与推广窗口未对齐'])
        self.assertEqual(bid_summary({'operation':'decrease','execution_status':'failed','execution_error':'PROMOTION_FRAME_NOT_FOUND'}),['调价失败：未找到推广操作页面'])
        self.assertIn('结果待核实',bid_summary({'execution_status':'failed','execution_error':'PROMOTION_RESULT_UNKNOWN'})[0])
        self.assertEqual(bid_summary({'execution_status':'failed','execution_error':'OTHER_ERROR'}),['调价失败：OTHER_ERROR'])

    def test_popup_recognition_failure_does_not_claim_the_window_never_opened(self):
        action={'operation':'decrease','execution_status':'failed','execution_error':'PROMOTION_DIALOG_NOT_FOUND'}
        self.assertEqual(bid_summary(action),['调价失败：未识别到对应修改浮窗'])
        self.assertEqual(bid_summary(dict(action,execution_error='PROMOTION_STEPPER_UNAVAILABLE')),
                         ['调价失败：未找到金额加减按钮'])

    def test_floor_is_a_short_non_execution_result(self):
        now,report=observation(3,0,1,bid=.5)
        decision=bid_decision(configuration('bidder',{'min_bid':.1}),report,now)
        self.assertEqual(bid_summary(decision),['本次未调价：已达平台最低出价 0.50 元'])
        self.assertEqual(bid_summary({'operation':'decrease','execution_status':'skipped',
            'non_execution_reason':'PLATFORM_MIN_BID'}),['本次未调价：已达平台最低出价 0.50 元'])

    def test_broadcast_overlays_only_its_report_execution_and_preserves_persisted_table(self):
        tree=ast.parse(Path('backend/app/bid_presentation.py').read_text())
        fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='delivery_bid_actions')
        fn.body=[n for n in fn.body if not isinstance(n,ast.ImportFrom)]
        query=Mock(return_value=[{'decision':{'operation':'decrease','reason':'conversion_below_target'},'execution_status':'failed','execution_error':'PROMOTION_FRAME_NOT_FOUND','execution_result':None}])
        scope={'rows':query};exec(compile(ast.Module(body=[fn],type_ignores=[]),'bid_presentation.py','exec'),scope)
        report={'id':'report-1','workspace_id':'workspace','channel_store_id':'store','content':{'table':{'ad_cost_interval':0},'bid_actions':[{'operation':'decrease'}]}}
        result=scope['delivery_bid_actions'](None,report)
        self.assertEqual(result['content']['table'],report['content']['table'])
        self.assertEqual(bid_summary(result['content']['bid_actions'][0]),['调价失败：未找到推广操作页面'])
        self.assertNotIn('execution_status',report['content']['bid_actions'][0])
        self.assertEqual(query.call_args.kwargs,{'report':'report-1','ws':'workspace','store':'store'})
        sql=query.call_args.args[1]
        for clause in ('p.report_id=:report','p.workspace_id=:ws','p.channel_store_id=:store'):self.assertIn(clause,sql)
