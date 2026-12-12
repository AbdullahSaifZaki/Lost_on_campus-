create function protect_revision() returns trigger language plpgsql as $$
begin
    raise exception 'approved revision is immutable';
end $$;
create trigger prevent_approved_revision_update before update on report_revisions
    for each row when (old.approved_at is not null) execute function protect_revision();
create trigger prevent_approved_revision_delete before delete on report_revisions
    for each row when (old.approved_at is not null) execute function protect_revision();

create function protect_photo() returns trigger language plpgsql
set search_path=pg_catalog,campus,pg_temp as $$
begin
    if tg_op='UPDATE' and new.revision_id<>old.revision_id then raise exception 'cannot move photo'; end if;
    perform from report_revisions where id=coalesce(new.revision_id,old.revision_id)
        and approved_at is null for update;
    if not found then raise exception 'approved photo is immutable'; end if;
    return coalesce(new,old);
end $$;
create trigger protect_approved_photo before insert or update or delete on report_photos
    for each row execute function protect_photo();

create function check_approval() returns trigger language plpgsql
set search_path=pg_catalog,campus,pg_temp as $$
begin
    if new.approved_revision_id is null or not exists (
        select from report_revisions v where v.id=new.approved_revision_id and v.report_id=new.id
        and v.approved_at is not null and v.approved_by=actor_id()
        and ((new.kind='FOUND' and officer() and new.assigned_officer_id=v.approved_by
              and v.finder_info is not null and new.status='HELD_BY_SECURITY')
          or (new.kind='LOST' and new.created_by=v.approved_by and new.status='PENDING'))
        and (old.approved_revision_id is null or v.revision_no >
            (select revision_no from report_revisions where id=old.approved_revision_id))
    ) then raise exception 'invalid approval'; end if;
    return new;
end $$;
create trigger validate_approved_revision before update of approved_revision_id on reports
    for each row when (old.approved_revision_id is distinct from new.approved_revision_id)
    execute function check_approval();

create function check_transition() returns trigger language plpgsql
set search_path=pg_catalog,campus,pg_temp as $$
begin
    if tg_op='INSERT' then
        if new.status<>'DRAFT' then raise exception 'draft required'; end if;
    elsif (old.kind,old.created_by) is distinct from (new.kind,new.created_by) then
        raise exception 'cannot change kind or creator';
    elsif old.status<>new.status and not coalesce((
        (new.kind='LOST' and new.created_by=actor_id() and
            (old.status,new.status) in (('DRAFT','AWAITING_APPROVAL'),('AWAITING_APPROVAL','DRAFT'),
                                        ('AWAITING_APPROVAL','PENDING')))
        or (officer() and new.assigned_officer_id=actor_id() and (
            (old.status='DRAFT' and new.status='HELD_BY_SECURITY')
            or ((old.status,new.status) in (('PENDING','FOUND'),('HELD_BY_SECURITY','READY_FOR_COLLECTION'))
                and exists(select from match_decisions where decision='CONFIRMED'
                    and new.id in (lost_report_id,found_report_id) and reviewed_by=actor_id()))
            or (old.status in ('FOUND','READY_FOR_COLLECTION') and new.status='RETURNED'
                and exists(select from return_records h join match_decisions d on d.id=h.match_id
                    where new.id in (d.lost_report_id,d.found_report_id) and h.officer_id=actor_id()))
        ))),false) then raise exception 'invalid status change'; end if;
    if new.assigned_officer_id is not null and not exists (
        select from users where id=new.assigned_officer_id and role='SECURITY_OFFICER' and active
    ) then raise exception 'invalid officer'; end if;
    return new;
end $$;
create trigger validate_status_transition before insert or update on reports
    for each row execute function check_transition();

create function touch_row() returns trigger language plpgsql as $$
begin
    new.updated_at=clock_timestamp();
    return new;
end $$;
do $$
declare t text;
begin
    foreach t in array array['users','reports','report_revisions','report_photos','report_embeddings'] loop
        execute format('create trigger update_timestamp before update on %I for each row execute function touch_row()',t);
    end loop;
end $$;
