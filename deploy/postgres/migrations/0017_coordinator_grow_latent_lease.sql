-- graph.grow_latent's lease is twice its first batch, rounded up to the minute (plan decision 4). 0003 took 85.3 s,
-- the batch in memory; as a job in the image, loading and writing the run, it takes 93.7 s (the M1 gate report). A
-- deployment that set its own lease keeps it.
UPDATE pipeline.job_type_config SET lease = interval '240 seconds'
WHERE job_type = 'graph.grow_latent' AND lease = interval '180 seconds';
