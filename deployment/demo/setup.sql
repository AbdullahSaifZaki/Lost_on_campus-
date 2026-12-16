BEGIN;
DO $$ BEGIN
    IF current_database() <> 'campus_demo' THEN RAISE EXCEPTION 'Demo database required'; END IF;
END $$;
SET LOCAL ROLE loc_admin;
INSERT INTO campus.users(auth0_sub, role, name) VALUES
    ('demo-campus', 'CAMPUS_USER', 'Elif Yılmaz'),
    ('demo-officer', 'SECURITY_OFFICER', 'Mehmet Kaya')
ON CONFLICT (auth0_sub) DO UPDATE SET name = EXCLUDED.name
WHERE users.name IS DISTINCT FROM EXCLUDED.name;

CREATE OR REPLACE FUNCTION campus.demo_assign() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,campus,pg_temp AS $$
BEGIN
    NEW.assigned_officer_id := (SELECT id FROM campus.users WHERE auth0_sub='demo-officer');
    RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER demo_assignment BEFORE INSERT ON campus.reports
    FOR EACH ROW WHEN (NEW.kind='LOST') EXECUTE FUNCTION campus.demo_assign();
COMMIT;
