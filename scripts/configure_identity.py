"""Review a current-store DOM rule in the explicitly selected native Chrome profile.

No platform requests, cookies or page content are written to the rule file.
Used by managed profiles. Existing desktop profiles use the Chrome extension.
"""
import asyncio
import json
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from backend.app.browser_policy import PORTALS, MERCHANT_HOSTS
from scripts.chrome_worker import (BrowserError, observe_store,
                                   private_directory, private_json, validate_identity_profiles)
from scripts.identity_text import selection_mode

ROOT = Path(__file__).resolve().parents[1]
PICKER = Path(__file__).with_name('identity_picker.js').read_text(encoding='utf-8')
ELEMENT_PATH = """node => {
    const parts=[];
    while(node && node.nodeType===1) {
        const siblings=node.parentElement ? [...node.parentElement.children].filter(n=>n.localName===node.localName) : [node];
        parts.unshift(node.localName+':nth-of-type('+(siblings.indexOf(node)+1)+')');
        node=node.parentElement;
    }
    return parts.join(' > ');
}"""


class IdentitySetupError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def trusted(url):
    parsed = urlsplit(url)
    return (parsed.scheme == 'https' and parsed.hostname in MERCHANT_HOSTS['meituan']
            and not any(word in url.lower() for word in ('login', 'passport')))


def rule_from_selection(selection, expected, frame_selector=None):
    mode = selection_mode(selection['text'], expected)
    rule = {'status': 'reviewed', 'allowed_hosts': sorted(MERCHANT_HOSTS['meituan']),
            'scope_selector': selection['scope_selector'], 'store_id_selector': selection['store_id_selector'],
            'store_id_attribute': None, 'frame_selector': frame_selector, 'store_id_text_mode': mode}
    validate_identity_profiles({'meituan': rule})
    return rule


async def pick_rule(page, expected, timeout=300, confirm_selection=False):
    key = '__workbench_identity_' + uuid4().hex
    deadline = asyncio.get_running_loop().time() + timeout
    touched = []
    try:
        # Only the authoritative home and direct, trusted, visible child frames.
        while asyncio.get_running_loop().time() < deadline:
            if page.is_closed():
                raise IdentitySetupError('IDENTITY_SETUP_CANCELLED', '配置窗口已关闭，未保存规则。')
            if not trusted(page.url):
                raise IdentitySetupError('LOGIN_REQUIRED', '页面已离开登录后的美团商家后台，未保存规则。')
            for frame in page.frames:
                if not trusted(frame.url):
                    continue
                frame_selector = None
                if frame != page.main_frame:
                    if frame.parent_frame != page.main_frame:
                        continue
                    element = await frame.frame_element()
                    if not await element.is_visible():
                        continue
                    frame_selector = await element.evaluate(ELEMENT_PATH)
                if frame not in touched:
                    touched.append(frame)
                await frame.evaluate(PICKER, {'key': key, 'confirmSelection': confirm_selection,
                                              'expected': expected})
                state = await frame.evaluate('(key) => window[key] && ({selection:window[key].selection,cancelled:window[key].cancelled})', key)
                if state and state.get('cancelled'):
                    raise IdentitySetupError('IDENTITY_SETUP_CANCELLED', '已取消配置，未保存规则。')
                if state and state.get('selection'):
                    return rule_from_selection(state['selection'], expected, frame_selector)
            await asyncio.sleep(.2)
        raise IdentitySetupError('IDENTITY_SETUP_TIMEOUT', '点选超时，未保存规则。请重新核验。')
    finally:
        for frame in touched:
            try:
                await frame.evaluate('(key) => {window[key]?.dispose?.(); delete window[key];}', key)
            except Exception:
                pass  # Closed/navigated frames no longer contain our picker.


async def configure_bound_page(page, expected, path, previous):
    """Guided first verification on the worker's already-bound execution page."""
    if not trusted(page.url):
        raise IdentitySetupError('LOGIN_REQUIRED', '请先在绑定的 Chrome 资料完成美团登录。')
    await page.bring_to_front()
    rule = await pick_rule(page, expected, timeout=180, confirm_selection=True)
    try:
        await verify_and_save(page, expected, rule, path, previous)
    except BrowserError as exc:
        raise IdentitySetupError(str(exc), '当前门店身份未通过复核，未保存规则。') from None


async def verify_and_save(page, expected, rule, path, previous):
    """Never save on mismatch or on a selector that works only before reload."""
    for reload_home in (False, True):
        if reload_home:
            await page.goto(PORTALS['meituan'], wait_until='domcontentloaded', timeout=30000)
            await page.reload(wait_until='domcontentloaded', timeout=30000)
        if await observe_store(page, 'meituan', rule) != expected:
            raise ValueError('当前页面门店 ID 不符，未保存规则。')
    # Refuse to overwrite an unexpected edit made while the user was reviewing.
    if path.is_symlink():
        raise ValueError('配置文件不能为符号链接。')
    current = validate_identity_profiles(json.loads(path.read_text(encoding='utf-8'))) if path.exists() else {}
    if current != previous:
        raise ValueError('配置文件在点选期间已被修改，请重新配置。')
    merged = dict(previous, meituan=rule)
    validate_identity_profiles(merged)
    private_directory(path.parent)
    private_json(path, merged)


def main():
    raise SystemExit('请使用桌面 Chrome 连接扩展，并在工作台发起门店核验；原页面会显示 ID 点选引导。')


if __name__ == '__main__':
    main()
