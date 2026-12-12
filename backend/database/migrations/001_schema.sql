-- Run via install.psql in a dedicated database.
create extension if not exists vector;
create extension if not exists pgcrypto;
set local role loc_admin;
create schema campus;
set search_path = campus, public;

create table users (
    id uuid primary key default gen_random_uuid(),
    auth0_sub varchar(255) unique not null check (auth0_sub ~ '\S'),
    name varchar(200) check (name ~ '\S'),
    email varchar(320) check (email ~ '\S'),
    role text not null default 'CAMPUS_USER' check (role in ('CAMPUS_USER','SECURITY_OFFICER')),
    active boolean not null default true,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table reports (
    id uuid primary key default gen_random_uuid(),
    kind text not null check (kind in ('LOST','FOUND')),
    status text not null default 'DRAFT',
    created_by uuid not null references users on delete restrict,
    assigned_officer_id uuid references users on delete restrict,
    approved_revision_id uuid,
    custody_location varchar(256) check (custody_location ~ '\S'),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    check ((kind='LOST' and custody_location is null and
            status in ('DRAFT','AWAITING_APPROVAL','PENDING','FOUND','RETURNED'))
        or (kind='FOUND' and assigned_officer_id is not null and
            status in ('DRAFT','HELD_BY_SECURITY','READY_FOR_COLLECTION','RETURNED'))),
    check ((approved_revision_id is null) = (status in ('DRAFT','AWAITING_APPROVAL'))),
    check (kind <> 'FOUND' or status='DRAFT' or custody_location is not null)
);
create index reports_owner on reports(created_by, created_at desc);
create index reports_queue on reports(assigned_officer_id, status);

create table report_revisions (
    id uuid primary key default gen_random_uuid(),
    report_id uuid not null references reports on delete restrict,
    revision_no integer not null check (revision_no > 0),
    edit_version integer not null default 1 check (edit_version > 0),
    description varchar(5000),
    event_at timestamptz check (isfinite(event_at)),
    event_location varchar(256),
    finder_info varchar(512) check (finder_info ~ '\S'),
    category varchar(100) check (category ~ '\S'),
    color varchar(100) check (color ~ '\S'),
    brand varchar(128) check (brand ~ '\S'),
    distinctive_features varchar(1000) check (distinctive_features ~ '\S'),
    sensitivity text not null default 'UNCLASSIFIED'
        check (sensitivity in ('UNCLASSIFIED','SENSITIVE','CLEARED')),
    approved_by uuid references users on delete restrict,
    approved_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (report_id, revision_no),
    unique (report_id, id),
    check ((approved_at is null) = (approved_by is null)),
    check (approved_at is null or (description is not null and description ~ '\S'
        and event_at is not null and event_location is not null and event_location ~ '\S'))
);
create unique index one_draft on report_revisions(report_id) where approved_at is null;
alter table reports add constraint approved_same_report
    foreign key (id, approved_revision_id) references report_revisions(report_id,id) on delete restrict;

create table report_photos (
    revision_id uuid primary key references report_revisions on delete restrict,
    blob_key varchar(512) unique not null check (blob_key ~ '^[A-Za-z0-9_-][A-Za-z0-9_./-]*$' and strpos(blob_key,'..')=0),
    mime_type text not null check (mime_type in ('image/jpeg','image/png','image/webp')),
    size_bytes integer not null check (size_bytes between 1 and 10485760),
    sensitivity text not null default 'UNCLASSIFIED'
        check (sensitivity in ('UNCLASSIFIED','SENSITIVE','CLEARED')),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table report_embeddings (
    revision_id uuid primary key references report_revisions on delete restrict,
    status text not null default 'PENDING' check (status in ('PENDING','READY','FAILED')),
    model text not null default 'text-embedding-3-small' check (model ~ '\S'),
    -- Only the separately cleared, canonical payload may enter the worker queue.
    input_text varchar(8000) check (input_text ~ '\S'),
    input_hash bytea generated always as (digest(input_text, 'sha256')) stored,
    embedding vector(1536),
    attempt_count integer not null default 0 check (attempt_count between 0 and 5),
    claim_token uuid unique,
    claim_expires_at timestamptz,
    next_attempt_at timestamptz not null default now(),
    error_code text check (error_code in ('TIMEOUT','PROVIDER','INVALID_VECTOR','NO_SAFE_INPUT','EXHAUSTED')),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    check ((claim_token is null) = (claim_expires_at is null)),
    check (claim_token is null or status='PENDING'),
    check ((status='READY') = (embedding is not null)),
    check (status <> 'READY' or (vector_norm(embedding)>0 and input_hash is not null and error_code is null)),
    check (status <> 'FAILED' or error_code is not null)
);
create index due_jobs on report_embeddings(next_attempt_at,revision_id) where status='PENDING';

create table match_decisions (
    id uuid primary key default gen_random_uuid(),
    lost_report_id uuid not null,
    lost_revision_id uuid not null,
    found_report_id uuid not null,
    found_revision_id uuid not null,
    similarity_score double precision not null check (similarity_score between -1 and 1),
    decision text not null check (decision in ('CONFIRMED','REJECTED')),
    reviewed_by uuid not null references users on delete restrict,
    reviewed_at timestamptz not null default now(),
    collection_location varchar(256) check (collection_location ~ '\S'),
    check ((decision='CONFIRMED') = (collection_location is not null)),
    check (lost_report_id <> found_report_id),
    foreign key (lost_report_id,lost_revision_id) references report_revisions(report_id,id) on delete restrict,
    foreign key (found_report_id,found_revision_id) references report_revisions(report_id,id) on delete restrict,
    unique (lost_revision_id,found_revision_id)
);
create unique index confirmed_lost on match_decisions(lost_report_id) where decision='CONFIRMED';
create unique index confirmed_found on match_decisions(found_report_id) where decision='CONFIRMED';
create index pair_history on match_decisions(lost_report_id,found_report_id);

create table notifications (
    id uuid primary key default gen_random_uuid(),
    recipient_id uuid not null references users on delete restrict,
    report_id uuid not null references reports on delete restrict,
    match_id uuid unique not null references match_decisions on delete restrict,
    type text not null default 'MATCH_CONFIRMED'
        check (type in ('MATCH_CONFIRMED','READY_FOR_COLLECTION','COLLECTION_CONFIRMED')),
    message text not null,
    collection_location varchar(256) not null,
    is_read boolean not null default false,
    created_at timestamptz not null default now()
);

create table return_records (
    id uuid primary key default gen_random_uuid(),
    match_id uuid unique not null references match_decisions on delete restrict,
    officer_id uuid not null references users on delete restrict,
    ownership_verified boolean not null check (ownership_verified),
    handed_over boolean not null check (handed_over),
    handover_location varchar(256) not null check (handover_location ~ '\S'),
    returned_at timestamptz not null default now()
);

create table context_secret (
    singleton boolean primary key default true check (singleton),
    key_hex text not null check (key_hex ~ '^[0-9a-f]{64}$')
);
