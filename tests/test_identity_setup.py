import json
import fcntl
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from scripts.configure_identity import rule_from_selection, trusted, verify_and_save, pick_rule, IdentitySetupError
from scripts.identity_text import selection_mode, store_id_text
from scripts.chrome_worker import validate_identity_profiles, ChromeOwner, BrowserError


class IdentitySelectionTests(unittest.TestCase):
    def test_plain_and_labelled_id_only(self):
        for text in (' 12345 ', '门店 ID：12345', '店铺编号: 12345', '商家ID 12345'):
            mode = selection_mode(text, '12345')
            self.assertEqual(store_id_text(text, mode), '12345')
        for text in ('门店 ID：99999', '门店 ID：12345\n其他门店 ID：67890',
                     '今日访问数：12345', '门店 ID：123456', '请选择门店12345'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                selection_mode(text, '12345')
        self.assertIsNone(store_id_text('门店 ID：12345', 'unknown'))

    def test_generated_rule_never_pins_expected_id(self):
        selected = {'text': '门店 ID：12345', 'scope_selector': 'html > body > header',
                    'store_id_selector': ':scope > span:nth-of-type(2)'}
        rule = rule_from_selection(selected, '12345')
        validate_identity_profiles({'meituan': rule})
        self.assertNotIn('12345', json.dumps(rule))
        self.assertNotIn('门店 ID：', json.dumps(rule, ensure_ascii=False))
        self.assertEqual(rule['store_id_text_mode'], 'labelled_id')
        # The same rule must extract another store's actual ID for comparison.
        self.assertEqual(store_id_text('门店 ID：99999', rule['store_id_text_mode']), '99999')

    def test_labelled_mode_rejects_attributes_and_unsupported_modes(self):
        rule = rule_from_selection({'text': '12345', 'scope_selector': 'header',
                                    'store_id_selector': 'span'}, '12345')
        for changes in ({'store_id_text_mode': 'regex'},
                        {'store_id_text_mode': 'labelled_id', 'store_id_attribute': 'data-id'}):
            with self.assertRaises(ValueError):
                validate_identity_profiles({'meituan': dict(rule, **changes)})

    def test_only_trusted_logged_in_merchant_hosts(self):
        self.assertTrue(trusted('https://shangoue.meituan.com/#/seller/home'))
        for url in ('https://shangoue.meituan.com.evil.test/', 'http://shangoue.meituan.com/',
                    'https://shangoue.meituan.com/login', 'https://accounts.google.com/'):
            self.assertFalse(trusted(url))


class SaveRuleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name).resolve() / 'identity-profiles.json'
        self.rule = rule_from_selection({'text': '12345', 'scope_selector': 'header',
                                        'store_id_selector': 'span'}, '12345')
        self.page = AsyncMock()

    async def test_matching_before_and_after_reload_saves_without_cookie_or_id(self):
        with patch('scripts.configure_identity.observe_store', AsyncMock(return_value='12345')) as observe:
            await verify_and_save(self.page, '12345', self.rule, self.path, {})
        self.assertEqual(observe.await_count, 2)
        self.page.reload.assert_awaited_once()
        self.assertEqual(json.loads(self.path.read_text()), {'meituan': self.rule})
        self.assertNotIn('12345', self.path.read_text())
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    async def test_mismatch_or_reload_failure_never_saves(self):
        for observations in (['99999'], ['12345', '99999']):
            with self.subTest(observations=observations):
                with patch('scripts.configure_identity.observe_store', AsyncMock(side_effect=observations)):
                    with self.assertRaises(ValueError):
                        await verify_and_save(self.page, '12345', self.rule, self.path, {})
                self.assertFalse(self.path.exists())
        self.page.reload.side_effect = TimeoutError()
        with patch('scripts.configure_identity.observe_store', AsyncMock(return_value='12345')):
            with self.assertRaises(TimeoutError):
                await verify_and_save(self.page, '12345', self.rule, self.path, {})
        self.assertFalse(self.path.exists())

    async def test_existing_other_channel_is_preserved_and_concurrent_edit_refused(self):
        other = dict(self.rule, allowed_hosts=['napos.ele.me'])
        existing = {'taobao_flash': other}
        self.path.write_text(json.dumps(existing))
        with patch('scripts.configure_identity.observe_store', AsyncMock(return_value='12345')):
            await verify_and_save(self.page, '12345', self.rule, self.path, existing)
            saved = self.path.read_text()
            self.assertEqual(json.loads(saved)['taobao_flash'], other)
            with self.assertRaisesRegex(ValueError, '已被修改'):
                await verify_and_save(self.page, '12345', self.rule, self.path, existing)
            self.assertEqual(self.path.read_text(), saved)

    async def test_symlink_config_is_rejected(self):
        target = self.path.with_name('target.json')
        target.write_text('{}')
        self.path.symlink_to(target)
        with patch('scripts.configure_identity.observe_store', AsyncMock(return_value='12345')):
            with self.assertRaisesRegex(ValueError, '符号链接'):
                await verify_and_save(self.page, '12345', self.rule, self.path, {})
        self.assertEqual(target.read_text(), '{}')


class BoundIdentitySetupTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.owner = ChromeOwner(MagicMock(), self.root, {})
        self.page = MagicMock(url='https://shangoue.meituan.com/#/seller/home')
        self.page.bring_to_front, self.page.goto, self.page.reload = AsyncMock(), AsyncMock(), AsyncMock()
        self.browser = MagicMock(close=AsyncMock())
        self.command = {key: str(uuid4()) for key in ('workspace_id', 'channel_store_id', 'cookie_id', 'chrome_profile_id')}
        self.command.update(kind='verify', platform='meituan', external_store_id='12345',
                            source_directory=None, chrome_profile_name='重庆001')
        self.owner.page = AsyncMock(return_value=self.page)
        self.rule = rule_from_selection({'text': '门店 ID：12345', 'scope_selector': 'header',
                                         'store_id_selector': 'span'}, '12345')
        self.path = self.root / 'identity-profiles.json'

    async def test_first_verify_saves_reviewed_rule_then_reuses_it_without_restart(self):
        with patch('scripts.configure_identity.pick_rule', AsyncMock(return_value=self.rule)) as picker, \
             patch('scripts.configure_identity.observe_store', AsyncMock(return_value='12345')), \
             patch('scripts.chrome_worker.observe_store', AsyncMock(return_value='12345')):
            first = await self.owner.execute(self.command)
            self.assertEqual(first, {'observed_store_id': '12345'})
            picker.assert_awaited_once_with(self.page, '12345', timeout=180, confirm_selection=True)
            self.assertEqual(json.loads(self.path.read_text()), {'meituan': self.rule})
            self.assertNotIn('12345', self.path.read_text())
            await self.owner.execute(dict(self.command, kind='agent.inspect'))
            self.assertEqual(picker.await_count, 1)
        self.browser.close.assert_not_awaited()

    async def test_cancel_timeout_and_wrong_store_do_not_save_or_keep_window(self):
        for error in ('IDENTITY_SETUP_CANCELLED', 'IDENTITY_SETUP_TIMEOUT'):
            with self.subTest(error=error), \
                 patch('scripts.configure_identity.pick_rule', AsyncMock(side_effect=IdentitySetupError(error, '停止'))):
                with self.assertRaisesRegex(BrowserError, error):
                    await self.owner.execute(self.command)
                self.assertFalse(self.path.exists())
        with patch('scripts.configure_identity.pick_rule', AsyncMock(return_value=self.rule)), \
             patch('scripts.configure_identity.observe_store', AsyncMock(side_effect=['12345', '99999'])):
            with self.assertRaisesRegex(BrowserError, 'IDENTITY_SETUP_FAILED'):
                await self.owner.execute(self.command)
        self.assertFalse(self.path.exists())
        self.assertFalse(self.owner.identity_profiles)
        self.browser.close.assert_not_awaited()

    async def test_collect_missing_id_or_other_platform_never_opens_setup(self):
        for changes, code in [({'kind': 'agent.collect_traffic'}, 'IDENTITY_RULE_MISSING'),
                              ({'external_store_id': None}, 'STORE_ID_REQUIRED'),
                              ({'platform': 'jd_instant'}, 'IDENTITY_RULE_MISSING')]:
            with self.subTest(changes=changes), self.assertRaisesRegex(BrowserError, code):
                await self.owner.execute(dict(self.command, **changes))
        self.owner.page.assert_not_awaited()

    async def test_config_changes_reload_and_invalid_or_deleted_config_fails_closed(self):
        self.path.write_text(json.dumps({'meituan': self.rule}))
        with patch('scripts.configure_identity.pick_rule', AsyncMock()) as picker, \
             patch('scripts.chrome_worker.observe_store', AsyncMock(return_value='12345')) as observe:
            await self.owner.execute(self.command)
            changed = dict(self.rule, scope_selector='main > header')
            self.path.write_text(json.dumps({'meituan': changed}))
            await self.owner.execute(self.command)
            self.assertEqual(observe.call_args.args[2], changed)
            for content in ('invalid', None):
                if content is None:
                    self.path.unlink()
                else:
                    self.path.write_text(content)
                with self.assertRaisesRegex(BrowserError, 'IDENTITY_CONFIG_INVALID'):
                    await self.owner.execute(self.command)
            picker.assert_not_awaited()

    async def test_managed_profile_uses_same_guided_verification(self):
        self.owner.page = AsyncMock(return_value=self.page)
        with patch('scripts.configure_identity.pick_rule', AsyncMock(return_value=self.rule)), \
             patch('scripts.configure_identity.observe_store', AsyncMock(return_value='12345')), \
             patch('scripts.chrome_worker.observe_store', AsyncMock(return_value='12345')):
            result = await self.owner.execute(dict(self.command, source_directory=None))
            self.assertEqual(result, {'observed_store_id': '12345'})
            self.assertTrue(self.path.exists())
        self.owner.page.assert_awaited_once()

    async def test_picker_cancellation_removes_overlay_and_never_selects(self):
        frame = MagicMock(url=self.page.url)
        frame.evaluate = AsyncMock(side_effect=[None, {'selection': None, 'cancelled': True}, None])
        self.page.is_closed.return_value = False
        self.page.frames, self.page.main_frame = [frame], frame
        with self.assertRaisesRegex(IdentitySetupError, '已取消'):
            await pick_rule(self.page, '12345', confirm_selection=True)
        self.assertIn('dispose', frame.evaluate.call_args.args[0])
        self.assertTrue(frame.evaluate.call_args_list[0].args[1]['confirmSelection'])

    async def test_login_redirect_does_not_open_picker(self):
        self.page.url = 'https://shangoue.meituan.com/login'
        with patch('scripts.configure_identity.pick_rule', AsyncMock()) as picker:
            with self.assertRaisesRegex(BrowserError, 'LOGIN_REQUIRED'):
                await self.owner.execute(self.command)
            picker.assert_not_awaited()
        self.assertFalse(self.path.exists())
