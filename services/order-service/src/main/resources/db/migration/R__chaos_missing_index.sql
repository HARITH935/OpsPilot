-- Chaos fault C03, "a migration drops an index" (ADR 0018, ADR 0020). Off everywhere except in the chaos lab.
--
-- A repeatable migration (R__): Flyway runs it again whenever its text changes, and the text includes the flag's
-- value below (Flyway fills in the placeholder before it compares). So a new revision with CHAOS_MISSING_INDEX=true
-- drops the index, and a rollback (the flag back to false) creates it again. With the flag off it only makes sure
-- V1's index exists: a no-op.
--
-- Without the index, every "orders with this status, newest first" query (the order list, the saga timeout job every
-- 5 s) reads the whole table and sorts it. On a big table (R__order_history_seed) that is slow.
DO $$
BEGIN
    -- the words Spring reads as true for chaos.missing-index (anything else, Spring refuses to start)
    IF lower('${chaos-missing-index}') IN ('true', 'on', 'yes', '1') THEN
        DROP INDEX IF EXISTS idx_orders_status_created_at;
    ELSE
        CREATE INDEX IF NOT EXISTS idx_orders_status_created_at ON orders (status, created_at);
    END IF;
END
$$;
