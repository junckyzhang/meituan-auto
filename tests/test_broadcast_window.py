from datetime import datetime,timezone
from unittest import TestCase
from unittest.mock import MagicMock,Mock,patch
from backend.app.agent_policy import configuration,in_broadcast_window
from backend.app.domain import DomainError
from test_manual_operations import method


class BroadcastWindowTests(TestCase):
    def test_existing_config_remains_all_day_and_time_inputs_are_validated(self):
        cfg=configuration('manager',{'enabled':True})
        self.assertEqual((cfg['broadcast_start'],cfg['broadcast_end']),('00:00','00:00'))
        for key in ('broadcast_start','broadcast_end'):
            for value in ('24:00','8:30','08:60',None,True):
                with self.assertRaises(DomainError):configuration('manager',{key:value})

    def test_boundaries_overnight_and_store_timezone(self):
        cfg={'broadcast_start':'08:30','broadcast_end':'22:00'}
        for clock,expected in [('08:29:59',False),('08:30:00',True),('21:59:59',True),('22:00:00',False)]:
            self.assertEqual(in_broadcast_window(cfg,datetime.fromisoformat('2026-11-19T'+clock+'+08:00'),'Asia/Shanghai'),expected)
        overnight={'broadcast_start':'22:00','broadcast_end':'08:30'}
        for clock,expected in [('21:59:59',False),('22:00:00',True),('00:00:00',True),('08:29:59',True),('08:30:00',False)]:
            self.assertEqual(in_broadcast_window(overnight,datetime.fromisoformat('2026-11-19T'+clock+'+08:00'),'Asia/Shanghai'),expected)
        at=datetime.fromisoformat('2026-11-19T00:30:00+00:00')
        self.assertTrue(in_broadcast_window(cfg,at,'Asia/Shanghai'))
        self.assertFalse(in_broadcast_window(cfg,at,'UTC'))
        self.assertTrue(in_broadcast_window({'broadcast_start':'08:30','broadcast_end':'08:30'},at,'UTC'))

    def deliver(self,automatic,slot,now,workbook='saved'):
        cfg={'enabled':True,'subscriptions':['traffic_halfhour'],'broadcast_start':'08:30','broadcast_end':'22:00'}
        delivery={'id':'delivery','status':'pending','target_id':'target','requested_by':'actor','target_version':1,
                  'automatic':automatic,'manager_version':1,'report_id':'report'}
        target={'enabled':True,'version':1,'agent_id':'manager','secret_cipher':'cipher'}
        report={'kind':'traffic_halfhour','slot':slot,'content':{'table':{'test':True},'workbook_state':workbook}}
        def one(c,sql,**params):
            if 'FROM agent_deliveries' in sql:return delivery
            if 'FROM notification_targets' in sql:return target
            if 'FROM members' in sql:return {'id':'actor'}
            if 'FROM agent_reports' in sql:return report
            if 'FROM physical_stores' in sql:return {'timezone':'Asia/Shanghai'}
            raise AssertionError(sql)
        class Clock:
            @staticmethod
            def now(tz):return now
        owner=MagicMock();owner.agent.return_value=({}, {'id':'store','physical_store_id':'physical','name':'store'}, {'config':cfg,'version':1})
        execute=Mock();send=Mock(return_value=('sent',None))
        deliver=method('deliver',{'one':one,'execute':execute,'send':send,'in_broadcast_window':in_broadcast_window,'report_text':Mock(return_value='report'),'datetime':Clock})
        with patch('backend.app.bid_presentation.delivery_bid_actions',side_effect=lambda c,r:r),patch('backend.app.promotion_settlement.settle_report',return_value=True):
            deliver(owner,'delivery')
        return execute,send

    def test_automatic_send_rechecks_report_slot_and_actual_send_time(self):
        at=lambda clock:datetime.fromisoformat('2026-11-19T'+clock+'+08:00')
        for slot,now in [('08:00','08:31'),('21:30','22:00')]:
            execute,send=self.deliver(True,at(slot),at(now));send.assert_not_called()
            self.assertEqual(execute.call_args.kwargs['code'],'OUTSIDE_BROADCAST_WINDOW')
        _,send=self.deliver(True,at('08:30'),at('08:31'));send.assert_called_once()

    def test_manual_send_bypasses_window_but_still_waits_for_workbook(self):
        at=datetime.fromisoformat('2026-11-19T03:30:00+08:00')
        _,send=self.deliver(False,at,at);send.assert_called_once()
        _,send=self.deliver(False,at,at,'failed');send.assert_not_called()

    def test_outside_window_delivery_has_an_auditable_skipped_record(self):
        one=Mock(return_value={'id':'delivery','status':'skipped'})
        method('delivery',{'one':one})(MagicMock(),None,{'id':'target','version':1},
                                     {'id':'report','workspace_id':'ws','channel_store_id':'store'},'actor',True,2,'OUTSIDE_BROADCAST_WINDOW')
        self.assertEqual(one.call_args.kwargs['status'],'skipped')
        self.assertEqual(one.call_args.kwargs['error'],'OUTSIDE_BROADCAST_WINDOW')
