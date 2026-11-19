import argparse
from hashlib import sha256
import os
from pathlib import Path
import secrets

from backend.app.db import make_engine, one, execute
from backend.app.settings import Settings, ROOT


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["migrate", "reset-admin-token"])
    args = parser.parse_args()
    settings = Settings.from_env()
    if args.command == "migrate":
        from alembic import command
        from alembic.config import Config
        config = Config(str(ROOT / "alembic.ini"))
        config.set_main_option("script_location", str(ROOT / "migrations"))
        command.upgrade(config, "head")
        print("Framework migration complete. Legacy workbooks were not modified.")
    else:
        token = secrets.token_urlsafe(36)
        engine = make_engine(settings)
        with engine.begin() as c:
            admin = one(c, "SELECT id FROM members WHERE role='admin' AND active ORDER BY created_at LIMIT 1 FOR UPDATE")
            if not admin:
                raise SystemExit("No active administrator. Initialize the workspace first.")
            execute(c, "UPDATE members SET token_hash=:hash WHERE id=:id", hash=sha256(token.encode()).hexdigest(), id=admin["id"])
        # Printed only for the operator explicitly running credential recovery.
        print(token)


if __name__ == "__main__":
    main()
