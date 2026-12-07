-- A concept's related concepts from either side (07 §7.4): the key serves `concept_lo`, this index `concept_hi`.
CREATE INDEX concept_related_by_hi ON graph.concept_related (concept_hi);
