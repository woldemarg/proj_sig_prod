-- Roles and schemas of every service, and the grants between them (11 §5.1, §6; 10 §8). Run by the cluster
-- administrator. A service has a runtime role named after it and a migration role `<service>_migrator`, which owns the
-- service's schema and its `_api` schema and runs the service's migrations. The runtime role reads and writes the
-- tables of its own schema and creates nothing in any schema of the database. The migration role holds the rights of
-- its runtime role, so a view it creates can read the contracts that its service consumes.
DO $$
DECLARE
    s record;
BEGIN
    FOR s IN SELECT * FROM (VALUES
        ('coordinator', 'pipeline'), ('ingestion', 'ingestion'), ('entity', 'entity'), ('graph', 'graph'),
        ('analytics', 'analytics'), ('description', 'description'), ('navigation', 'navigation')
    ) AS t(service, schema)
    LOOP
        -- roles belong to the server, so another database on it may have created them already
        IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = s.service) THEN
            EXECUTE format('CREATE ROLE %I LOGIN', s.service);
        END IF;
        IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = s.service || '_migrator') THEN
            EXECUTE format('CREATE ROLE %I NOLOGIN', s.service || '_migrator');
        END IF;
        EXECUTE format('GRANT %I TO %I', s.service, s.service || '_migrator');
        EXECUTE format('CREATE SCHEMA %I AUTHORIZATION %I', s.schema, s.service || '_migrator');
        EXECUTE format('CREATE SCHEMA %I AUTHORIZATION %I', s.schema || '_api', s.service || '_migrator');
        EXECUTE format('GRANT USAGE ON SCHEMA %I, %I TO %I', s.schema, s.schema || '_api', s.service);
        EXECUTE format(
            'ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA %I GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO %I',
            s.service || '_migrator', s.schema, s.service);
        EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA %I GRANT USAGE ON SEQUENCES TO %I',
            s.service || '_migrator', s.schema, s.service);
    END LOOP;
END $$;

-- The readers of each `_api` schema: its owner and the consumers of its contracts in 10 §8
-- (tests/test_database.py checks this against the catalogue). A view runs with its owner's rights, so a reader needs
-- nothing on the tables behind it.
GRANT USAGE ON SCHEMA pipeline_api TO ingestion, entity, graph, analytics, description, navigation;
ALTER DEFAULT PRIVILEGES FOR ROLE coordinator_migrator IN SCHEMA pipeline_api
    GRANT SELECT ON TABLES TO coordinator, ingestion, entity, graph, analytics, description, navigation;
GRANT USAGE ON SCHEMA ingestion_api TO coordinator, entity, graph, analytics, description, navigation;
ALTER DEFAULT PRIVILEGES FOR ROLE ingestion_migrator IN SCHEMA ingestion_api
    GRANT SELECT ON TABLES TO ingestion, coordinator, entity, graph, analytics, description, navigation;
GRANT USAGE ON SCHEMA entity_api TO graph, description, navigation;
ALTER DEFAULT PRIVILEGES FOR ROLE entity_migrator IN SCHEMA entity_api
    GRANT SELECT ON TABLES TO entity, graph, description, navigation;
GRANT USAGE ON SCHEMA graph_api TO analytics, description, navigation;
ALTER DEFAULT PRIVILEGES FOR ROLE graph_migrator IN SCHEMA graph_api
    GRANT SELECT ON TABLES TO graph, analytics, description, navigation;
GRANT USAGE ON SCHEMA analytics_api TO description, navigation;
ALTER DEFAULT PRIVILEGES FOR ROLE analytics_migrator IN SCHEMA analytics_api
    GRANT SELECT ON TABLES TO analytics, description, navigation;
GRANT USAGE ON SCHEMA description_api TO navigation;
ALTER DEFAULT PRIVILEGES FOR ROLE description_migrator IN SCHEMA description_api
    GRANT SELECT ON TABLES TO description, navigation;
ALTER DEFAULT PRIVILEGES FOR ROLE navigation_migrator IN SCHEMA navigation_api
    GRANT SELECT ON TABLES TO navigation;

-- Every service role may call the job and event functions in `pipeline` (09 §3) and holds no other right there.
GRANT USAGE ON SCHEMA pipeline TO ingestion, entity, graph, analytics, description, navigation;
