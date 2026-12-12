reset role;
create role loc_app login nosuperuser nocreatedb nocreaterole nobypassrls connection limit 30 password :'app_password';
create role loc_worker login nosuperuser nocreatedb nocreaterole nobypassrls connection limit 6 password :'worker_password';
grant connect on database :"DBNAME" to loc_app,loc_worker;
alter role loc_app set search_path = pg_catalog,campus;
alter role loc_worker set search_path = pg_catalog,campus;
alter role loc_app set statement_timeout = '10s';
alter role loc_worker set statement_timeout = '10s';
set local role loc_admin;
alter default privileges revoke execute on functions from public;
alter default privileges revoke all on tables from public,loc_app,loc_worker;
alter default privileges revoke all on sequences from public,loc_app,loc_worker;
revoke all on all tables in schema campus from public,loc_app,loc_worker;
revoke execute on all functions in schema campus from public;
grant usage on schema campus to loc_app,loc_worker;

-- Authenticate the context even if a runtime SQL session changes a custom GUC.
insert into context_secret(key_hex) values (:'context_key');
alter table context_secret enable row level security;

create function actor_id() returns uuid
language sql stable security definer set search_path=pg_catalog,campus,pg_temp as $$
    select u.id from users u cross join context_secret s
    where u.active and u.auth0_sub=current_setting('loc.sub',true)
      and current_setting('loc.signature',true) = encode(public.hmac(
          convert_to(pg_current_xact_id()::text || ':' || u.auth0_sub,'UTF8'),
          decode(s.key_hex,'hex'),'sha256'),'hex')
$$;
create function officer() returns boolean
language sql stable security definer set search_path=pg_catalog,campus,pg_temp as $$
    select exists(select from users where id=actor_id() and role='SECURITY_OFFICER')
$$;
create function can_review(r reports) returns boolean
language sql stable security definer set search_path=pg_catalog,campus,pg_temp as $$
    select (r.kind='LOST' and r.created_by=actor_id())
        or (r.assigned_officer_id=actor_id() and officer())
$$;
grant execute on function actor_id(),officer() to loc_app;

alter table users enable row level security;
alter table reports enable row level security;
alter table report_revisions enable row level security;
alter table report_photos enable row level security;
alter table report_embeddings enable row level security;
alter table match_decisions enable row level security;
alter table notifications enable row level security;
alter table return_records enable row level security;

create policy self on users for select to loc_app using (id=(select actor_id()));
grant select(id,role) on users to loc_app;
create policy own_or_assigned on reports for select to loc_app using (
    (kind='LOST' and created_by=(select actor_id()))
    or (assigned_officer_id=(select actor_id()) and (select officer())));
grant select(id,kind,status,created_by,approved_revision_id,custody_location,created_at,updated_at)
    on reports to loc_app;
create policy visible_revision on report_revisions for select to loc_app using (
    exists(select from reports where id=report_id));
grant select(id,report_id,revision_no,edit_version,description,event_at,event_location,
    category,color,brand,distinctive_features,sensitivity,approved_at,created_at,updated_at)
    on report_revisions to loc_app;
create policy own_alert on notifications for select to loc_app using (recipient_id=(select actor_id()));
create policy mark_read on notifications for update to loc_app
    using (recipient_id=(select actor_id())) with check (recipient_id=(select actor_id()) and is_read);
grant select(id,report_id,type,message,collection_location,is_read,created_at),update(is_read)
    on notifications to loc_app;
create policy assigned_decisions on match_decisions for select to loc_app using (
    (select officer()) and exists(select from reports where id=found_report_id)
    and exists(select from reports where id=lost_report_id));
grant select on match_decisions to loc_app;
create policy assigned_returns on return_records for select to loc_app using (
    exists(select from match_decisions where id=match_id));
grant select on return_records to loc_app;

-- No raw runtime grants on photos, embeddings or finder_info.
create view report_history with (security_invoker=true,security_barrier=true) as
    select id,kind,status,approved_revision_id,created_at,updated_at from reports;
create view officer_details with (security_barrier=true) as
    select v.id as revision_id,v.finder_info,p.blob_key,p.mime_type,p.sensitivity as photo_sensitivity
    from reports r join report_revisions v on v.report_id=r.id
    left join report_photos p on p.revision_id=v.id
    where officer() and r.assigned_officer_id=actor_id();
create view cleared_photos with (security_barrier=true) as
    select p.revision_id,p.blob_key,p.mime_type from report_photos p
    join report_revisions v on p.revision_id=v.id join reports r on r.id=v.report_id
    where r.kind='LOST' and r.created_by=actor_id()
      and p.sensitivity='CLEARED' and v.sensitivity='CLEARED';
grant select on report_history,officer_details,cleared_photos to loc_app;

-- All workflow writes pass through fixed-path functions. The owner bypasses
-- RLS inside them, so each entry point checks identity and scope explicitly.
create function create_report(p_kind text, custody text default null) returns uuid
language plpgsql security definer set search_path=pg_catalog,campus,pg_temp as $$
declare result uuid;
begin
    if actor_id() is null or (p_kind='FOUND' and not officer()) then
        raise insufficient_privilege;
    end if;
    insert into reports(kind,created_by,assigned_officer_id,custody_location)
    values(p_kind,actor_id(),case when p_kind='FOUND' then actor_id() end,custody)
    returning id into result;
    return result;
end $$;

create function editable(p_report uuid) returns reports
language plpgsql security definer set search_path=pg_catalog,campus,pg_temp as $$
declare r reports;
begin
    select * into r from reports where id=p_report for update;
    if not found or not coalesce(can_review(r),false)
       or (r.kind='LOST' and r.created_by<>actor_id())
       or r.status not in ('DRAFT','AWAITING_APPROVAL','PENDING','HELD_BY_SECURITY') then
        raise insufficient_privilege;
    end if;
    return r;
end $$;

-- Full draft replacement. Null revision and version start a new revision.
create function save_draft(p_report uuid, rev uuid, expected integer, fields jsonb,
                           photo jsonb default null) returns uuid
language plpgsql security definer set search_path=pg_catalog,campus,pg_temp as $$
declare r reports; v record; result uuid; creating boolean := rev is null and expected is null;
begin
    r := editable(p_report);
    if jsonb_typeof(fields) is distinct from 'object' or
       (fields->>'event_at' is not null and fields->>'event_at' !~
        '^[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(:[0-9]{2}([.][0-9]+)?)?(Z|[+-][0-9]{2}:[0-9]{2})$')
    then raise exception 'expected draft with timezone-aware event_at'; end if;
    select * into v from jsonb_to_record(fields) as f(
        description text,event_at timestamptz,event_location text,finder_info text,
        category text,color text,brand text,distinctive_features text,sensitivity text);
    if not officer() and (v.finder_info is not null or v.sensitivity='CLEARED'
        or photo->>'sensitivity'='CLEARED') then raise insufficient_privilege; end if;
    if creating then
        insert into report_revisions(report_id,revision_no)
        select p_report,coalesce(max(revision_no),0)+1 from report_revisions where report_id=p_report
        returning id,edit_version into rev,expected;
    end if;
    update report_revisions set description=v.description,event_at=v.event_at,
        event_location=v.event_location,finder_info=v.finder_info,category=v.category,
        color=v.color,brand=v.brand,distinctive_features=v.distinctive_features,
        sensitivity=coalesce(v.sensitivity,'UNCLASSIFIED'),edit_version=case when creating then 1 else edit_version+1 end
    where id=rev and report_id=p_report and edit_version=expected and approved_at is null
    returning id into result;
    if not found then raise exception 'stale draft'; end if;
    if photo is not null then
        delete from report_photos where revision_id=rev;
        if photo <> 'null'::jsonb then
            insert into report_photos(revision_id,blob_key,mime_type,size_bytes,sensitivity)
            values(rev,photo->>'blob_key',photo->>'mime_type',(photo->>'size_bytes')::integer,
                coalesce(photo->>'sensitivity','UNCLASSIFIED'));
        end if;
    end if;
    update reports set status=case when status='AWAITING_APPROVAL' then 'DRAFT' else status end
        where id=p_report;
    return result;
end $$;

create function open_review(p_report uuid) returns void
language plpgsql security definer set search_path=pg_catalog,campus,pg_temp as $$
declare r reports;
begin
    r := editable(p_report);
    if not exists(select from report_revisions where report_id=p_report and approved_at is null)
        then raise exception 'no draft'; end if;
    if r.kind='LOST' and r.status='DRAFT' then
        update reports set status='AWAITING_APPROVAL' where id=p_report;
    end if;
end $$;

create function approve_revision(p_report uuid, rev uuid, expected integer, safe_input text default null,
                                 input_signature text default null)
returns uuid language plpgsql security definer set search_path=pg_catalog,campus,pg_temp as $$
declare r reports; v report_revisions;
begin
    select * into r from reports where id=p_report for update;
    if not found or not coalesce(can_review(r),false)
       or (r.kind='LOST' and r.created_by<>actor_id()) then raise insufficient_privilege; end if;
    select * into v from report_revisions where report_id=p_report and id=rev for update;
    if not found or expected is distinct from v.edit_version then raise exception 'stale review'; end if;
    if v.approved_at is not null then return rev; end if;
    if r.status not in ('AWAITING_APPROVAL','PENDING','HELD_BY_SECURITY')
       and not (r.kind='FOUND' and r.status='DRAFT') then raise exception 'review required'; end if;
    if r.kind='FOUND' and v.finder_info is null then raise exception 'finder required'; end if;
    -- Only backend-cleared input bound to this reviewed version can leave the DB.
    if safe_input is not null and not exists (
        select from context_secret where input_signature=encode(public.hmac(
            convert_to('input:' || pg_current_xact_id()::text || ':' || rev::text ||
                ':' || expected::text || ':' || safe_input, 'UTF8'),
            decode(key_hex,'hex'),'sha256'),'hex')
    ) then raise insufficient_privilege; end if;
    update report_revisions set approved_by=actor_id(),approved_at=clock_timestamp() where id=rev;
    update reports set approved_revision_id=rev,
        status=case kind when 'LOST' then 'PENDING' else 'HELD_BY_SECURITY' end where id=p_report;
    insert into report_embeddings(revision_id,input_text) values(rev,safe_input);
    return rev;
end $$;

-- An assigned officer may classify a lost draft without changing the student's text.
create function classify_draft(p_report uuid, rev uuid, expected integer,
                               classification text, photo_classification text) returns void
language plpgsql security definer set search_path=pg_catalog,campus,pg_temp as $$
begin
    perform from reports where id=p_report and assigned_officer_id=actor_id() and officer()
        and status in ('DRAFT','AWAITING_APPROVAL','PENDING','HELD_BY_SECURITY') for update;
    if not found then raise insufficient_privilege; end if;
    update report_revisions set sensitivity=classification,edit_version=edit_version+1
        where report_id=p_report and id=rev and edit_version=expected and approved_at is null;
    if not found then raise exception 'stale draft'; end if;
    update report_photos set sensitivity=photo_classification where revision_id=rev;
end $$;
grant execute on function classify_draft(uuid,uuid,integer,text,text) to loc_app;

create function move_item(p_report uuid, location text) returns void
language plpgsql security definer set search_path=pg_catalog,campus,pg_temp as $$
begin
    update reports set custody_location=location where id=p_report and kind='FOUND'
        and assigned_officer_id=actor_id() and officer() and status in ('DRAFT','HELD_BY_SECURITY');
    if not found then raise insufficient_privilege; end if;
end $$;
grant execute on function create_report(text,text),save_draft(uuid,uuid,integer,jsonb,jsonb),
    open_review(uuid),approve_revision(uuid,uuid,integer,text,text),move_item(uuid,text) to loc_app;

-- Claim commits before the external call. Never return raw revision fields.
create function claim_embedding()
returns table(revision_id uuid,claim_token uuid,model text,input_text text,attempt_count integer)
language plpgsql security definer set search_path=pg_catalog,campus,pg_temp as $$
declare job report_embeddings;
begin
    select e.* into job from report_embeddings e join reports r on r.approved_revision_id=e.revision_id
    where e.status='PENDING' and e.next_attempt_at<=now()
      and (e.claim_expires_at is null or e.claim_expires_at<=now())
      and r.status in ('PENDING','HELD_BY_SECURITY')
    order by e.next_attempt_at,e.revision_id limit 1 for update of e skip locked;
    if not found then return; end if;
    if job.attempt_count>=5 or job.input_text is null then
        update report_embeddings e set status='FAILED',claim_token=null,claim_expires_at=null,
            error_code=case when job.input_text is null then 'NO_SAFE_INPUT' else 'EXHAUSTED' end
            where e.revision_id=job.revision_id;
        return;
    end if;
    return query update report_embeddings e set attempt_count=e.attempt_count+1,
        claim_token=gen_random_uuid(),claim_expires_at=clock_timestamp()+interval '2 minutes'
        where e.revision_id=job.revision_id
        returning e.revision_id,e.claim_token,e.model,e.input_text::text,e.attempt_count;
end $$;

create function finish_embedding(rev uuid, token uuid, result real[], failure text default null)
returns void language plpgsql security definer set search_path=pg_catalog,campus,public,pg_temp as $$
begin
    perform from reports where approved_revision_id=rev and status in ('PENDING','HELD_BY_SECURITY') for update;
    if not found then raise exception 'obsolete job'; end if;
    if (result is null)=(failure is null) then raise exception 'provide one outcome'; end if;
    update report_embeddings set embedding=result::vector(1536),
        status=case when failure is null then 'READY'
            when failure in ('TIMEOUT','PROVIDER') and attempt_count<5 then 'PENDING' else 'FAILED' end,
        claim_token=null,claim_expires_at=null,error_code=failure,
        next_attempt_at=clock_timestamp()+interval '30 seconds'*attempt_count
    where revision_id=rev and status='PENDING' and claim_token=token and claim_expires_at>clock_timestamp();
    if not found then raise exception 'invalid or expired claim'; end if;
end $$;
grant execute on function claim_embedding(),finish_embedding(uuid,uuid,real[],text) to loc_worker;

-- Shared eligibility query for both display and the locked decision.
create function rank_candidates(lost uuid)
returns table(lost_report_id uuid,found_report_id uuid,lost_revision_id uuid,
              found_revision_id uuid,similarity_score double precision)
language sql stable security definer set search_path=pg_catalog,campus,public,pg_temp as $$
    select l.id,f.id,a.revision_id,b.revision_id,1-(b.embedding <=> a.embedding) as score
    from reports l join report_embeddings a on a.revision_id=l.approved_revision_id
    join reports f on f.assigned_officer_id=l.assigned_officer_id
    join report_embeddings b on b.revision_id=f.approved_revision_id and b.model=a.model
    where officer() and l.assigned_officer_id=actor_id() and l.created_by<>actor_id()
      and l.id=lost and l.status='PENDING' and f.status='HELD_BY_SECURITY'
      and a.status='READY' and b.status='READY' and 1-(b.embedding <=> a.embedding)>=0.70
      and not exists (
        select from match_decisions d
        join report_embeddings x on x.revision_id=d.lost_revision_id
        join report_embeddings y on y.revision_id=d.found_revision_id
        where d.lost_report_id=l.id and d.found_report_id=f.id
          and (d.decision='CONFIRMED' or (x.input_hash=a.input_hash and y.input_hash=b.input_hash)))
    order by score desc,f.id limit 20
$$;

create function decide_match(lost uuid, item uuid, lost_rev uuid, item_rev uuid,
                             verdict text, location text default null) returns uuid
language plpgsql security definer set search_path=pg_catalog,campus,pg_temp as $$
declare result uuid; score double precision;
begin
    if not officer() then raise insufficient_privilege; end if;
    perform from reports where id in (lost,item) and assigned_officer_id=actor_id() order by id for update;
    select similarity_score into score from rank_candidates(lost)
        where found_report_id=item and lost_revision_id=lost_rev and found_revision_id=item_rev;
    if not found then raise exception 'ineligible candidate'; end if;
    insert into match_decisions(lost_report_id,lost_revision_id,found_report_id,found_revision_id,
        similarity_score,decision,reviewed_by,collection_location)
    values(lost,lost_rev,item,item_rev,score,verdict,actor_id(),location) returning id into result;
    if verdict='CONFIRMED' then
        update reports set status='FOUND' where id=lost;
        update reports set status='READY_FOR_COLLECTION',custody_location=location where id=item;
        insert into notifications(recipient_id,report_id,match_id,message,collection_location)
        select created_by,id,result,'Your item is ready for collection.',location from reports where id=lost;
    end if;
    return result;
end $$;

create function record_return(pair uuid, verified boolean, collected boolean, location text)
returns uuid language plpgsql security definer set search_path=pg_catalog,campus,pg_temp as $$
declare d match_decisions; result uuid; n integer;
begin
    if not officer() then raise insufficient_privilege; end if;
    select * into d from match_decisions where id=pair and decision='CONFIRMED';
    perform from reports where assigned_officer_id=actor_id() and
        ((id=d.lost_report_id and status='FOUND' and created_by<>actor_id())
        or (id=d.found_report_id and status='READY_FOR_COLLECTION')) order by id for update;
    get diagnostics n = row_count;
    if n<>2 then raise insufficient_privilege; end if;
    insert into return_records(match_id,officer_id,ownership_verified,handed_over,handover_location)
        values(pair,actor_id(),verified,collected,location) returning id into result;
    update reports set status='RETURNED' where id=d.lost_report_id;
    update reports set status='RETURNED',custody_location=location where id=d.found_report_id;
    return result;
end $$;
grant execute on function rank_candidates(uuid),decide_match(uuid,uuid,uuid,uuid,text,text),
    record_return(uuid,boolean,boolean,text) to loc_app;
