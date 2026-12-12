create table audit_logs (
    id bigint generated always as identity primary key,
    actor_id uuid,
    database_actor name not null default session_user,
    action text not null,
    resource_type text not null,
    resource_id uuid not null,
    created_at timestamptz not null default clock_timestamp()
);
create index audit_resource on audit_logs(resource_type,resource_id,created_at);
alter table audit_logs enable row level security;
revoke all on audit_logs from public,loc_app,loc_worker;

create function audit_change() returns trigger language plpgsql security definer
set search_path=pg_catalog,campus,pg_temp as $$
declare event text := tg_op; resource uuid;
begin
    if tg_table_name in ('report_embeddings','report_photos') then
        resource := coalesce(new.revision_id,old.revision_id);
    else
        resource := coalesce(new.id,old.id);
    end if;
    if tg_table_name='reports' then
        if new.approved_revision_id is distinct from old.approved_revision_id then
            event := new.kind || '_REPORT_APPROVED';
        elsif new.assigned_officer_id is distinct from old.assigned_officer_id then
            event := 'ASSIGNMENT_CHANGED';
        elsif new.custody_location is distinct from old.custody_location then
            event := 'LOCATION_UPDATED';
        end if;
    elsif tg_table_name='users' and tg_op='UPDATE' then
        event := 'PERMISSIONS_CHANGED';
    elsif tg_table_name='match_decisions' and tg_op='INSERT' then
        event := 'MATCH_' || new.decision;
    elsif tg_table_name='return_records' and tg_op='INSERT' then
        insert into audit_logs(actor_id,action,resource_type,resource_id)
            values(actor_id(),'OWNERSHIP_VERIFIED',tg_table_name,resource);
        event := 'ITEM_RETURNED';
    end if;
    insert into audit_logs(actor_id,action,resource_type,resource_id)
        values(actor_id(),event,tg_table_name,resource);
    return null;
end $$;
do $$
declare t text;
begin
    foreach t in array array['users','reports','report_revisions','report_photos','report_embeddings',
                              'match_decisions','notifications','return_records'] loop
        execute format('create trigger record_change after insert or update or delete on %I
                        for each row execute function audit_change()',t);
    end loop;
end $$;
