from dataclasses import dataclass
import hmac
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parent


def connector_credential(secret, host_id):
    signature = hmac.digest(secret.encode(), ("chrome-host:" + host_id).encode(), "sha256").hex()
    return "ChromeHost " + host_id + "." + signature


@dataclass(frozen=True)
class Settings:
    database_url: str
    redis_url: str
    data_root: Path
    bootstrap_token: str
    local_admin_access: bool = False

    @classmethod
    def from_env(cls):
        database = os.environ.get("DATABASE_URL", "")
        if not database.startswith("postgresql+psycopg://"):
            raise RuntimeError("DATABASE_URL must configure PostgreSQL with the psycopg driver")
        token = os.environ.get("BOOTSTRAP_TOKEN", "")
        if len(token) < 32:
            raise RuntimeError("BOOTSTRAP_TOKEN must contain at least 32 characters")
        return cls(database, os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0"),
                   Path(os.environ.get("DATA_ROOT", str(REPO_ROOT / ".local" / "service"))).absolute(), token,
                   os.environ.get("LOCAL_ADMIN_ACCESS") == "1")
