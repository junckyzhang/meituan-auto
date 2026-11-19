"""Agent schedules, reports, encrypted notification targets and strategy proposals."""
from alembic import op
revision = '0008_agent_operations'
down_revision = '0007_agent_collection'
branch_labels = None
depends_on = None

def upgrade():
    op.execute('''
    ALTER TABLE browser_commands ADD COLUMN agent_config_version integer;
    ALTER TABLE browser_commands DROP CONSTRAINT browser_commands_kind_check;
    ALTER TABLE browser_commands ADD CONSTRAINT browser_commands_kind_check CHECK(kind IN
      ('login','verify','agent.inspect','agent.collect_traffic','agent.collect_promo','agent.collect_products'));
    ALTER TABLE collection_snapshots DROP CONSTRAINT collection_snapshots_dataset_check;
    ALTER TABLE collection_snapshots ADD CONSTRAINT collection_snapshots_dataset_check CHECK(dataset IN ('traffic','promo','products'));
    CREATE TABLE agent_cycles (
      id uuid PRIMARY KEY, workspace_id uuid NOT NULL, channel_store_id uuid NOT NULL, agent_id uuid NOT NULL,
      kind text NOT NULL CHECK(kind IN ('traffic_halfhour','inventory_daily','business_daily')),
      slot timestamptz NOT NULL, config_version integer NOT NULL, requested_by uuid NOT NULL REFERENCES members(id),
      state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','running','complete','missed','cancelled')),
      commands jsonb NOT NULL DEFAULT '{}', error_code text, created_at timestamptz NOT NULL DEFAULT now(),
      FOREIGN KEY(workspace_id,channel_store_id,agent_id) REFERENCES agent_instances(workspace_id,channel_store_id,id),
      UNIQUE(channel_store_id,kind,slot)
    );
    CREATE TABLE agent_reports (
      id uuid PRIMARY KEY, workspace_id uuid NOT NULL, channel_store_id uuid NOT NULL, agent_id uuid NOT NULL,
      cycle_id uuid UNIQUE REFERENCES agent_cycles(id), kind text NOT NULL, slot timestamptz NOT NULL,
      content jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
      FOREIGN KEY(workspace_id,channel_store_id,agent_id) REFERENCES agent_instances(workspace_id,channel_store_id,id)
    );
    CREATE INDEX agent_report_store ON agent_reports(channel_store_id,slot DESC);
    CREATE TABLE notification_targets (
      id uuid PRIMARY KEY, workspace_id uuid NOT NULL, channel_store_id uuid NOT NULL, agent_id uuid NOT NULL,
      name text NOT NULL, version integer NOT NULL DEFAULT 1, enabled boolean NOT NULL DEFAULT false,
      secret_cipher text NOT NULL, created_by uuid NOT NULL REFERENCES members(id),
      FOREIGN KEY(workspace_id,channel_store_id,agent_id) REFERENCES agent_instances(workspace_id,channel_store_id,id)
    );
    CREATE TABLE agent_deliveries (
      id uuid PRIMARY KEY, workspace_id uuid NOT NULL, channel_store_id uuid NOT NULL,
      target_id uuid NOT NULL REFERENCES notification_targets(id), target_version integer NOT NULL,
      report_id uuid NOT NULL REFERENCES agent_reports(id), requested_by uuid NOT NULL REFERENCES members(id),
      status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','sending','sent','failed','unknown','skipped')),
      automatic boolean NOT NULL DEFAULT false, manager_version integer,
      attempts integer NOT NULL DEFAULT 0, error_code text, next_attempt_at timestamptz NOT NULL DEFAULT now(), created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(), UNIQUE(target_id,report_id)
    );
    CREATE TABLE promotion_proposals (
      id uuid PRIMARY KEY, workspace_id uuid NOT NULL, channel_store_id uuid NOT NULL, agent_id uuid NOT NULL,
      report_id uuid NOT NULL REFERENCES agent_reports(id), config_version integer NOT NULL,
      decision jsonb NOT NULL, status text NOT NULL DEFAULT 'suggested', created_at timestamptz NOT NULL DEFAULT now(),
      FOREIGN KEY(workspace_id,channel_store_id,agent_id) REFERENCES agent_instances(workspace_id,channel_store_id,id),
      UNIQUE(agent_id,report_id)
    );
    ''')

def downgrade():
    raise RuntimeError('Restore a verified backup to preserve Agent records.')
