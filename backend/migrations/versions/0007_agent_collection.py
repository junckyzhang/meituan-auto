"""Bound, read-only Agent collection commands and authoritative snapshots."""
from alembic import op

revision = "0007_agent_collection"
down_revision = "0006_existing_chrome"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE browser_commands DROP CONSTRAINT browser_commands_kind_check;
        ALTER TABLE browser_commands ADD CONSTRAINT browser_commands_kind_check
            CHECK(kind IN ('login','verify','agent.inspect','agent.collect_traffic','agent.collect_promo'));
        ALTER TABLE browser_commands ADD COLUMN command_key uuid;
        CREATE UNIQUE INDEX browser_command_idempotency ON browser_commands(workspace_id,command_key)
            WHERE command_key IS NOT NULL;
        CREATE TABLE collection_snapshots (
            command_id uuid PRIMARY KEY REFERENCES browser_commands(id),
            workspace_id uuid NOT NULL, channel_store_id uuid NOT NULL, cookie_id uuid NOT NULL,
            agent_id uuid NOT NULL, dataset text NOT NULL CHECK(dataset IN ('traffic','promo')),
            collected_at timestamptz NOT NULL, received_at timestamptz NOT NULL DEFAULT now(),
            snapshot jsonb NOT NULL,
            FOREIGN KEY(workspace_id,channel_store_id,cookie_id)
                REFERENCES browser_sessions(workspace_id,channel_store_id,cookie_id),
            FOREIGN KEY(workspace_id,channel_store_id,agent_id)
                REFERENCES agent_instances(workspace_id,channel_store_id,id)
        );
        CREATE INDEX collection_store_time ON collection_snapshots(workspace_id,channel_store_id,collected_at);
    """)


def downgrade():
    raise RuntimeError("Restore a verified backup to preserve collected data.")
