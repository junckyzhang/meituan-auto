"""Host Chrome profiles, exclusive store bindings and fenced browser commands."""
from alembic import op

revision = "0004_chrome_bindings"
down_revision = "0003_strong_relations"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    CREATE TABLE chrome_hosts (
        id uuid PRIMARY KEY, workspace_id uuid NOT NULL, member_id uuid NOT NULL,
        name text NOT NULL, last_seen_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE(workspace_id,id),
        FOREIGN KEY(workspace_id,member_id) REFERENCES members(workspace_id,id)
    );
    CREATE TABLE chrome_profiles (
        id uuid PRIMARY KEY, workspace_id uuid NOT NULL, host_id uuid NOT NULL, channel_store_id uuid NOT NULL,
        name text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE(workspace_id,id), UNIQUE(host_id,name), UNIQUE(workspace_id,channel_store_id,id),
        FOREIGN KEY(workspace_id,host_id) REFERENCES chrome_hosts(workspace_id,id),
        FOREIGN KEY(workspace_id,channel_store_id) REFERENCES channel_stores(workspace_id,id)
    );
    ALTER TABLE browser_sessions ADD COLUMN chrome_profile_id uuid;
    ALTER TABLE browser_sessions ADD CONSTRAINT session_chrome_profile_fk
        FOREIGN KEY(workspace_id,channel_store_id,chrome_profile_id)
            REFERENCES chrome_profiles(workspace_id,channel_store_id,id);
    CREATE UNIQUE INDEX one_store_per_chrome_profile ON browser_sessions(chrome_profile_id)
        WHERE chrome_profile_id IS NOT NULL AND status <> 'revoked';
    CREATE TABLE browser_commands (
        id uuid PRIMARY KEY, workspace_id uuid NOT NULL, channel_store_id uuid NOT NULL,
        cookie_id uuid NOT NULL, chrome_profile_id uuid NOT NULL, requested_by uuid NOT NULL,
        agent_id uuid, agent_relation_version integer, channel_version integer NOT NULL,
        kind text NOT NULL CHECK(kind IN ('login','verify','agent.inspect')),
        status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','succeeded','failed')),
        lease_token uuid, lease_until timestamptz, result jsonb, error_code text,
        created_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz,
        FOREIGN KEY(workspace_id,channel_store_id,cookie_id)
            REFERENCES browser_sessions(workspace_id,channel_store_id,cookie_id),
        FOREIGN KEY(workspace_id,chrome_profile_id) REFERENCES chrome_profiles(workspace_id,id),
        FOREIGN KEY(workspace_id,requested_by) REFERENCES members(workspace_id,id)
    );
    CREATE UNIQUE INDEX one_browser_command_per_store ON browser_commands(channel_store_id)
        WHERE status IN ('queued','running');
    """)


def downgrade():
    raise RuntimeError("Restore a verified backup to preserve Chrome bindings and command history.")
