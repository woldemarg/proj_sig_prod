-- graph.grow_latent's lease is twice its first batch, rounded up to the minute (plan decision 4). The model stack
-- now seals 1,000 chunks a batch and its growth profiles cap the first batch's dictionary at 316 concepts (PL-121):
-- as a job in the image that first batch (995 rows) takes 177.1 s on a stack still loading the corpus and 166.8 s on
-- a quiet one, against 0017's 93.7 s at 382 rows. A deployment that set its own lease keeps it.
UPDATE pipeline.job_type_config SET lease = interval '360 seconds'
WHERE job_type = 'graph.grow_latent' AND lease = interval '240 seconds';
