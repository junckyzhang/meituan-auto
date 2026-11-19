"""Recognize a platform route error without recording its internal diagnostics."""
from pathlib import Path
from urllib.parse import urlsplit
from backend.app.browser_policy import MERCHANT_HOSTS

# Share the exact bounded DOM check with the extension's isolated world.
ROUTE_CHECK = (Path(__file__).resolve().parents[1] / 'chrome-extension/route-error.mjs').read_text().split('export ', 1)[1]


async def route_failed(page):
    for frame in page.frames:
        parsed = urlsplit(frame.url)
        if parsed.scheme != 'https' or parsed.hostname not in MERCHANT_HOSTS['meituan'] | {'s3plus.vip.sankuai.com'}:
            continue
        if await frame.evaluate(ROUTE_CHECK) == 'MERCHANT_ROUTE_NOT_FOUND':
            return True
    return False
