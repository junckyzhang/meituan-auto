import ast
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock
from backend.app.chrome_ownership import OCCUPANCY_SQL,occupancy_reason
from backend.app.domain import DomainError


class ChromeOwnershipTests(TestCase):
    def test_opened_or_logged_in_page_is_not_a_binding(self):
        self.assertIsNone(occupancy_reason({'active_binding':False,'busy':False,'open_tabs':10,'logged_in':True}))
        self.assertEqual(occupancy_reason({'active_binding':True}),'PROFILE_ALREADY_BOUND')
        self.assertEqual(occupancy_reason({'busy':True}),'PROFILE_IN_USE')

    def release(self,current):
        fn=next(n for n in ast.parse(Path('backend/app/chrome_ownership.py').read_text()).body if isinstance(n,ast.FunctionDef) and n.name=='release_inactive_source')
        fn.body=[n for n in fn.body if not isinstance(n,ast.ImportFrom)]
        one=Mock(return_value=current);execute=Mock()
        scope={'one':one,'execute':execute,'OCCUPANCY_SQL':OCCUPANCY_SQL,'DomainError':DomainError,'occupancy_reason':occupancy_reason}
        exec(compile(ast.Module(body=[fn],type_ignores=[]),'ownership.py','exec'),scope)
        return scope['release_inactive_source'],one,execute

    def test_inactive_reservation_is_released_without_deleting_historical_rows(self):
        release,one,execute=self.release({'active_binding':False,'busy':False})
        release(None,{'workspace_id':'ws','role':'admin'},{'id':'old'})
        self.assertEqual(one.call_args.kwargs,{'ws':'ws','id':'old'})
        statements=[c.args[1] for c in execute.call_args_list]
        self.assertEqual(len(statements),3)
        self.assertIn('DELETE FROM active_session_bindings',statements[0])
        self.assertIn("status='revoked'",statements[1])
        self.assertIn('source_directory=NULL',statements[2])
        for table in ('browser_commands','browser_sessions','chrome_profiles'):
            self.assertTrue(all('DELETE FROM '+table not in sql for sql in statements))

    def test_binding_or_task_appearing_after_dropdown_load_prevents_reassignment(self):
        for delta,code in [({'active_binding':True},'PROFILE_ALREADY_BOUND'),({'busy':True},'PROFILE_IN_USE')]:
            release,_,execute=self.release(dict(store_name='已绑定二号店',**delta))
            with self.assertRaises(DomainError) as error:release(None,{'workspace_id':'ws','role':'admin'},{'id':'old'})
            self.assertEqual(error.exception.code,code);execute.assert_not_called()

    def test_only_live_unarchived_binding_reserves_a_profile(self):
        for clause in ('active_session_bindings',"bs.status<>'revoked'",'NOT s.archived','NOT physical.archived',"b.status IN ('queued','running')"):
            self.assertIn(clause,OCCUPANCY_SQL)
