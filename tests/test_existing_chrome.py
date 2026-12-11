import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from scripts.existing_chrome import (ExistingChromeError, inventory, selected_profile,
                                     read_meituan_cookies, decrypt_value, open_login)
from scripts.chrome_worker import ChromeOwner, BrowserError
from test_collection import identity_evidence


class ExistingProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.profile = self.root / "Profile 2"
        self.profile.mkdir()
        (self.root / "Local State").write_text(json.dumps({"profile": {"info_cache": {
            "Profile 2": {"name": "重庆001"}, "../escape": {"name": "invalid"}, "Profile 3": {"name": "missing"}}}}))
        self.db = self.profile / "Cookies"
        with sqlite3.connect(self.db) as c:
            c.executescript("""CREATE TABLE meta(key TEXT,value TEXT); INSERT INTO meta VALUES('version','24');
                CREATE TABLE cookies(host_key TEXT,name TEXT,path TEXT,is_secure INTEGER,expires_utc INTEGER,
                is_httponly INTEGER,value TEXT,encrypted_value BLOB,samesite INTEGER,top_frame_site_key TEXT);""")
        self.key = b"0" * 16

    def encrypt(self, host, value, version=24):
        from Crypto.Cipher import AES
        raw = (hashlib.sha256(host.encode()).digest() if version >= 24 else b"") + value.encode()
        pad = 16 - len(raw) % 16
        return b"v10" + AES.new(self.key, AES.MODE_CBC, iv=b" "*16).encrypt(raw + bytes([pad]) * pad)

    def insert(self, host=".meituan.com", value="selected-secret", expires=0, partition="", encrypted=True):
        with sqlite3.connect(self.db) as c:
            c.execute("INSERT INTO cookies VALUES(?,?,?,?,?,?,?,?,?,?)", (host,"session","/",1,expires,1,
                      "" if encrypted else value,self.encrypt(host,value) if encrypted else b"",1,partition))

    def test_inventory_returns_only_real_named_profile_folders(self):
        self.assertEqual(inventory(self.root), [{"directory": "Profile 2", "name": "重庆001"}])
        for folder in ("../Profile 2", "Profile 3", "Default", "Profile 2/../Default"):
            with self.assertRaises(ExistingChromeError):
                selected_profile(folder, self.root)

    def test_new_opened_profile_preferences_are_found_before_global_cache_updates(self):
        new=self.root/'Profile 4';new.mkdir()
        (new/'Preferences').write_text(json.dumps({'profile':{'name':'新门店004'},'account_info':[{'email':'private@example.com'}]}))
        found=inventory(self.root)
        self.assertEqual(found,[{'directory':'Profile 2','name':'重庆001'},{'directory':'Profile 4','name':'新门店004'}])
        self.assertEqual(selected_profile('Profile 4',self.root),new)
        self.assertNotIn('private',json.dumps(found))
        (self.root/'Local State').write_text('{')
        self.assertEqual(inventory(self.root),[{'directory':'Profile 4','name':'新门店004'}])

    def test_active_profiles_are_ordered_first_without_hiding_other_created_accounts(self):
        cache={'Profile 2':{'name':'重庆001'},'Profile 10':{'name':'十店'},'Default':{'name':'默认'}}
        for directory in ('Profile 10','Default'):(self.root/directory).mkdir()
        (self.root/'Local State').write_text(json.dumps({'profile':{'info_cache':cache,'last_active_profiles':['Profile 10','Profile 2']}}))
        self.assertEqual([p['directory'] for p in inventory(self.root)],['Profile 10','Profile 2','Default'])

    def test_profile_discovery_rejects_symlinks_and_reports_unreadable_inventory(self):
        (self.root/'Profile 8').symlink_to(self.profile,target_is_directory=True)
        (self.root/'Profile 9').mkdir();(self.root/'Profile 9'/'Preferences').symlink_to(self.root/'Local State')
        self.assertEqual(len(inventory(self.root)),1)
        (self.root/'Local State').write_text('{')
        with self.assertRaisesRegex(ExistingChromeError,'CHROME_INVENTORY_UNAVAILABLE'):inventory(self.root)

    def test_rejects_symlink_cookie_database(self):
        self.db.rename(self.root / "other")
        self.db.symlink_to(self.root / "other")
        with self.assertRaises(ExistingChromeError):
            read_meituan_cookies("Profile 2", self.root, lambda: self.key)

    def test_reads_selected_profile_only_and_filters_other_domains(self):
        self.insert()
        self.insert("meituan.com.evil.test", "unrelated")
        self.insert(".google.com", "unrelated")
        before = self.db.read_bytes()
        cookies = read_meituan_cookies("Profile 2", self.root, lambda: self.key)
        self.assertEqual(len(cookies), 1)
        self.assertEqual(cookies[0]["value"], "selected-secret")
        self.assertEqual(cookies[0]["sameSite"], "Lax")
        self.assertEqual(self.db.read_bytes(), before)

    def test_schema_24_host_hash_is_validated_and_old_version_does_not_strip_value(self):
        encrypted = self.encrypt(".meituan.com", "123")
        self.assertEqual(decrypt_value(encrypted, self.key, ".meituan.com", 24), "123")
        with self.assertRaises(ExistingChromeError):
            decrypt_value(encrypted, self.key, "waimaie.meituan.com", 24)
        old = "a" * 64
        self.assertEqual(decrypt_value(self.encrypt("host",old,23), self.key,"host",23), old)
        with self.assertRaises(ExistingChromeError):
            decrypt_value(b"v20"+encrypted[3:], self.key, ".meituan.com", 24)

    def test_plaintext_cookie_and_expired_cookie_do_not_request_keychain(self):
        provider = MagicMock(side_effect=AssertionError("Keychain must not be queried"))
        self.insert(value="plain", encrypted=False)
        self.insert(expires=int((time.time()+11644473600-60)*1000000))
        self.assertEqual(read_meituan_cookies("Profile 2", self.root, provider)[0]["value"], "plain")
        provider.assert_not_called()

    def test_partitioned_and_empty_state_fail_without_silent_fallback(self):
        with self.assertRaisesRegex(ExistingChromeError, "SOURCE_LOGIN_REQUIRED"):
            read_meituan_cookies("Profile 2", self.root, lambda: self.key)
        self.insert(partition="https://meituan.com")
        with self.assertRaisesRegex(ExistingChromeError, "PARTITIONED"):
            read_meituan_cookies("Profile 2", self.root, lambda: self.key)

    def test_keychain_failure_is_propagated_without_other_profile_lookup(self):
        self.insert()
        with self.assertRaisesRegex(ExistingChromeError, "CHROME_KEYCHAIN_DENIED"):
            read_meituan_cookies("Profile 2", self.root, MagicMock(side_effect=ExistingChromeError("CHROME_KEYCHAIN_DENIED")))

    def test_live_sqlite_wal_is_read(self):
        with sqlite3.connect(self.db) as writer:
            writer.execute("PRAGMA journal_mode=WAL")
            self.insert()
            self.assertEqual(len(read_meituan_cookies("Profile 2",self.root,lambda:self.key)),1)

    def test_native_launch_uses_exact_profile_argument_without_shell(self):
        process = MagicMock()
        process.wait.return_value = 0
        with patch("scripts.existing_chrome.selected_profile") as selected, patch("scripts.existing_chrome.subprocess.Popen",return_value=process) as launch:
            selected.return_value = self.profile
            open_login("Profile 2", "https://waimaie.meituan.com/")
            selected.assert_called_once_with("Profile 2")
            self.assertIn("--profile-directory=Profile 2",launch.call_args.args[0])
            self.assertIn("--user-data-dir="+str(self.root),launch.call_args.args[0])
            self.assertNotIn("shell", launch.call_args.kwargs)
            self.assertNotIn("--new-window", launch.call_args.args[0])


class ExistingWorkerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.playwright = MagicMock()
        self.owner = ChromeOwner(self.playwright,Path(self.tmp.name).resolve(),{"meituan":{"status":"reviewed"}})
        self.command = {k:str(uuid4()) for k in ("workspace_id","channel_store_id","chrome_profile_id","cookie_id")}
        self.command.update(source_directory="Profile 2",chrome_profile_name="重庆001",kind="login",
                            platform="meituan",external_store_id="store-a")

    async def test_existing_login_opens_original_chrome_without_reading_cookies(self):
        with patch("scripts.chrome_worker.open_login") as launch, patch("scripts.existing_chrome.read_meituan_cookies") as read:
            self.assertEqual(await self.owner.execute(self.command),{"source_directory":"Profile 2"})
            launch.assert_called_once_with("Profile 2","https://shangoue.meituan.com/#/page/sellercenter/commonWrapper?tabId=20&menuId=800005")
            read.assert_not_called()
            self.playwright.chromium.launch_persistent_context.assert_not_called()

    async def test_desktop_verify_never_copies_cookies_or_launches_browser(self):
        bridge = MagicMock()
        bridge.execute = AsyncMock(return_value={'observed_store_id':'12345','source_directory':'Profile 2','identity_evidence':identity_evidence(store='12345',parts=[],method='store_details')})
        self.owner.desktop_bridge = bridge
        with patch('scripts.existing_chrome.read_meituan_cookies') as read:
            result = await self.owner.execute(dict(self.command, kind='verify'))
            self.assertEqual(result['observed_store_id'], '12345')
            read.assert_not_called()
        self.playwright.chromium.launch.assert_not_called()
        self.playwright.chromium.launch_persistent_context.assert_not_called()
        await self.owner.close()
        bridge.close.assert_not_called()

    async def test_desktop_wrong_store_is_rejected_without_closing_user_browser(self):
        bridge = MagicMock()
        bridge.execute = AsyncMock(return_value={'observed_store_id':'store-b','source_directory':'Profile 2'})
        self.owner.desktop_bridge = bridge
        with self.assertRaisesRegex(BrowserError, 'STORE_MISMATCH'):
            await self.owner.execute(dict(self.command, kind='agent.inspect'))
        self.playwright.chromium.launch.assert_not_called()
        bridge.close.assert_not_called()


if __name__ == "__main__":
    unittest.main()
