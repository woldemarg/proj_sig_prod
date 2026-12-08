-- The navigation API's role (07 §9, 10 §8 rule 6, 11 §6; PL-59): it reads the contracts navigation consumes, the
-- tables of navigation's own schema and the migration ledger, and runs the two search functions; it writes nothing and
-- calls no `pipeline` function. The layout worker keeps the role `navigation`, the writer of that schema. A later
-- contract object, or a later navigation table, is readable by default, per migration role as 0001 grants them.
DO $$
BEGIN
    -- roles belong to the server, so another database on it may have created this one already
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'navigation_reader') THEN
        CREATE ROLE navigation_reader LOGIN;
    END IF;
END $$;

GRANT USAGE ON SCHEMA navigation, pipeline_api, ingestion_api, entity_api, graph_api, analytics_api, description_api
    TO navigation_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA
    navigation, pipeline_api, ingestion_api, entity_api, graph_api, analytics_api, description_api
    TO navigation_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE navigation_migrator IN SCHEMA navigation GRANT SELECT ON TABLES TO navigation_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE coordinator_migrator IN SCHEMA pipeline_api
    GRANT SELECT ON TABLES TO navigation_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE ingestion_migrator IN SCHEMA ingestion_api
    GRANT SELECT ON TABLES TO navigation_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE entity_migrator IN SCHEMA entity_api GRANT SELECT ON TABLES TO navigation_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE graph_migrator IN SCHEMA graph_api GRANT SELECT ON TABLES TO navigation_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE analytics_migrator IN SCHEMA analytics_api
    GRANT SELECT ON TABLES TO navigation_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE description_migrator IN SCHEMA description_api
    GRANT SELECT ON TABLES TO navigation_reader;
-- dense_search_v1 runs with its caller's rights and was never revoked from PUBLIC: the reads above let it run
GRANT EXECUTE ON FUNCTION ingestion_api.lexical_search_v1(text, text, integer) TO navigation_reader;
GRANT SELECT ON public.schema_migrations TO navigation_reader;
