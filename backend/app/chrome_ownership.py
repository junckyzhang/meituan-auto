"""Desktop profile occupancy comes from live workbench bindings, never tabs."""

OCCUPANCY_SQL='''SELECT p.id,p.host_id,p.source_directory,p.channel_store_id,s.name AS store_name,
    EXISTS(SELECT 1 FROM active_session_bindings ab JOIN browser_sessions bs ON bs.cookie_id=ab.cookie_id
      WHERE bs.chrome_profile_id=p.id AND bs.workspace_id=p.workspace_id AND bs.status<>'revoked'
        AND ab.channel_store_id=p.channel_store_id AND NOT s.archived AND NOT physical.archived) AS active_binding,
    EXISTS(SELECT 1 FROM browser_commands b WHERE b.chrome_profile_id=p.id
      AND b.status IN ('queued','running')) AS busy
    FROM chrome_profiles p JOIN channel_stores s ON s.id=p.channel_store_id
    JOIN physical_stores physical ON physical.id=s.physical_store_id
    WHERE p.workspace_id=:ws AND p.source_directory IS NOT NULL'''


def occupancy_reason(profile):
    if profile.get('busy'):return 'PROFILE_IN_USE'
    if profile.get('active_binding'):return 'PROFILE_ALREADY_BOUND'
    return None


def release_inactive_source(c,actor,profile):
    """Release an unused source reservation, retaining historical FK rows.

    Caller holds workspace relation and host locks. Recheck the same live
    condition used by the picker before reassigning the desktop directory.
    """
    from backend.app.db import one,execute
    from backend.app.domain import DomainError
    current=one(c,OCCUPANCY_SQL+' AND p.id=:id FOR UPDATE OF p',ws=actor['workspace_id'],id=profile['id'])
    if not current:return
    reason=occupancy_reason(current)
    if reason:
        name=current['store_name'] if actor['role']=='admin' else '其他门店'
        raise DomainError(reason,'此 Chrome 资料'+('正在执行任务：' if reason=='PROFILE_IN_USE' else '当前绑定：')+name,409)
    execute(c,'''DELETE FROM active_session_bindings WHERE cookie_id IN
        (SELECT cookie_id FROM browser_sessions WHERE chrome_profile_id=:id)''',id=profile['id'])
    execute(c,"UPDATE browser_sessions SET status='revoked',last_verified_at=NULL WHERE chrome_profile_id=:id",id=profile['id'])
    execute(c,'UPDATE chrome_profiles SET source_directory=NULL WHERE id=:id',id=profile['id'])
