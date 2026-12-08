-- What the map reads of the served layout (07 §6.1; PL-81): the circles of a level, or of a parent's children, and the
-- top level. The primary key leads with the node; this index serves a level and a parent.
CREATE INDEX layout_nodes_by_level ON navigation.layout_nodes (corpus_id, run_id, layout_profile, level, parent_ref);
