from pathlib import Path
import stat
import tempfile
import unittest
from uuid import uuid4

from scripts.b0.browser_sessions import SessionStore, canonical_uuid
from scripts.b0.diagnose_meituan import check_dom_evidence, validate_page_profile, write_report


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.store = SessionStore(Path(self.temporary.name) / "sessions")
        self.workspace, self.channel = str(uuid4()), str(uuid4())
        self.metadata = self.store.create(self.workspace, self.channel, "meituan", "shop-a")
        self.cookie_id = self.metadata["cookie_id"]

    def tearDown(self):
        self.temporary.cleanup()

    def test_cookie_reference_is_distinct_and_unverified(self):
        self.assertNotEqual(self.cookie_id, "shop-a")
        self.assertEqual(canonical_uuid(self.cookie_id), self.cookie_id)
        self.assertFalse(self.metadata["identity_verified"])
        self.assertEqual(self.metadata["status"], "login_required")

    def test_wrong_workspace_or_store_cannot_use_session(self):
        for workspace, channel in ((str(uuid4()), self.channel), (self.workspace, str(uuid4()))):
            with self.assertRaises(ValueError):
                self.store.assert_owner(self.cookie_id, workspace, channel)

    def test_duplicate_channel_or_platform_store_cannot_bind(self):
        with self.assertRaises(ValueError):
            self.store.create(self.workspace, self.channel, "meituan", "shop-b")
        with self.assertRaises(ValueError):
            self.store.create(self.workspace, str(uuid4()), "meituan", "shop-a")

    def test_profile_has_one_browser_owner_and_lock_releases(self):
        with self.store.lease(self.cookie_id):
            with self.assertRaises(RuntimeError):
                with self.store.lease(self.cookie_id):
                    pass
        with self.store.lease(self.cookie_id):
            pass

    def test_path_traversal_and_symlink_profile_rejected(self):
        with self.assertRaises(ValueError):
            self.store.session_dir("../../other")
        profile = self.store.profile_dir(self.cookie_id)
        profile.rmdir()
        profile.symlink_to(self.temporary.name, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.store.profile_dir(self.cookie_id)

    def test_state_is_private_versioned_and_does_not_imply_verified(self):
        with self.store.lease(self.cookie_id):
            self.store.save_state(self.cookie_id, {"cookies": [], "origins": []}, "identity_unverified", False)
        path = self.store.session_dir(self.cookie_id) / "storage_state.json"
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        metadata = self.store.read(self.cookie_id)
        self.assertEqual(metadata["session_version"], 1)
        self.assertFalse(metadata["identity_verified"])


class DOMIdentityTests(unittest.TestCase):
    def check(self, **updates):
        values = dict(expected_id="shop-a", expected_name="Store A", observed_id="shop-a",
                      observed_name="Store A", scope_count=1, id_count=1, name_count=1,
                      all_visible=True, approved_host=True)
        values.update(updates)
        return check_dom_evidence(**values)

    def test_exact_current_shop_and_name_verify(self):
        self.assertEqual(self.check(), "verified")

    def test_same_name_different_id_or_changed_name_fails(self):
        self.assertEqual(self.check(observed_id="shop-b"), "store_mismatch")
        self.assertEqual(self.check(observed_name="Store B"), "store_mismatch")

    def test_hidden_ambiguous_and_wrong_host_do_not_verify(self):
        for change in ({"all_visible": False}, {"scope_count": 2}, {"id_count": 0},
                       {"name_count": 2}, {"approved_host": False}, {"expected_id": None},
                       {"observed_name": ""}, {"observed_id": True}):
            with self.subTest(change=change):
                self.assertEqual(self.check(**change), "unverified")

    def test_profile_requires_real_review_and_allowed_host(self):
        profile = dict(version="test-v1", status="reviewed", allowed_hosts=["shangoue.meituan.com"],
                       frame_selector=None, scope_selector="#active-store", store_id_selector=".id",
                       store_name_selector=".name", store_id_attribute=None)
        self.assertEqual(validate_page_profile(profile), profile)
        for change in ({"status": "example_only"}, {"allowed_hosts": ["meituan.com.evil.test"]},
                       {"store_id_attribute": "onclick"}, {"scope_selector": ""}):
            with self.assertRaises(ValueError):
                validate_page_profile(dict(profile, **change))

    def test_report_permissions_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            write_report({"status": "network_unavailable"}, path)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            with self.assertRaises(FileExistsError):
                write_report({}, path)


if __name__ == "__main__":
    unittest.main()
