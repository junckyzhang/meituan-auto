"""Restore the requested Jiulongpo Meituan channel without replaying tasks."""
from alembic import op
from backend.app.store_recovery import restore_channel

revision = "0005_restore_jiulongpo"
down_revision = "0004_chrome_bindings"
branch_labels = None
depends_on = None


def upgrade():
    result = restore_channel(op.get_bind(), "重庆九龙坡001店", "meituan")
    print("Jiulongpo Meituan channel recovery: " + result["status"])


def downgrade():
    raise RuntimeError("Recovery must not re-archive the store; restore a verified backup if required.")
