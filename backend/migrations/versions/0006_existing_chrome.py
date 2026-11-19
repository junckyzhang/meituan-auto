"""Inventory and exclusive binding of existing desktop Chrome profiles."""
from alembic import op

revision = "0006_existing_chrome"
down_revision = "0005_restore_jiulongpo"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE chrome_hosts ADD COLUMN profile_inventory jsonb NOT NULL DEFAULT '[]';
        ALTER TABLE chrome_profiles ADD COLUMN source_directory text;
        ALTER TABLE chrome_profiles ADD CONSTRAINT chrome_source_directory_valid
            CHECK(source_directory IS NULL OR source_directory ~ '^(Default|Profile [0-9]+)$');
        CREATE UNIQUE INDEX one_binding_per_existing_profile ON chrome_profiles(host_id,source_directory)
            WHERE source_directory IS NOT NULL;
        ALTER TABLE chrome_profiles DROP CONSTRAINT chrome_profiles_host_id_name_key;
    """)


def downgrade():
    raise RuntimeError("Restore a verified backup to preserve source profile ownership.")
