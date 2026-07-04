#!/usr/bin/env python3
"""
一次性探索脚本：从美团闪购门户进入「门店推广」页面，
拦截所有 JSON 接口（含 iframe），保存到 promo_data.json 供分析。
"""

import asyncio
import json
from pathlib import Path
from playwright.async_api import async_playwright

COOKIE_FILE     = Path(__file__).parent / "meituan_cookies.json"
OUTPUT_FILE     = Path(__file__).parent / "promo_data.json"
SCREENSHOT_FILE = Path(__file__).parent / "promo_screenshot.png"

PORTAL_URL = "https://shangoue.meituan.com/#/seller/home"

# 感兴趣的域名关键词
INTERESTING = ["waimaieapp.meituan.com", "shangoue.meituan.com/ad", "meituan.com/ad"]
# 要跳过的噪音接口
SKIP = ["horn", "lxsdk", "cat-config", "logan", "H5guard", "edgedata",
        "catfront", "metric", "pv?", "speed?", "batch?", "api/log",
        "pushToken", "report/log", "msp.meituan", "certificates.meituan"]


async def main():
    print("🚀 启动推广页面数据探索...")

    cookies = json.loads(COOKIE_FILE.read_text())
    all_responses = []   # 所有域名（含 waimaieapp）
    ad_responses  = []   # 仅推广相关

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=False,
            args=["--disable-blink-features=AutomationControlled"],
        )
        context = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            locale="zh-CN",
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/148.0.0.0 Safari/537.36"
            ),
        )
        await context.add_cookies(cookies)

        # ── 用 context 级别监听，捕获所有 frame（含 iframe）的响应 ──
        async def handle_response(response):
            url = response.url
            if response.status != 200:
                return
            content_type = response.headers.get("content-type", "")
            if "json" not in content_type:
                return
            if any(s in url for s in SKIP):
                return
            try:
                body = await response.json()
            except Exception:
                return

            # 记录所有 waimaieapp 或 shangoue ad 接口
            is_interesting = any(k in url for k in INTERESTING)
            if is_interesting:
                ad_responses.append({"url": url, "data": body})
                print(f"  🎯 AD API: {url[:120]}")
            else:
                all_responses.append({"url": url, "data": body})
                print(f"  📡 {url[:100]}")

        context.on("response", handle_response)

        page = await context.new_page()

        # ── Step 1: 访问门户主页 ──
        print(f"\n📱 访问门户主页: {PORTAL_URL}")
        await page.goto(PORTAL_URL, wait_until="domcontentloaded")
        await asyncio.sleep(8)

        # ── Step 2: 通过门户 hash 跳转到门店推广 ──
        print("\n📱 通过门户跳转到门店推广...")
        await page.evaluate("window.location.hash = 'https://waimaieapp.meituan.com/ad/v1/pc'")
        await asyncio.sleep(5)

        # ── Step 3: 点击「门店推广」菜单 ──
        try:
            clicked = await page.evaluate("""
                () => {
                    const all = document.querySelectorAll('*');
                    for (const el of all) {
                        if (el.childElementCount === 0 && el.textContent.trim() === '门店推广') {
                            el.click();
                            return true;
                        }
                    }
                    return false;
                }
            """)
            if clicked:
                print("✅ 点击了「门店推广」菜单")
        except Exception as e:
            print(f"⚠️  点击失败: {e}")

        await asyncio.sleep(12)

        # ── Step 4: 检查 iframe，进入一站式推广子页面 ──
        frames = page.frames
        print(f"\n📐 当前 frames: {len(frames)}")
        for f in frames:
            print(f"  Frame URL: {f.url[:120]}")

        # 找到 waimaieapp iframe，并通过 hash 导航到 onestop 页面
        onestop_frame = None
        for f in frames:
            if f.url.startswith("https://waimaieapp.meituan.com/"):
                onestop_frame = f
                break

        if onestop_frame:
            print(f"✅ 找到 waimaieapp iframe: {onestop_frame.url[:80]}")
            # 通过 hash 导航到一站式页面
            try:
                await onestop_frame.evaluate(
                    "window.location.hash = '/subapp/isomor_sg_onestop/pages/onestop/index'"
                )
                print("✅ 已导航到一站式页面 (hash)")
            except Exception as e:
                print(f"⚠️  iframe hash 导航失败: {e}")
                # 备选：在主页面中点击一站式按钮
                for frame in frames:
                    try:
                        clicked2 = await frame.evaluate("""
                            () => {
                                const els = document.querySelectorAll('*');
                                for (const el of els) {
                                    if (el.childElementCount === 0 && el.textContent.trim() === '一站式') {
                                        el.click();
                                        return el.textContent.trim();
                                    }
                                }
                                return null;
                            }
                        """)
                        if clicked2:
                            print(f"✅ 点击了「{clicked2}」")
                            break
                    except Exception:
                        pass
        else:
            print("⚠️  未找到 waimaieapp iframe，尝试在所有 frame 中点击一站式")
            for frame in frames:
                try:
                    clicked2 = await frame.evaluate("""
                        () => {
                            const els = document.querySelectorAll('*');
                            for (const el of els) {
                                if (el.childElementCount === 0 && el.textContent.trim() === '一站式') {
                                    el.click();
                                    return el.textContent.trim();
                                }
                            }
                            return null;
                        }
                    """)
                    if clicked2:
                        print(f"✅ 点击了「{clicked2}」")
                        break
                except Exception:
                    pass

        await asyncio.sleep(15)

        # 再检查 frames 列表
        frames2 = page.frames
        print(f"\n📐 点击后 frames: {len(frames2)}")
        for f in frames2:
            print(f"  Frame URL: {f.url[:120]}")

        try:
            await page.screenshot(path=str(SCREENSHOT_FILE))
            print(f"📸 截图: {SCREENSHOT_FILE}")
        except Exception as e:
            print(f"⚠️  截图失败: {e}")

        # ── Step 5: 等待更多接口 ──
        print("\n⏳ 等待接口响应（15秒）...")
        await asyncio.sleep(15)

        print(f"\n✅ AD接口: {len(ad_responses)} 条  |  其他接口: {len(all_responses)} 条")

        output = {
            "ad_responses": ad_responses,
            "other_responses": all_responses,
        }
        OUTPUT_FILE.write_text(json.dumps(output, ensure_ascii=False, indent=2))
        print(f"💾 已保存: {OUTPUT_FILE}")

        if ad_responses:
            print("\n🎯 推广接口详情：")
            for r in ad_responses:
                preview = json.dumps(r["data"], ensure_ascii=False)[:400]
                print(f"\n  URL: {r['url']}")
                print(f"  DATA: {preview}")
        else:
            print("\n⚠️  未捕获到推广接口，请查看截图确认页面状态")
            print("   其他接口 URL 列表：")
            for r in all_responses[:20]:
                print(f"    {r['url']}")

        print("\n💡 按 Ctrl+C 退出")
        try:
            await asyncio.sleep(30)
        except KeyboardInterrupt:
            pass

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
