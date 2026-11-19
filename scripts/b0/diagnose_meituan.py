"""Run: python -m scripts.b0.diagnose_meituan --help

Supplemental diagnostic using the existing launch/new_context/add_cookies flow.
This diagnostic checks DOM identity only; production collectors retain their
existing browser-response parsing and iframe pagination, without modification.
"""

import argparse
import asyncio
from datetime import datetime, timezone
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import sys
import time
from urllib.parse import urlsplit

from scripts.b0.browser_sessions import SessionStore, valid_store_id

ROOT = Path(__file__).resolve().parents[2]
PORTAL = "https://shangoue.meituan.com/"
HOSTS = {"shangoue.meituan.com", "waimaie.meituan.com", "e.meituan.com"}


def validate_page_profile(profile):
    required = {"version", "status", "allowed_hosts", "frame_selector", "scope_selector",
                "store_id_selector", "store_id_attribute", "store_name_selector"}
    if not isinstance(profile, dict) or set(profile) != required:
        raise ValueError("invalid DOM profile fields")
    if profile["status"] != "reviewed" or not isinstance(profile["version"], str) or not profile["version"]:
        raise ValueError("DOM profile must be reviewed against the actual page")
    hosts = profile["allowed_hosts"]
    if not isinstance(hosts, list) or not hosts or not all(h in HOSTS for h in hosts):
        raise ValueError("invalid merchant hosts")
    for key in ("scope_selector", "store_id_selector", "store_name_selector"):
        if not isinstance(profile[key], str) or not profile[key].strip():
            raise ValueError("selectors must be explicit")
    frame = profile["frame_selector"]
    if frame is not None and (not isinstance(frame, str) or not frame.strip()):
        raise ValueError("invalid frame selector")
    attribute = profile["store_id_attribute"]
    if attribute is not None and (not isinstance(attribute, str)
                                  or not re.fullmatch(r"data-[a-z0-9-]+", attribute)):
        raise ValueError("ID attribute must be reviewed data attribute or null")
    return profile


def check_dom_evidence(expected_id, expected_name, observed_id, observed_name,
                       scope_count, id_count, name_count, all_visible, approved_host):
    if not approved_host or not all_visible or (scope_count, id_count, name_count) != (1, 1, 1):
        return "unverified"
    actual_id = valid_store_id(observed_id)
    if not expected_id or actual_id is None or not isinstance(observed_name, str) or not observed_name.strip():
        return "unverified"
    if actual_id != expected_id or (expected_name and observed_name.strip() != expected_name.strip()):
        return "store_mismatch"
    return "verified"


async def read_dom_identity(page, profile, metadata):
    if profile is None:
        return "unverified"
    url = urlsplit(page.url)
    if url.scheme != "https" or url.hostname not in profile["allowed_hosts"]:
        return "unverified"
    target = page
    if profile["frame_selector"]:
        frame_element = page.locator(profile["frame_selector"])
        if await frame_element.count() != 1 or not await frame_element.is_visible():
            return "unverified"
        element = await frame_element.element_handle()
        target = await element.content_frame() if element else None
        if target is None:
            return "unverified"
        frame_url = urlsplit(target.url)
        if frame_url.scheme != "https" or frame_url.hostname not in profile["allowed_hosts"]:
            return "unverified"
    scope = target.locator(profile["scope_selector"])
    if await scope.count() != 1 or not await scope.is_visible():
        return "unverified"
    id_element, name_element = (scope.locator(profile["store_id_selector"]),
                                scope.locator(profile["store_name_selector"]))
    if (await id_element.count(), await name_element.count()) != (1, 1):
        return "unverified"
    if not await id_element.is_visible() or not await name_element.is_visible():
        return "unverified"
    observed_id = (await id_element.get_attribute(profile["store_id_attribute"])
                   if profile["store_id_attribute"] else await id_element.inner_text())
    observed_name = await name_element.inner_text()
    return check_dom_evidence(metadata["expected_external_store_id"], metadata["expected_store_name"],
                              observed_id, observed_name, 1, 1, 1, True, True)


def preflight():
    try:
        playwright = importlib.metadata.version("playwright")
    except importlib.metadata.PackageNotFoundError:
        playwright = None
    report = {
        "schema_version": 2, "checked_at": datetime.now(timezone.utc).isoformat(),
        "mode": "legacy_cookie_context_diagnostic", "status": "preflight", "identity_verified": False,
        "python": platform.python_version(), "python_service_version_ready": sys.version_info >= (3, 11),
        "playwright_version": playwright,
        "tools_available": {n: bool(shutil.which(n)) for n in (
            "docker", "psql", "redis-server", "python3.11", "python3.12")},
        "platform_api_called_by_tool": False, "network_responses_intercepted": False,
        "cookie_values_recorded": False, "store_switch_tested": False, "limitations": [],
    }
    try:
        socket.getaddrinfo("shangoue.meituan.com", 443)
        report["dns_available"] = True
    except OSError:
        report["dns_available"] = False
    return report


async def observe(report, store, metadata, profile, args):
    if not report["dns_available"]:
        report["status"] = "network_unavailable"
        return
    if not metadata:
        report["status"] = "browser_session_required"
        return
    if not report["playwright_version"]:
        report["status"] = "playwright_missing"
        return
    if metadata["platform"] != "meituan":
        report["status"] = "platform_not_implemented"
        return
    from playwright.async_api import async_playwright
    started = time.monotonic()
    try:
        with store.lease(metadata["cookie_id"]):
            async with async_playwright() as p:
                browser = await p.chromium.launch(
                    headless=not args.login,
                    args=["--disable-blink-features=AutomationControlled"],
                )
                try:
                    state_path = store.session_dir(metadata["cookie_id"]) / "storage_state.json"
                    if state_path.is_symlink():
                        raise ValueError("symlink state is not allowed")
                    context = await browser.new_context(
                        locale="zh-CN", viewport={"width": 1440, "height": 900},
                        storage_state=str(state_path) if state_path.is_file() else None,
                    )
                    if args.import_legacy_cookies:
                        data = json.loads((ROOT / "meituan_cookies.json").read_text(encoding="utf-8"))
                        if not isinstance(data, list):
                            raise ValueError("invalid legacy cookie list")
                        cookies = [c for c in data if isinstance(c, dict)
                                   and isinstance(c.get("domain"), str)
                                   and (c["domain"].lstrip(".") == "meituan.com"
                                        or c["domain"].endswith(".meituan.com"))]
                        await context.add_cookies(cookies)
                        report["legacy_cookie_imported"] = True
                    if not state_path.is_file() and not args.import_legacy_cookies and not args.login:
                        report["status"] = "session_state_missing"
                        return
                    page = await context.new_page()
                    await page.goto(PORTAL, wait_until="domcontentloaded", timeout=30000)
                    # If --login, the user completes login in the visible browser.
                    await asyncio.sleep(args.observe_seconds)
                    verdict = await read_dom_identity(page, profile, metadata)
                    url = urlsplit(page.url)
                    login = bool(re.search(r"login|passport", url.path + url.fragment, re.IGNORECASE))
                    report["status"] = ("login_required" if login else "identity_verified"
                                        if verdict == "verified" else "store_mismatch"
                                        if verdict == "store_mismatch" else "identity_unverified")
                    report["identity_verified"] = report["status"] == "identity_verified"
                    if profile is None:
                        report["limitations"].append("DOM_PROFILE_NOT_REVIEWED")
                    if not metadata["expected_external_store_id"]:
                        report["limitations"].append("EXPECTED_STORE_ID_MISSING")
                    state = await context.storage_state(indexed_db=True)
                    store.save_state(metadata["cookie_id"], state, report["status"], report["identity_verified"])
                    report["state_saved"] = True
                    report["session_version"] = store.read(metadata["cookie_id"])["session_version"]
                finally:
                    await browser.close()
    except Exception as exc:
        report.update(status="browser_or_session_unavailable", error_type=type(exc).__name__,
                      identity_verified=False)
    report["observation_seconds"] = round(time.monotonic() - started, 2)


def write_report(report, path):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--create-session", action="store_true")
    parser.add_argument("--cookie-id")
    parser.add_argument("--workspace-id")
    parser.add_argument("--channel-store-id")
    parser.add_argument("--external-store-id")
    parser.add_argument("--expected-store-name")
    parser.add_argument("--page-profile", type=Path)
    parser.add_argument("--login", action="store_true")
    parser.add_argument("--import-legacy-cookies", action="store_true")
    parser.add_argument("--observe-seconds", type=int, default=10, choices=range(1, 181), metavar="1..180")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    store = SessionStore(ROOT / ".local" / "browser_sessions")
    if args.create_session:
        if args.cookie_id or not args.workspace_id or not args.channel_store_id:
            parser.error("create requires workspace/channel store IDs and no existing cookie ID")
        try:
            metadata = store.create(args.workspace_id, args.channel_store_id, "meituan",
                                    args.external_store_id, args.expected_store_name)
        except (ValueError, OSError, RuntimeError):
            parser.error("invalid IDs, duplicate binding or registry busy")
        print(json.dumps({"cookie_id": metadata["cookie_id"], "status": metadata["status"]}))
        return 0
    if (args.login or args.import_legacy_cookies or args.page_profile) and not args.cookie_id:
        parser.error("browser actions require an explicitly bound --cookie-id")
    if args.cookie_id and (not args.workspace_id or not args.channel_store_id):
        parser.error("session use requires workspace and channel store IDs")
    metadata = profile = None
    try:
        if args.cookie_id:
            metadata = store.assert_owner(args.cookie_id, args.workspace_id, args.channel_store_id)
        if args.page_profile:
            profile = validate_page_profile(json.loads(args.page_profile.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError):
        parser.error("invalid session ownership or unreviewed DOM profile")
    report = preflight()
    if metadata:
        report["cookie_id"] = metadata["cookie_id"]
    asyncio.run(observe(report, store, metadata, profile, args))
    output = args.output or ROOT / ".local" / "diagnostics" / (
        "browser-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".json")
    write_report(report, output)
    print(json.dumps({"status": report["status"], "identity_verified": report["identity_verified"],
                      "report": str(output)}, ensure_ascii=False))
    return 0 if report["identity_verified"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
