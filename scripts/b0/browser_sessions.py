"""B0 cookie_id registry for the existing Cookie + BrowserContext workflow.

Local ownership/locks are a prototype; PostgreSQL multi-host leases follow in B1.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import tempfile
from uuid import UUID, uuid4


def canonical_uuid(value):
    try:
        result = str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("invalid UUID") from None
    if result != str(value):
        raise ValueError("UUID must use canonical lowercase form")
    return result


def valid_store_id(value):
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    value = str(value).strip()
    return value if re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value) else None


def private_json(path, value):
    fd, temporary = tempfile.mkstemp(prefix=".pending-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@contextmanager
def exclusive_file_lock(path):
    fd = os.open(str(path), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("BROWSER_SESSION_BUSY") from None
        yield
    finally:
        os.close(fd)


class SessionStore:
    def __init__(self, root):
        self.root = Path(root).absolute()

    def session_dir(self, cookie_id):
        path = self.root / canonical_uuid(cookie_id)
        if self.root.is_symlink() or path.is_symlink():
            raise ValueError("symlink session directories are not allowed")
        return path

    def read(self, cookie_id):
        path = self.session_dir(cookie_id) / "session.json"
        if path.is_symlink():
            raise ValueError("symlink metadata is not allowed")
        metadata = json.loads(path.read_text(encoding="utf-8"))
        if metadata.get("cookie_id") != cookie_id:
            raise ValueError("session ID mismatch")
        canonical_uuid(metadata["workspace_id"])
        canonical_uuid(metadata["channel_store_id"])
        if metadata.get("platform") not in {"meituan", "taobao_flash", "jd_instant"}:
            raise ValueError("invalid platform")
        return metadata

    def create(self, workspace_id, channel_store_id, platform,
               external_store_id=None, expected_store_name=None):
        workspace_id, channel_store_id = canonical_uuid(workspace_id), canonical_uuid(channel_store_id)
        if platform not in {"meituan", "taobao_flash", "jd_instant"}:
            raise ValueError("unsupported platform")
        if external_store_id is not None and valid_store_id(external_store_id) != external_store_id:
            raise ValueError("invalid external store ID")
        if self.root.is_symlink():
            raise ValueError("symlink registry is not allowed")
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        with exclusive_file_lock(self.root / ".registry.lock"):
            for item in self.root.glob("*/session.json"):
                other = self.read(item.parent.name)
                if (other["workspace_id"], other["channel_store_id"]) == (workspace_id, channel_store_id):
                    raise ValueError("channel store already has a session")
                if (external_store_id is not None and other["workspace_id"] == workspace_id
                        and other["platform"] == platform
                        and other["expected_external_store_id"] == external_store_id):
                    raise ValueError("platform store already has a session")
            cookie_id = str(uuid4())
            directory = self.session_dir(cookie_id)
            directory.mkdir(mode=0o700)
            (directory / "profile").mkdir(mode=0o700)
            metadata = {
                "schema_version": 1, "cookie_id": cookie_id,
                "workspace_id": workspace_id, "channel_store_id": channel_store_id,
                "platform": platform, "expected_external_store_id": external_store_id,
                "expected_store_name": expected_store_name,
                "status": "login_required", "identity_verified": False, "session_version": 0,
                "browser_mode": "legacy_cookie_context",
                "created_at": datetime.now(timezone.utc).isoformat(), "last_checked_at": None,
            }
            private_json(directory / "session.json", metadata)
            return metadata

    def assert_owner(self, cookie_id, workspace_id, channel_store_id):
        metadata = self.read(cookie_id)
        if (metadata["workspace_id"], metadata["channel_store_id"]) != (
                canonical_uuid(workspace_id), canonical_uuid(channel_store_id)):
            raise ValueError("SESSION_STORE_MISMATCH")
        return metadata

    @contextmanager
    def lease(self, cookie_id):
        self.read(cookie_id)
        with exclusive_file_lock(self.session_dir(cookie_id) / ".lock"):
            yield

    def profile_dir(self, cookie_id):
        path = self.session_dir(cookie_id) / "profile"
        if path.is_symlink():
            raise ValueError("symlink profile is not allowed")
        return path

    def save_state(self, cookie_id, state, status, verified):
        # Caller holds the lease. Existing Cookie format is preserved in state.
        private_json(self.session_dir(cookie_id) / "storage_state.json", state)
        metadata = self.read(cookie_id)
        metadata.update(session_version=metadata["session_version"] + 1,
                        status=status, identity_verified=bool(verified),
                        last_checked_at=datetime.now(timezone.utc).isoformat())
        private_json(self.session_dir(cookie_id) / "session.json", metadata)
