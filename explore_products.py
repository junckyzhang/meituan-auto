#!/usr/bin/env python3
"""
一次性探索脚本：访问美团闪购「商品列表」页面，
拦截所有 JSON 接口（含 iframe），保存到 products_data.json 供分析。

目的：找出返回每件 SKU 的 名称 / 月销 / 库存 的接口 URL 与字段名，
用以确定 collect_products.py 的拦截规则。
"""

import asyncio
import json
from pathlib import Path
from playwright.async_api import async_playwright

COOKIE_FILE     = Path(__file__).parent / "meituan_cookies.json"
OUTPUT_FILE     = Path(__file__).parent / "products_data.json"
SCREENSHOT_FILE = Path(__file__).parent / "products_screenshot.png"

TARGET_URL = "https://shangoue.meituan.com/#/reuse/sc/product/page/list/product/list"

INTERESTING = ["shangoue.meituan.com", "waimaieapp.meituan.com", "meituan.com/sc", "meituan.com/product"]
SKIP = ["horn", "lxsdk", "cat-config", "logan", "H5guard", "edgedata",
        "catfront", "metric", "pv?", "speed?", "batch?", "api/log",
        "pushToken", "report/log", "msp.meituan", "certificates.meituan",
        "/static/", ".js", ".css", ".png", ".jpg", ".svg", ".woff"]

# 关键词命中即视为「疑似商品列表接口」，方便人工筛查
KEYWORDS_HINT = ["product", "sku", "spu", "goods", "stock", "inventory",
                 "monthSale", "monthSales", "saleCount", "month_sale"]


async def main():
    print("🚀 启动商品列表页面数据探索...")

    if not COOKIE_FILE.exists():
        print("❌ 未找到 Cookie 文件，请先运行 login.py")
        return

    cookies = json.loads(COOKIE_FILE.read_text())
    all_responses = []
    hit_responses = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-setuid-sandbox",
            ],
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

        async def handle_response(response):
            url = response.url
            if response.status != 200:
                return
            content_type = response.headers.get("content-type", "")
            if "json" not in content_type:
                return
            if any(s in url for s in SKIP):
                return
            if not any(k in url for k in INTERESTING):
                return
            try:
                body = await response.json()
            except Exception:
                return

            entry = {"url": url, "data": body}

            body_str = json.dumps(body, ensure_ascii=False)[:5000]
            if any(k.lower() in (url + body_str).lower() for k in KEYWORDS_HINT):
                hit_responses.append(entry)
                print(f"  🎯 HIT: {url[:140]}")
            else:
                all_responses.append(entry)
                print(f"  📡 {url[:140]}")

        context.on("response", handle_response)

        page = await context.new_page()
        print(f"\n📱 打开商品列表页: {TARGET_URL}")
        await page.goto(TARGET_URL, wait_until="domcontentloaded", timeout=90000)

        # 等待页面渲染 + 接口返回（30s）
        print("⏳ 等待 30 秒以捕获分页/详情接口...")
        await asyncio.sleep(30)

        # 尝试触发翻页：滚动到底部，看是否懒加载
        try:
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            await asyncio.sleep(5)
        except Exception:
            pass

        # 尝试点击「下一页」（若存在）
        try:
            clicked = await page.evaluate("""
                () => {
                    const candidates = ['下一页', 'Next', 'next-page'];
                    for (const txt of candidates) {
                        for (const el of document.querySelectorAll('button, a, span, li, div')) {
                            if (el.childElementCount === 0 && el.textContent.trim() === txt) {
                                el.click();
                                return txt;
                            }
                        }
                    }
                    return null;
                }
            """)
            if clicked:
                print(f"✅ 点击「{clicked}」")
                await asyncio.sleep(8)
        except Exception as e:
            print(f"⚠️  翻页尝试失败: {e}")

        try:
            await page.screenshot(path=str(SCREENSHOT_FILE), full_page=True)
            print(f"📸 截图: {SCREENSHOT_FILE}")
        except Exception as e:
            print(f"⚠️  截图失败: {e}")

        # 列出所有 frame，便于定位
        print(f"\n📐 frames: {len(page.frames)}")
        for f in page.frames:
            print(f"  Frame URL: {f.url[:160]}")

        print(f"\n✅ 命中疑似商品接口: {len(hit_responses)} 条  |  其他: {len(all_responses)} 条")

        output = {
            "target_url": TARGET_URL,
            "hit_responses": hit_responses,
            "other_responses": all_responses,
        }
        OUTPUT_FILE.write_text(json.dumps(output, ensure_ascii=False, indent=2))
        print(f"💾 已保存: {OUTPUT_FILE}")

        if hit_responses:
            print("\n🎯 命中接口详情：")
            for r in hit_responses:
                preview = json.dumps(r["data"], ensure_ascii=False)[:500]
                print(f"\n  URL: {r['url']}")
                print(f"  DATA: {preview}")
        else:
            print("\n⚠️  未命中关键词；请打开 products_data.json 手工查 other_responses")
            for r in all_responses[:30]:
                print(f"    {r['url']}")

        print("\n💡 浏览器保留 60 秒供观察，按 Ctrl+C 提前退出")
        try:
            await asyncio.sleep(2)
        except KeyboardInterrupt:
            pass

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
