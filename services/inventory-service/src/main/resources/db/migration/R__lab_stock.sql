-- A warehouse that doesn't run dry, for the lab's long runs (ADR 0021, addendum): with LAB_STOCK above 0, every product
-- but SKU-10 has at least that many units on hand. The seed's 100-800 per product sell out within minutes of steady
-- traffic, and from then on every order is cancelled OUT_OF_STOCK: the chaos lab's hour of scenarios and Phase 8's
-- 5-hour runs of normal traffic need a shop that keeps selling. SKU-10 keeps its 3: the out-of-stock demo.
-- 0 (the default everywhere but the chaos cluster) changes nothing.
--
-- Repeatable (R__): it runs again when the number changes (the placeholder below is part of its text). It only ever
-- raises stock: reserved units stay reserved, and a lower number (or 0 again) takes nothing away.
DO $$
DECLARE
    wanted integer := '${lab-stock}'::integer;   -- not a whole number: the migration fails, the pod won't start
BEGIN
    IF wanted < 0 OR wanted > 10000000 THEN
        RAISE EXCEPTION 'LAB_STOCK must be 0 to 10000000, got %', wanted;
    END IF;

    UPDATE products
    SET stock   = wanted,
        version = version + 1   -- a change like any other: a reservation that read the old row retries (@Version)
    WHERE sku <> 'SKU-10'
      AND stock < wanted;
END
$$;
