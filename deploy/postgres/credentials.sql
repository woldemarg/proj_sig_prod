-- The runtime roles' passwords in the Compose project (deploy/compose), passed as psql variables. The migrations create
-- the roles without one; a platform sets them from its secret store instead (11 §4, §6).
ALTER ROLE coordinator PASSWORD :'coordinator';
ALTER ROLE ingestion PASSWORD :'ingestion';
ALTER ROLE graph PASSWORD :'graph';  -- the end-to-end check reads batches as the graph service will
ALTER ROLE entity PASSWORD :'entity';
ALTER ROLE analytics PASSWORD :'analytics';
ALTER ROLE description PASSWORD :'description';
ALTER ROLE navigation PASSWORD :'navigation';
ALTER ROLE navigation_reader PASSWORD :'navigation_reader';  -- the navigation API's
ALTER ROLE agent PASSWORD :'agent';
