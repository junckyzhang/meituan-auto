"""Read only the selected macOS Chrome profile's Meituan cookies.

No cookie material is sent to the web service or printed. Chrome's Keychain
secret is requested only when the user verifies a selected existing profile.
"""
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time


class ExistingChromeError(Exception):
    def __init__(self, code, stage=None, diagnostic=None, collection_failure=None):
        super().__init__(code)
        self.stage = stage
        self.identity_diagnostic = diagnostic
        self.collection_failure = collection_failure


def chrome_root():
    if sys.platform != "darwin":
        raise ExistingChromeError("EXISTING_CHROME_UNSUPPORTED")
    return Path.home() / "Library/Application Support/Google/Chrome"


def inventory(root=None):
    root = root if root is not None else chrome_root()
    state = root / "Local State"
    if not root.exists():return []
    cache={};active=[]
    try:
        profile=json.loads(state.read_text()).get('profile',{}) if state.is_file() and not state.is_symlink() else {}
        cache=profile.get('info_cache',{});active=profile.get('last_active_profiles',[])
        if not isinstance(cache,dict):cache={}
        if not isinstance(active,list):active=[]
    except (OSError,ValueError,AttributeError):
        pass # Chrome may be rewriting Local State; Preferences can still identify new profiles.
    try:folders=list(root.iterdir())
    except OSError:
        raise ExistingChromeError("CHROME_INVENTORY_UNAVAILABLE") from None
    result=[]
    for path in folders:
        directory=path.name
        if not re.fullmatch(r'Default|Profile [0-9]+',directory) or path.is_symlink() or not path.is_dir():continue
        info=cache.get(directory,{})
        if not isinstance(info,dict):info={}
        preferences=path/'Preferences';local={}
        try:
            if preferences.is_file() and not preferences.is_symlink():local=json.loads(preferences.read_text()).get('profile',{})
        except (OSError,ValueError,AttributeError):pass
        if not isinstance(local,dict):local={}
        if directory not in cache and not local:continue
        result.append({'directory':directory,'name':str(info.get('name') or local.get('name') or directory)[:160]})
    # Chrome's active-profile registry is a preference for ordering, not proof
    # that a window is still open. No emails, cookies or tab URLs are read.
    def order(item):
        directory=item['directory']
        return (active.index(directory) if directory in active else len(active),
                -1 if directory=='Default' else int(directory.split()[1]))
    if not result and state.exists() and not cache:
        raise ExistingChromeError('CHROME_INVENTORY_UNAVAILABLE')
    return sorted(result,key=order)


def selected_profile(directory, root=None):
    root = root if root is not None else chrome_root()
    if not isinstance(directory, str) or not re.fullmatch(r"Default|Profile [0-9]+", directory):
        raise ExistingChromeError("SOURCE_PROFILE_NOT_FOUND")
    if directory not in {item["directory"] for item in inventory(root)}:
        raise ExistingChromeError("SOURCE_PROFILE_NOT_FOUND")
    path = root / directory
    if path.resolve().parent != root.resolve() or path.is_symlink():
        raise ExistingChromeError("SOURCE_PROFILE_NOT_FOUND")
    return path


def open_login(directory, url):
    open_profile_url(directory, url)


def open_profile_url(directory, url):
    profile = selected_profile(directory)
    # A normal Chrome window, with the chosen profile's existing credentials.
    try:
        process = subprocess.Popen(["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                                    "--user-data-dir=" + str(profile.parent),
                                    "--profile-directory=" + directory, url],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            code = process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            return
        if code:
            raise ExistingChromeError("SOURCE_CHROME_OPEN_FAILED")
    except (OSError, subprocess.SubprocessError):
        raise ExistingChromeError("SOURCE_CHROME_OPEN_FAILED") from None


def encryption_key():
    try:
        result = subprocess.run(["/usr/bin/security", "find-generic-password", "-w",
                                 "-a", "Chrome", "-s", "Chrome Safe Storage"],
                                check=True, capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        raise ExistingChromeError("CHROME_KEYCHAIN_DENIED") from None
    return hashlib.pbkdf2_hmac("sha1", result.stdout.rstrip(b"\r\n"), b"saltysalt", 1003, 16)


def decrypt_value(encrypted, key, host, schema_version):
    from Crypto.Cipher import AES
    if not encrypted.startswith(b"v10") or not encrypted[3:] or len(encrypted[3:]) % 16:
        raise ExistingChromeError("CHROME_COOKIE_FORMAT_UNSUPPORTED")
    value = AES.new(key, AES.MODE_CBC, iv=b" " * 16).decrypt(encrypted[3:])
    padding = value[-1]
    if padding < 1 or padding > 16 or value[-padding:] != bytes([padding]) * padding:
        raise ExistingChromeError("CHROME_COOKIE_DECRYPT_FAILED")
    value = value[:-padding]
    if schema_version >= 24:
        digest = hashlib.sha256(host.encode()).digest()
        if value[:32] != digest:
            raise ExistingChromeError("CHROME_COOKIE_DECRYPT_FAILED")
        value = value[32:]
    try:
        return value.decode("utf-8")
    except UnicodeError:
        raise ExistingChromeError("CHROME_COOKIE_DECRYPT_FAILED") from None


def read_meituan_cookies(directory, root=None, key_provider=encryption_key):
    profile = selected_profile(directory, root)
    path = next((profile / p for p in ("Network/Cookies", "Cookies") if (profile / p).is_file()), None)
    if path is None or path.is_symlink() or profile.resolve() not in path.resolve().parents:
        raise ExistingChromeError("SOURCE_COOKIE_DATABASE_MISSING")
    try:
        # Read a transaction snapshot, including WAL; no unlocked file copy or
        # immutable=1 shortcut that could silently miss a newly completed login.
        from contextlib import closing
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=3)) as connection:
            connection.execute("BEGIN")
            version = int(connection.execute("SELECT value FROM meta WHERE key='version'").fetchone()[0])
            records = connection.execute("""SELECT host_key,name,path,is_secure,expires_utc,is_httponly,
                value,encrypted_value,samesite,top_frame_site_key FROM cookies
                WHERE host_key='meituan.com' OR host_key LIKE '%.meituan.com'""").fetchall()
    except (OSError, sqlite3.Error, TypeError, ValueError):
        raise ExistingChromeError("SOURCE_COOKIES_UNAVAILABLE") from None
    key, cookies, now = None, [], time.time()
    for host, name, path, secure, expires, http_only, plain, encrypted, same_site, partition in records:
        if host.lstrip(".") != "meituan.com" and not host.endswith(".meituan.com"):
            continue
        expiry = expires / 1000000 - 11644473600 if expires else -1
        if expiry != -1 and expiry <= now:
            continue
        # Partitioned cookies cannot be safely flattened into another top-level site.
        if partition:
            raise ExistingChromeError("CHROME_PARTITIONED_COOKIE_UNSUPPORTED")
        if encrypted:
            if key is None:
                key = key_provider()
            plain = decrypt_value(bytes(encrypted), key, host, version)
        if not plain:
            continue
        cookie = dict(name=name, value=plain, domain=host, path=path,
                      secure=bool(secure), httpOnly=bool(http_only), expires=expiry)
        if same_site in {0, 1, 2}:
            cookie["sameSite"] = {0: "None", 1: "Lax", 2: "Strict"}[same_site]
        cookies.append(cookie)
    if not cookies:
        raise ExistingChromeError("SOURCE_LOGIN_REQUIRED")
    return cookies
