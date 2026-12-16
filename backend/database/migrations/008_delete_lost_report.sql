-- Retain immutable revisions and audit records. A deleted loss is terminal,
-- unassigned and ineligible for matching, indexing, edits and approval.
set local role loc_admin;
set local search_path = campus, pg_catalog;

alter table reports
    drop constraint reports_check,
    drop constraint reports_check1,
    add constraint reports_kind_status check (
        (kind='LOST' and custody_location is null and
            (status in ('DRAFT','AWAITING_APPROVAL','PENDING','FOUND','RETURNED')
             or (status='DELETED' and assigned_officer_id is null)))
        or (kind='FOUND' and assigned_officer_id is not null and
            status in ('DRAFT','HELD_BY_SECURITY','READY_FOR_COLLECTION','RETURNED'))),
    add constraint reports_approval_status check (
        status='DELETED' or (approved_revision_id is null) = (status in ('DRAFT','AWAITING_APPROVAL')));

create or replace function check_transition() returns trigger language plpgsql
set search_path=pg_catalog,campus,pg_temp as $$
begin
    if tg_op='INSERT' then
        if new.status<>'DRAFT' then raise exception 'draft required'; end if;
    elsif (old.kind,old.created_by) is distinct from (new.kind,new.created_by) then
        raise exception 'cannot change kind or creator';
    elsif old.status<>new.status and not coalesce((
        (new.kind='LOST' and new.created_by=actor_id() and
            ((new.status='DELETED' and old.status in ('DRAFT','AWAITING_APPROVAL','PENDING') and not officer())
             or (old.status,new.status) in (('DRAFT','AWAITING_APPROVAL'),('AWAITING_APPROVAL','DRAFT'),
                                        ('AWAITING_APPROVAL','PENDING'))))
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

alter policy own_or_assigned on reports using (
    status <> 'DELETED' and (
        (kind='LOST' and created_by=(select actor_id()))
        or (assigned_officer_id=(select actor_id()) and (select officer()))));

-- These owner-executed views bypass the reports policy.
create or replace view cleared_photos with (security_barrier=true) as
    select p.revision_id,p.blob_key,p.mime_type from report_photos p
    join report_revisions v on p.revision_id=v.id join reports r on r.id=v.report_id
    where r.kind='LOST' and r.status<>'DELETED' and r.created_by=actor_id()
      and p.sensitivity='CLEARED' and v.sensitivity='CLEARED';

create or replace view embedding_states with (security_barrier=true) as
    select e.revision_id,e.status
    from reports r join report_embeddings e on e.revision_id=r.approved_revision_id
    where r.status<>'DELETED' and ((r.kind='LOST' and r.created_by=actor_id())
       or (r.assigned_officer_id=actor_id() and officer()));

create function delete_lost_report(p_report uuid) returns boolean
language plpgsql security definer set search_path=pg_catalog,campus,pg_temp as $$
declare current_status text;
begin
    -- Serialize against decide_match and approval before checking eligibility.
    select status into current_status from reports
        where id=p_report and kind='LOST' and created_by=actor_id() and not officer()
          and status<>'DELETED' for update;
    if not found then return false; end if;
    if current_status not in ('DRAFT','AWAITING_APPROVAL','PENDING') then
        raise exception 'report already resolved';
    end if;
    update reports set status='DELETED', assigned_officer_id=null where id=p_report;
    insert into audit_logs(actor_id,action,resource_type,resource_id)
        values(actor_id(),'LOST_REPORT_DELETED','reports',p_report);
    return true;
end $$;
revoke execute on function delete_lost_report(uuid) from public;
grant execute on function delete_lost_report(uuid) to loc_app;
