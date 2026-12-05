-- Every service's readiness check reads the migration ledger: a release is ready once the migrations it needs are
-- applied (09 §10). Reading the ledger is the only right a service role holds in `public`.
GRANT SELECT ON public.schema_migrations TO coordinator, ingestion, entity, graph, analytics, description, navigation;
