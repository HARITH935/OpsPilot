-- A shop with a history (ADR 0020): ORDER_HISTORY_SEED old, finished orders, so the chaos lab's database is as big as
-- a real shop's after a while. A missing index (C03) or a small connection pool (C06) only shows on a big table.
-- 0 (the default everywhere but the chaos cluster) adds nothing.
--
-- Repeatable (R__): it runs again when the number changes (the placeholder below is part of its text). Each run
-- first removes the previous seed, so the table ends with exactly that many. The seed orders are marked by their
-- customer_id 'history-seed' and have no items: they are only there to be counted and listed.
DO $$
DECLARE
    wanted integer := '${order-history-seed}'::integer;   -- not a whole number: the migration fails, the pod won't start
BEGIN
    IF wanted < 0 OR wanted > 1000000 THEN
        RAISE EXCEPTION 'ORDER_HISTORY_SEED must be 0 to 1000000, got %', wanted;
    END IF;

    DELETE FROM orders WHERE customer_id = 'history-seed';

    INSERT INTO orders (id, customer_id, status, total_amount, cancel_reason, version, created_at, updated_at)
    SELECT gen_random_uuid(),
           'history-seed',
           CASE WHEN n % 10 = 0 THEN 'CANCELLED' ELSE 'CONFIRMED' END,   -- 1 in 10 cancelled, as in a real shop
           (10 + n % 190)::numeric(12, 2),                                 -- 10.00 to 199.00
           CASE WHEN n % 10 = 0 THEN 'PAYMENT_FAILED' END,
           0,
           now() - n * interval '100 seconds',                            -- one every 100 s, going back in time
           now() - n * interval '100 seconds' + interval '2 seconds'
    FROM generate_series(1, wanted) AS n;
END
$$;

-- Fresh statistics now, not when autovacuum next looks (up to a minute later): until then the planner still thinks
-- the table is small and may read all of it instead of using the index.
ANALYZE orders;
