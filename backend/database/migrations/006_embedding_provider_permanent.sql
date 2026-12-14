-- Apply via install.psql or as the database administrator in a single transaction.
set local role loc_admin;
set local search_path = campus, pg_catalog;

alter table report_embeddings
    drop constraint report_embeddings_error_code_check,
    add constraint report_embeddings_error_code_check check (error_code in (
        'TIMEOUT', 'PROVIDER', 'PROVIDER_PERMANENT',
        'INVALID_VECTOR', 'NO_SAFE_INPUT', 'EXHAUSTED'
    ));
