-- What navigation reads of a run by key (07 §6.1, §7.4; PL-80): a community's rows in every kept run, a run's
-- children of a community and its members, `BRIDGES` from the higher end, and the lineage event that ended a community.
-- The primary keys lead with the run and the lower end; these indexes serve the other directions.
CREATE INDEX run_communities_by_community ON analytics.run_communities (community_id);
CREATE INDEX run_communities_by_parent ON analytics.run_communities (run_id, parent_id);
CREATE INDEX community_members_by_community ON analytics.community_members (run_id, community_id);
CREATE INDEX supergraph_edges_by_hi ON analytics.supergraph_edges (run_id, concept_hi);
CREATE INDEX community_edges_by_hi ON analytics.community_edges (run_id, level, community_hi);
CREATE INDEX lineage_by_from ON analytics.lineage USING gin (from_ids);
