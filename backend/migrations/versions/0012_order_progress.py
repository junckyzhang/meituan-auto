"""Durable per-command order collection progress."""
from alembic import op

revision = '0012_order_progress'
down_revision = '0011_order_collection'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE order_collection_progress (
            command_id uuid NOT NULL REFERENCES browser_commands(id) ON DELETE CASCADE,
            sequence text NOT NULL, revision integer NOT NULL, phase text NOT NULL,
            fields jsonb NOT NULL, items jsonb NOT NULL, error_code text,
            PRIMARY KEY(command_id,sequence)
        )
    """)


def downgrade():
    raise RuntimeError('Restore a verified backup to preserve collected progress.')
