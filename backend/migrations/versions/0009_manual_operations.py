"""Separate explicit manual requests from scheduled slots and delivery dedup."""
from alembic import op
revision='0009_manual_operations'
down_revision='0008_agent_operations'
branch_labels=None
depends_on=None

def upgrade():
    op.execute('''
      ALTER TABLE agent_cycles ADD COLUMN trigger_source text NOT NULL DEFAULT 'automatic'
        CHECK(trigger_source IN ('automatic','manual'));
      ALTER TABLE agent_cycles ADD COLUMN request_id uuid;
      ALTER TABLE agent_cycles DROP CONSTRAINT agent_cycles_channel_store_id_kind_slot_key;
      CREATE UNIQUE INDEX agent_cycle_automatic_slot ON agent_cycles(channel_store_id,kind,slot) WHERE trigger_source='automatic';
      CREATE UNIQUE INDEX agent_cycle_manual_request ON agent_cycles(agent_id,request_id) WHERE request_id IS NOT NULL;
      ALTER TABLE agent_deliveries ADD COLUMN request_id uuid;
      ALTER TABLE agent_deliveries DROP CONSTRAINT agent_deliveries_target_id_report_id_key;
      CREATE UNIQUE INDEX agent_delivery_report ON agent_deliveries(target_id,report_id) WHERE request_id IS NULL;
      CREATE UNIQUE INDEX agent_delivery_request ON agent_deliveries(target_id,request_id) WHERE request_id IS NOT NULL;
    ''')

def downgrade():
    raise RuntimeError('Restore a verified backup to preserve manual operations.')
