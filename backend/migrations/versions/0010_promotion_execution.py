"""Bound desktop promotion settings and durable execution receipts."""
from alembic import op
revision='0010_promotion_execution'
down_revision='0009_manual_operations'
branch_labels=None
depends_on=None

def upgrade():
    op.execute('''
      ALTER TABLE browser_commands DROP CONSTRAINT browser_commands_kind_check;
      ALTER TABLE browser_commands ADD CONSTRAINT browser_commands_kind_check CHECK(kind IN
        ('login','verify','agent.inspect','agent.collect_traffic','agent.collect_promo','agent.collect_products',
         'agent.promotion_write','agent.promotion_read'));
      ALTER TABLE browser_commands ADD COLUMN payload jsonb NOT NULL DEFAULT '{}';
      ALTER TABLE browser_commands ADD COLUMN write_started_at timestamptz;
      ALTER TABLE promotion_proposals ADD COLUMN command_id uuid UNIQUE REFERENCES browser_commands(id);
    ''')

def downgrade():
    raise RuntimeError('Restore a verified backup to preserve promotion execution records.')
