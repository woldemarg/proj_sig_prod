-- The roles, the schemas and the grants of the service `agent` (13 §5, §9), as 0001 gives them to the others, and the
-- ledger that `/ready` reads (0006). Of the other services' schemas it reads `pipeline_api` alone: the corpora, their
-- profiles and bindings, where no text of a corpus is. It reaches the graph through navigation, over HTTP.
DO $$
BEGIN  -- roles belong to the server, so another database on it may have created them already
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'agent') THEN
        CREATE ROLE agent LOGIN;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'agent_migrator') THEN
        CREATE ROLE agent_migrator NOLOGIN;
    END IF;
END $$;
GRANT agent TO agent_migrator;
CREATE SCHEMA agent AUTHORIZATION agent_migrator;
CREATE SCHEMA agent_api AUTHORIZATION agent_migrator;
GRANT USAGE ON SCHEMA agent, agent_api TO agent;
ALTER DEFAULT PRIVILEGES FOR ROLE agent_migrator IN SCHEMA agent
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO agent;
ALTER DEFAULT PRIVILEGES FOR ROLE agent_migrator IN SCHEMA agent GRANT USAGE ON SEQUENCES TO agent;
ALTER DEFAULT PRIVILEGES FOR ROLE agent_migrator IN SCHEMA agent_api GRANT SELECT ON TABLES TO agent;

GRANT USAGE ON SCHEMA pipeline_api TO agent;
GRANT SELECT ON ALL TABLES IN SCHEMA pipeline_api TO agent;
ALTER DEFAULT PRIVILEGES FOR ROLE coordinator_migrator IN SCHEMA pipeline_api GRANT SELECT ON TABLES TO agent;
GRANT USAGE ON SCHEMA pipeline TO agent;  -- for the one function of 0044
GRANT SELECT ON public.schema_migrations TO agent;
