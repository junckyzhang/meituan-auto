#!/usr/bin/env python3
"""
美团商家后台自动登录脚本
从 Chrome Cookie 数据库读取并解密 Cookie（macOS Keychain），
注入到 Playwright 实现免登录自动化操作
"""

import asyncio
import hashlib
import json
import shutil
import sqlite3
import subprocess
import tempfile
from pathlib import Path

from Crypto.Cipher import AES
from playwright.async_api import async_playwright

# 配置
MEITUAN_URL = "https://waimaie.meituan.com"
COOKIE_FILE = Path(__file__).parent / "meituan_cookies.json"
CHROME_COOKIE_DB = Path.home() / "Library/Application Support/Google/Chrome/Default/Cookies"

TARGET_DOMAIN_SUFFIX = ".meituan.com"


def get_chrome_encryption_key():
    """从 macOS Keychain 获取 Chrome Cookie 加密密钥"""
    result = subprocess.run(
        ["security", "find-generic-password", "-w", "-a", "Chrome", "-s", "Chrome Safe Storage"],
        capture_output=True, text=True
    )
    if result.returncode != 0:
        raise RuntimeError(f"无法从 Keychain 获取 Chrome 密钥: {result.stderr.strip()}")
    password = result.stdout.strip().encode("utf-8")
    # PBKDF2 派生 AES-128 密钥
    key = hashlib.pbkdf2_hmac("sha1", password, b"saltysalt", 1003, dklen=16)
    return key


def decrypt_chrome_cookie(encrypted_value: bytes, key: bytes) -> str:
    """解密 Chrome macOS v10 格式的 Cookie 值"""
    if not encrypted_value or len(encrypted_value) < 3:
        return ""
    prefix = encrypted_value[:3]
    if prefix != b"v10":
        # 旧版未加密
        return encrypted_value.decode("utf-8", errors="ignore")
    # 去掉 v10 前缀，IV 为 16 字节空格
    payload = encrypted_value[3:]
    iv = b" " * 16
    cipher = AES.new(key, AES.MODE_CBC, iv)
    decrypted = cipher.decrypt(payload)
    # PKCS7 去填充
    pad_len = decrypted[-1]
    if pad_len < 1 or pad_len > 16:
        return ""
    plaintext = decrypted[:-pad_len]
    # Chrome 新版本（128+）在明文前加了 32 字节随机前缀，需跳过
    if len(plaintext) > 32:
        candidate = plaintext[32:]
        if all(32 <= b <= 126 for b in candidate):
            return candidate.decode("utf-8", errors="ignore")
    # 回退：直接尝试全部明文
    return plaintext.decode("utf-8", errors="ignore")


def extract_chrome_cookies():
    """从 Chrome Cookie 数据库提取并解密美团 Cookie"""
    if not CHROME_COOKIE_DB.exists():
        print(f"❌ 找不到 Chrome Cookie 文件: {CHROME_COOKIE_DB}")
        return []

    print("🔑 正在从 Keychain 获取 Chrome 加密密钥...")
    try:
        key = get_chrome_encryption_key()
        print("✅ 密钥获取成功")
    except Exception as e:
        print(f"❌ 获取密钥失败: {e}")
        return []

    # 复制数据库（Chrome 可能锁定原文件）
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    shutil.copy2(CHROME_COOKIE_DB, tmp_path)

    cookies = []
    try:
        conn = sqlite3.connect(tmp_path)
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT host_key, name, path, is_secure, expires_utc, is_httponly, value, encrypted_value
            FROM cookies
            WHERE host_key LIKE ?
            """,
            (f"%{TARGET_DOMAIN_SUFFIX}",),
        )
        rows = cursor.fetchall()
        conn.close()
        print(f"📦 找到 {len(rows)} 条美团 Cookie，开始解密...")

        for host_key, name, path, is_secure, expires_utc, is_httponly, value, encrypted_value in rows:
            if encrypted_value:
                cookie_value = decrypt_chrome_cookie(bytes(encrypted_value), key)
            else:
                cookie_value = value or ""

            if not cookie_value:
                continue

            # 过滤掉含控制字符的 Cookie
            if any(ord(c) < 32 for c in cookie_value):
                continue

            expires = None
            if expires_utc and expires_utc > 0:
                expires = (expires_utc / 1_000_000) - 11644473600

            cookies.append({
                "name": name,
                "value": cookie_value,
                "domain": host_key,
                "path": path,
                "secure": bool(is_secure),
                "httpOnly": bool(is_httponly),
                **({"expires": int(expires)} if expires and expires > 0 else {}),
            })

        print(f"✅ 成功解密 {len(cookies)} 条 Cookie")
    except Exception as e:
        print(f"❌ 读取 Cookie 失败: {e}")
    finally:
        tmp_path.unlink(missing_ok=True)

    return cookies


def save_cookies_to_file(cookies):
    COOKIE_FILE.write_text(json.dumps(cookies, indent=2, ensure_ascii=False))
    print(f"💾 Cookie 已保存到: {COOKIE_FILE}")


async def check_login_status(page):
    current_url = page.url
    print(f"  [debug] 当前URL: {current_url}")
    # 美团商家后台可能跳转到多个子域名
    merchant_domains = ["waimaie.meituan.com", "shangoue.meituan.com", "e.meituan.com"]
    login_paths = ["login", "passport", "login_gw"]
    for domain in merchant_domains:
        if domain in current_url:
            if not any(kw in current_url.lower() for kw in login_paths):
                return True
    return False


async def main():
    print("🚀 美团商家后台 - Cookie 提取并验证登录")
    print("=" * 60)

    print("\n📥 Step 1: 从 Chrome 读取并解密美团 Cookie...")
    cookies = extract_chrome_cookies()

    if not cookies:
        print("❌ 未能提取到有效 Cookie，请确认已在 Chrome 中登录美团商家后台")
        return

    save_cookies_to_file(cookies)

    print("\n🔍 Step 2: 启动 Playwright 验证登录状态...")
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=False,
            args=["--disable-blink-features=AutomationControlled"],
        )
        context = await browser.new_context(
            viewport={"width": 1280, "height": 800},
            locale="zh-CN",
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36",
        )
        await context.add_cookies(cookies)
        print(f"✅ 已注入 {len(cookies)} 条 Cookie")

        page = await context.new_page()
        print(f"📱 正在访问: {MEITUAN_URL}")
        await page.goto(MEITUAN_URL, wait_until="domcontentloaded")
        await asyncio.sleep(4)

        if await check_login_status(page):
            print("\n✅ 登录验证成功！可以开始自动化操作")
            print(f"📄 当前页面: {page.url}")
        else:
            print("\n⚠️  Cookie 注入后仍在登录页，Cookie 可能已过期")
            print(f"📄 当前页面: {page.url}")
            print("👉 请在 Chrome 中重新登录美团后再运行本脚本")

        print("\n💡 浏览器保持打开，按 Ctrl+C 退出")
        try:
            await asyncio.sleep(3600)
        except KeyboardInterrupt:
            print("\n👋 退出")
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
