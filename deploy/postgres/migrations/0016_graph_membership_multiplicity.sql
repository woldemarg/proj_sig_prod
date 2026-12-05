-- A membership's number of the engine's activations of its (chunk, concept) pair: two atoms an existing concept absorbs
-- can give one chunk that concept twice, and each pulls it. `member_count` is the sum, so a retirement decrements it
-- exactly (04 §7.4).
ALTER TABLE graph.chunk_concepts ADD COLUMN multiplicity integer NOT NULL DEFAULT 1 CHECK (multiplicity >= 1);
