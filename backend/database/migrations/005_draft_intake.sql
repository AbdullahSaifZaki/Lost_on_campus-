-- Applied by install.psql, or as the DB administrator in a single transaction.
set local role loc_admin;
set local search_path = campus, pg_catalog;

-- A replacement form accepts all four reviewed values, including intentional nulls.
-- Classification also bumps edit_version, but never updates the attributes.
alter table report_revisions add column attributes_reviewed boolean not null default false;
grant select(attributes_reviewed) on report_revisions to loc_app;

create function remember_manual_attributes() returns trigger language plpgsql as $$
begin
    -- A form edit cannot undo an officer's restriction. Only classify_draft can.
    if old.sensitivity='SENSITIVE' then new.sensitivity := 'SENSITIVE'; end if;
    new.attributes_reviewed := true;
    return new;
end $$;
create trigger manual_attributes before update of category,color,brand,distinctive_features
    on report_revisions for each row when (new.edit_version > old.edit_version)
    execute function remember_manual_attributes();

-- No report contents, tokens or private references are copied into retry receipts.
create table draft_requests (
    actor uuid not null references users(id),
    request_id uuid not null,
    fingerprint bytea not null,
    report_id uuid not null,
    revision_id uuid not null,
    primary key(actor, request_id),
    foreign key(report_id, revision_id) references report_revisions(report_id,id)
);
alter table draft_requests enable row level security;
revoke all on draft_requests from public,loc_app,loc_worker;

create function create_draft_once(request_id uuid, kind text, custody text, fields jsonb, photo jsonb)
returns table(report_id uuid, revision_id uuid)
language plpgsql security definer set search_path=pg_catalog,campus,pg_temp as $$
declare
    uid uuid := actor_id();
    prior draft_requests;
    fingerprint bytea := public.digest(jsonb_build_array(kind,custody,fields,photo)::text,'sha256');
begin
    if uid is null or request_id is null or (kind='FOUND' and not officer()) then
        raise insufficient_privilege;
    end if;
    -- Serialize concurrent first submissions. Different actors have independent keys.
    perform pg_advisory_xact_lock(hashtextextended(uid::text || request_id::text, 0));
    select * into prior from draft_requests d where d.actor=uid and d.request_id=$1;
    if found then
        if prior.fingerprint<>fingerprint then raise exception 'idempotency conflict'; end if;
        perform editable(prior.report_id);
        return query select prior.report_id,prior.revision_id;
        return;
    end if;
    report_id := create_report(kind,custody);
    revision_id := save_draft(report_id,null,null,fields,photo);
    insert into draft_requests values(uid,request_id,fingerprint,report_id,revision_id);
    return next;
end $$;
revoke execute on function create_draft_once(uuid,text,text,jsonb,jsonb) from public;
grant execute on function create_draft_once(uuid,text,text,jsonb,jsonb) to loc_app;
