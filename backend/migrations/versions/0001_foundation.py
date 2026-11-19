"""New framework tables only; existing workbook sheets are not migrated."""
from pathlib import Path
from alembic import op

revision = "0001_foundation"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    source = Path(__file__).parents[1] / "sql" / "0001_foundation.sql"
    for statement in source.read_text(encoding="utf-8").split(";"):
        if statement.strip():
            op.execute(statement)


def downgrade():
    raise RuntimeError("Destructive downgrade disabled. Restore a verified database backup instead.")
