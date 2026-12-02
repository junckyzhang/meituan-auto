"""Retain order details when a later collection replaces the daily batch."""
from alembic import op

revision = '0013_order_history'
down_revision = '0012_order_progress'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE order_collection_history (
            command_id uuid NOT NULL REFERENCES collection_snapshots(command_id) ON DELETE CASCADE,
            sequence text NOT NULL,
            fields jsonb NOT NULL,
            items jsonb NOT NULL,
            validity text NOT NULL,
            PRIMARY KEY (command_id, sequence)
        )
    """)


def downgrade():
    raise RuntimeError('Restore a verified backup to preserve order collection history.')
