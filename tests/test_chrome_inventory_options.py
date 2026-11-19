from unittest import TestCase
from unittest.mock import MagicMock,Mock
from test_promotion_execution import service_method


class ChromeInventoryOptionsTests(TestCase):
    def test_options_show_all_profiles_and_mark_occupied_without_cross_store_binding_details(self):
        owner=MagicMock();owner.service.fresh_actor.return_value={'workspace_id':'ws','role':'admin'}
        owner.service.channel.return_value={'platform':'meituan'}
        inventory=[{'directory':'Default','name':'juncky'},{'directory':'Profile 1','name':'1'},
                   {'directory':'Profile 2','name':'重庆001'},{'directory':'Profile 3','name':'002店'}]
        def rows(c,sql,**params):
            self.assertEqual(params['ws'],'ws')
            if 'last_seen_at' in sql:return [{'id':'host','online':True}]
            if 'LEFT JOIN browser_sessions' in sql:return []
            if 'profile_inventory' in sql:return [{'id':'host','profile_inventory':inventory}]
            if 'source_directory IS NOT NULL' in sql:return [
                {'host_id':'host','source_directory':'Profile 2','channel_store_id':'other','store_name':'一号店','active_binding':True,'busy':False},
                {'host_id':'host','source_directory':'Profile 3','channel_store_id':'old-store','store_name':'旧二号店','active_binding':False,'busy':False}]
            raise AssertionError(sql)
        options=service_method('options',{'rows':rows})(owner,{},'new-store')
        self.assertEqual(len(options['existing_profiles']),4)
        occupied=options['existing_profiles'][2]
        self.assertEqual(occupied['unavailable_reason'],'PROFILE_ALREADY_BOUND')
        self.assertNotIn('channel_store_id',occupied)
        self.assertEqual(occupied['bound_store_name'],'一号店')
        self.assertIsNone(options['existing_profiles'][3]['unavailable_reason'])

    def test_failed_inventory_refresh_keeps_last_registered_profiles(self):
        owner=MagicMock();owner.service.fresh_actor.return_value={'workspace_id':'ws'}
        owner.owned_host.return_value={'id':'host','profile_inventory':[{'directory':'Profile 3','name':'002店'}]}
        execute=Mock()
        host=service_method('host',{'execute':execute,'json':__import__('json'),'identifier':lambda value:value,'label':lambda value:value,'require_admin':lambda actor:None})
        result=host(owner,{},'host',None,None)
        execute.assert_not_called();self.assertNotIn('profile_inventory',result)
