#!/usr/bin/env python3
"""
读取美团商家后台流量分析页面数据
"""

import asyncio
import json
from pathlib import Path
from playwright.async_api import async_playwright

COOKIE_FILE = Path(__file__).parent / "meituan_cookies.json"
TARGET_URL = "https://shangoue.meituan.com/#/seller/business-traffic-analysis/BusinessTrafficAnalysisPC"
SCREENSHOT_FILE = Path(__file__).parent / "traffic_screenshot.png"


async def main():
    print("🚀 启动流量数据读取...")

    cookies = json.loads(COOKIE_FILE.read_text())

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=False,
            args=["--disable-blink-features=AutomationControlled"],
        )
        context = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            locale="zh-CN",
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36",
        )
        await context.add_cookies(cookies)

        page = await context.new_page()

        # 监听所有 XHR/fetch 请求，捕获接口数据
        api_responses = []

        async def handle_response(response):
            url = response.url
            if "meituan" in url and response.status == 200:
                content_type = response.headers.get("content-type", "")
                if "json" in content_type:
                    try:
                        body = await response.json()
                        api_responses.append({"url": url, "data": body})
                    except Exception:
                        pass

        page.on("response", handle_response)

        print(f"📱 正在访问: {TARGET_URL}")
        await page.goto(TARGET_URL, wait_until="domcontentloaded")

        # 等待页面渲染完成
        print("⏳ 等待页面加载...")
        await asyncio.sleep(8)

        # 截图
        await page.screenshot(path=str(SCREENSHOT_FILE), full_page=True)
        print(f"📸 截图已保存: {SCREENSHOT_FILE}")

        # 提取页面上所有可见文本数据
        print("\n📊 正在提取页面数据...")

        # 尝试提取所有数字/指标数据
        page_text = await page.evaluate("""
            () => {
                // 获取所有可见文本节点
                const walker = document.createTreeWalker(
                    document.body,
                    NodeFilter.SHOW_TEXT,
                    null,
                    false
                );
                const texts = [];
                let node;
                while (node = walker.nextNode()) {
                    const text = node.textContent.trim();
                    if (text.length > 0 && text.length < 200) {
                        texts.push(text);
                    }
                }
                return texts;
            }
        """)

        # 提取表格数据
        tables = await page.evaluate("""
            () => {
                const tables = [];
                document.querySelectorAll('table').forEach(table => {
                    const rows = [];
                    table.querySelectorAll('tr').forEach(tr => {
                        const cells = [];
                        tr.querySelectorAll('th, td').forEach(cell => {
                            cells.push(cell.textContent.trim());
                        });
                        if (cells.length > 0) rows.push(cells);
                    });
                    if (rows.length > 0) tables.push(rows);
                });
                return tables;
            }
        """)

        # 提取所有带数据属性的元素
        data_elements = await page.evaluate("""
            () => {
                const results = [];
                // 找标签+数值的组合（通常是指标卡片）
                const cards = document.querySelectorAll('[class*="card"], [class*="item"], [class*="metric"], [class*="data"], [class*="stat"], [class*="number"], [class*="count"]');
                cards.forEach(card => {
                    const text = card.textContent.trim().replace(/\\s+/g, ' ');
                    if (text.length > 0 && text.length < 500) {
                        results.push(text);
                    }
                });
                return [...new Set(results)];
            }
        """)

        print("\n" + "="*60)
        print("📡 捕获到的 API 接口数据：")
        print("="*60)
        if api_responses:
            for resp in api_responses:
                print(f"\n🔗 URL: {resp['url']}")
                print(f"   数据: {json.dumps(resp['data'], ensure_ascii=False, indent=2)[:500]}...")
        else:
            print("  未捕获到 JSON 接口（页面可能用 SSR 或其他方式加载）")

        print("\n" + "="*60)
        print("📋 页面可见文本（过滤后）：")
        print("="*60)
        # 过滤无意义的文本
        meaningful = [t for t in page_text if len(t) > 1 and not t.isspace()]
        for t in meaningful[:100]:
            print(f"  {t}")

        print("\n" + "="*60)
        print("📊 数据卡片内容：")
        print("="*60)
        for item in data_elements[:30]:
            print(f"  {item}")

        print("\n" + "="*60)
        print("📑 表格数据：")
        print("="*60)
        for table in tables:
            for row in table:
                print(f"  {' | '.join(row)}")

        # 保存所有数据到文件
        output = {
            "api_responses": api_responses,
            "page_texts": meaningful,
            "data_cards": data_elements,
            "tables": tables,
        }
        output_file = Path(__file__).parent / "traffic_data.json"
        output_file.write_text(json.dumps(output, ensure_ascii=False, indent=2))
        print(f"\n💾 完整数据已保存到: {output_file}")

        print("\n💡 按 Ctrl+C 退出")
        try:
            await asyncio.sleep(3600)
        except KeyboardInterrupt:
            pass

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
