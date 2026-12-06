-- Campaigns (09 §6, §8; PL-19, PL-20): their kinds and states, the campaign's own read of the event log, one open
-- campaign per corpus, and the operator's cancel before the switch.
ALTER TABLE pipeline.campaigns
    ADD COLUMN event_position bigint NOT NULL DEFAULT 0,  -- the campaign's read: its events above this are unread
    ADD CHECK (kind IN ('rebuild_corpus', 'reextract', 'reresolve', 'restructure', 'regrow', 'reanalyse', 'repassport')),
    ADD CHECK (status IN ('running', 'completed', 'cancelled'));
CREATE UNIQUE INDEX campaigns_one_open ON pipeline.campaigns (corpus_id) WHERE status = 'running';

-- Waits for the corpus's scheduler pass and locks the campaign's jobs; then, in statements whose snapshots are newer
-- than those locks, refuses a campaign that has an event (its switch job committed: rule 5 of 09 §8), and otherwise
-- cancels its unfinished jobs and the campaign. A running switch job can then no longer complete. Returns the
-- campaign, changed or not; null for an unknown one.
CREATE FUNCTION pipeline.cancel_campaign(campaign_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    corpus text;
BEGIN
    SELECT c.corpus_id INTO corpus FROM pipeline.campaigns c WHERE c.campaign_id = cancel_campaign.campaign_id;
    IF corpus IS NULL THEN
        RETURN NULL;
    END IF;
    PERFORM pg_advisory_xact_lock(hashtext('pipeline.scheduler'), hashtext(corpus));
    PERFORM FROM pipeline.jobs j WHERE j.campaign_id = cancel_campaign.campaign_id FOR UPDATE;
    PERFORM FROM pipeline.campaigns c WHERE c.campaign_id = cancel_campaign.campaign_id AND c.status = 'running'
        FOR UPDATE;
    IF EXISTS (SELECT FROM pipeline.campaigns c
               WHERE c.campaign_id = cancel_campaign.campaign_id AND c.status = 'running') THEN
        IF EXISTS (SELECT FROM pipeline.events e WHERE e.campaign_id = cancel_campaign.campaign_id) THEN
            RAISE EXCEPTION 'campaign % has switched: it can only complete', cancel_campaign.campaign_id
                USING ERRCODE = 'object_not_in_prerequisite_state';
        END IF;
        UPDATE pipeline.jobs j SET status = 'cancelled', finished_at = now(), lease_expires_at = NULL
        WHERE j.campaign_id = cancel_campaign.campaign_id AND j.status IN ('queued', 'running', 'dead');
        UPDATE pipeline.campaigns c SET status = 'cancelled' WHERE c.campaign_id = cancel_campaign.campaign_id;
    END IF;
    RETURN (SELECT to_jsonb(c) FROM pipeline.campaigns c WHERE c.campaign_id = cancel_campaign.campaign_id);
END $$;

REVOKE EXECUTE ON FUNCTION pipeline.cancel_campaign(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pipeline.cancel_campaign(uuid) TO coordinator;
