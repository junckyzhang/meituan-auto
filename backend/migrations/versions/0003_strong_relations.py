"""Exclusive store ownership and versioned authoritative canvas connections."""
from alembic import op
import sqlalchemy as sa

revision = "0003_strong_relations"
down_revision = "0002_canvas"
branch_labels = None
depends_on = None


def upgrade():
    # Do not silently choose an owner or delete existing responsibility records.
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM operator_stores GROUP BY workspace_id,physical_store_id HAVING count(*)>1) THEN
            RAISE EXCEPTION 'Multiple operators own one physical store. Resolve duplicate assignments in the existing operator management page before retrying migration.';
        END IF;
    END $$""")
    op.create_unique_constraint("one_operator_per_physical_store", "operator_stores", ["workspace_id", "physical_store_id"])
    for table in ("physical_stores", "channel_stores", "agent_instances"):
        op.add_column(table, sa.Column("relation_version", sa.Integer(), nullable=False, server_default="1"))
        op.create_check_constraint(table + "_relation_version_positive", table, "relation_version>0")
    # Keep the composite store/agent FK. Only pristine disabled instances can be
    # moved by the service; their empty initial config follows in the same txn.
    foreign_keys = sa.inspect(op.get_bind()).get_foreign_keys("agent_config_versions")
    for fk in foreign_keys:
        if fk["referred_table"] == "agent_instances":
            op.drop_constraint(fk["name"], "agent_config_versions", type_="foreignkey")
    op.create_foreign_key("agent_config_owner_fk", "agent_config_versions", "agent_instances",
                          ["workspace_id", "channel_store_id", "agent_id"],
                          ["workspace_id", "channel_store_id", "id"], onupdate="CASCADE")
    op.create_table("relationship_events",
                    sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
                    sa.Column("workspace_id", sa.Uuid(), nullable=False),
                    sa.Column("actor_id", sa.Uuid(), nullable=False),
                    sa.Column("child", sa.Text(), nullable=False),
                    sa.Column("old_parent", sa.Text()), sa.Column("new_parent", sa.Text()),
                    sa.Column("relation_version", sa.Integer(), nullable=False),
                    sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
                    sa.ForeignKeyConstraint(["workspace_id", "actor_id"], ["members.workspace_id", "members.id"]))


def downgrade():
    raise RuntimeError("Restore a verified backup instead of removing ownership constraints.")
