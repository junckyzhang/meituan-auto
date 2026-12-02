from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from unittest import TestCase
from unittest.mock import MagicMock,patch
from types import SimpleNamespace
from backend.app.agent_policy import configuration,slot_at
from test_manual_operations import method

class OrderScheduleTests(TestCase):
    def test_daily_order_plan_starts_2350_in_store_timezone(self):
        a={'id':'analyst','channel_store_id':'store','timezone':'Asia/Shanghai','config':{'enabled':True},'created_by':'actor'}
        plan=method('plan',{'rows':lambda *args:[a],'one':lambda *args,**kw:{'slot':None},
                            'configuration':configuration,'ZoneInfo':ZoneInfo,'slot_at':slot_at,'timedelta':timedelta})
        owner=MagicMock()
        for when,count in [('2026-11-26T15:49:59+00:00',0),('2026-11-26T15:50:00+00:00',1),('2026-11-26T15:59:59+00:00',1)]:
            owner.create_cycle.reset_mock();plan(owner,datetime.fromisoformat(when))
            calls=[c for c in owner.create_cycle.call_args_list if c.args[2]=='orders_daily']
            self.assertEqual(len(calls),count)
            if calls:self.assertEqual(calls[0].args[3].isoformat(),'2026-11-26T23:50:00+08:00')

    def test_running_order_cycle_is_not_expired_at_midnight(self):
        at=datetime.fromisoformat('2026-11-26T23:50:00+08:00')
        cycle={'id':'cycle','kind':'orders_daily','created_at':at,'slot':at,'state':'running','trigger_source':'automatic',
               'commands':{'orders':'command'},'config_version':1,'agent_id':'analyst','requested_by':'actor'}
        def one(c,query,**params):
            if 'FROM agent_cycles' in query:return cycle
            if 'FROM members' in query:return {'id':'actor'}
            if 'timezone FROM' in query:return {'timezone':'Asia/Shanghai'}
            if 'SELECT status FROM browser_commands' in query:return {'status':'running'}
            raise AssertionError(query)
        advance=method('_advance',{'one':one,'execute':MagicMock(),'timedelta':timedelta,'ZoneInfo':ZoneInfo})
        owner=MagicMock();owner.agent.return_value=({'current_version':1},{'physical_store_id':'physical'},{})
        with patch.dict('sys.modules',{'backend.app.browser_service':SimpleNamespace(BrowserService=MagicMock())}):
            advance(owner,'cycle',at+timedelta(minutes=15));owner.finish.assert_not_called()
