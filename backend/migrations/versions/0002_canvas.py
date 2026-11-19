"""Personal canvas layouts only. Legacy data sheets are unchanged."""
from alembic import op

revision = "0002_canvas"
down_revision = "0001_foundation"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE canvas_layouts (
        workspace_id uuid NOT NULL, member_id uuid NOT NULL,
        version integer NOT NULL CHECK(version>0), layout jsonb NOT NULL,
        updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY(workspace_id,member_id),
        FOREIGN KEY(workspace_id,member_id) REFERENCES members(workspace_id,id)
    )""")


def downgrade():
    raise RuntimeError("Restore a verified backup instead of deleting stored layouts.")
