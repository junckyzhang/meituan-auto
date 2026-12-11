import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from backend.app.browser_policy import assert_binding, verified_status
from backend.app.domain import DomainError
from scripts.chrome_worker import BrowserError, ChromeOwner, Client, load_identity_profiles, observe_store, validate_identity_profiles


class IdentityConfigTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.default = self.root / '.local' / 'identity-profiles.json'
        self.default.parent.mkdir()
        self.data_root = self.root / 'host'
        self.data_root.mkdir()
        patcher = patch('scripts.chrome_worker.__file__', str(self.root / 'scripts' / 'chrome_worker.py'))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.profiles = {'meituan': {'status': 'reviewed', 'allowed_hosts': ['shangoue.meituan.com'],
            'scope_selector': '#synthetic-current-store', 'store_id_selector': '.synthetic-id',
            'store_id_attribute': None, 'frame_selector': None}}

    def test_absent_rules_do_not_invent_identity(self):
        self.assertEqual(load_identity_profiles(data_root=self.data_root), ({}, None))

    def test_data_root_default_and_repo_default_precedence(self):
        fallback = self.data_root / 'identity-profiles.json'
        fallback.write_text(json.dumps(self.profiles))
        self.assertEqual(load_identity_profiles(data_root=self.data_root), (self.profiles, fallback))
        self.default.write_text(json.dumps(self.profiles))
        self.assertEqual(load_identity_profiles(data_root=self.data_root), (self.profiles, self.default))

    def test_explicit_file_wins_even_when_default_invalid(self):
        self.default.write_text('invalid')
        explicit = self.root / 'reviewed.json'
        explicit.write_text(json.dumps(self.profiles))
        self.assertEqual(load_identity_profiles(explicit, self.data_root), (self.profiles, explicit))

    def test_invalid_or_missing_explicit_rules_never_fall_back(self):
        self.default.write_text(json.dumps(self.profiles))
        explicit = self.root / 'explicit.json'
        for content in (None, '{', '{"meituan":null}', '{"meituan":{"status":"draft"}}'):
            if content is not None:
                explicit.write_text(content)
            with self.subTest(content=content), self.assertRaisesRegex(BrowserError, 'IDENTITY_CONFIG_INVALID'):
                load_identity_profiles(explicit, self.data_root)

    def test_invalid_default_does_not_fall_back_to_host_rules(self):
        self.default.write_text('invalid')
        (self.data_root / 'identity-profiles.json').write_text(json.dumps(self.profiles))
        with self.assertRaisesRegex(BrowserError, 'IDENTITY_CONFIG_INVALID'):
            load_identity_profiles(data_root=self.data_root)


def command(**changes):
    result = {k: str(uuid4()) for k in ("workspace_id", "channel_store_id", "cookie_id", "chrome_profile_id", "agent_id")}
    result.update(kind="agent.inspect", channel_version=1, agent_relation_version=1,
                  platform="meituan", external_store_id="store-1", chrome_profile_name="Store A")
    result.update(changes)
    return result


class OwnershipTests(unittest.TestCase):
    def test_desktop_read_probes_are_allowed_without_ready_but_actions_still_require_it(self):
        channel = dict(self.channel, external_store_id='store-1')
        for status in ('login_required', 'identity_unverified', 'store_mismatch'):
            session = dict(self.session, source_directory='Profile 2', platform='meituan', status=status)
            for kind in ('agent.inspect', 'agent.collect_traffic', 'agent.collect_promo'):
                assert_binding(dict(self.command, kind=kind), channel, session, self.agent)
            with self.assertRaises(DomainError):
                assert_binding(dict(self.command, kind='agent.adjust_price'), channel, session, self.agent)
            with self.assertRaises(DomainError):
                assert_binding(self.command, dict(channel,external_store_id=None), session, self.agent)
        with self.assertRaises(DomainError):
            assert_binding(self.command, channel, dict(session,status='revoked'), self.agent)

    def setUp(self):
        self.command = command()
        self.channel = {"id": self.command["channel_store_id"], "version": 1}
        self.session = dict(self.command, status="ready")
        self.agent = {"id": self.command["agent_id"], "workspace_id": self.command["workspace_id"],
                      "channel_store_id": self.command["channel_store_id"], "relation_version": 1, "lifecycle": "disabled"}

    def test_correct_owner_uses_ready_bound_session(self):
        assert_binding(self.command, self.channel, self.session, self.agent)

    def test_cross_store_profile_cookie_workspace_and_revoked_session_rejected(self):
        for key in ("workspace_id", "channel_store_id", "cookie_id", "chrome_profile_id"):
            with self.subTest(key=key), self.assertRaises(DomainError):
                assert_binding(self.command, self.channel, dict(self.session, **{key: str(uuid4())}), self.agent)
        with self.assertRaises(DomainError):
            assert_binding(self.command, self.channel, dict(self.session, status="revoked"), self.agent)

    def test_agent_moved_or_channel_edited_while_queued_is_rejected(self):
        for patch in ({"channel_store_id": str(uuid4())}, {"relation_version": 2}, {"lifecycle": "archived"}, {"workspace_id": str(uuid4())}):
            with self.subTest(patch=patch), self.assertRaises(DomainError):
                assert_binding(self.command, self.channel, self.session, dict(self.agent, **patch))
        with self.assertRaises(DomainError):
            assert_binding(self.command, dict(self.channel, version=2), self.session, self.agent)

    def test_login_does_not_require_verified_state_but_agent_does(self):
        for status in ("login_required", "state_saved", "identity_unverified", "store_mismatch"):
            session = dict(self.session, status=status)
            assert_binding(dict(self.command, kind="login"), self.channel, session)
            with self.assertRaises(DomainError):
                assert_binding(self.command, self.channel, session, self.agent)

    def test_missing_identity_never_marks_ready(self):
        self.assertEqual(verified_status(None, "a"), "identity_unverified")
        self.assertEqual(verified_status("a", None), "identity_unverified")
        self.assertEqual(verified_status("a", "b"), "store_mismatch")
        self.assertEqual(verified_status("a", "a"), "ready")


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.playwright = MagicMock()
        self.owner = ChromeOwner(self.playwright, self.root, {})

    def test_profile_path_is_owned_private_and_never_default(self):
        run = command()
        path = self.owner.profile_path(run)
        self.assertEqual(path, self.root / "profiles" / run["chrome_profile_id"] / "chrome")
        self.assertEqual(path.stat().st_mode & 0o777, 0o700)
        metadata = json.loads((path.parent / "session.json").read_text())
        self.assertEqual(metadata["cookie_id"], run["cookie_id"])
        with self.assertRaises(BrowserError):
            self.owner.profile_path(dict(run, channel_store_id=str(uuid4())))
        with self.assertRaises(DomainError):
            self.owner.profile_path(dict(run, chrome_profile_id="../../Default"))

    def test_symlink_profile_is_rejected(self):
        run = command()
        directory = self.root / "profiles"
        directory.mkdir()
        (directory / run["chrome_profile_id"]).symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(BrowserError):
            self.owner.profile_path(run)

    def test_remote_service_credentials_are_never_sent(self):
        for url in ("https://example.org", "http://127.0.0.1:8000@evil.test", "http://localhost:8000/path"):
            with self.assertRaises(ValueError):
                Client(url, "secret")

    async def test_same_cookie_reuses_exact_page_and_new_login_opens_new_tab(self):
        context = MagicMock()
        first, second = MagicMock(), MagicMock()
        for page in (first, second):
            page.goto = AsyncMock()
            page.bring_to_front = AsyncMock()
            page.is_closed.return_value = False
        context.new_page = AsyncMock(side_effect=[first, second])
        self.playwright.chromium.launch_persistent_context = AsyncMock(return_value=context)
        run = command()
        self.assertIs(await self.owner.page(run), first)
        self.assertIs(await self.owner.page(run), first)
        self.assertIs(await self.owner.page(run, new=True), second)
        self.playwright.chromium.launch_persistent_context.assert_awaited_once()
        self.assertEqual(self.playwright.chromium.launch_persistent_context.call_args.kwargs["channel"], "chrome")
        self.assertEqual(context.new_page.await_count, 2)

    async def test_different_profile_never_reuses_another_store_page(self):
        contexts = [MagicMock(), MagicMock()]
        pages = [MagicMock(), MagicMock()]
        for context, page in zip(contexts, pages):
            page.goto, page.bring_to_front = AsyncMock(), AsyncMock()
            page.is_closed.return_value = False
            context.new_page = AsyncMock(return_value=page)
        self.playwright.chromium.launch_persistent_context = AsyncMock(side_effect=contexts)
        a, b = command(), command()
        self.assertIs(await self.owner.page(a), pages[0])
        self.assertIs(await self.owner.page(b), pages[1])
        self.assertIs(await self.owner.page(a), pages[0])

    async def test_login_uses_merchant_entry_and_keeps_original_profile(self):
        context, page = MagicMock(), MagicMock()
        context.new_page = AsyncMock(return_value=page)
        page.goto, page.bring_to_front = AsyncMock(), AsyncMock()
        page.is_closed.return_value = False
        self.playwright.chromium.launch_persistent_context = AsyncMock(return_value=context)
        run = command(kind="login")
        await self.owner.execute(run)
        page.goto.assert_awaited_once_with("https://shangoue.meituan.com/#/page/sellercenter/commonWrapper?tabId=20&menuId=800005", wait_until="domcontentloaded", timeout=30000)
        self.assertEqual(self.playwright.chromium.launch_persistent_context.call_args.args[0],
                         str(self.root / "profiles" / run["chrome_profile_id"] / "chrome"))

    def test_transport_diagnostics_never_record_credentials_or_url_parameters(self):
        run = command()
        directory = self.owner.profile_path(run)
        page = MagicMock()
        self.owner.watch_login(page, directory)
        handlers = dict(call.args for call in page.on.call_args_list)
        response = MagicMock(status=403, url="https://passport.meituan.com/private-secret?token=secret#password")
        response.request.resource_type = "xhr"
        with patch("builtins.print"):
            handlers["response"](response)
        diagnostics = directory.parent / "login-diagnostics.json"
        content = diagnostics.read_text()
        self.assertNotIn("secret", content)
        self.assertNotIn("password", content)
        self.assertEqual(json.loads(content)["events"][0]["status"], 403)
        self.assertEqual(diagnostics.stat().st_mode & 0o777, 0o600)
        response.body.assert_not_called()
        response.json.assert_not_called()

    async def test_unsupported_agent_action_cannot_open_any_browser(self):
        self.owner.page = AsyncMock()
        with self.assertRaises(BrowserError):
            await self.owner.execute(command(kind="agent.adjust_price"))
        self.owner.page.assert_not_called()

    async def test_missing_identity_rule_keeps_agent_blocked(self):
        self.owner.page = AsyncMock(return_value=MagicMock())
        with self.assertRaisesRegex(BrowserError, "IDENTITY_RULE_MISSING"):
            await self.owner.execute(command())

    async def test_agent_refreshes_bound_page_and_blocks_store_switched_in_another_tab(self):
        page = MagicMock()
        page.goto = AsyncMock()
        self.owner.page = AsyncMock(return_value=page)
        self.owner.identity_profiles = {"meituan": {"test": "reviewed-rule"}}
        async def observe(*args):
            page.goto.assert_awaited_once()
            self.assertIs(args[0], page)
            return "another-store"
        with patch("scripts.chrome_worker.observe_store", side_effect=observe):
            with self.assertRaisesRegex(BrowserError, "STORE_MISMATCH"):
                await self.owner.execute(command())


class IdentityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.profile = {"status": "reviewed", "allowed_hosts": ["shangoue.meituan.com"],
                        "scope_selector": "#current-store", "store_id_selector": ".store-id",
                        "store_id_attribute": "data-id", "frame_selector": None}
        self.page, self.scope, self.store = MagicMock(), MagicMock(), MagicMock()
        self.page.url = "https://shangoue.meituan.com/#/seller/home"
        self.page.locator.return_value = self.scope
        self.scope.locator.return_value = self.store
        for node in (self.scope, self.store):
            node.count, node.is_visible = AsyncMock(return_value=1), AsyncMock(return_value=True)
            node.wait_for = AsyncMock()
        self.store.get_attribute = AsyncMock(return_value="store-1")

    async def test_exact_single_visible_current_store_is_observed(self):
        self.assertEqual(await observe_store(self.page, "meituan", self.profile), "store-1")

    async def test_visible_labelled_id_is_parsed_but_names_and_multiple_ids_fail(self):
        self.profile.update(store_id_attribute=None, store_id_text_mode='labelled_id')
        self.store.inner_text = AsyncMock(return_value='门店 ID：12345')
        self.assertEqual(await observe_store(self.page, 'meituan', self.profile), '12345')
        for value in ('重庆001', '门店 ID：12345\n门店 ID：99999', '12345'):
            self.store.inner_text.return_value = value
            with self.assertRaisesRegex(BrowserError, 'IDENTITY_UNVERIFIED'):
                await observe_store(self.page, 'meituan', self.profile)

    async def test_wrong_host_login_redirect_hidden_or_ambiguous_store_fails(self):
        for url in ("https://shangoue.meituan.com.evil.test/", "https://shangoue.meituan.com/login", "http://shangoue.meituan.com/"):
            self.page.url = url
            with self.assertRaises(BrowserError):
                await observe_store(self.page, "meituan", self.profile)
        self.page.url = "https://shangoue.meituan.com/"
        self.scope.count.return_value = 2
        with self.assertRaises(BrowserError):
            await observe_store(self.page, "meituan", self.profile)
        self.scope.count.return_value = 1
        self.store.is_visible.return_value = False
        with self.assertRaises(BrowserError):
            await observe_store(self.page, "meituan", self.profile)

    def test_unreviewed_or_foreign_identity_rules_rejected(self):
        validate_identity_profiles({"meituan": self.profile})
        for patch in ({"status": "example"}, {"allowed_hosts": ["evil.test"]}, {"store_id_attribute": "onclick"}):
            with self.assertRaises(ValueError):
                validate_identity_profiles({"meituan": dict(self.profile, **patch)})


if __name__ == "__main__":
    unittest.main()
