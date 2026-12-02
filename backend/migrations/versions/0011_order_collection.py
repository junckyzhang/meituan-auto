"""Per-channel merchant orders and daily collection."""
from alembic import op
revision = '0011_order_collection'
down_revision = '0010_promotion_execution'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''
    ALTER TABLE browser_commands DROP CONSTRAINT browser_commands_kind_check;
    ALTER TABLE browser_commands ADD CONSTRAINT browser_commands_kind_check CHECK(kind IN
      ('login','verify','agent.inspect','agent.collect_traffic','agent.collect_promo','agent.collect_products',
       'agent.collect_orders','agent.promotion_write','agent.promotion_read'));
    ALTER TABLE collection_snapshots DROP CONSTRAINT collection_snapshots_dataset_check;
    ALTER TABLE collection_snapshots ADD CONSTRAINT collection_snapshots_dataset_check
      CHECK(dataset IN ('traffic','promo','products','orders'));
    ALTER TABLE agent_cycles DROP CONSTRAINT agent_cycles_kind_check;
    ALTER TABLE agent_cycles ADD CONSTRAINT agent_cycles_kind_check
      CHECK(kind IN ('traffic_halfhour','inventory_daily','business_daily','orders_daily'));
    CREATE TABLE merchant_orders (
      workspace_id uuid NOT NULL, channel_store_id uuid NOT NULL,
      order_id text NOT NULL, order_date date NOT NULL, sequence text NOT NULL,
      fields jsonb NOT NULL, items jsonb NOT NULL,
      validity text NOT NULL CHECK(validity IN ('有效订单','无效订单')),
      source_command_id uuid NOT NULL REFERENCES browser_commands(id),
      collected_at timestamptz NOT NULL, status_checked_at timestamptz NOT NULL,
      updated_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY(workspace_id,channel_store_id,order_id),
      FOREIGN KEY(workspace_id,channel_store_id) REFERENCES channel_stores(workspace_id,id)
    );
    CREATE INDEX merchant_orders_date ON merchant_orders(workspace_id,channel_store_id,order_date,sequence);
    ''')


def downgrade():
    raise RuntimeError('Restore a verified backup to preserve collected orders.')
