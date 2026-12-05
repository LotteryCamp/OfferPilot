ALTER FUNCTION core.cleanup_requirement_evidence()
    SECURITY DEFINER SET search_path = pg_catalog, pg_temp;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'offerpilot_app') THEN
        GRANT DELETE ON core.matter, core.task TO offerpilot_app;
    END IF;
END $$;
