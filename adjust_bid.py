#!/usr/bin/env python3
"""
美团闪购一站式推广 - 出价调整脚本
通过stepper +/-按钮调整出价，JS直接点击正确的保存BUTTON，验证弹窗关闭和页面出价变化
可作为模块导入调用 adjust_bid(target_bid)，也可直接运行
"""

import asyncio
import json
import sys
from pathlib import Path
from playwright.async_api import async_playwright

COOKIE_FILE = Path(__file__).parent / "meituan_cookies.json"
SCREENSHOT_DIR = Path(__file__).parent

PROMO_URL = "https://shangoue.meituan.com/#https://waimaieapp.meituan.com/ad/v1/rpc?&device_uuid=!83881e76-7d07-461e-89ac-020fd23ffcb3&region_id=1000500100&bsid=KzQzbT7j6uKno0n2Da_SPNYDT_4iCXiR0mr0Ke0Pvng7L1VzBBN5XLlB3zShJ1uxUc72yLCTaCi8zJgVPJHo5Q&appType=3&acctType=200&poiCount=1&brandId=100083098&device_uuid=!83881e76-7d07-461e-89ac-020fd23ffcb3&region_id=1000500100&bsid=KzQzbT7j6uKno0n2Da_SPNYDT_4iCXiR0mr0Ke0Pvng7L1VzBBN5XLlB3zShJ1uxUc72yLCTaCi8zJgVPJHo5Q&appType=3&acctType=200&poiCount=1&brandId=100083098&device_uuid=!83881e76-7d07-461e-89ac-020fd23ffcb3&region_id=1000500100&bsid=KzQzbT7j6uKno0n2Da_SPNYDT_4iCXiR0mr0Ke0Pvng7L1VzBBN5XLlB3zShJ1uxUc72yLCTaCi8zJgVPJHo5Q&appType=3&acctType=200&poiCount=1&brandId=100083098#/subapp/isomor_sg_onestop/pages/onestop/index"

STEP = 0.1


async def _dismiss_popups(frame):
    """反复关闭所有已知弹窗直到没有新的弹出"""
    for _ in range(5):
        closed = await frame.evaluate("""() => {
            let count = 0;
            for (const btn of document.querySelectorAll('.pc-has-back-modal-btn-cancel')) {
                if (btn.offsetParent !== null) { btn.click(); count++; }
            }
            for (const btn of document.querySelectorAll(
                '.r2x-modal__close, [class*="modal-close"], [class*="popup-close"]')) {
                if (btn.offsetParent !== null) { btn.click(); count++; }
            }
            const texts = ['我知道了', '关闭', '知道了', '暂不调整', '不开启', '取消'];
            for (const el of document.querySelectorAll('*')) {
                if (el.childElementCount === 0 && el.offsetParent !== null
                    && texts.includes(el.textContent.trim())
                    && el.closest('[class*="modal"], [class*="popup"], [class*="dialog"]')) {
                    el.click(); count++;
                }
            }
            return count;
        }""")
        if closed == 0:
            break
        await asyncio.sleep(1)


async def adjust_bid(target_bid: str) -> dict:
    """
    调整出价到 target_bid。
    返回 dict: {ok: bool, old_bid: str, new_bid: str, msg: str}
    """
    if not COOKIE_FILE.exists():
        return {"ok": False, "old_bid": None, "new_bid": None, "msg": "Cookie文件不存在"}

    cookies = json.loads(COOKIE_FILE.read_text())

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
        page = await context.new_page()

        await page.goto(PROMO_URL, wait_until="domcontentloaded", timeout=90000)

        # 等待iframe和内容加载
        target_frame = None
        for i in range(90):
            for frame in page.frames:
                if frame.url.startswith("https://waimaieapp.meituan.com/"):
                    target_frame = frame
                    break
            if target_frame:
                try:
                    has = await target_frame.evaluate("""() => {
                        for (const el of document.querySelectorAll('*')) {
                            if (el.childElementCount === 0
                                && el.textContent.trim() === '曝光进店') return true;
                        }
                        return false;
                    }""")
                    if has:
                        break
                except Exception:
                    pass
            await asyncio.sleep(1)

        if not target_frame:
            await browser.close()
            return {"ok": False, "old_bid": None, "new_bid": None, "msg": "iframe未加载"}

        await _dismiss_popups(target_frame)

        # 点击曝光进店
        tab = target_frame.locator("text=曝光进店").first
        if await tab.count() > 0:
            await tab.click(force=True)
        await asyncio.sleep(5)

        await _dismiss_popups(target_frame)

        # 等待推广出价区域出现
        for _ in range(20):
            try:
                found = await target_frame.evaluate("""() => {
                    return !!document.querySelector('.promotion-bid');
                }""")
                if found:
                    break
            except Exception:
                pass
            await asyncio.sleep(1)

        # 点击推广出价打开编辑弹窗（带重试）
        bid_input = target_frame.locator("input.isomor-stepper-plus-input")
        for attempt in range(3):
            await _dismiss_popups(target_frame)
            await target_frame.evaluate("""() => {
                // 精确定位：.promotion-bid 容器内的 .daily-budget-right-new
                const bidContainer = document.querySelector('.promotion-bid');
                if (bidContainer) {
                    const rightDiv = bidContainer.querySelector('.daily-budget-right-new');
                    if (rightDiv) { rightDiv.click(); return; }
                }
                // 回退：通过"推广出价"文本标签向上找金额元素
                for (const el of document.querySelectorAll('*')) {
                    if (el.childElementCount === 0 && el.offsetParent !== null
                        && el.textContent.trim() === '推广出价') {
                        let container = el.parentElement;
                        for (let i = 0; i < 5 && container; i++) {
                            for (const child of container.querySelectorAll('*')) {
                                if (child === el) continue;
                                const t = child.textContent.trim();
                                if (t.match(/\\d+\\.?\\d*元/) && child.offsetParent !== null
                                    && child.tagName !== 'STYLE') {
                                    child.click(); return;
                                }
                            }
                            container = container.parentElement;
                        }
                        break;
                    }
                }
            }""")
            for _ in range(15):
                await asyncio.sleep(1)
                if await bid_input.count() > 0:
                    break
            if await bid_input.count() > 0:
                break
            await asyncio.sleep(2)

        if await bid_input.count() == 0:
            await browser.close()
            return {"ok": False, "old_bid": None, "new_bid": None, "msg": "未找到出价input"}

        current_val = await bid_input.input_value()
        current_float = float(current_val)
        target_float = float(target_bid)
        clicks_needed = round((target_float - current_float) / STEP)

        if clicks_needed == 0:
            await browser.close()
            return {"ok": True, "old_bid": current_val, "new_bid": current_val,
                    "msg": "出价已是目标值，无需调整"}

        # 点击+/-按钮
        btn_selector = "side-r" if clicks_needed > 0 else "side-l"
        for _ in range(abs(clicks_needed)):
            await target_frame.evaluate("""(selector) => {
                const btns = document.querySelectorAll('[class*="' + selector + '"]');
                for (const btn of btns) {
                    if (btn.className.includes('isomor-stepper-plus-' + selector)
                        && !btn.className.includes('wrapper')
                        && btn.offsetParent !== null) {
                        btn.click(); return;
                    }
                }
            }""", btn_selector)
            await asyncio.sleep(0.5)

        final_val = await bid_input.input_value()

        # 点击保存按钮
        save_result = await target_frame.evaluate("""() => {
            const confirmDiv = document.querySelector('.isomor-popup-btn-confirm');
            if (confirmDiv) {
                const btn = confirmDiv.querySelector('button');
                if (btn) { btn.click(); return true; }
            }
            const buttons = document.querySelectorAll('button.roo-btn-primary');
            for (const btn of buttons) {
                if (btn.textContent.trim().includes('保存') && btn.offsetParent !== null) {
                    btn.click(); return true;
                }
            }
            return false;
        }""")

        if not save_result:
            await browser.close()
            return {"ok": False, "old_bid": current_val, "new_bid": final_val,
                    "msg": "未找到保存按钮"}

        # 等待弹窗关闭
        popup_closed = False
        for i in range(15):
            await asyncio.sleep(1)
            if await bid_input.count() == 0:
                popup_closed = True
                break

        if not popup_closed:
            await browser.close()
            return {"ok": False, "old_bid": current_val, "new_bid": final_val,
                    "msg": "保存后弹窗未关闭"}

        await asyncio.sleep(3)

        # 验证页面出价（带重试）
        verify_val = None
        for _ in range(5):
            verify_val = await target_frame.evaluate("""() => {
                const bidContainer = document.querySelector('.promotion-bid');
                if (bidContainer) {
                    const rightDiv = bidContainer.querySelector('.daily-budget-right-new');
                    if (rightDiv) {
                        const m = rightDiv.textContent.trim().match(/(\\d+\\.?\\d*)元/);
                        if (m) return m[1];
                    }
                }
                for (const el of document.querySelectorAll('*')) {
                    if (el.childElementCount === 0 && el.offsetParent !== null
                        && el.textContent.trim() === '推广出价') {
                        let container = el.parentElement;
                        for (let i = 0; i < 5 && container; i++) {
                            for (const child of container.querySelectorAll('*')) {
                                if (child === el) continue;
                                const t = child.textContent.trim();
                                const m = t.match(/(\\d+\\.?\\d*)元/);
                                if (m && child.offsetParent !== null
                                    && child.tagName !== 'STYLE') return m[1];
                            }
                            container = container.parentElement;
                        }
                        break;
                    }
                }
                return null;
            }""")
            if verify_val is not None:
                break
            await asyncio.sleep(2)

        await browser.close()

        if verify_val is not None and abs(float(verify_val) - float(target_bid)) < 0.01:
            return {"ok": True, "old_bid": current_val, "new_bid": verify_val,
                    "msg": "调价成功"}
        else:
            return {"ok": False, "old_bid": current_val, "new_bid": verify_val,
                    "msg": f"验证失败，页面显示{verify_val}元"}


async def main():
    if len(sys.argv) > 1:
        target = sys.argv[1]
    else:
        target = "1.6"

    print(f"目标出价: {target}元")
    result = await adjust_bid(target)
    if result["ok"]:
        print(f"✅ 成功! 出价从 {result['old_bid']}元 调整为 {result['new_bid']}元")
    else:
        print(f"❌ 失败: {result['msg']}")


if __name__ == "__main__":
    asyncio.run(main())
