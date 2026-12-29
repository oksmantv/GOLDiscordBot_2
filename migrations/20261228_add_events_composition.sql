-- Migration: Add composition + briefing thread link to events (used by /yearreview)
ALTER TABLE events
    ADD COLUMN IF NOT EXISTS composition VARCHAR(100),
    ADD COLUMN IF NOT EXISTS briefing_thread_id BIGINT;
