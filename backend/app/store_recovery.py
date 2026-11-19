"""Explicit, narrowly scoped recovery of an accidentally archived channel."""
from backend.app.db import execute, rows


def restore_channel(connection, physical_name, platform):
    matches = rows(connection, """SELECT c.id,c.workspace_id,c.physical_store_id,c.archived,
        p.archived AS parent_archived FROM channel_stores c
        JOIN physical_stores p ON p.workspace_id=c.workspace_id AND p.id=c.physical_store_id
        WHERE p.name=:name AND c.platform=:platform FOR UPDATE OF c,p""",
        name=physical_name, platform=platform)
    if not matches:
        return {"status": "not_found"}
    if len(matches) != 1:
        raise RuntimeError("Store recovery is ambiguous; identify the exact workspace/channel before retrying.")
    return restore_channel_record(connection, matches[0])


def restore_channel_record(connection, channel):
    """Caller resolves scope and locks the parent/channel before entering."""
    changed = channel["archived"] or channel["parent_archived"]
    execute(connection, """UPDATE physical_stores SET archived=false,version=version+1
        WHERE id=:id AND archived""", id=channel["physical_store_id"])
    execute(connection, """UPDATE channel_stores SET archived=false,version=version+1
        WHERE id=:id AND archived""", id=channel["id"])
    # Make the recovered channel visible in existing personal layouts. Preserve
    # positions, viewport, unrelated collapses, agents, cookies and task history.
    execute(connection, """UPDATE canvas_layouts SET
        layout=jsonb_set(layout,'{collapsed}',(layout->'collapsed') - CAST(:node AS text)),
        version=version+1,updated_at=now()
        WHERE workspace_id=:ws AND (layout->'collapsed') ? CAST(:node AS text)""",
        ws=channel["workspace_id"], node="physical:" + str(channel["physical_store_id"]))
    # Archival cancelled jobs and paused schedules. Do not replay those jobs or
    # guess which schedules/agents had previously been enabled.
    return {"status": "restored" if changed else "already_active",
            "channel_store_id": str(channel["id"]),
            "physical_store_id": str(channel["physical_store_id"])}
