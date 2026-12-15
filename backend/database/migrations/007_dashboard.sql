-- Run in one transaction after 006. Keep worker payloads and raw audit rows private.
set local role loc_admin;
set local search_path = campus, pg_catalog;

create view embedding_states with (security_barrier=true) as
    select e.revision_id,e.status
    from reports r join report_embeddings e on e.revision_id=r.approved_revision_id
    where (r.kind='LOST' and r.created_by=actor_id())
       or (r.assigned_officer_id=actor_id() and officer());
grant select on embedding_states to loc_app;

-- Only a current assigned case with previously filtered input can be retried.
create function retry_embedding(p_report uuid, rev uuid) returns void
language plpgsql security definer set search_path=pg_catalog,campus,pg_temp as $$
begin
    perform from reports where id=p_report and officer() and assigned_officer_id=actor_id()
        and approved_revision_id=rev and status in ('PENDING','HELD_BY_SECURITY') for update;
    if not found then raise insufficient_privilege; end if;
    update report_embeddings set status='PENDING',attempt_count=0,
        next_attempt_at=clock_timestamp(),error_code=null
    where revision_id=rev and status='FAILED' and input_text is not null;
    if not found then raise exception 'job not retryable'; end if;
end $$;

-- Original uploads remain single-use. Only start_edit may reference the same
-- immutable bytes on later revisions of that same report.
alter table report_photos add column inherited boolean not null default false;
alter table report_photos drop constraint report_photos_blob_key_key;
create unique index original_photo on report_photos(blob_key) where not inherited;

create function start_edit(p_report uuid, base uuid) returns uuid
language plpgsql security definer set search_path=pg_catalog,campus,pg_temp as $$
declare r reports; result uuid;
begin
    r := editable(p_report);
    if base is null or r.approved_revision_id is distinct from base then
        raise exception 'stale approved revision';
    end if;
    select id into result from report_revisions where report_id=p_report and approved_at is null;
    if found then return result; end if;
    insert into report_revisions(report_id,revision_no,description,event_at,event_location,
        finder_info,category,color,brand,distinctive_features,sensitivity,attributes_reviewed)
    select report_id,revision_no+1,description,event_at,event_location,finder_info,
        category,color,brand,distinctive_features,sensitivity,true
    from report_revisions where id=base returning id into result;
    insert into report_photos(revision_id,blob_key,mime_type,size_bytes,sensitivity,inherited)
    select result,blob_key,mime_type,size_bytes,sensitivity,true
    from report_photos where revision_id=base;
    return result;
end $$;

-- Return a case timeline without actor identifiers, log internals or other cases.
create function report_activity(p_report uuid)
returns table(action text,created_at timestamptz,event_id bigint)
language sql stable security definer set search_path=pg_catalog,campus,pg_temp as $$
    with assigned as (
        select id from reports where id=p_report and officer() and assigned_officer_id=actor_id()
    ), decisions as (
        select d.id from match_decisions d join assigned r on r.id in (d.lost_report_id,d.found_report_id)
        join reports l on l.id=d.lost_report_id and l.assigned_officer_id=actor_id()
        join reports f on f.id=d.found_report_id and f.assigned_officer_id=actor_id()
    )
    select a.action,a.created_at,a.id from audit_logs a
    where (a.resource_type='reports' and a.resource_id in (select id from assigned)
           and a.action in ('LOST_REPORT_APPROVED','FOUND_REPORT_APPROVED','LOCATION_UPDATED'))
       or (a.resource_type='match_decisions' and a.resource_id in (select id from decisions)
           and a.action in ('MATCH_CONFIRMED','MATCH_REJECTED'))
       or (a.resource_type='return_records' and a.resource_id in (
            select id from return_records where match_id in (select id from decisions))
           and a.action in ('OWNERSHIP_VERIFIED','ITEM_RETURNED'))
$$;
grant execute on function start_edit(uuid,uuid),retry_embedding(uuid,uuid),
    report_activity(uuid) to loc_app;
