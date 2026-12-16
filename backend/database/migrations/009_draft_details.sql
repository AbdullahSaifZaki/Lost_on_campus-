-- Background edits to the description, time, location or finder must not
-- turn suggested attributes or untouched blanks into reviewed choices.
set local role loc_admin;
set local search_path = campus, pg_catalog;

create function save_draft_details(p_report uuid, rev uuid, expected integer, fields jsonb)
returns void language plpgsql security definer set search_path=pg_catalog,campus,pg_temp as $$
declare r reports;
begin
    r := editable(p_report);
    if jsonb_typeof(fields) is distinct from 'object' or
       (fields->>'event_at' is not null and fields->>'event_at' !~
        '^[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(:[0-9]{2}([.][0-9]+)?)?(Z|[+-][0-9]{2}:[0-9]{2})$')
    then raise exception 'expected draft with timezone-aware event_at'; end if;
    if fields->>'finder_info' is not null and (r.kind<>'FOUND' or not officer()) then
        raise insufficient_privilege;
    end if;
    update report_revisions
       set description=fields->>'description', event_at=(fields->>'event_at')::timestamptz,
           event_location=fields->>'event_location', finder_info=fields->>'finder_info',
           sensitivity=case when sensitivity='SENSITIVE' then 'SENSITIVE' else 'UNCLASSIFIED' end,
           edit_version=edit_version+1
     where id=rev and report_id=p_report and edit_version=expected and approved_at is null;
    if not found then raise exception 'stale draft'; end if;
    update reports set updated_at=clock_timestamp() where id=p_report;
end $$;
revoke execute on function save_draft_details(uuid,uuid,integer,jsonb) from public;
grant execute on function save_draft_details(uuid,uuid,integer,jsonb) to loc_app;
